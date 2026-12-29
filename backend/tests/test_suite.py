"""Verification suite (v1, preserved): GSTIN engine, dataset invariants, entity resolution ground truth,
FTS5 safety, the four workflow APIs and live ingestion / governance roundtrips."""
from __future__ import annotations

import pytest

from backend import database as db
from backend.entity_resolution import evaluate, name_similarity, normalize_phone, resolve
from backend.gstin_utils import (HONESTY_BADGE, corrupt_gstin, decode_pan_status, gstin_check_digit,
                                 is_valid_gstin, make_gstin, validate_gstin)
from backend.seed_data import generate

from .conftest import with_senzing

FIXTURES = ["27AAPFU0939F1ZV", "27AAACR5055K1Z7", "07AAGCM2868D1ZG", "33AAACC1206D1ZN", "37AAACI1681G2ZN", "35AAACI1681G1ZS"]


@pytest.fixture(scope="module")
def dataset():
    return generate()


# ----------------------------------------------------------------------------- GSTIN engine
@pytest.mark.parametrize("g", FIXTURES)
def test_documented_gstin_fixtures_pass(g):
    assert gstin_check_digit(g[:14]) == g[14]
    assert validate_gstin(g)["valid"], validate_gstin(g)["errors"]


@pytest.mark.parametrize("g", FIXTURES)
def test_corrupted_fixtures_rejected(g):
    for mode in ("checksum", "pos14", "digit"):
        bad = corrupt_gstin(g, mode)
        assert not is_valid_gstin(bad), (mode, bad)


def test_checksum_diagnostic_is_exact():
    g = "27AAPFU0939F1ZV"
    rep = validate_gstin(g[:14] + "A")
    assert "Checksum mismatch: expected V, got A" in rep["errors"]
    rep2 = validate_gstin(g[:13] + "Y" + g[14])
    assert any(e.startswith("Position 14 mismatch: expected Z, got Y") for e in rep2["errors"])


def test_structural_validation():
    assert "Invalid length" in validate_gstin("27AAPFU0939F1Z")["errors"][0]
    assert any("Invalid state code" in e for e in validate_gstin(make_gstin("40", "AAPFU0939F")[:15])["errors"])
    assert validate_gstin("")["valid"] is False
    assert validate_gstin(FIXTURES[0])["badge"] == HONESTY_BADGE


def test_pan_status_and_state_decoding():
    assert decode_pan_status("AAPFU0939F") == "Firm/LLP"
    assert decode_pan_status("AAACR5055K") == "Company"
    rep = validate_gstin("07AAGCM2868D1ZG")
    assert rep["state_name"] == "Delhi" and rep["pan"] == "AAGCM2868D" and rep["pan_status"] == "Company"


# ----------------------------------------------------------------------------- dataset invariants
def test_dataset_deterministic(dataset):
    again = generate()
    assert [r["record_id"] for r in dataset["records"]] == [r["record_id"] for r in again["records"]]
    assert [r["gstin"] for r in dataset["records"]] == [r["gstin"] for r in again["records"]]


def test_dataset_shape(dataset):
    recs = dataset["records"]
    sources = {r["source"] for r in recs}
    assert sources == {"CRM_MASTER", "ERP_GST_INVOICE", "SUPPORT_TICKET", "WEB_RFQ", "PUBLIC_EVIDENCE"}
    assert 180 <= len(recs) <= 260
    labels = {r["entity_label"] for r in recs}
    assert sum(1 for l in labels if l.startswith("A")) == 48
    assert sum(1 for l in labels if l.startswith("P")) == 12


def test_all_erp_gstins_valid_and_typos_quarantined(dataset):
    recs = dataset["records"]
    erp = [r for r in recs if r["source"] == "ERP_GST_INVOICE"]
    assert erp and all(is_valid_gstin(r["gstin"]) for r in erp)
    bad = [r for r in recs if r["gstin"] and not is_valid_gstin(r["gstin"])]
    assert len(bad) >= 4
    assert all(r["source"] in ("CRM_MASTER", "WEB_RFQ") for r in bad)
    for r in bad:
        assert any("mismatch" in e for e in validate_gstin(r["gstin"])["errors"])


def test_multi_state_pan_entities(dataset):
    pans: dict[str, set[str]] = {}
    for r in dataset["records"]:
        if r["gstin"] and is_valid_gstin(r["gstin"]):
            pans.setdefault(r["gstin"][2:12], set()).add(r["gstin"][:2])
    assert sum(1 for states in pans.values() if len(states) >= 2) >= 6


def test_ground_truth_stress_cases_labeled(dataset):
    cases = {c for *_, c in dataset["ground_truth"]}
    for needed in ("MULTI_STATE_BRANCH", "NAME_DRIFT", "SHARED_ESTATE_NEGATIVE", "SHARED_FREEMAIL_NEGATIVE",
                   "RESELLER_NEGATIVE", "TYPO_GSTIN_QUARANTINE"):
        assert needed in cases


# ----------------------------------------------------------------------------- entity resolution
def test_er_ground_truth_harness(dataset):
    res = resolve(dataset["records"])
    m = evaluate(res["clusters"], {r["record_id"]: r["entity_label"] for r in dataset["records"]}, dataset["ground_truth"])
    assert m["pairwise_precision"] >= 0.95
    assert m["pairwise_recall"] >= 0.90
    assert m["over_merged_clusters"] == 0
    assert m["negative_trap_checks"]["violations"] == 0
    assert m["negative_trap_checks"]["by_case"]["MULTI_STATE_BRANCH"]["satisfied"] == m["negative_trap_checks"]["by_case"]["MULTI_STATE_BRANCH"]["pairs"]
    assert res["blocking"]["candidate_pairs"] < res["blocking"]["naive_pairs"] / 10


def test_conflicting_pan_hard_negative(dataset):
    recs = dataset["records"]
    fm = [r for r in recs if r["email"] == "procurement@gmail.com"]
    assert len(fm) >= 2
    res = resolve(recs)
    cluster_of = {rid: i for i, c in enumerate(res["clusters"]) for rid in c}
    assert len({cluster_of[r["record_id"]] for r in fm}) == len(fm)
    a, b = fm[0], fm[1]
    from backend.entity_resolution import build_features, score_pair
    f = build_features([a, b])
    s, reasons = score_pair(f[a["record_id"]], f[b["record_id"]], a, b)
    assert s == 0.0 and reasons[0]["signal"] == "CONFLICTING_VALID_PAN"


def test_bridge_pruning_prevents_mega_cluster():
    base = {"gstin": None, "phone": None, "city": "Pune", "area": "Bhosari", "state_code": "27", "pin": "411026",
            "contact_name": None, "contact_title": None, "vertical": None, "website": None, "event_date": "2026-01-01",
            "payload": {}, "entity_label": None}
    recs = [
        {**base, "record_id": "X1", "seq": 1, "source": "CRM_MASTER", "name": "Alpha Robotics", "email": "a@alpharobo.in"},
        {**base, "record_id": "X2", "seq": 2, "source": "WEB_RFQ", "name": "Alpha Robotics", "email": "b@alpharobo.in"},
        {**base, "record_id": "X3", "seq": 3, "source": "CRM_MASTER", "name": "Alphax Robotic", "email": "c@alphaxbots.in", "phone": "9811111111"},
        {**base, "record_id": "X4", "seq": 4, "source": "WEB_RFQ", "name": "Alphax Robotic", "email": "d@alphaxbots.in"},
        {**base, "record_id": "X5", "seq": 5, "source": "WEB_RFQ", "name": "Alpha Robotics", "email": None, "phone": "9811111111"},
    ]
    res = resolve(recs)
    # X5 links Alpha (name) and Alphax (phone) weakly; pruning must not leave a 5-record mega cluster
    assert max(len(c) for c in res["clusters"]) < 5


def test_normalizers():
    assert normalize_phone("098450-12345") == "+919845012345"
    assert normalize_phone("+91 98450 12345") == "+919845012345"
    assert name_similarity("Vayu Autonomous Systems Pvt. Ltd.", "VAYU AUTONOMOUS SYSTEMS PRIVATE LIMITED") == 1.0
    assert name_similarity("Bhosari Precision Automation", "Bhosari Precision Drives") < 0.85


# ----------------------------------------------------------------------------- FTS5 safety
@pytest.mark.parametrize("q", ["ESP32-S3", "6-DOF", 'say "hello', "Orin-NX", "NEAR(arm", "a OR b AND NOT c", "***", "'; DROP TABLE x; --", "(", "^col:x"])
def test_fts5_sanitizer_never_errors(q, client):
    conn = db.connect()
    try:
        db.fts_search(conn, q)
        r = client.post("/api/territory/query", json={"query": q})
        assert r.status_code == 200
    finally:
        conn.close()


def test_fts5_hyphen_sku_matches(client):
    conn = db.connect()
    try:
        assert db.sanitize_fts_query("ESP32-S3") == '"ESP32-S3"*'
        assert db.fts_search(conn, "ESP32-S3")
        assert db.fts_search(conn, "6-DOF")
    finally:
        conn.close()
    if db.is_postgres():
        return  # the raw-FTS5 syntax check below is SQLite-specific
    from sqlalchemy.exc import OperationalError
    with pytest.raises(OperationalError):
        c2 = db.connect()
        try:
            c2.execute("SELECT * FROM accounts_fts WHERE accounts_fts MATCH ?", ("ESP32-S3 NEAR(",)).fetchall()
        finally:
            c2.close()


# ----------------------------------------------------------------------------- APIs & workflows
def test_health_and_metrics(client):
    assert client.get("/api/health").json()["status"] == "ok"
    m = client.get("/api/resolution/metrics").json()
    assert m["over_merged_clusters"] == 0
    assert m["pairwise_precision"] >= 0.95 and m["pairwise_recall"] >= 0.90
    assert m["resolved_accounts"] == 48 and m["prospects"] == 12
    assert m["flagged_invalid_gstins"] >= 4
    assert m["pending_review_pairs"] == 0


def _all_evidence_resolvable(client, ids):
    for e in list(ids)[:15]:
        assert client.get(f"/api/evidence/{e}").status_code == 200, e


def test_account_brief(client):
    b = client.get("/api/briefs/1").json()
    assert b["account"]["name"] and b["gstin_branches"]
    assert all(validate_gstin(g["gstin"])["valid"] for g in b["gstin_branches"])
    assert b["gstin_badge"] == HONESTY_BADGE
    prep = b["meeting_prep"]
    assert prep["opening_hook"]["evidence"] and prep["discovery_questions"] and prep["risk_mitigation"] and prep["cross_sell"]
    assert "[EV-" in b["markdown"]
    _all_evidence_resolvable(client, b["evidence_ids"])
    assert client.get("/api/briefs/99999").status_code == 404
    bundle = client.get("/api/briefs/1/bundle")
    assert bundle.status_code == 200 and bundle.json()["evidence"]


def test_brief_support_alert_present(client):
    accs = client.get("/api/accounts?kind=account").json()["accounts"]
    crit = next(a for a in accs if a["open_critical"] > 0)
    b = client.get(f"/api/briefs/{crit['account_id']}").json()
    assert any(t["severity"] == "Critical" for t in b["support_alerts"])
    assert all(s["gate"] == "Resolve Support First" for s in b["signals"])


@pytest.mark.parametrize("q,expect", [
    ("Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L", {"min_spend", "product", "geo"}),
    ("Hyderabad drone or LiDAR buyers with open support tickets", {"product", "geo", "open_tickets"}),
    ("NCR accounts with recent funding and no PCB Stack orders", {"geo", "trigger", "exclude_product"}),
])
def test_territory_nl_queries(client, q, expect):
    d = client.post("/api/territory/query", json={"query": q}).json()
    assert expect <= {f["type"] for f in d["facets"]}
    assert d["kpis"]["matching_accounts"] >= 1 and d["rows"]
    assert all(r["evidence"] for r in d["rows"])
    # edited facets round-trip
    d2 = client.post("/api/territory/query", json={"query": q, "facets": d["facets"][:1]}).json()
    assert d2["kpis"]["matching_accounts"] >= d["kpis"]["matching_accounts"]


def test_territory_summary(client):
    s = client.get("/api/territory/summary").json()
    assert s["kpis"]["matching_accounts"] == 48 and len(s["hub_revenue"]) >= 5


def test_lead_discovery_and_promotion(client):
    d = client.get("/api/leads/discover").json()
    assert d["prospects"] and d["whitespace"]
    for l in d["prospects"] + d["whitespace"]:
        assert 0 <= l["score"] <= 100 and l["evidence"]
        assert round(sum(b["score"] for b in l["breakdown"])) == l["score"] or abs(sum(b["score"] for b in l["breakdown"]) - l["score"]) <= 1
    lead = d["prospects"][0]
    o = client.get(f"/api/leads/{lead['lead_id']}/outreach").json()
    assert "[EV-" in o["markdown"]
    p = client.post(f"/api/leads/{lead['lead_id']}/promote").json()
    assert p["promoted"] and p["kind"] == "account"
    d2 = client.get("/api/leads/discover").json()
    assert lead["lead_id"] not in {l["lead_id"] for l in d2["prospects"]}
    client.post("/api/admin/reset")


def test_next_need_signals(client):
    d = client.get("/api/signals/next-need").json()
    rules = {s["rule"] for s in d["signals"]}
    assert {"PROTOTYPE_TO_PRODUCTION", "PERCEPTION_STACK", "DRONE_FLEET_SCALING", "LAB_TURNKEY_EXPANSION"} <= rules
    assert any(s["gate"] == "Resolve Support First" for s in d["signals"])
    for s in d["signals"]:
        assert s["trigger_evidence"] and s["recommended"] and s["est_value"] > 0
        assert s["urgency"] in ("Immediate 0-30d", "Near-Term 30-60d", "Quarterly")
        assert 0 < s["confidence"] <= 1


def test_graph_endpoints(client):
    o = client.get("/api/graph/overview").json()
    assert o["total_nodes"] > 100 and o["territory"]["nodes"]
    e = client.get("/api/graph/ego/1").json()
    types = {n["data"]["nodeType"] for n in e["nodes"]}
    assert {"ACCOUNT", "GSTIN_BRANCH", "HARDWARE_CATEGORY"} <= types
    pos = [(n["position"]["x"], n["position"]["y"]) for n in e["nodes"]]
    assert len(set(pos)) == len(pos)
    assert sum(1 for p in pos if p == (0, 0)) <= 1


def test_spa_404_for_unknown_api(client):
    assert client.get("/api/nonexistent-endpoint").status_code == 404
    assert client.get("/api").status_code == 404
    assert client.get("/assets/missing-file.js").status_code == 404


# ----------------------------------------------------------------------------- governance & ingestion
def test_review_approve_reject_split_roundtrip(client):
    client.post("/api/admin/reset")
    q = [p for p in client.get("/api/resolution/queue").json()["automatic"] if p["band"] == "auto"]
    before = client.get("/api/resolution/metrics").json()
    item = q[0]
    pair = {"rec_a": item["rec_a"], "rec_b": item["rec_b"]}
    r = client.post("/api/resolution/reject", json=pair).json()  # a person corrects an automatic join
    assert r["accounts"][item["rec_a"]] != r["accounts"][item["rec_b"]]
    assert r["metrics"]["pairwise_recall"] < before["pairwise_recall"] and r["metrics"]["pending_review_pairs"] == 0
    r = client.post("/api/resolution/approve", json=pair).json()
    assert r["accounts"][item["rec_a"]] == r["accounts"][item["rec_b"]]
    assert r["metrics"]["pairwise_recall"] == before["pairwise_recall"] and r["metrics"]["over_merged_clusters"] == 0
    s = client.post("/api/resolution/split", json={"record_id": item["rec_b"] if item["b"]["source"] == "WEB_RFQ" else item["rec_a"]}).json()
    assert s["ok"] and s["metrics"]["over_merged_clusters"] == 0
    assert s["metrics"]["pairwise_recall"] < before["pairwise_recall"]
    client.post("/api/admin/reset")


def test_the_bigger_part_keeps_the_number(client):
    client.post("/api/admin/reset")
    a = client.get("/api/briefs/1").json()["account"]
    client.post("/api/resolution/split", json={"record_id": "SRC-0162"})  # the oldest CRM record, which gave the customer its number
    b = client.get("/api/briefs/1").json()["account"]
    # the bare "Vaayu Autonomus" enquiry leaves too: with two companies of that name, nothing says whose it is
    assert b["name"] == a["name"] and len(a["record_ids"]) - 2 <= len(b["record_ids"]) < len(a["record_ids"])
    client.post("/api/admin/reset")


def test_ingest_presets(client):
    client.post("/api/admin/reset")
    presets = client.get("/api/ingest/presets").json()["presets"]
    assert {p["id"] for p in presets} == {"multi_state_pan", "freemail_trap", "funding_hiring"}
    r = client.post("/api/ingest", json={"preset": "multi_state_pan"}).json()
    ing = r["ingested"][0]
    assert ing["gstin_check"]["valid"] and ing["merged_into_existing"] and ing["new_gstin_branch"]
    assert r["metrics_after"]["over_merged_clusters"] == 0
    r2 = client.post("/api/ingest", json={"preset": "freemail_trap"}).json()
    a, b = r2["ingested"]
    assert a["account_id"] != b["account_id"]
    assert r2["metrics_after"]["over_merged_clusters"] == 0
    r3 = client.post("/api/ingest", json={"preset": "funding_hiring"}).json()
    assert any(s["rule"] == "PROTOTYPE_TO_PRODUCTION" for s in r3["signals_fired"])
    client.post("/api/admin/reset")


def test_ingest_csv_with_typo_gstin(client):
    good = "29AAACR5055K1Z" + gstin_check_digit("29AAACR5055K1Z")
    bad = good[:14] + ("A" if good[14] != "A" else "B")
    csv_text = ("source,name,gstin,email,city,state_code,pin,payload.rfq_no,payload.status\n"
                f"WEB_RFQ,Neo Test Robotics,{bad},buyer@neotestrobotics.in,Bengaluru,29,560100,RFQ-CSV-1,Open\n"
                f"WEB_RFQ,Neo Test Robotics,{good},cto@neotestrobotics.in,Bengaluru,29,560100,RFQ-CSV-2,Open\n")
    r = client.post("/api/ingest", json={"csv": csv_text}).json()
    first, second = r["ingested"]
    assert not first["gstin_check"]["valid"]
    assert any("Checksum mismatch" in e for e in first["gstin_check"]["errors"])
    assert second["gstin_check"]["valid"]
    assert first["account_id"] == second["account_id"]  # linked by corporate domain + name, not by the bad GSTIN
    inv = client.get("/api/resolution/invalid-gstins").json()["items"]
    assert any(i["record_id"] == first["record_id"] for i in inv)
    client.post("/api/admin/reset")


def test_gstin_validate_endpoint(client):
    assert client.post("/api/gstin/validate", json={"gstin": FIXTURES[0]}).json()["valid"]
    assert not client.post("/api/gstin/validate", json={"gstin": FIXTURES[0][:14] + "0"}).json()["valid"]
