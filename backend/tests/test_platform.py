"""Platform tests (v2): authentication, RBAC & territory scoping, audit chain, imports, webhooks,
connectors, news, GSTIN tiers, golden-record corrections, reversible merges, signal outcomes,
exports, ER calibration and retention."""
from __future__ import annotations

import io
import json
import time

import httpx
import pytest

from backend import connectors, database as db, news, webhooks
from backend.gst_verify import tiers
from backend.gstin_utils import gstin_check_digit
from backend.tests.conftest import ADMIN_PW, login


def _gstin(state: str, pan: str) -> str:
    first = f"{state}{pan}1Z"
    return first + gstin_check_digit(first)


# ============================================================================ authentication
def test_api_requires_login(anon):
    assert anon.get("/api/health").status_code == 200  # liveness stays public
    for path in ("/api/dashboard", "/api/briefs/1", "/api/accounts", "/api/audit", "/api/evidence/EV-0001"):
        assert anon.get(path).status_code == 401, path


def test_login_failure_and_lockout(anon):
    from backend.security import limiter
    for _ in range(5):
        assert anon.post("/api/auth/login", json={"email": "analyst@sutra.local", "password": "wrong-password-1"}).status_code == 401
    r = anon.post("/api/auth/login", json={"email": "analyst@sutra.local", "password": ADMIN_PW})
    assert r.status_code == 401 and "locked" in r.json()["detail"].lower()
    c = db.connect()
    c.execute("UPDATE users SET locked_until = NULL, failed_logins = 0 WHERE email = 'analyst@sutra.local'")
    c.commit(); c.close()
    limiter.reset()
    # unknown user gets the same message (no enumeration)
    r2 = anon.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x" * 12})
    assert r2.status_code == 401 and r2.json()["detail"] == "Invalid email or password"


def test_csrf_required_for_mutations(client, anon):
    login(anon)
    token = anon.headers.pop("X-CSRF-Token")
    assert anon.post("/api/signals/feedback", json={"account_id": 1, "rule": "X", "status": "accepted"}).status_code == 403
    anon.headers["X-CSRF-Token"] = token
    assert anon.get("/api/auth/me").json()["user"]["role"] == "super_admin"


def test_session_cookie_flags_and_logout(anon):
    r = anon.post("/api/auth/login", json={"email": "manager@sutra.local", "password": ADMIN_PW})
    cookie = r.headers.get("set-cookie", "")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
    anon.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert anon.post("/api/auth/logout").status_code == 200
    assert anon.get("/api/dashboard").status_code == 401


def test_password_change_and_reset_flow(client, anon):
    u = client.post("/api/users", json={"email": "temp.user@example.com", "name": "Temp", "role": "analyst",
                                        "password": "Initial-pass-9"}).json()["user"]
    login(anon, "temp.user@example.com", "Initial-pass-9")
    # forced change before other actions
    assert anon.get("/api/dashboard").status_code == 403
    assert anon.post("/api/auth/change-password", json={"current_password": "Initial-pass-9", "new_password": "short"}).status_code == 400
    assert anon.post("/api/auth/change-password", json={"current_password": "Initial-pass-9", "new_password": "Changed-pass-9"}).status_code == 200
    assert anon.get("/api/dashboard").status_code == 200
    link = client.post(f"/api/users/{u['id']}/reset-link").json()["reset_url"]
    token = link.split("token=")[1]
    assert anon.post("/api/auth/reset", json={"token": token, "new_password": "Reset-pass-99"}).status_code == 200
    assert anon.post("/api/auth/reset", json={"token": token, "new_password": "Reset-pass-98"}).status_code == 400  # single use
    assert anon.get("/api/dashboard").status_code == 401  # sessions revoked
    login(anon, "temp.user@example.com", "Reset-pass-99")
    assert anon.post("/api/auth/forgot", json={"email": "doesnotexist@example.com"}).status_code == 200


def test_passwords_are_hashed():
    c = db.connect()
    rows = c.execute("SELECT password_hash FROM users").fetchall()
    c.close()
    assert rows and all(r["password_hash"].startswith("scrypt$") and ADMIN_PW not in r["password_hash"] for r in rows)


# ============================================================================ RBAC & territory
def test_role_permissions(client, as_user):
    rep = as_user("rep.south@sutra.local")
    assert rep.get("/api/audit").status_code == 403
    assert rep.post("/api/territory/export", json={"query": ""}).status_code == 403
    assert rep.post("/api/resolution/approve", json={"rec_a": "SRC-0001", "rec_b": "SRC-0002"}).status_code == 403
    assert rep.get("/api/users").status_code == 403
    analyst = as_user("analyst@sutra.local")
    assert analyst.post("/api/ingest", json={"preset": "freemail_trap"}).status_code == 403
    assert analyst.post("/api/territory/export", json={"query": ""}).status_code == 200
    reviewer = as_user("reviewer@sutra.local")
    assert reviewer.post("/api/admin/reset").status_code == 403
    assert reviewer.get("/api/resolution/queue").status_code == 200
    mgr = as_user("manager@sutra.local")
    assert mgr.get("/api/connectors").status_code == 403


def test_territory_scoping_for_sales_rep(client, as_user):
    all_accts = client.get("/api/accounts?kind=account&page_size=500").json()["accounts"]
    rep = as_user("rep.south@sutra.local")
    mine = rep.get("/api/accounts?kind=account&page_size=500").json()["accounts"]
    assert 0 < len(mine) < len(all_accts)
    allowed = {"Bengaluru", "Chennai", "Hyderabad"}
    outside = next(a for a in all_accts if a["region"] not in allowed and a["account_id"] not in {m["account_id"] for m in mine})
    assert rep.get(f"/api/briefs/{outside['account_id']}").status_code == 404
    assert rep.get(f"/api/graph/ego/{outside['account_id']}").status_code == 404
    sigs = rep.get("/api/signals/next-need").json()["signals"]
    assert all(s["account_id"] in {m["account_id"] for m in mine} for s in sigs)
    # explicit assignment widens access
    rep_id = rep.get("/api/auth/me").json()["user"]["id"]
    client.put(f"/api/users/{rep_id}/assignments", json={"account_ids": [outside["account_id"]]})
    rep2 = as_user("rep.south@sutra.local")
    assert rep2.get(f"/api/briefs/{outside['account_id']}").status_code == 200
    client.put(f"/api/users/{rep_id}/assignments", json={"account_ids": []})


def test_analyst_sees_masked_pii(client, as_user):
    analyst = as_user("analyst@sutra.local")
    b = analyst.get("/api/briefs/1").json()
    emails = [c["email"] for c in b["contacts"] if c.get("email")]
    assert emails and all("•••" in e for e in emails)
    full = client.get("/api/briefs/1").json()
    assert all("•••" not in c["email"] for c in full["contacts"] if c.get("email"))


def test_cannot_remove_last_admin(client):
    me = client.get("/api/auth/me").json()["user"]
    assert client.patch(f"/api/users/{me['id']}", json={"role": "analyst"}).status_code == 400


# ============================================================================ audit
def test_audit_chain_and_append_only(client):
    client.post("/api/signals/feedback", json={"account_id": 1, "rule": "NOPE", "status": "won", "outcome_value": 1000})
    v = client.get("/api/audit/verify").json()
    assert v["ok"] and v["checked"] > 0
    page = client.get("/api/audit?page_size=5").json()
    assert page["items"] and page["total"] >= len(page["items"])
    c = db.connect()
    with pytest.raises(Exception):
        c.execute("UPDATE audit_events SET reason = 'tampered' WHERE id = 1")
        c.commit()
    c.rollback()
    with pytest.raises(Exception):
        c.execute("DELETE FROM audit_events")
        c.commit()
    c.rollback(); c.close()


# ============================================================================ imports
CSV_CRM = (
    "Customer ID,Company Name,GST No,Email ID,Mobile,City,State,Pincode,Contact Person,Designation\n"
    "CRM-9001,Zephyr Field Robotics Pvt Ltd,{g1},ops@zephyrfield.in,98450 11122,Bengaluru,Karnataka,560100,Asha Rao,CTO\n"
    "CRM-9002,Zephyr Field Robotics,{bad},buy@zephyrfield.in,+91-9845011122,Bengaluru,Karnataka,560100,Ravi K,Buyer\n"
    "CRM-9003,,{g2},x@example.org,,Pune,Maharashtra,411026,,\n"
    "CRM-9001,Zephyr Field Robotics Pvt Ltd,{g1},ops@zephyrfield.in,98450 11122,Bengaluru,Karnataka,560100,Asha Rao,CTO\n"
)


def _upload(client, source, name, content):
    return client.post("/api/imports", data={"source": source}, files={"file": (name, content, "text/csv")})


def test_csv_import_lifecycle(client):
    client.post("/api/admin/reset")
    g1 = _gstin("29", "ZEPHR1234F")
    g1 = _gstin("29", "AAICZ1234F")
    bad = g1[:14] + ("A" if g1[14] != "A" else "B")
    g2 = _gstin("27", "AAFCQ9876K")
    up = _upload(client, "CRM_MASTER", "crm export.csv", CSV_CRM.format(g1=g1, bad=bad, g2=g2).encode())
    assert up.status_code == 200, up.text
    res = up.json()
    m = res["suggested_mapping"]
    assert m["name"] == "Company Name" and m["gstin"] == "GST No" and m["pin"] == "Pincode" and m["state"] == "State"
    v = client.post(f"/api/imports/{res['batch_id']}/validate", json={"mapping": m}).json()
    counts = v["batch"]["summary"]["counts"]
    assert counts["error"] == 1 and counts["duplicate"] == 1 and counts["warning"] >= 1
    rows = {r["row_no"]: r for r in client.get(f"/api/imports/{res['batch_id']}/rows").json()["rows"]}
    assert rows[2]["normalized"]["phone"] == "+919845011122" and rows[2]["normalized"]["state_code"] == "29"
    assert any("quarantined" in w for w in rows[3]["warnings"])
    assert any("Missing required field: name" in e for e in rows[4]["errors"])
    errs_csv = client.get(f"/api/imports/{res['batch_id']}/errors.csv").text
    assert "Missing required field" in errs_csv
    before = client.get("/api/resolution/metrics").json()["raw_records"]
    com = client.post(f"/api/imports/{res['batch_id']}/commit", json={"include_warnings": True}).json()
    assert com["committed"] == 2
    after = client.get("/api/resolution/metrics").json()
    assert after["raw_records"] == before + 2 and after["over_merged_clusters"] == 0
    rid = com["records"][0]["record_id"]
    ev = client.get(f"/api/evidence/{rid}").json()
    assert ev["origin"] == "imported" and ev["raw_values"]["Company Name"] and ev["transformations"] and ev["batch"]["id"] == res["batch_id"]
    # same file again: already imported, every row is a duplicate
    again = _upload(client, "CRM_MASTER", "crm export.csv", CSV_CRM.format(g1=g1, bad=bad, g2=g2).encode()).json()
    assert again["already_imported"]
    v2 = client.post(f"/api/imports/{again['batch_id']}/validate", json={"mapping": m}).json()
    assert v2["batch"]["summary"]["counts"]["duplicate"] >= 2
    # rollback removes the records and restores counts
    rb = client.post(f"/api/imports/{res['batch_id']}/rollback", json={"reason": "wrong export"}).json()
    assert rb["removed_records"] == 2
    assert client.get("/api/resolution/metrics").json()["raw_records"] == before
    assert client.get(f"/api/evidence/{rid}").status_code == 404
    hist = client.get("/api/imports").json()["items"]
    assert any(b["id"] == res["batch_id"] and b["status"] == "rolled_back" for b in hist)


def test_xlsx_invoice_import_merges_lines(client):
    from openpyxl import Workbook
    g = _gstin("29", "AAICZ1234F")
    wb = Workbook()
    ws = wb.active
    ws.append(["Party Name", "GSTIN/UIN", "Voucher No", "Invoice Date", "Item Code", "Particulars", "Qty", "Line Total", "Grand Total"])
    ws.append(["Zephyr Field Robotics Pvt Ltd", g, "TR/26/777", "05/11/2026", "JETSON-ORIN-NX-16", "Jetson Orin NX 16GB", 2, "1,80,000", ""])
    ws.append(["Zephyr Field Robotics Pvt Ltd", g, "TR/26/777", "05/11/2026", "LIDAR-SS-2D3D", "LiDAR", 1, "₹45,000", ""])
    buf = io.BytesIO()
    wb.save(buf)
    up = client.post("/api/imports", data={"source": "ERP_GST_INVOICE"},
                     files={"file": ("tally.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}).json()
    m = up["suggested_mapping"]
    assert m["invoice_no"] == "Voucher No" and m["event_date"] == "Invoice Date" and m["line_amount"] == "Line Total"
    m.pop("amount", None)
    v = client.post(f"/api/imports/{up['batch_id']}/validate", json={"mapping": m}).json()
    assert v["batch"]["summary"]["invoice_lines_merged"] == 1
    com = client.post(f"/api/imports/{up['batch_id']}/commit", json={}).json()
    assert com["committed"] == 1
    ev = client.get(f"/api/evidence/{com['records'][0]['record_id']}").json()
    p = ev["record"]["payload"]
    assert len(p["lines"]) == 2 and p["amount"] == 225000.0 and ev["record"]["event_date"] == "2026-11-05"
    client.post(f"/api/imports/{up['batch_id']}/rollback", json={"reason": "test cleanup"})


@pytest.mark.parametrize("name,content", [("evil.xlsm", b"PK\x03\x04macro"), ("data.xls", b"\xd0\xcf"), ("x.exe", b"MZ"),
                                           ("fake.xlsx", b"not a zip"), ("bin.csv", b"a,b\x00\x00")])
def test_import_rejects_unsafe_files(client, name, content):
    r = client.post("/api/imports", data={"source": "CRM_MASTER"}, files={"file": (name, content, "application/octet-stream")})
    assert r.status_code == 400


def test_import_rejects_oversize(client, monkeypatch):
    from backend.config import get_settings, reset_settings_cache
    monkeypatch.setenv("SUTRA_MAX_UPLOAD_MB", "1")
    reset_settings_cache()
    try:
        big = b"Company Name\n" + b"x" * (1024 * 1024 + 10)
        assert client.post("/api/imports", data={"source": "CRM_MASTER"}, files={"file": ("big.csv", big, "text/csv")}).status_code == 413
    finally:
        monkeypatch.delenv("SUTRA_MAX_UPLOAD_MB")
        reset_settings_cache()
        assert get_settings().max_upload_mb == 10


# ============================================================================ webhooks
def _ws(client, slug="crm-hook", scheme="hmac_sha256"):
    r = client.post("/api/webhook-sources", json={"slug": slug, "name": slug, "signature_scheme": scheme})
    if r.status_code == 409:
        return None
    return r.json()["signing_secret"]


def test_webhook_signature_idempotency_and_replay(client, anon):
    client.post("/api/admin/reset")
    secret = _ws(client, "web-rfq")
    body = json.dumps({"id": "evt_1", "type": "rfq.created", "data": {
        "name": "Kestrel Aerial Labs", "email": "buy@kestrelaerial.in", "city": "Bengaluru", "pin": "560100",
        "payload": {"rfq_no": "RFQ-WH-1", "status": "Open", "est_value": 250000, "items": []}}}).encode()
    bad = anon.post("/api/webhooks/web-rfq", content=body, headers={"X-Sutra-Signature": "t=1,v1=deadbeef"})
    assert bad.status_code == 401
    old = webhooks.sign(secret, body, int(time.time()) - 3600)
    assert anon.post("/api/webhooks/web-rfq", content=body, headers={"X-Sutra-Signature": old}).status_code == 401
    ok = anon.post("/api/webhooks/web-rfq", content=body, headers={"X-Sutra-Signature": webhooks.sign(secret, body)})
    assert ok.status_code == 202 and ok.json()["status"] == "processed"
    rid = ok.json()["record_ids"][0]
    dup = anon.post("/api/webhooks/web-rfq", content=body, headers={"X-Sutra-Signature": webhooks.sign(secret, body)})
    assert dup.json()["status"] == "duplicate"
    assert client.get(f"/api/evidence/{rid}").json()["origin"] == "webhook"
    # failed event (no name) -> replay after fixing is refused for processed, allowed for failed
    body2 = json.dumps({"id": "evt_2", "type": "rfq.created", "data": {"email": "x@y.in"}}).encode()
    f = anon.post("/api/webhooks/web-rfq", content=body2, headers={"X-Sutra-Signature": webhooks.sign(secret, body2)}).json()
    assert f["status"] == "failed"
    evs = client.get("/api/webhook-events?status=failed").json()["items"]
    assert any(e["event_id"] == "evt_2" for e in evs)
    assert client.post(f"/api/webhook-events/{f['event']}/replay").json()["status"] == "failed"
    assert client.post(f"/api/webhook-events/{ok.json()['event']}/replay").status_code == 409
    assert anon.post("/api/webhooks/nope", content=body).status_code == 404


def test_webhook_ticket_status_update(client, anon):
    secret = _ws(client, "desk") or "skip"
    if secret == "skip":
        pytest.skip("source exists")
    mk = lambda i, t, d: json.dumps({"id": i, "type": t, "data": d}).encode()  # noqa: E731
    b1 = mk("t1", "ticket.created", {"name": "Kestrel Aerial Labs", "email": "ops@kestrelaerial.in",
                                     "payload": {"ticket_no": "TCK-WH-9", "severity": "Critical", "status": "Open", "subject": "Board dead"}})
    r1 = anon.post("/api/webhooks/desk", content=b1, headers={"X-Sutra-Signature": webhooks.sign(secret, b1)}).json()
    b2 = mk("t2", "ticket.updated", {"payload": {"ticket_no": "TCK-WH-9", "status": "Resolved"}})
    r2 = anon.post("/api/webhooks/desk", content=b2, headers={"X-Sutra-Signature": webhooks.sign(secret, b2)}).json()
    assert r2["status"] == "processed" and r2["record_ids"] == r1["record_ids"]
    ev = client.get(f"/api/evidence/{r1['record_ids'][0]}").json()
    assert ev["record"]["payload"]["status"] == "Resolved" and any("Open" in t and "Resolved" in t for t in ev["transformations"])


def test_shopify_webhook_hmac(client, anon):
    import base64, hashlib, hmac
    r = client.post("/api/webhook-sources", json={"slug": "shopify-orders", "name": "Shop", "signature_scheme": "shopify"}).json()
    secret = r["signing_secret"]
    body = json.dumps({"id": 1, "name": "#1001", "created_at": "2026-12-01T10:00:00+05:30", "email": "a@kestrelaerial.in",
                       "total_price": "12500.00", "currency": "INR", "financial_status": "paid",
                       "billing_address": {"company": "Kestrel Aerial Labs", "city": "Bengaluru", "province_code": "KA", "zip": "560100"},
                       "line_items": [{"sku": "TR-0615-BLDC-4PK", "name": "Motor pack", "quantity": 2, "price": "6250.00"}]}).encode()
    sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    ok = anon.post("/api/webhooks/shopify-orders", content=body, headers={"X-Shopify-Hmac-Sha256": sig, "X-Shopify-Topic": "orders/create",
                                                                           "X-Shopify-Webhook-Id": "wh-1"}).json()
    assert ok["status"] == "processed"
    rec = client.get(f"/api/evidence/{ok['record_ids'][0]}").json()["record"]
    assert rec["source"] == "ERP_GST_INVOICE" and rec["state_code"] == "29" and rec["payload"]["amount"] == 12500.0
    assert anon.post("/api/webhooks/shopify-orders", content=body, headers={"X-Shopify-Hmac-Sha256": "bad", "X-Shopify-Topic": "orders/create",
                                                                             "X-Shopify-Webhook-Id": "wh-2"}).status_code == 401


# ============================================================================ connectors
def _mock_pages(pages: list[list[dict]], fail_first: int = 0):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= fail_first:
            return httpx.Response(503, headers={"Retry-After": "0"})
        page = int(request.url.params.get("page", "1"))
        assert request.headers["Authorization"] == "Bearer test-token"
        return httpx.Response(200, json={"results": pages[page - 1] if page <= len(pages) else []})
    return httpx.MockTransport(handler), calls


def test_generic_rest_connector_sync(client, monkeypatch):
    monkeypatch.setenv("CRM_TEST_TOKEN", "test-token")
    cfg = {"base_url": "https://crm.example.com/api", "path": "/companies", "auth": {"type": "bearer"},
           "pagination": {"type": "page", "page_size": 2}, "records_path": "results",
           "incremental": {"param": "updated_since", "record_field": "updated_at"},
           "field_map": {"external_id": "id", "name": "company.name", "email": "contact.email", "city": "address.city",
                         "pin": "address.pin", "event_date": "updated_at"}}
    r = client.post("/api/connectors", json={"name": "Test CRM", "provider": "generic_rest", "source": "CRM_MASTER",
                                             "config": cfg, "secret_env": "CRM_TEST_TOKEN"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["credential_present"]
    rows = [{"id": f"c{i}", "company": {"name": f"Connector Co {i}"}, "contact": {"email": f"a@connco{i}.in"},
             "address": {"city": "Pune", "pin": "411026"}, "updated_at": f"2026-12-0{i}"} for i in range(1, 4)]
    transport, calls = _mock_pages([rows[:2], rows[2:]], fail_first=1)
    c = db.connect()
    try:
        res = connectors.run(c, cid, "sync", transport=transport, sleep=lambda s: None)
        assert res["status"] == "success" and res["fetched"] == 3 and res["ingested"] == 3 and res["pages"] == 2
        assert res["cursor"] == "2026-12-03" and calls["n"] >= 3  # one retry after 503
        transport2, _ = _mock_pages([rows[:2], rows[2:]])
        res2 = connectors.run(c, cid, "sync", transport=transport2, sleep=lambda s: None)
        assert res2["ingested"] == 0 and res2["skipped"] == 3  # idempotent on external ids
    finally:
        c.close()
    runs = client.get(f"/api/connectors/{cid}/runs").json()["items"]
    assert len(runs) == 2 and runs[0]["status"] == "success"


def test_connector_refuses_inline_secrets_and_bad_urls(client, monkeypatch):
    bad = client.post("/api/connectors", json={"name": "Leaky", "provider": "generic_rest", "source": "CRM_MASTER",
                                               "config": {"base_url": "https://x.example.com", "headers": {"Authorization": "Bearer abc"},
                                                          "field_map": {"name": "n"}}})
    assert bad.status_code == 400 and "credential" in bad.json()["detail"]
    monkeypatch.delenv("SUTRA_ALLOW_INSECURE_CONNECTORS")
    with pytest.raises(connectors.ConnectorError):
        connectors.guard_url("http://example.com/x")
    with pytest.raises(connectors.ConnectorError):
        connectors.guard_url("https://127.0.0.1/x")


def test_connector_missing_credential_fails_cleanly(client):
    r = client.post("/api/connectors", json={"name": "NoCred", "provider": "generic_rest", "source": "CRM_MASTER",
                                             "config": {"base_url": "https://crm.example.com", "auth": {"type": "bearer"},
                                                        "field_map": {"name": "name"}}, "secret_env": "SUTRA_UNSET_TOKEN_XYZ"}).json()
    res = client.post(f"/api/connectors/{r['id']}/test").json()
    assert res["status"] == "failed" and "credential" in res["errors"][0]


def test_shopify_mapping():
    node = {"id": "gid://shopify/Order/1", "name": "#1002", "createdAt": "2026-11-30T10:00:00Z", "email": "p@x.in",
            "displayFinancialStatus": "PAID", "totalPriceSet": {"shopMoney": {"amount": "5000.0", "currencyCode": "INR"}},
            "billingAddress": {"company": "Acme Robotics", "city": "Pune", "provinceCode": "MH", "zip": "411026"},
            "lineItems": {"edges": [{"node": {"sku": "ESP32-S3", "name": "ESP32", "quantity": 5, "originalTotalSet": {"shopMoney": {"amount": "5000"}}}}]}}
    rec = connectors.map_shopify({"resource": "orders"}, "ERP_GST_INVOICE", node)
    assert rec["name"] == "Acme Robotics" and rec["state_code"] == "27" and rec["payload"]["lines"][0]["qty"] == 5


# ============================================================================ news
FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><title>Vayu Autonomous Systems raises Rs 40 crore Series B to scale drone fleet</title><link>https://news.example.com/a</link>
<pubDate>Tue, 01 Dec 2026 10:00:00 +0530</pubDate><description>The robotics startup will hire 50 engineers.</description></item>
<item><title>Vayu Autonomous Systems raises Rs 40 crore Series B to scale drone fleet!</title><link>https://news.example.com/a-copy</link></item>
<item><title>Unknown Startup bags DST grant for warehouse robots</title><link>https://news.example.com/b</link></item>
</channel></rss>"""


def test_news_parse_classify_dedupe_and_link(client):
    client.post("/api/admin/reset")
    items = news.parse_feed(FEED)
    assert len(items) == 3 and items[0]["published"] == "2026-12-01T04:30:00Z"
    assert set(news.classify(items[0]["title"] + " " + items[0]["summary"])) >= {"Funding", "Hiring"}
    with pytest.raises(connectors.ConnectorError):
        news.parse_feed(b"<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>")  # entity expansion refused
    src = client.post("/api/news/sources", json={"name": "Test feed", "url": "https://news.example.com/rss"}).json()
    c = db.connect()
    try:
        res = news.fetch_source(c, src["id"], transport=httpx.MockTransport(lambda r: httpx.Response(200, content=FEED)))
    finally:
        c.close()
    assert res["added"] == 2 and res["duplicates"] == 1 and res["auto_linked"] == 1
    lst = client.get("/api/news/items").json()
    assert "not verified" in lst["notice"]
    linked = next(i for i in lst["items"] if i["status"] == "linked")
    ev = client.get(f"/api/evidence/{linked['record_id']}").json()
    assert ev["origin"] == "news" and ev["record"]["payload"]["verification"] == "unverified" and ev["record"]["payload"]["url"]
    assert ev["account"]["name"].startswith("Vayu")
    other = next(i for i in lst["items"] if i["status"] == "unverified")
    r = client.post(f"/api/news/items/{other['id']}/link", json={"company_name": "Unknown Startup Pvt Ltd"}).json()
    assert client.get(f"/api/evidence/{r['record_id']}").json()["account"]["kind"] == "prospect"


# ============================================================================ GSTIN tiers
def test_gstin_tiers_and_history(client):
    good = "27AAPFU0939F1ZV"
    t = tiers(good)
    assert t["format_valid"] and t["checksum_valid"]
    t2 = tiers(good[:14] + "A")
    assert t2["format_valid"] and not t2["checksum_valid"]
    t3 = tiers("27AAPFU0939F1YV")
    assert not t3["format_valid"]
    r = client.post("/api/gstin/validate", json={"gstin": good}).json()
    assert r["verification"]["registration"]["registration_status"] == "unavailable"
    assert r["verification"]["summary"] == "Checksum valid · Registration not verified"
    h = client.get(f"/api/gstin/history?gstin={good}").json()
    assert h["items"] and h["provider_configured"] is False


def test_duplicate_gstin_report(client):
    d = client.get("/api/resolution/duplicate-gstins").json()
    assert d["items"] and all(i["records"] >= 2 for i in d["items"])


# ============================================================================ golden record, merges, signals
def test_golden_record_correction_and_revoke(client):
    client.post("/api/admin/reset")
    b = client.get("/api/briefs/1").json()
    old = b["account"]["vertical"]
    r = client.post("/api/accounts/1/overrides", json={"field": "vertical", "value": "Agri Robotics", "reason": "Confirmed on call"})
    assert r.status_code == 200 and r.json()["previous_value"] == old
    b2 = client.get("/api/briefs/1").json()
    assert b2["account"]["vertical"] == "Agri Robotics"
    lin = b2["lineage"]["vertical"]
    assert lin["winning_source"] == "MANUAL_CORRECTION" and lin["previous_value"] == old and lin["competing_values"]
    assert client.post("/api/accounts/1/overrides", json={"field": "pan", "value": "X", "reason": "nope"}).status_code == 400
    oid = b2["overrides"][0]["id"]
    client.request("DELETE", f"/api/accounts/1/overrides/{oid}", json={"reason": "undo test"})
    assert client.get("/api/briefs/1").json()["account"]["vertical"] == old
    assert any(e["action"] == "golden.field_corrected" for e in client.get("/api/audit?action=golden.field_corrected").json()["items"])


def test_revoke_merge_decision(client):
    client.post("/api/admin/reset")
    q = client.get("/api/resolution/queue").json()
    item = next(p for p in q["automatic"] if p["band"] == "auto")
    r = client.post("/api/resolution/reject", json={"rec_a": item["rec_a"], "rec_b": item["rec_b"], "note": "same company"}).json()
    assert r["accounts"][item["rec_a"]] != r["accounts"][item["rec_b"]]
    dec = client.get("/api/resolution/queue").json()["history"][0]
    assert dec["action"] == "reject" and dec["score_at_decision"] is not None and dec["user_email"] == "admin@sutra.local"
    rv = client.post(f"/api/resolution/decisions/{dec['id']}/revoke", json={"reason": "approved by mistake"})
    assert rv.status_code == 200
    q2 = client.get("/api/resolution/queue").json()
    assert any({p["rec_a"], p["rec_b"]} == {item["rec_a"], item["rec_b"]} for p in q2["automatic"])
    td = client.get("/api/resolution/training-data").json()
    assert all(i["id"] != dec["id"] for i in td["items"])


def test_manual_merge_refuses_conflicting_pans(client):
    accs = client.get("/api/accounts?kind=account&page_size=500").json()["accounts"]
    briefs = [client.get(f"/api/briefs/{a['account_id']}").json()["account"] for a in accs[:12]]
    with_pan = [b for b in briefs if b["pan"]]
    a, b = with_pan[0], next(x for x in with_pan[1:] if x["pan"] != with_pan[0]["pan"])
    r = client.post("/api/resolution/merge-accounts", json={"account_a": a["account_id"], "account_b": b["account_id"], "reason": "test"})
    assert r.status_code == 409


def test_signal_feedback_and_outcomes(client):
    client.post("/api/admin/reset")
    s = client.get("/api/signals/next-need").json()["signals"][0]
    assert "not a guaranteed prediction" in s["inference"].lower()
    assert client.post("/api/signals/feedback", json={"account_id": s["account_id"], "rule": s["rule"], "status": "dismissed",
                                                      "note": "Already in talks"}).status_code == 200
    d = client.get("/api/signals/next-need").json()
    assert all((x["account_id"], x["rule"]) != (s["account_id"], s["rule"]) for x in d["signals"])
    d2 = client.get("/api/signals/next-need?include_dismissed=true").json()
    hit = next(x for x in d2["signals"] if (x["account_id"], x["rule"]) == (s["account_id"], s["rule"]))
    assert hit["feedback"]["status"] == "dismissed"
    client.post("/api/signals/feedback", json={"account_id": s["account_id"], "rule": s["rule"], "status": "won", "outcome_value": 150000})
    assert client.get("/api/signals/next-need").json()["outcomes"]["won"]["value"] >= 150000


def test_territory_export_csv_and_new_facets(client):
    r = client.post("/api/territory/export", json={"query": "Karnataka and Pune customers who purchased NVIDIA Jetson products with lifetime spending above ₹5 lakh"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("account_id,name") and len(lines) > 1
    d = client.post("/api/territory/query", json={"query": "active accounts in Bengaluru without complaints purchased in last 24 months"}).json()
    assert {"status", "no_open_tickets", "purchased_within_days", "geo"} <= {f["type"] for f in d["facets"]}
    assert all(r["open_tickets"] == 0 for r in d["rows"])


def test_csv_formula_injection_neutralised():
    from backend.routes.core import _csv_safe
    assert _csv_safe("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _csv_safe("Acme") == "Acme"


def test_er_config_evaluate_and_apply(client):
    cur = client.get("/api/admin/er-config").json()
    assert cur["active"]["auto_merge"] == 0.72
    ev = client.post("/api/admin/er-config/evaluate", json={"config": {"auto_merge": 0.95}}).json()
    assert ev["proposed"]["synthetic_ground_truth"]["pairwise_recall"] <= ev["current"]["synthetic_ground_truth"]["pairwise_recall"]
    assert "reviewer_decisions" in ev["proposed"]
    put = client.put("/api/admin/er-config", json={"config": {"auto_merge": 0.72}, "reason": "keep default"})
    assert put.status_code == 200 and put.json()["active"]["auto_merge"] == 0.72


def test_resolution_metrics_carry_evaluation_caveat(client):
    m = client.get("/api/resolution/metrics").json()
    assert "not a claim about accuracy on real customer data" in m["evaluation_note"]


def test_erase_account(client):
    client.post("/api/admin/reset")
    accs = client.get("/api/accounts?kind=account&page_size=500").json()["accounts"]
    victim = accs[-1]
    r = client.post(f"/api/admin/accounts/{victim['account_id']}/erase", json={"reason": "Customer deletion request"}).json()
    assert r["erased_records"] > 0
    assert client.get(f"/api/briefs/{victim['account_id']}").status_code == 404
    ev = client.get("/api/audit?action=privacy.account_erased").json()["items"][0]
    assert ev["after"]["records_deleted"] == r["erased_records"]
    client.post("/api/admin/reset")


def test_security_headers(client):
    r = client.get("/api/dashboard")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and r.headers["Cache-Control"] == "no-store"


def test_validation_errors_are_safe(client):
    r = client.post("/api/signals/feedback", json={"account_id": "x"})
    assert r.status_code == 422 and "Traceback" not in r.text
