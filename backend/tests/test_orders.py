"""After the quote: payment terms, the proforma invoice, and the order tracker."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from backend import database as db
from backend import orders, quotes


@pytest.fixture()
def fresh(client):
    client.post("/api/admin/reset")
    return client


def day(n: int) -> str:
    return (orders.today() + timedelta(days=n)).isoformat()


def won(c, account=1, terms="ADVANCE_30", lines=None, **kw):
    lines = lines or [{"sku": "JETSON-ORIN-NX-16", "qty": 10}, {"sku": "LIDAR-SS-2D3D", "qty": 2}]
    r = c.post("/api/quotes", json={"account_id": account, "delivery_state": "29", "lines": lines, "terms": terms, **kw})
    assert r.status_code == 200, r.text
    q = r.json()
    if q["needs_approval"]:
        assert c.post(f"/api/quotes/{q['id']}/approve").status_code == 200
    for s in ("sent", "won"):
        assert c.post(f"/api/quotes/{q['id']}/status", json={"status": s}).status_code == 200
    return q


def order(c, promised=5, **kw):
    q = won(c, **kw)
    r = c.post("/api/orders", json={"quote_id": q["id"], "promised_date": day(promised), "customer_po": "PO-77"})
    assert r.status_code == 200, r.text
    return r.json()


def act(c, o, what, **body):
    return c.post(f"/api/orders/{o['id']}/{what}", json=body)


def backdate(oid: int, promised: int) -> None:
    """Move a promise into the past, which the API rightly refuses to do."""
    conn = db.connect()
    try:
        conn.execute("UPDATE orders SET promised_date = ? WHERE id = ?", (day(promised), oid))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- terms and proforma
@pytest.mark.parametrize("total", [0.01, 1.0, 99.99, 100.01, 1475840.09, 333333.33])
def test_payment_parts_always_add_up(total):
    for k in quotes.TERMS:
        assert round(sum(p["amount"] for p in quotes.schedule(k, total)), 2) == total


def test_every_kind_of_terms_can_be_saved_and_ordered(fresh):
    offered = [t["key"] for t in fresh.get("/api/quotes/options/1").json()["terms"]]
    assert offered == list(quotes.TERMS)
    for k in offered:
        o = order(fresh, terms=k)
        assert o["terms_label"] == quotes.TERMS[k]["label"], k


def test_amount_in_words_uses_lakh_and_crore():
    assert quotes.in_words(1475840.09) == "Rupees Fourteen Lakh Seventy Five Thousand Eight Hundred Forty and Nine Paise only"
    assert quotes.in_words(20000019) == "Rupees Two Crore Nineteen only"
    assert quotes.in_words(0.5) == "Rupees Zero and Fifty Paise only"
    assert orders.rupees(1475840.09) == "₹14,75,840.09" and orders.rupees(999) == "₹999" and orders.rupees(100000) == "₹1,00,000"


def test_credit_needs_a_manager_even_without_a_discount(fresh, as_user):
    rep = as_user("rep.south@sutra.local")
    q = rep.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "LIDAR-SS-2D3D", "qty": 1}], "terms": "NET_30"}).json()
    assert q["needs_approval"] and q["approval_for"] == ["30 days of credit"]
    r = rep.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"})
    assert r.status_code == 400 and "credit" in r.json()["detail"]
    assert as_user("manager@sutra.local").post(f"/api/quotes/{q['id']}/approve").status_code == 200
    assert rep.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"}).status_code == 200
    assert rep.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "LIDAR-SS-2D3D", "qty": 1}], "terms": "SOMEDAY"}).status_code == 400


def test_proforma_only_after_the_quote_is_sent_and_only_once(fresh):
    q = fresh.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "JETSON-ORIN-NX-16", "qty": 3}], "terms": "ADVANCE_30"}).json()
    url = f"/api/quotes/{q['id']}/proforma"
    assert fresh.post(url).status_code == 400
    fresh.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"})
    p = fresh.post(url).json()
    assert p["proforma"]["no"] == q["quote_no"].replace("/QT/", "/PI/") and p["total"] == q["total"]
    assert p["proforma"]["bank"] == []  # never invented
    assert p["schedule"][0]["amount"] == pytest.approx(q["total"] * 0.3, abs=0.01)
    again = fresh.post(url).json()
    assert again["proforma"] == p["proforma"]
    assert sum(1 for e in fresh.get("/api/audit", params={"page_size": 100}).json()["items"] if e["action"] == "proforma.issued" and e["entity_id"] == q["quote_no"]) == 1


def test_no_proforma_for_an_expired_or_lost_quote(fresh):
    q = fresh.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "JETSON-ORIN-NX-16", "qty": 3}]}).json()
    fresh.post(f"/api/quotes/{q['id']}/status", json={"status": "sent"})
    conn = db.connect()
    conn.execute("UPDATE quotes SET valid_until = '2026-01-01T00:00:00Z' WHERE id = ?", (q["id"],))
    conn.commit()
    conn.close()
    r = fresh.post(f"/api/quotes/{q['id']}/proforma")
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    fresh.post(f"/api/quotes/{q['id']}/status", json={"status": "lost"})
    assert fresh.post(f"/api/quotes/{q['id']}/proforma").status_code == 400


# ---------------------------------------------------------------- orders
def test_order_starts_only_from_a_won_quote_with_a_real_date(fresh):
    q = fresh.post("/api/quotes", json={"account_id": 1, "delivery_state": "29", "lines": [{"sku": "JETSON-ORIN-NX-16", "qty": 1}]}).json()
    new = lambda d, i=q["id"]: fresh.post("/api/orders", json={"quote_id": i, "promised_date": d})  # noqa: E731
    assert new(day(3)).status_code == 400
    w = won(fresh)
    assert w["id"] in {x["quote_id"] for x in fresh.get("/api/orders").json()["undated"]}
    for bad in (day(-1), "2026-02-30", "soon", day(2000)):
        assert new(bad, w["id"]).status_code == 400, bad
    o = new(day(0), w["id"]).json()
    assert o["status"] == "open" and o["pending"] == 12 and o["money"]["total"] == w["total"]
    assert new(day(3), w["id"]).status_code == 400  # one order per quote
    assert not fresh.get("/api/orders").json()["undated"]
    assert fresh.get(f"/api/quotes/{w['id']}").json()["order_no"] == o["order_no"]


def test_part_dispatch_counts_what_is_left(fresh):
    o = order(fresh)
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 11}]).status_code == 400
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 6}, {"line": 0, "qty": 5}]).status_code == 400  # the same line twice
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 0}]).status_code == 400
    assert act(fresh, o, "dispatch", lines=[{"line": 7, "qty": 1}]).status_code == 400
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 1}], day=day(1)).status_code == 400
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 1}], day=day(-1)).status_code == 400  # before the order existed
    p = act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 6}], courier="Blue Dart", tracking="BD-1").json()
    assert (p["status"], p["pending"]) == ("part", 6) and [ln["pending"] for ln in p["lines"]] == [4, 2]
    assert 0 < p["pending_value"] < p["money"]["total"]
    assert "Sent: 6 x" in p["message"]["en"] and "Still to come: 4 x" in p["message"]["en"] and "PO-77" in p["message"]["hi"]
    done = act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 4}, {"line": 1, "qty": 2}]).json()
    assert done["status"] == "sent" and done["pending_value"] == 0 and done["on_time"] and "Still to come" not in done["message"]["en"]
    assert act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 1}]).status_code == 400
    assert act(fresh, o, "date", promised_date=day(9), reason="too late now").status_code == 400


def test_money_follows_the_terms(fresh):
    o = order(fresh, terms="ADVANCE_30")
    total = o["money"]["total"]
    assert o["money"]["before_dispatch"] and o["money"]["due"] == pytest.approx(total * 0.3, abs=0.01)
    assert act(fresh, o, "payment", amount=total + 1).status_code == 400
    p = act(fresh, o, "payment", amount=o["money"]["due"], ref="UTR1").json()
    assert p["money"]["why"] == "Before dispatch" and p["money"]["due"] == pytest.approx(total * 0.7, abs=0.02)
    p = act(fresh, o, "payment", amount=p["money"]["due"]).json()
    assert p["money"]["due"] == 0 and p["money"]["left"] == 0
    assert act(fresh, o, "payment", amount=1).status_code == 400

    credit = order(fresh, terms="NET_30")
    assert credit["money"]["due"] == 0 and not credit["money"]["before_dispatch"]
    sent = act(fresh, credit, "dispatch", lines=[{"line": 0, "qty": 10}, {"line": 1, "qty": 2}]).json()
    assert sent["money"]["due"] == sent["money"]["total"] and sent["money"]["by"] == day(30) and not sent["money"]["overdue"]


def test_moving_the_date_keeps_the_first_promise(fresh):
    o = order(fresh, promised=2)
    assert act(fresh, o, "date", promised_date=day(2), reason="same day").status_code == 400
    assert act(fresh, o, "date", promised_date=day(9), reason="").status_code == 422
    m = act(fresh, o, "date", promised_date=day(9), reason="Customs delay").json()
    assert m["promised_date"] == day(9) and m["first_promise"] == day(2) and m["moves"] == 1
    assert orders.day_text(day(2)) in m["message"]["en"] and orders.day_text(day(9)) in m["message"]["en"]


def test_undo_crosses_out_and_does_not_delete(fresh):
    o = order(fresh)
    act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 6}])
    act(fresh, o, "payment", amount=100)
    a = act(fresh, o, "undo").json()
    assert a["money"]["paid"] == 0 and a["status"] == "part"
    b = act(fresh, o, "undo").json()
    assert b["status"] == "open" and [h["undone"] for h in b["history"]] == [True, True]
    assert act(fresh, o, "undo").status_code == 400
    c = act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 2}]).json()
    assert [h["n"] for h in c["history"]] == [1, 2, 3] and c["pending"] == 10


def test_cancel_stops_the_rest_and_says_what_was_paid(fresh):
    o = order(fresh)
    act(fresh, o, "payment", amount=o["money"]["due"])
    c = act(fresh, o, "cancel", reason="Project stopped").json()
    assert c["status"] == "cancelled" and c["pending"] == 0 and "accounts" in c["money"]["why"]
    assert act(fresh, o, "payment", amount=1).status_code == 400
    assert act(fresh, o, "undo").json()["status"] == "open"


def test_two_people_saving_at_once_cannot_both_win(fresh):
    o = order(fresh)
    conn = db.connect()
    try:
        stale = orders.get(conn, o["id"])
        orders.dispatch(conn, stale, {0: 6}, None, None, None, None)
        conn.commit()
        with pytest.raises(orders.OrderClash):
            orders.dispatch(conn, stale, {0: 6}, None, None, None, None)
        assert orders.get(conn, o["id"])["pending"] == 6
    finally:
        conn.close()


def test_late_order_reaches_today_first_and_leaves_when_dated(fresh):
    o = order(fresh, account=3)
    row = lambda: next(i for i in fresh.get("/api/today").json()["items"] if i["account_id"] == 3)  # noqa: E731
    assert row()["play"] != "DELIVERY"
    backdate(o["id"], -3)
    r = row()
    assert r["play"] == "DELIVERY" and "3 days late" in r["why"][0] and r["open"]["to"] == f"/orders/{o['id']}"
    assert "we are late" in r["message"]["en"]
    assert fresh.post("/api/today/feedback", json={"account_id": 3, "play": "DELIVERY", "status": "dismissed"}).status_code == 400
    snap = fresh.get("/api/snapshot/3").json()
    assert snap["orders"][0]["late"] and snap["orders"][0]["pending"] == 12
    act(fresh, o, "date", promised_date=day(10), reason="Waiting for stock")
    assert row()["play"] != "DELIVERY"


def test_won_quote_without_a_date_is_an_action(fresh):
    q = won(fresh, account=17)  # a customer with nothing else to do
    r = next(i for i in fresh.get("/api/today").json()["items"] if i["account_id"] == 17)
    assert r["play"] == "DELIVERY" and r["open"]["to"] == f"/quotes/{q['id']}"


def test_ask_by_order_or_purchase_order_number(fresh, as_user):
    o = order(fresh)
    for q in (o["order_no"], o["order_no"].lower(), "PO-77", o["quote_no"]):
        a = fresh.get("/api/ask", params={"q": q}).json()
        assert a["status"] == "found" and a["open"]["to"] == f"/orders/{o['id']}" and a["matches"][0]["account_id"] == 1, q
    west = as_user("rep.west@sutra.local")
    assert west.get("/api/ask", params={"q": o["order_no"]}).json()["status"] != "found"
    order(fresh)  # a second order with the same PO number: no longer certain
    assert "open" not in fresh.get("/api/ask", params={"q": "PO-77"}).json()


def test_orders_respect_territory_and_role(fresh, as_user):
    o = order(fresh)  # Bengaluru
    west, analyst = as_user("rep.west@sutra.local"), as_user("analyst@sutra.local")
    assert west.get(f"/api/orders/{o['id']}").status_code == 404 and o["id"] not in {x["id"] for x in west.get("/api/orders").json()["items"]}
    assert act(west, o, "dispatch", lines=[{"line": 0, "qty": 1}]).status_code == 404
    assert analyst.get(f"/api/orders/{o['id']}").status_code == 200
    assert act(analyst, o, "dispatch", lines=[{"line": 0, "qty": 1}]).status_code == 403


def test_every_change_is_in_the_audit_log(fresh):
    o = order(fresh)
    act(fresh, o, "payment", amount=10)
    act(fresh, o, "dispatch", lines=[{"line": 0, "qty": 1}])
    act(fresh, o, "undo")
    seen = [e["action"] for e in fresh.get("/api/audit", params={"page_size": 100}).json()["items"] if e["entity_id"] == o["order_no"]]
    assert {"order.created", "order.payment", "order.dispatched", "order.undone"} <= set(seen)
    assert fresh.get("/api/audit/verify").json()["ok"]


def test_deleting_a_person_or_a_company_covers_orders(fresh):
    b = fresh.get("/api/briefs/1").json()["contacts"][0]
    o = order(fresh, contact=b["name"])
    act(fresh, o, "date", promised_date=day(20), reason=f"Asked by {b['email']}")
    found = {p["place"] for p in fresh.post("/api/privacy/find", json={"identifier": b["email"]}).json()["places"]}
    assert {"Orders", "Order history"} <= found
    fresh.post("/api/privacy/erase", json={"identifier": b["email"], "reason": "They asked"})
    conn = db.connect()
    try:
        for t in ("orders", "order_events"):
            text = json.dumps([dict(x) for x in conn.execute(f"SELECT * FROM {t}").fetchall()], default=str)
            assert b["email"] not in text and b["name"] not in text, t
        from backend import retention, security
        user = security.User(**{**{f: None for f in security.User.__dataclass_fields__}, "id": 1, "email": "admin@sutra.local", "name": "Admin", "role": "admin"})
        retention.erase_account(conn, 1, user, "Closed", None)
        assert not conn.execute("SELECT 1 FROM orders WHERE account_id = 1").fetchone()
        assert not conn.execute("SELECT 1 FROM order_events WHERE order_id = ?", (o["id"],)).fetchone()
    finally:
        conn.close()


def test_demo_orders_show_each_state(fresh):
    d = fresh.get("/api/orders").json()
    assert [(o["status"], o["late"]) for o in d["items"]] == [("part", True), ("open", False), ("sent", False)]
    assert d["summary"]["late"] == 1 and d["summary"]["on_time"] == d["summary"]["done"] == 1
    assert d["items"][1]["money"]["why"] == "Advance"
