"""PS-01 requirements: plain-word territory search, one shared graph, incremental updates, similar customers, order fields."""
from __future__ import annotations

import json
import random

import pytest

from backend import database as db
from backend import benchmark, connectors, importer, pins, pipeline, places, senzing_engine, webhooks, workflows
from backend.entity_resolution import resolve
from backend.pipeline import get_state


@pytest.fixture()
def conn(client):
    c = db.connect()
    yield c
    c.close()


def names(conn, q):
    r = workflows.territory_query(conn, get_state(conn), q)
    return {x["name"] for x in r["rows"]}, r


# ---------------------------------------------------------------- 1. territory search in plain words
@pytest.mark.parametrize("plain,same", [
    ("PIN 560058", "560058"), ("customers in PIN code 560058", "560058"), ("pincode 560058", "560058"),
    ("top customers in Chennai", "Chennai"), ("companies in Pune", "Pune"), ("5600xx", "PIN starting with 5600"),
    ("New Delhi", "Delhi"), ("Bangalore Urban district", "Bengaluru Urban district"), ("Mysore", "customers in Mysuru"),
])
def test_extra_words_do_not_change_the_answer(conn, plain, same):
    a, ra = names(conn, plain)
    b, _ = names(conn, same)
    assert a == b and ra["ignored"] == []
    if "Mys" not in plain:
        assert a


def test_district_pin_prefix_and_range_match_the_pin_of_each_customer(conn):
    accs = get_state(conn).active_accounts()

    def expect(ok):
        return {a["name"] for a in accs if any(p and ok(p) for p in [a["pin"], *(b.get("pin") for b in a["gstin_branches"]), *(s["pin"] for s in a["ship_to_sites"])])}
    assert names(conn, "Pune district")[0] == expect(lambda p: (pins.lookup(p) or {}).get("district") == "Pune") != set()
    assert names(conn, "pin 411")[0] == expect(lambda p: p.startswith("411")) != set()
    assert names(conn, "560050 to 560100")[0] == expect(lambda p: "560050" <= p <= "560100") != set()


def test_industry_and_category_words(conn):
    st = get_state(conn)
    for q, vertical, region in [("warehouse robots in Pune", "Warehouse AMR", "Pune"), ("Medical robotics in Pune", "Medical Robotics", "Pune"),
                                ("industrial automation", "Factory Automation", None)]:
        assert names(conn, q)[0] == {a["name"] for a in st.active_accounts() if a["vertical"] == vertical and region in (None, a["region"])}, q
    for q, cat in [("sensors", "Vision & LiDAR"), ("Edge AI", "Edge AI Compute"), ("fabrication", "Fabrication Services")]:
        assert names(conn, q)[0] == {a["name"] for a in st.active_accounts() if cat in {c["category"] for c in a["categories"]}} != set(), q


def test_unknown_word_is_reported_not_silently_dropped(conn):
    a, r = names(conn, "Pune blockchain")
    assert a == names(conn, "Pune")[0] and r["ignored"] == ["blockchain"]
    b, r = names(conn, "blockchain")  # the whole question is unknown: nobody, not everybody
    assert b == set() and r["ignored"] == []


@pytest.mark.parametrize("q,base,without", [
    ("customers without lidar in Pune", "Pune", ["lidar"]), ("no lidar Pune", "Pune", ["lidar"]), ("customers not buying lidar in Pune", "Pune", ["lidar"]),
    ("jetson but not lidar", "jetson", ["lidar"]), ("jetson buyers who haven't bought lidar", "jetson", ["lidar"]), ("jetson buyers who don\u2019t buy any lidar", "jetson", ["lidar"]),
    ("jetson customers who have never bought lidar", "jetson", ["lidar"]), ("Pune customers without lidar or stereo cameras", "Pune", ["lidar", "stereo camera"]),
    ("Karnataka customers except drone buyers", "Karnataka", ["drone"]), ("jetson without jetson orin nano", "jetson", ["orin nano"]),
])
def test_not_buying_a_product_leaves_out_its_buyers_and_nothing_else(conn, q, base, without):
    want = names(conn, base)[0] - set().union(*(names(conn, w)[0] for w in without))
    got, r = names(conn, q)
    assert got == want != set() and r["ignored"] == []


@pytest.mark.parametrize("q,base,without", [
    ("customers not in Pune", "", ["Pune"]), ("customers outside Karnataka", "", ["Karnataka"]), ("lidar buyers not in Pune", "lidar", ["Pune"]),
    ("customers not in Pune or Chennai", "", ["Pune", "Chennai"]), ("lidar buyers except Bengaluru", "lidar", ["Bengaluru"]), ("customers who aren't in Pune", "", ["Pune"]),
    ("customers not in PIN 560058", "", ["560058"]), ("Karnataka but not 560058", "Karnataka", ["560058"]), ("customers not in Pune district", "", ["Pune district"]),
    ("customers not in punee", "", ["Pune"]),
])
def test_not_in_a_place_leaves_out_that_place_and_nothing_else(conn, q, base, without):
    want = names(conn, base)[0] - set().union(*(names(conn, w)[0] for w in without))
    got, r = names(conn, q)
    assert got == want != set() and r["ignored"] == []


def test_a_no_about_a_product_does_not_reach_the_place(conn):
    assert names(conn, "customers not in Pune but in Chennai")[0] == names(conn, "Chennai")[0]
    assert names(conn, "not buying lidar in Pune")[0] == names(conn, "Pune")[0] - names(conn, "lidar")[0]


@pytest.mark.parametrize("typed,meant", [
    ("customers in bangalor", "Bengaluru"), ("banglore", "Bengaluru"), ("customers in bengalooru buying lidar", "Bengaluru lidar"), ("hydrabad", "Hyderabad"), ("lidar chenai", "Chennai lidar"),
    ("customers in gurgoan", "Gurugram"), ("new dehli", "New Delhi"), ("customers in Karnatka", "Karnataka"),
])
def test_a_misspelt_place_is_read_as_the_real_one_and_says_so(conn, typed, meant):
    got, r = names(conn, typed)
    assert got == names(conn, meant)[0] != set() and r["ignored"] == []
    assert any("you typed" in f["label"] for f in r["facets"])


def test_a_misspelt_district_needs_a_place_word():
    geo = lambda q: [f["value"]["value"] for f in workflows.parse_territory_query(q)[0] if f["type"] == "geo"]  # noqa: E731
    assert geo("customers in Coimbtore") == ["Coimbatore"] and geo("Coimbtore Robotics") == []


@pytest.mark.parametrize("q", ["customers in stock", "customers in hardware", "customers from china", "customers in general", "customers in march", "prune", "nokia", "customers in total", "customers from india", "medical robotics", "customers in person",
                               "customers in production", "customers in manufacturing", "customers in transit", "customers in education", "customers in defence"])
def test_ordinary_words_are_not_misspelt_places(q):
    assert [f for f in workflows.parse_territory_query(q)[0] if "geo" in f["type"]] == []


def test_not_only_is_not_a_no():
    assert [f["type"] for f in workflows.parse_territory_query("not only lidar")[0]][0] == "product"


def test_ordinary_district_words_are_not_read_as_places():
    ask = lambda q: [f for f in workflows.parse_territory_query(q)[0] if f["type"] == "geo"]  # noqa: E731
    assert ask("Anand Robotics") == [] and ask("central purchase team") == []
    assert ask("customers in Anand")[0]["value"]["value"] == "Anand"
    assert all(set(v.split("|")) <= {p["district"] for p in pins.directory().values()} for v in places.districts().values())


# ---------------------------------------------------------------- 2. one shared graph
def _shape(kg):
    n = {k: {x: y for x, y in d.items()} for k, d in kg.g.nodes(data=True)}
    return n, sorted((u, v, k, repr(sorted(d.items(), key=lambda i: i[0]))) for u, v, k, d in kg.g.edges(keys=True, data=True))


def test_graph_connects_customers_people_places_products_orders_and_visits(conn):
    kg = get_state(conn).graph
    nodes, links = kg.counts()
    assert {"ACCOUNT", "CONTACT", "LOCATION", "DISTRICT", "PRODUCT", "ORDER", "ENQUIRY", "PUBLIC_SIGNAL", "WEB_VISIT", "INDUSTRY"} <= set(nodes)
    assert {"PLACED", "CONTAINS", "BROWSED", "AT_PIN", "IN_DISTRICT", "IN_INDUSTRY", "HAS_CONTACT"} <= set(links)


def test_customers_read_from_the_graph_are_complete(conn):
    st = get_state(conn)
    for aid, a in st.accounts.items():
        assert {k: v for k, v in st.graph.account(aid).items() if k != "visits"} == a


def test_all_four_workflows_answer_from_the_graph(conn):
    """Take one customer out of the graph only: every workflow must stop seeing it."""
    st = get_state(conn)
    sig = workflows.next_need_signals(st)["signals"][0]["account_id"]
    lead = workflows.discover_leads(st)["prospects"][0]["account_id"]
    version, graph = st.version, st._graph
    try:
        st._graph = graph.patched([sig, lead], [], {})
        assert workflows.account_brief(st, sig) is None
        assert sig not in {r["account_id"] for r in workflows.territory_query(conn, st, "")["rows"]}
        assert sig not in {s["account_id"] for s in workflows.next_need_signals(st)["signals"]}
        assert lead not in {x["account_id"] for x in workflows.discover_leads(st)["prospects"]}
    finally:
        st._graph = graph
    assert get_state(conn).version == version and graph.account(sig)


# ---------------------------------------------------------------- 3. incremental updates
def _everything(conn, st):
    tables = {t: sorted(repr(tuple(dict(r).values())) for r in conn.execute(f"SELECT * FROM {t}").fetchall())
              for t in ("accounts", "record_cluster", "pair_scores", "gstin_checks", "account_keys")}
    fts = sorted(repr(tuple(dict(r).values())) for r in conn.execute("SELECT account_id, name, location, vertical, products, signals, body FROM accounts_fts").fetchall())
    key = lambda ps: sorted(repr(sorted(p.items(), key=lambda i: i[0])) for p in ps)  # noqa: E731
    return {**tables, "fts": fts, "acc": st.accounts, "of": st.account_of, "metrics": st.metrics, "pairs": key(st.pairs), "pruned": key(st.pruned),
            "gstins": st.invalid_gstins, "ev": st.ev_index, "sessions": st.sessions, "graph": _shape(st.graph)}


def _check(client, conn):
    """The incremental result, in memory and in every table, must equal a full rebuild of the same data."""
    u = db.get_meta(conn, "last_update")
    inc = _everything(conn, get_state(conn))
    pipeline.run_pipeline(conn, full=True)
    assert db.get_meta(conn, "last_update")["mode"] == "full"
    full = _everything(conn, get_state(conn))
    for k in full:
        assert inc[k] == full[k], k
    return u


def test_every_kind_of_update_equals_a_full_rebuild(client, conn):
    client.post("/api/admin/reset")
    get_state(conn).graph  # noqa: B018 - built, so the next run patches it
    for preset in ("multi_state_pan", "freemail_trap", "funding_hiring"):
        r = client.post("/api/ingest", json={"preset": preset}).json()
        assert r["update"]["mode"] == "incremental" and r["update"]["customers_rebuilt"] < r["update"]["customers_total"] / 2
        _check(client, conn)
    q = client.get("/api/resolution/queue").json()["automatic"]
    for act, p in (("reject", q[0]), ("approve", q[0]), ("reject", q[1])):
        client.post(f"/api/resolution/{act}", json={"rec_a": p["rec_a"], "rec_b": p["rec_b"]})
        assert _check(client, conn)["mode"] == "incremental"
    client.post("/api/resolution/split", json={"record_id": q[0]["rec_b"]})
    assert _check(client, conn)["mode"] == "incremental"
    did = conn.execute("SELECT MAX(id) AS m FROM review_decisions").fetchone()["m"]
    assert client.post(f"/api/resolution/decisions/{did}/revoke", json={"reason": "test"}).status_code == 200
    assert _check(client, conn)["mode"] == "incremental"
    assert client.post("/api/accounts/1/overrides", json={"field": "city", "value": "Mysuru", "reason": "moved"}).status_code == 200
    u = _check(client, conn)
    assert u["mode"] == "incremental" and u["customers_rebuilt"] == 1 and u["records_regrouped"] == 0
    lead = client.get("/api/leads/discover").json()["prospects"][0]
    client.post(f"/api/leads/{lead['lead_id']}/promote")
    assert _check(client, conn)["customers_rebuilt"] == 1
    mail = get_state(conn).accounts[2]["contacts"][0]["email"]
    r = client.post("/api/visits", json=[{"session_id": "T-1", "started_at": "2026-12-05T10:00:00Z", "email": mail, "items": [{"sku": "LIDAR-SS-2D3D", "views": 3, "seconds": 90}]}])
    assert r.json() == {"added": 1, "linked": 1}
    assert "T-1" in {v["session_id"] for v in get_state(conn).graph.account(2)["visits"]}
    u = _check(client, conn)
    assert u["mode"] == "incremental" and u["customers_rebuilt"] == 0


def test_erasing_records_falls_back_to_a_full_run(client, conn):
    client.post("/api/admin/reset")
    get_state(conn).graph  # noqa: B018
    who = get_state(conn).accounts[1]["contacts"][0]["email"]
    client.post("/api/privacy/erase", json={"identifier": who, "reason": "request"})
    u = db.get_meta(conn, "last_update")
    assert u["mode"] == "full" and "changed or deleted" in u["reason"]
    assert not any(who in n for n in get_state(conn).graph.g)
    client.post("/api/admin/reset")


@pytest.mark.parametrize("seed", [11, 12])
def test_matching_in_pieces_equals_matching_at_once(seed):
    rng = random.Random(seed)
    recs = benchmark.generate(seed, 300)[0]
    rng.shuffle(recs)
    r, decisions, n = senzing_engine.new_resolver(None, len(recs), "live"), [], 220
    r.update(recs[:n])
    while n < len(recs):
        step = rng.choice([1, 2, 5])
        new, n = recs[n:n + step], n + step
        p = rng.choice(list(r.rows.values()))
        decisions.append({"action": rng.choice(["approve", "reject"]), "rec_a": p["rec_a"], "rec_b": p["rec_b"]})
        r.update(new, decisions)
        a, b = r.result(), resolve(recs[:n], decisions)
        assert a["clusters"] == b["clusters"] and a["features"] == b["features"] and a["blocking"] == b["blocking"]
        assert sorted(map(repr, a["pairs"])) == sorted(map(repr, b["pairs"])) and sorted(map(repr, a["pruned"])) == sorted(map(repr, b["pruned"]))


# ---------------------------------------------------------------- 4. similar customers, tenders and imports
def test_similar_customer_signal_is_true_to_the_data(conn):
    st = get_state(conn)
    found = [s for s in workflows.next_need_signals(st)["signals"] if s["rule"] == "PEER_PATTERN"]
    assert found
    by_ev = {f"EV-{r['seq']:04d}": st.account_of[rid] for rid, r in st.records.items()}
    for s in found:
        me, sku = st.accounts[s["account_id"]], s["recommended"][0]["sku"]
        mine = {x["sku"] for x in me["skus"]}
        peers = [a for a in st.accounts.values() if a["kind"] == "account" and a is not me and a["vertical"] == me["vertical"] and mine & {x["sku"] for x in a["skus"]}]
        users = [a for a in peers if sku in {x["sku"] for x in a["skus"]}]
        assert sku not in mine and len(users) >= 3 and len(users) / len(peers) >= 0.6
        assert f"{len(users)} of {len(peers)} similar" in s["rationale"]
        assert by_ev[s["trigger_evidence"][0]] == me["account_id"]
        assert {by_ev[e] for e in s["trigger_evidence"][1:]} <= {a["account_id"] for a in users}


def test_a_territory_rep_never_sees_similar_customers_from_elsewhere(conn):
    full = get_state(conn)
    st = full.scoped(lambda a: a["region"] == "Bengaluru")
    names = {a["name"] for a in full.accounts.values() if a["region"] != "Bengaluru"}
    for s in workflows.next_need_signals(st)["signals"]:
        assert not {p["name"] for p in s.get("peers", [])} & names
        assert all(st.ev_index.get(e) for e in s["trigger_evidence"])


def test_tender_and_import_records_become_signals(conn):
    found = [s for s in workflows.next_need_signals(get_state(conn))["signals"] if s["rule"] == "EXTERNAL_DEMAND"]
    text = " ".join(s["rationale"] for s in found)
    assert "tender" in text and "imports" in text
    assert names(conn, "companies importing")
    assert not any("imports" in workflows.account_brief(get_state(conn), s["account_id"])["meeting_prep"]["opening_hook"]["text"] for s in found)


# ---------------------------------------------------------------- 5. order and website details
def test_orders_carry_hsn_billing_and_delivery_pin(conn):
    st = get_state(conn)
    inv = [i for a in st.accounts.values() for i in a["invoices"]]
    assert inv and all(l["hsn"].isdigit() for i in inv for l in i["lines"])
    assert all(pins.lookup(i[k]["pin"]) for i in inv for k in ("bill_to", "ship_to"))
    assert any(i["bill_to"]["pin"] != i["ship_to"]["pin"] for i in inv)
    assert any(len(a["ship_to_sites"]) > 1 for a in st.accounts.values())


def test_a_delivery_pin_finds_the_customer_and_says_why(conn):
    st = get_state(conn)
    a, s = next((a, s) for a in st.accounts.values() for s in a["ship_to_sites"] if s["pin"] not in {a["pin"], *(b["pin"] for b in a["gstin_branches"])})
    row = next(r for r in workflows.territory_query(conn, st, f"PIN {s['pin']}")["rows"] if r["account_id"] == a["account_id"])
    assert row["delivers_here"][0]["pin"] == s["pin"] and s["ev"] in row["evidence"]


def test_imported_invoice_keeps_hsn_and_delivery_address(client, conn):
    csv = "Party Name,Invoice No,Date,Item,Qty,Line Total,HSN/SAC,Ship To Address,Shipping City,Delivery Pincode\nZeta Nine Robotics,Z-1,2026-11-02,LIDAR-SS-2D3D,2,85000,9015.10,Plot 9,Pune,411 057\n"
    rows = importer.parse_file("x.csv", csv.encode(), 10)
    m = importer.suggest_mapping("ERP_GST_INVOICE", rows[0])
    rec = importer.normalise_row("ERP_GST_INVOICE", rows[1][0], m)[0]
    assert rec["payload"]["lines"][0]["hsn"] == "901510"
    assert rec["payload"]["ship_to"] == {"city": "Pune", "area": "Plot 9", "pin": "411057"}


def test_shopify_delivery_address_is_kept():
    n = webhooks._shopify_rest_to_graphql("orders/create", {"id": 1, "name": "#1", "billing_address": {"company": "Zeta", "zip": "560001", "province_code": "KA"},
                                                            "shipping_address": {"city": "Pune", "zip": "411057", "province_code": "MH", "address1": "Plot 9"}})
    p = connectors.map_shopify({}, "ERP_GST_INVOICE", n)["payload"]
    assert p["ship_to"] == {"city": "Pune", "area": "Plot 9", "pin": "411057", "state_code": "27"}


def test_visit_searches_and_browser_are_kept_without_personal_details(client, conn):
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
    client.post("/api/visits", json=[{"session_id": "S-1", "started_at": "2026-12-05T10:00:00Z", "user_agent": ua, "searches": ["lidar for amr", "call 98450 12345 or me@example.com"]}])
    v = next(x for x in client.get("/api/visits").json()["items"] if x["session_id"] == "S-1")
    assert v["user_agent"] == "Chrome 143 on Windows" and v["searches"] == ["lidar for amr", "call [phone] or [e-mail]"]
    assert "AppleWebKit" not in repr([dict(r) for r in conn.execute("SELECT * FROM web_sessions").fetchall()])
    client.post("/api/admin/reset")


def test_profiles_from_an_older_version_are_rebuilt_at_start(client, conn):
    ids = {a["anchor"]: k for k, a in get_state(conn).accounts.items()}
    for r in conn.execute("SELECT account_id, data FROM accounts").fetchall():
        old = {k: v for k, v in json.loads(r["data"]).items() if k != "ship_to_sites"}
        conn.execute("UPDATE accounts SET data = ? WHERE account_id = ?", (json.dumps(old), r["account_id"]))
    conn.execute("DELETE FROM meta WHERE key = 'profile_format'")
    conn.commit()
    pipeline.bootstrap(conn)
    st = get_state(conn)
    assert {a["anchor"]: k for k, a in st.accounts.items()} == ids and all("ship_to_sites" in a for a in st.accounts.values())
