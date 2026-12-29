"""Finals features: hard matching, honest confidence, ask-anything, money list, quotes, visits, outage, privacy."""
from __future__ import annotations

import json
from datetime import date

import pytest

from backend import benchmark, confidence, pins
from backend import database as db
from backend.entity_resolution import different_business, fold_name, name_similarity, resolve
from backend.gstin_utils import make_gstin

from .conftest import with_senzing


@pytest.fixture(scope="module")
def bench():
    return benchmark.run(seed=4242, records=900, sweep=True)


@pytest.fixture()
def fresh(client):
    client.post("/api/admin/reset")
    return client


def ask(c, q):
    r = c.get("/api/ask", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- names, PINs, confidence
def test_indian_spelling_variants_fold_together():
    assert fold_name("Shree Laxmi Engg. Pvt Ltd") == fold_name("Sri Lakshmi Engineering")
    assert name_similarity("Vishwakarma Automation", "Viswakarma Automation LLP") >= 0.9
    assert different_business(fold_name("Rudra Industries"), fold_name("Rudra Mechatronics"))
    assert not different_business(fold_name("Rudra Industries"), fold_name("Rudra Inds."))


def test_pin_with_a_wrong_digit_is_repaired_only_when_clear():
    fix = pins.check("650100", "29", "Bengaluru")
    assert fix["status"] == "unlisted" and fix["suggestions"][0]["pin"] == "560100"
    vague = pins.check("560190", "29", "Bengaluru")
    assert vague["suggestions"][0]["confidence"] < 0.6  # several real PINs fit, so it does not pretend to know
    assert pins.check("411026", "29")["status"] == "conflict"
    assert pins.check("560100", "29", "Bengaluru")["status"] == "ok"


def test_agreement_raises_confidence_and_conflict_lowers_it():
    day = date(2026, 12, 6)
    one = [{"value": "560100", "source": "CRM_MASTER", "observed": "2026-11-01"}]
    two = one + [{"value": "560100", "source": "ERP_GST_INVOICE", "observed": "2026-11-20"}]
    fight = two + [{"value": "411026", "source": "SUPPORT_TICKET", "observed": "2026-12-01"}]
    a, b, c = (confidence.fact("pin", "560100", o, day)["confidence"] for o in (one, two, fight))
    assert b > a and b > c
    old = [{**one[0], "observed": "2021-01-01"}]
    assert confidence.fact("pin", "560100", old, day)["confidence"] < a
    assert confidence.fact("pin", "560100", one * 10, day)["confidence"] == a  # repeats inside one system prove nothing


# ---------------------------------------------------------------- matching on hard data
def test_hard_benchmark_beats_simple_methods(bench):
    ours = bench["ours"]
    assert ours["match_rate"] >= 0.80 and ours["false_merge_rate"] <= 0.06
    assert all(ours["f1"] > b["f1"] for b in bench["baselines"])
    e = bench["errors"]
    assert e["total"] and e["flagged"] / e["total"] >= 0.75  # it knows about most of its own mistakes
    assert len(bench["curve"]) == 6 and {c["case"] for c in bench["cases"]} == set(benchmark.CASES)


def _rec(i, name, **kw):
    return {"record_id": f"T{i}", "seq": i, "source": "WEB_RFQ", "name": name, "gstin": None, "email": None, "phone": None, "city": "Pune", "state_code": "27", "pin": "411026", "website": None, **kw}


def _same(recs, a, b):
    cl = resolve(recs)["clusters"]
    return any(a in c and b in c for c in cl)


def test_agent_phone_never_joins_companies():
    recs = [_rec(i, n, phone="9876501234", email="orders@agent.example") for i, n in enumerate(["Rudra Robotics", "Zenith Controls", "Kaveri Drones", "Orbit Instruments"])]
    assert len(resolve(recs)["clusters"]) == 4


def test_same_name_different_pan_never_merges_and_unclear_is_kept_apart():
    a = _rec(1, "Shree Ganesh Engineering", gstin=make_gstin("27", "ABCCG1234K", "1"))
    b = _rec(2, "Shri Ganesh Engg", gstin=make_gstin("27", "XYZCG9876L", "1"))
    c = _rec(3, "Shree Ganesh Engineering", phone="9822011111")
    res = resolve([a, b, c])
    assert len(res["clusters"]) == 3
    assert any(p["band"] == "apart" and "T3" in (p["rec_a"], p["rec_b"]) and p["reasons"][-1]["detail"].startswith("Kept apart: ") for p in res["pairs"])
    assert not any(p["band"] == "review" for p in res["pairs"])


def test_lone_fragment_joins_the_only_company_it_fits():
    a = _rec(1, "Trishul Mechatronics", gstin=make_gstin("27", "ABCCT1234K", "1"))
    assert _same([a, _rec(2, "Trisul Mechatronics Pvt Ltd", pin="411062")], "T1", "T2")


# ---------------------------------------------------------------- demo data
def test_conflict_pack_behaves(fresh):
    st = fresh.get("/api/resolution/metrics").json()
    assert st["over_merged_clusters"] == 0 and st["pending_review_pairs"] == 0 and st["self_decided_joined"] + st["self_decided_apart"] == 4
    ids = {json.loads(p)["rfq"]: a for p, a in _rfq_accounts().items()}
    vayu = ask(fresh, "vayu")["matches"][0]["account_id"]
    assert ids["RFQ-9504"] == vayu and ids["RFQ-9505"] == vayu
    assert ids["RFQ-9506"] != ask(fresh, "Garuda Aerial Intelligence")["matches"][0]["account_id"]


def _rfq_accounts():
    conn = db.connect()
    try:
        rows = conn.execute("SELECT r.payload, c.account_id FROM raw_records r JOIN record_cluster c ON c.record_id = r.record_id WHERE r.source = 'WEB_RFQ'").fetchall()
        return {json.dumps({"rfq": json.loads(r["payload"])["rfq_no"]}): r["account_id"] for r in rows}
    finally:
        conn.close()


# ---------------------------------------------------------------- ask anything
@pytest.mark.parametrize("name", ["Tata Motors", "tata motors", "Tata Motors Pvt Ltd", "Tata Motors in Pune", "find Tata Motors", "Hero Motors", "Bosch Automation", "ideaForge Drones",
                                  "Addverb Automation", "Mahindra Tools", "Mahindra Robotics", "Bangalore Robotics Pvt Ltd"])
def test_a_company_we_do_not_know_is_unknown_even_if_its_name_has_a_product_in_it(fresh, name):
    r = ask(fresh, name)
    assert r["status"] == "unknown" and r["matches"] == [] and r["read_as"] == "company name"


@pytest.mark.parametrize("name", ["Garuda Aerospace", "Medical Devices India", "Pune Vision Systems"])
def test_a_partly_matching_name_is_never_called_found(fresh, name):
    assert ask(fresh, name)["status"] == "maybe"


@pytest.mark.parametrize("q", ["Pune drones", "medical robotics", "who buys lidar", "drones in Pune", "Karnataka lidar", "customers in Pune buying motors", "jetson nano pune"])
def test_searches_are_still_searches(fresh, q):
    r = ask(fresh, q)
    assert r["read_as"] == "question" and r["status"] == "found"


def test_misspelt_city_in_the_ask_box(fresh):
    r = ask(fresh, "customers in bangalor buying lidar")
    assert r["status"] == "found" and "Bengaluru" in r["headline"] and r["matches"] and {m["city"] for m in r["matches"]} == {"Bengaluru"}
    assert ask(fresh, "bangalor")["status"] == "maybe"  # one word could also be a company
    assert ask(fresh, "Delphi Automation")["status"] == "unknown"
    out = ask(fresh, "lidar customers not in Bangalore")
    assert out["matches"] and "Bengaluru" not in {m["city"] for m in out["matches"]}


def test_every_customer_is_found_by_name(fresh):
    from backend import database as db, lookup
    from backend.pipeline import get_state
    conn = db.connect()
    try:
        st = get_state(conn)
        for a in st.accounts.values():
            if a["kind"] != "unresolved":
                for n in (a["name"], a["name"].replace("Pvt. Ltd.", "").strip().lower()):
                    r = lookup.ask(conn, st, st, n)
                    assert r["status"] == "found" and r["matches"][0]["account_id"] == a["account_id"], n
    finally:
        conn.close()


def test_ask_finds_by_every_identifier(fresh):
    a = fresh.get("/api/briefs/1").json()
    g, dom = a["gstin_branches"][0]["gstin"], a["account"]["domain"]
    for q in (a["account"]["name"], g, g.lower(), a["account"]["pan"], a["account"]["phone"], a["contacts"][0]["email"], f"someone.new@{dom}", dom):
        r = ask(fresh, q)
        assert r["status"] == "found" and r["matches"][0]["account_id"] == 1, (q, r)


def test_ask_says_maybe_and_unknown(fresh):
    g = fresh.get("/api/briefs/1").json()["gstin_branches"][0]["gstin"]
    typo = g[:6] + ("A" if g[6] != "A" else "B") + g[7:]
    r = ask(fresh, typo)
    assert r["status"] == "maybe" and r["matches"][0]["account_id"] == 1
    assert ask(fresh, "random.person@gmail.com")["status"] == "unknown"
    assert ask(fresh, "procurement@gmail.com")["status"] == "unknown"  # used by three customers
    assert ask(fresh, "+91-9845012345")["status"] == "unknown"  # shared phone
    assert ask(fresh, "Zomato")["status"] == "unknown"
    assert ask(fresh, "560190")["pin"]["suggestions"]
    assert ask(fresh, "")["status"] == "unknown"
    q = ask(fresh, "jetson buyers in pune")
    assert q["read_as"] == "question" and q["matches"]


def test_ask_respects_territory(fresh, as_user):
    west = as_user("rep.west@sutra.local")
    r = ask(west, "Vayu Autonomous Systems")  # Bengaluru account with a Pune branch may or may not be visible; ids must match scope
    mine = {a["account_id"] for a in west.get("/api/accounts").json()["accounts"]}
    assert {m["account_id"] for m in r["matches"]} <= mine
    assert "Only your territory was searched" in r["checked"]


# ---------------------------------------------------------------- money list, brief, plan
def test_money_list_ranks_and_learns(fresh):
    t = fresh.get("/api/today").json()
    items = t["items"]
    assert items and [i["rank"] for i in items] == list(range(1, len(items) + 1))
    assert len({i["account_id"] for i in items}) == len(items)  # one action per customer
    for i in items:
        assert i["message"]["whatsapp_en"].startswith("https://wa.me/?text=")  # never a number
        assert i["message"]["hi"] and "NVIDIA partner" not in i["message"]["en"]
    fix = [i for i in items if i["play"] == "FIX_FIRST"]
    assert fix and all(not i["also"] for i in fix)  # no selling into an open Critical problem
    i = next(x for x in items if x["play"] == "REORDER_DUE")
    r = fresh.post("/api/today/feedback", json={"account_id": i["account_id"], "play": "REORDER_DUE", "status": "won", "value": 1000}).json()
    assert r["rate"]["rate"] > r["rate"]["start"] and r["rate"]["won"] == 1
    after = fresh.get("/api/today").json()["items"]
    assert not any(x["account_id"] == i["account_id"] and x["play"] == "REORDER_DUE" for x in after)


def test_snapshot_is_complete_and_honest(fresh):
    s = fresh.get("/api/snapshot/1").json()
    assert s["identity"]["level"] and s["stage"]["stage"] and s["facts"] and s["say"]["text"]
    assert all(f["level"] in ("Confirmed", "Likely", "Weak", "Unknown") for f in s["facts"])
    assert any(p["pin"] == "560196" and p["suggestion"]["pin"] == "560106" for p in s["pin_issues"])
    for f in s["facts"]:
        if f["ev"]:
            assert fresh.get(f"/api/evidence/{f['ev']}").status_code == 200
    assert fresh.get("/api/snapshot/99999").status_code == 404


def test_every_account_has_a_snapshot(fresh):
    for a in fresh.get("/api/accounts").json()["accounts"]:
        assert fresh.get(f"/api/snapshot/{a['account_id']}").status_code == 200, a


def test_visit_plan(fresh):
    p = fresh.get("/api/plan", params={"pin": "560100", "km": 25, "stops": 4}).json()
    assert len(p["stops"]) == 4 and all(s["km"] <= 25 for s in p["stops"])
    assert [s["order"] for s in p["stops"]] == [1, 2, 3, 4]
    bad = fresh.get("/api/plan", params={"pin": "560190"}).json()
    assert bad["origin"] is None and bad["pin_check"]["suggestions"]


# ---------------------------------------------------------------- quotes
def _quote(c, disc=0.0, state="29", **kw):
    return c.post("/api/quotes", json={"account_id": 1, "delivery_state": state, "lines": [{"sku": "JETSON-ORIN-NX-16", "qty": 3, "discount": disc}], "play": "STALE_QUOTE", **kw})


def test_quote_tax_split(fresh):
    inter = _quote(fresh).json()["totals"]
    assert inter["igst"] > 0 and inter["cgst"] == inter["sgst"] == 0
    intra = _quote(fresh, state="07").json()["totals"]
    assert intra["igst"] == 0 and intra["cgst"] == intra["sgst"] > 0
    for t in (inter, intra):
        assert abs(t["taxable"] + t["tax"] - t["total"]) < 0.01


def test_quote_guards(fresh, as_user):
    other = fresh.get("/api/briefs/2").json()["gstin_branches"][0]["gstin"]
    assert _quote(fresh, gstin=other).status_code == 400
    assert _quote(fresh, gstin="29ABCDE1234F1Z5").status_code == 400
    assert any("GSTIN" in w for w in _quote(fresh).json()["warnings"])
    rep = as_user("rep.south@sutra.local")
    q = _quote(rep, disc=12).json()
    assert q["needs_approval"]
    assert rep.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"}).status_code == 400
    assert rep.post(f"/api/quotes/{q['id']}/approve").status_code == 403
    assert as_user("manager@sutra.local").post(f"/api/quotes/{q['id']}/approve").status_code == 200
    assert rep.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"}).status_code == 200
    assert rep.post(f"/api/quotes/{q['id']}/status", json={"status": "won"}).json()["status"] == "won"
    assert rep.post(f"/api/quotes/{q['id']}/status", json={"status": "lost"}).status_code == 400
    # typing a low unit price instead of a discount does not get around approval
    sly = rep.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "JETSON-ORIN-NX-16", "qty": 1, "unit_price": 1000}]}).json()
    assert sly["needs_approval"]


def test_quote_answers_only_the_enquiries_it_covers(fresh):
    def send(lines):
        q = fresh.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": lines, "play": "STALE_QUOTE"}).json()
        assert fresh.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"}).status_code == 200
        assert fresh.post(f"/api/quotes/{q['id']}/status", json={"status": "won"}).status_code == 200
        return fresh.get("/api/snapshot/1").json()

    before = fresh.get("/api/snapshot/1").json()["action"]
    assert before["play"] == "STALE_QUOTE" and len(before["lines"]) > 1
    part = send([{"sku": "JETSON-ORIN-NX-16", "qty": 3}])
    assert part["stage"]["stage"] == "Waiting for a price"  # the other enquiries still have no answer
    full = send([{"sku": l["sku"], "qty": l["qty"]} for l in before["lines"]])
    assert full["stage"]["stage"] == "Just bought"
    assert not (full["action"] and full["action"]["play"] == "STALE_QUOTE")


# ---------------------------------------------------------------- website visits
def test_shared_network_proves_nothing(fresh):
    v = fresh.get("/api/visits").json()
    shared = [s for s in v["items"] if s.get("shared_with")]
    assert shared and all(s["account_id"] is None for s in shared)
    assert "ip" not in json.dumps(v["items"][0]).split('"')  # no address leaves the server
    dom = fresh.get("/api/briefs/1").json()["account"]["domain"]
    r = fresh.post("/api/visits", json=[{"session_id": "NEW-1", "started_at": "2026-12-05T10:00:00Z", "email": f"new.engineer@{dom}", "ip": "203.0.113.250", "items": [{"sku": "LIDAR-SS-2D3D", "views": 3, "seconds": 90}]},
                                      {"session_id": "NEW-2", "started_at": "2026-12-05T11:00:00Z", "ip": "203.0.113.250", "items": [{"sku": "LIDAR-SS-2D3D"}]}]).json()
    assert r == {"added": 2, "linked": 2}
    conn = db.connect()
    try:
        row = conn.execute("SELECT ip_hash FROM web_sessions WHERE session_id = 'NEW-1'").fetchone()
        assert len(row["ip_hash"]) == 64 and "203.0" not in row["ip_hash"]
    finally:
        conn.close()


# ---------------------------------------------------------------- outage
@pytest.mark.parametrize("source", ["CRM_MASTER", "ERP_GST_INVOICE", "SUPPORT_TICKET", "WEB_RFQ", "PUBLIC_EVIDENCE"])
def test_outage_lowers_confidence_and_writes_nothing(fresh, source):
    v0 = fresh.get("/api/status").json()
    r = fresh.get("/api/proof/outage", params={"source": source}).json()
    assert r["after"]["Confirmed"] <= r["before"]["Confirmed"] and r["wrong_merges"] == 0
    assert sum(r["before"].values()) == sum(r["after"].values()) == r["facts"]
    assert fresh.get("/api/status").json()["version"] == v0["version"]


def test_benchmark_endpoint(client):
    r = client.get("/api/proof/benchmark", params={"seed": 5, "records": 300}).json()
    assert r["records"] >= 300 and r["ours"]["match_rate"] > 0.6


# ---------------------------------------------------------------- privacy
def test_erase_person_everywhere_and_keep_the_company(fresh):
    b = fresh.get("/api/briefs/1").json()
    who, name = b["contacts"][0]["email"], b["contacts"][0]["name"]
    fresh.post("/api/visits", json=[{"session_id": "P-1", "started_at": "2026-12-05T10:00:00Z", "email": who, "items": []}])
    _quote(fresh, contact=name, note=f"Send to {who}")
    found = fresh.post("/api/privacy/find", json={"identifier": who.upper()}).json()
    assert found["total"] >= 3 and {"Source records", "Website visits", "Quotes"} <= {p["place"] for p in found["places"]}
    r = fresh.post("/api/privacy/erase", json={"identifier": who, "reason": f"Request from {name} ({who})"}).json()
    assert r["verified"] and r["remaining"] == 0 and r["left_in_audit"] == 0
    after = fresh.get("/api/briefs/1").json()
    assert after["account"]["name"] == b["account"]["name"] and after["account"]["lifetime_revenue"] == b["account"]["lifetime_revenue"]
    assert after["account"]["domain"] == b["account"]["domain"]
    # A record that was joined only through the deleted e-mail address loses that evidence, so it stands alone again.
    gone = set(b["account"]["record_ids"]) - set(after["account"]["record_ids"])
    assert set(after["account"]["record_ids"]) <= set(b["account"]["record_ids"]) and gone <= {"SRC-0162"}
    assert who not in json.dumps(after) and name not in json.dumps(after["contacts"])
    assert fresh.get("/api/resolution/metrics").json()["over_merged_clusters"] == 0
    # nothing about them survives in any table, and the audit trail is still intact
    conn = db.connect()
    try:
        for t in ("raw_records", "accounts", "quotes", "web_sessions", "pair_scores", "audit_events", "meta"):
            assert who not in json.dumps([dict(x) for x in conn.execute(f"SELECT * FROM {t}").fetchall()], default=str).lower(), t
    finally:
        conn.close()
    assert fresh.get("/api/audit/verify").json()["ok"]
    # and they do not come back with the next import
    fresh.post("/api/ingest", json={"records": [{"source": "WEB_RFQ", "name": b["account"]["name"], "email": who, "contact_name": name, "city": "Bengaluru", "state_code": "29", "payload": {"rfq_no": "RFQ-BACK", "status": "Open", "items": []}}]})
    again = fresh.post("/api/privacy/find", json={"identifier": who}).json()
    assert again["total"] == 0 and again["erased_before"]


def test_privacy_needs_permission_and_a_real_identifier(fresh, as_user):
    assert as_user("rep.south@sutra.local").post("/api/privacy/find", json={"identifier": "a@b.co"}).status_code == 403
    assert fresh.post("/api/privacy/find", json={"identifier": "Priya"}).status_code == 400
    assert fresh.post("/api/privacy/erase", json={"identifier": "manager@sutra.local", "reason": "test"}).status_code == 400


def test_migration_up_and_down(tmp_path, monkeypatch):
    """Revision 0002 must add its three tables without touching the search index."""
    import os
    import sqlite3
    import subprocess
    import sys
    path = tmp_path / "m.db"
    env = {**os.environ, "KG_DB_PATH": str(path)}
    env.pop("DATABASE_URL", None)

    def alembic(*a):
        r = subprocess.run([sys.executable, "-m", "alembic", *a], env=env, capture_output=True, text=True, cwd=str(db.ROOT if hasattr(db, "ROOT") else os.getcwd()))
        assert r.returncode == 0, r.stderr

    def tables():
        with sqlite3.connect(path) as c:
            return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    alembic("upgrade", "head")
    new = {"web_sessions", "quotes", "privacy_suppressions"}
    assert new <= tables() and "accounts_fts" in tables()
    alembic("downgrade", "0001")
    assert not (new & tables()) and "accounts_fts" in tables()
    alembic("upgrade", "head")
    assert new <= tables()


def test_scripts_keep_their_type_when_windows_says_text_plain():
    import mimetypes

    from backend.main import fix_mime_types
    before = mimetypes.guess_type("a.js")[0]
    mimetypes.add_type("text/plain", ".js")
    try:
        assert mimetypes.guess_type("a.js")[0] == "text/plain"
        fix_mime_types()
        assert mimetypes.guess_type("a.js")[0] == "text/javascript"
    finally:
        mimetypes.add_type(before, ".js")


# ---------------------------------------------------------------- finding new customers
def check_list(c, text=None, **kw):
    r = c.post("/api/leads/check", data={"text": text} if text is not None else None, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def test_messy_list_is_sorted_into_customers_repeats_and_new_companies(fresh):
    before = fresh.get("/api/dashboard").json()["kpis"]
    d = check_list(fresh, fresh.get("/api/leads/sample").json()["text"])
    by = {x["row"]: x for x in d["items"]}
    assert by[1]["status"] == "customer" and by[1]["account"]["name"].startswith("Vayu Autonomous")  # misspelt, all capitals, 'Bangalore'
    assert by[2]["status"] in ("customer", "unsure") and by[13]["status"] in ("customer", "unsure")  # same name, no other proof: never 'new'
    assert by[4]["status"] == "repeat" and by[4]["same_as"] == 3
    assert by[14]["status"] == "skipped"
    assert by[3]["status"] == "new" and by[3]["level"] == "Call first" and by[3]["pitch_from"] == "asked" and [p["sku"] for p in by[3]["pitch"]] == ["LIDAR-SS-2D3D"]  # 'LiDAR for survey drones' asks for a LiDAR, not a drone
    assert by[12]["level"] == "Later"  # a print shop is not a robotics buyer
    assert by[7]["pitch_from"] == "similar" and by[7]["first_order"] > 0
    assert d["summary"]["rows"] == 15 == sum(d["summary"][k] for k in ("new", "unsure", "customer", "known", "repeat", "skipped"))
    assert fresh.get("/api/dashboard").json()["kpis"] == before  # checking saves nothing


def test_list_accepts_plain_lines_and_files(fresh):
    d = check_list(fresh, "Shree Drones, Coimbatore, 98000 00010, wants LiDAR\nNova Public School\tPune")
    a, b = sorted(d["items"], key=lambda x: x["row"])
    assert a["given"] == {"name": "Shree Drones", "city": "Coimbatore", "phone": "98000 00010", "note": "wants LiDAR"} and a["status"] == "new"
    assert b["city"] == "Pune" and b["vertical"] == "STEAM/University Robotics Labs"
    f = check_list(fresh, files={"file": ("fair.csv", b"Company Name,City,Requirement\nShree Drones,Coimbatore,lidar\n", "text/csv")})
    assert f["items"][0]["pitch"][0]["sku"] == "LIDAR-SS-2D3D"
    for bad in ({"data": {"text": "  "}}, {"files": {"file": ("x.csv", b"City,Phone\nPune,1\n", "text/csv")}}, {"files": {"file": ("x.xls", b"abc", "text/csv")}}):
        assert fresh.post("/api/leads/check", **bad).status_code == 400


def test_schools_with_the_same_name_in_two_towns_stay_apart(fresh):
    d = check_list(fresh, "Company,City\nDelhi Public School Kolhapur,Kolhapur\nDelhi Public School Solapur,Solapur\nKendriya Vidyalaya 1,Pune\nKendriya Vidyalaya 11,Pune")
    assert d["summary"]["new"] == 4
    fresh.post("/api/leads/save", json={"list_name": "Schools", "rows": [x["given"] for x in d["items"]]})
    names = {l["name"] for l in fresh.get("/api/leads/discover").json()["prospects"]}
    assert {"Delhi Public School Kolhapur", "Delhi Public School Solapur"} <= names


def test_saving_checks_again_so_a_customer_is_never_saved_as_new(fresh):
    known = next(a for a in fresh.get("/api/today").json()["items"] if a["kind"] == "account")["name"]
    r = fresh.post("/api/leads/save", json={"list_name": "Fair", "rows": [{"name": known, "city": "Pune"}, {"name": "Shree Drones", "city": "Coimbatore", "note": "wants LiDAR"}]}).json()
    assert r["saved"] == 1 and r["left_out"] == 1
    lead = next(l for l in fresh.get("/api/leads/discover").json()["prospects"] if l["name"] == "Shree Drones")
    assert lead["triggers"][0]["kind"] == "Enquiry" and "LiDAR" in lead["message"]["en"] and "news" not in lead["message"]["en"]
    assert [b["sku"] for b in lead["recommended_bundle"]] == ["LIDAR-SS-2D3D"]  # what they asked for, not what others bought
    again = check_list(fresh, "Shree Drones, Coimbatore")
    assert again["items"][0]["status"] == "known"
    assert fresh.post("/api/leads/save", json={"list_name": "Fair", "rows": [{"name": known}]}).status_code == 400


def test_first_messages_never_name_another_customer(fresh):
    d = fresh.get("/api/leads/discover").json()
    customers = {a["name"] for a in fresh.get("/api/today").json()["items"] if a["kind"] == "account"}
    texts = [(l["name"], l["message"]["en"]) for l in d["prospects"] + d["whitespace"]]
    texts += [(l["name"], fresh.get(f"/api/leads/{l['lead_id']}/outreach").json()["markdown"]) for l in d["prospects"][:3] + d["whitespace"][:3]]
    texts += [(x["name"], x["message"]["en"]) for x in check_list(fresh, fresh.get("/api/leads/sample").json()["text"])["items"] if x.get("message")]
    for name, text in texts:
        assert not [c for c in customers if c != name and c in text]


def test_a_rep_does_not_see_whose_customer_it_is_outside_their_area(fresh, as_user):
    owner = next(a for a in fresh.get("/api/today").json()["items"] if a["kind"] == "account" and a["city"] == "Pune")
    rep = as_user("rep.south@sutra.local")
    d = check_list(rep, f"{owner['name']}, Pune")
    x = d["items"][0]
    assert rep.get(f"/api/snapshot/{owner['account_id']}").status_code == 404
    assert x["status"] in ("customer", "unsure") and x["account"]["name"] is None and x["account"]["account_id"] is None
    if x["status"] == "unsure":
        assert "another team" in x["why"][0]
    # a lead the rep brings from outside the area stays with them, and nothing else opens up
    n = len(rep.get("/api/today").json()["items"])
    assert rep.post("/api/leads/save", json={"list_name": "Fair", "rows": [{"name": "Shree Drones", "city": "Coimbatore", "note": "lidar"}, {"name": owner["name"], "city": "Pune"}]}).json() == {"saved": 1, "left_out": 1, "outside_territory": 1}
    assert "Shree Drones" in {l["name"] for l in rep.get("/api/leads/discover").json()["prospects"]} and len(rep.get("/api/today").json()["items"]) == n + 1


def test_deleted_people_are_marked_on_a_new_list(fresh):
    who = fresh.get("/api/briefs/1").json()["contacts"][0]["email"]
    assert fresh.post("/api/privacy/erase", json={"identifier": who, "reason": "asked by mail"}).status_code == 200
    x = check_list(fresh, f"Quiet Example Traders, Kochi, {who}")["items"][0]
    assert x["do_not_contact"] and who not in json.dumps(x)
    assert fresh.post("/api/leads/save", json={"list_name": "Fair", "rows": [{"name": "Quiet Example Traders", "city": "Kochi", "email": who}]}).status_code == 400


def test_where_to_look_uses_our_own_invoices(fresh):
    d = fresh.get("/api/leads/where").json()
    assert [p["lifetime"] for p in d["profiles"]] == sorted((p["lifetime"] for p in d["profiles"]), reverse=True)
    assert all(p["starts_with"] and p["again"] <= p["customers"] for p in d["profiles"])
    accounts = {a["account_id"]: a for a in d["introductions"]}
    assert accounts and all(a["orders"] >= 3 and "Open" not in a["why"] for a in accounts.values())
