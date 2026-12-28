"""Orders after the quote is won: what was sent, what is still to come, the promised date and the money.

The order itself never changes. A dispatch, a payment, a new date or a cancellation is a row in its history,
and the status is worked out from those rows each time. A wrong entry is crossed out, not deleted, so the
story told to the customer and the story on file stay the same.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError

from . import database as db
from .opportunities import _short, pack
from .quotes import TERMS, bill_to, compute, financial_year, schedule
from .security import iso

IST = timezone(timedelta(hours=5, minutes=30))
STATUS = {"open": "Not sent yet", "part": "Part sent", "sent": "Sent in full", "cancelled": "Cancelled"}
SOON_DAYS = 2


class OrderError(ValueError):
    pass


class OrderClash(OrderError):
    """Someone else saved a change to the same order first."""


def today() -> date:
    return datetime.now(IST).date()


def day_text(d: str | date) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {d:%b}" + (f" {d.year}" if d.year != today().year else "")


def rupees(v: float | Decimal) -> str:
    """Exact, with Indian commas: ₹14,75,840.09. A short form such as 14.76 L is no use when someone has to pay it."""
    whole, _, paise = f"{Decimal(str(v)):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"₹{head + ',' if head else ''}{tail}" + (f".{paise}" if paise != "00" else "")


def _day(text: str, earliest: date, latest: date, what: str) -> str:
    try:
        d = date.fromisoformat(text)
    except ValueError as e:
        raise OrderError(f"{what} is not a date") from e
    if not earliest <= d <= latest:
        raise OrderError(f"{what} must be between {day_text(earliest)} and {day_text(latest)}")
    return d.isoformat()


def _items(lines: list[dict[str, Any]], key: str) -> str:
    return ", ".join(f"{ln[key]} x {_short(ln['name'])}" for ln in lines if ln[key])


# --------------------------------------------------------------------------- one order, worked out from its history
def _money(o: dict[str, Any], paid: Decimal, last_sent: str | None, on: date) -> dict[str, Any]:
    total = Decimal(str(o["totals"]["total"]))
    left, terms = total - paid, TERMS.get(o["terms"] or "")
    parts = {p["part"]: Decimal(str(p["amount"])) for p in schedule(o["terms"], float(total))}
    adv = parts.get("advance", Decimal(0))
    due, why, by, hold = Decimal(0), "Paid in full", None, False
    if o["status"] == "cancelled":
        sent = Decimal(str(round(sum(ln["amount"] * ln["sent"] / ln["qty"] for ln in o["lines"]), 2)))
        why = f"{rupees(paid - sent)} was paid for items that were not sent. Settle it with accounts." if paid > sent else "Nothing more to collect here"
    elif left <= 0:
        pass
    elif not terms:
        why = "Payment terms were not recorded"
    elif paid < adv:
        due, why, hold = adv - paid, "Advance", True
    elif not terms["days"]:
        due, why, hold = left, "Before dispatch", True
    elif o["status"] == "sent" and last_sent:
        by = (date.fromisoformat(last_sent) + timedelta(days=terms["days"])).isoformat()
        due, why = left, f"By {day_text(by)}"
    else:
        why = f"{rupees(left)} within {terms['days']} days of the last dispatch"
    return {"total": float(total), "paid": float(paid), "left": float(max(left, Decimal(0))), "due": float(due), "why": why, "by": by, "overdue": bool(by and on.isoformat() > by),
            "before_dispatch": hold and o["pending"] > 0}


def _entry(e: dict[str, Any], lines: list[dict[str, Any]]) -> dict[str, Any]:
    x, k = e["data"], e["kind"]
    if k == "dispatch":
        text = "Sent " + ", ".join(f"{q} x {_short(lines[int(i)]['name'])}" for i, q in x["qty"].items()) + (f" by {x['courier']}" if x.get("courier") else "") + (f", tracking {x['tracking']}" if x.get("tracking") else "")
    elif k == "payment":
        text = f"Received {rupees(x['amount'])}" + (f", reference {x['ref']}" if x.get("ref") else "")
    elif k == "promise":
        text = f"Delivery date moved from {day_text(x['from'])} to {day_text(x['to'])}: {x['reason']}"
    else:
        text = f"Cancelled what was left: {x['reason']}"
    return {"n": e["n"], "kind": k, "day": e["day"], "text": text, "by": e["by_name"], "undone": bool(e["undone_at"]), "undone_by": e["undone_by_name"]}


def _update(o: dict[str, Any]) -> dict[str, str]:
    """What to tell the customer now. It states only what is on file and never invents a new date."""
    sent, left = _items(o["lines"], "sent"), _items(o["lines"], "pending")
    po_en, po_hi = (f" (your PO {o['customer_po']})", f" (आपका PO {o['customer_po']})") if o["customer_po"] else ("", "")
    last = next((e for e in reversed(o["history"]) if e["kind"] == "dispatch" and not e["undone"]), None)
    en, hi = [f"Here is where your order {o['order_no']}{po_en} stands."], [f"आपके ऑर्डर {o['order_no']}{po_hi} की स्थिति यह है।"]
    if sent:
        how = f" The last parcel left on {day_text(last['day'])}." if last else ""
        en.append(f"Sent: {sent}.{how}")
        hi.append(f"भेजा गया: {sent}।" + (f" आख़िरी पार्सल {day_text(last['day'])} को निकला।" if last else ""))
    if o["status"] == "cancelled":
        en.append("The rest of the order is cancelled.")
        hi.append("बाकी ऑर्डर रद्द कर दिया गया है।")
    elif left:
        en.append(f"Still to come: {left}.")
        hi.append(f"अभी बाकी है: {left}।")
        if o["late"]:
            en.append(f"We promised this by {o['promised_text']} and we are late. We are sorry. I am checking the new date and will confirm it to you today.")
            hi.append(f"हमने {o['promised_text']} तक का वादा किया था और देर हो गई है। इसके लिए हमें खेद है। नई तारीख पता करके आज ही आपको बताएँगे।")
        elif o["moves"]:
            en.append(f"The new date is {o['promised_text']}. The date we first gave you was {day_text(o['first_promise'])}. We are sorry for the change.")
            hi.append(f"नई तारीख {o['promised_text']} है। पहले {day_text(o['first_promise'])} बताई थी। इस बदलाव के लिए हमें खेद है।")
        else:
            en.append(f"We expect to send it by {o['promised_text']}.")
            hi.append(f"{o['promised_text']} तक भेजने की उम्मीद है।")
    else:
        en.append("That is the full order. Please tell us if anything is missing or damaged.")
        hi.append("पूरा ऑर्डर भेज दिया गया है। कुछ कम हो या ख़राब निकले तो ज़रूर बताएँ।")
    if o["money"]["due"] and not o["late"]:
        en.append(f"Payment due: {rupees(o['money']['due'])} ({o['money']['why'][0].lower() + o['money']['why'][1:]}).")
        hi.append(f"बाकी भुगतान: {rupees(o['money']['due'])}।")
    return pack(o["bill_to"].get("contact"), "\n".join(en), "\n".join(hi), f"order {o['order_no']}")


def _build(row: Any, events: list[dict[str, Any]], on: date) -> dict[str, Any]:
    o = dict(row)
    for k in ("bill_to", "lines", "totals"):
        o[k] = json.loads(o[k])
    live = [e for e in events if not e["undone_at"]]
    sent: dict[int, int] = defaultdict(int)
    for e in live:
        for i, q in e["data"]["qty"].items() if e["kind"] == "dispatch" else ():
            sent[int(i)] += q
    for i, ln in enumerate(o["lines"]):
        ln["sent"], ln["pending"] = sent[i], ln["qty"] - sent[i]
    left = sum(ln["pending"] for ln in o["lines"])
    cancelled = any(e["kind"] == "cancel" for e in live)
    o["qty"], o["pending"] = sum(ln["qty"] for ln in o["lines"]), 0 if cancelled else left
    o["status"] = "cancelled" if cancelled else "sent" if not left else "part" if left < o["qty"] else "open"
    o["status_label"] = STATUS[o["status"]]
    o["pending_value"] = 0.0 if cancelled else round(sum(ln["amount"] * ln["pending"] / ln["qty"] for ln in o["lines"]), 2)
    moves = [e["data"]["to"] for e in live if e["kind"] == "promise"]
    o["first_promise"], o["moves"] = o["promised_date"], len(moves)
    o["promised_date"] = moves[-1] if moves else o["promised_date"]
    o["promised_text"] = day_text(o["promised_date"])
    d = o["days_left"] = (date.fromisoformat(o["promised_date"]) - on).days
    o["late"], o["due_soon"] = o["pending"] > 0 and d < 0, o["pending"] > 0 and 0 <= d <= SOON_DAYS
    dispatches = [e["day"] for e in live if e["kind"] == "dispatch"]
    o["last_sent"] = max(dispatches) if dispatches else None
    o["on_time"] = o["last_sent"] <= o["first_promise"] if o["status"] == "sent" else None
    if o["pending"]:
        o["when"] = f"{-d} day{'s' if d != -1 else ''} late" if d < 0 else "today" if d == 0 else "tomorrow" if d == 1 else f"in {d} days"
    else:
        o["when"] = "" if cancelled else "on time" if o["on_time"] else "after the first date we gave"
    o["terms_label"] = TERMS[o["terms"]]["label"] if o["terms"] in TERMS else None
    o["money"] = _money(o, sum((Decimal(str(e["data"]["amount"])) for e in live if e["kind"] == "payment"), Decimal(0)), o["last_sent"], on)
    o["history"] = [_entry(e, o["lines"]) for e in events]
    o["next_n"] = max((e["n"] for e in events), default=0) + 1
    o["message"] = _update(o)
    return o


_SELECT = "SELECT o.*, q.quote_no AS quote_no, u.name AS created_by_name FROM orders o LEFT JOIN quotes q ON q.id = o.quote_id LEFT JOIN users u ON u.id = o.created_by "
_EVENTS = "SELECT e.*, u.name AS by_name, x.name AS undone_by_name FROM order_events e LEFT JOIN users u ON u.id = e.user_id LEFT JOIN users x ON x.id = e.undone_by "


def _join(rows: list[Any], events: list[Any]) -> list[dict[str, Any]]:
    by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        by[e["order_id"]].append({**dict(e), "data": json.loads(e["data"])})
    on = today()
    return [_build(r, by[r["id"]], on) for r in rows]


def load(conn: db.Conn, visible: set[int] | None = None) -> list[dict[str, Any]]:
    """Late orders first, then by promised date, then the finished ones, newest first."""
    rows = [r for r in conn.execute(_SELECT + "ORDER BY o.id DESC").fetchall() if visible is None or r["account_id"] in visible]
    out = _join(rows, conn.execute(_EVENTS + "ORDER BY e.order_id, e.n").fetchall() if rows else [])
    return sorted(out, key=lambda o: (o["pending"] == 0, o["promised_date"] if o["pending"] else ""))


def get(conn: db.Conn, oid: int) -> dict[str, Any] | None:
    r = conn.execute(_SELECT + "WHERE o.id = ?", (oid,)).fetchone()
    return _join([r], conn.execute(_EVENTS + "WHERE e.order_id = ? ORDER BY e.n", (oid,)).fetchall())[0] if r else None


def find(conn: db.Conn, number: str) -> dict[str, Any] | None:
    """By our order, quote or proforma number, or by the customer's own PO number when only one order has it."""
    n = number.strip().upper()
    rows = conn.execute("SELECT o.id FROM orders o LEFT JOIN quotes q ON q.id = o.quote_id WHERE UPPER(o.order_no) = ? OR UPPER(q.quote_no) = ? OR UPPER(q.proforma_no) = ? OR UPPER(o.customer_po) = ?",
                        (n, n, n, n)).fetchall()
    return get(conn, rows[0]["id"]) if len(rows) == 1 else None


def summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    done = [o for o in items if o["status"] == "sent"]
    return {"open": sum(1 for o in items if o["pending"]), "late": sum(1 for o in items if o["late"]), "pending_value": round(sum(o["pending_value"] for o in items), 2),
            "due": round(sum(o["money"]["due"] for o in items), 2), "done": len(done), "on_time": sum(1 for o in done if o["on_time"])}


# --------------------------------------------------------------------------- changes
def _insert(conn: db.Conn, account_id: int, bill: dict[str, Any], lines: list[dict[str, Any]], totals: dict[str, Any], terms: str | None, promised: str,
            po: str | None = None, quote_id: int | None = None, user_id: int | None = None, made: datetime | None = None) -> int:
    n = int(conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM orders").fetchone()["m"]) + 1
    no = f"TR/SO/{financial_year(datetime.now(IST))}/{n:04d}"
    try:
        conn.execute("INSERT INTO orders(order_no, account_id, quote_id, customer_po, bill_to, lines, totals, terms, promised_date, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (no, account_id, quote_id, po, json.dumps(bill, ensure_ascii=False), json.dumps([{k: ln[k] for k in ("sku", "name", "qty", "unit_price", "amount")} for ln in lines], ensure_ascii=False),
                      json.dumps(totals, ensure_ascii=False), terms, promised, user_id, iso(made)))
    except IntegrityError as e:
        conn.rollback()
        raise OrderClash("Someone else just started this order. Open Orders to see it.") from e
    return int(conn.execute("SELECT id FROM orders WHERE order_no = ?", (no,)).fetchone()["id"])


def create(conn: db.Conn, q: dict[str, Any], promised: str, po: str | None, user_id: int) -> dict[str, Any]:
    if q["order_id"]:
        raise OrderError(f"This quote already has order {q['order_no']}")
    if q["status"] != "won":
        raise OrderError("Mark the quote as won first")
    on = today()
    d = _day(promised, on, on + timedelta(days=730), "The delivery date")
    return get(conn, _insert(conn, q["account_id"], q["bill_to"], q["lines"], q["totals"], q["terms"], d, (po or "").strip() or None, q["id"], user_id))  # type: ignore[return-value]


def _add(conn: db.Conn, o: dict[str, Any], kind: str, day: str, data: dict[str, Any], user_id: int | None) -> dict[str, Any]:
    try:
        conn.execute("INSERT INTO order_events(order_id, n, kind, day, data, user_id, created_at) VALUES (?,?,?,?,?,?,?)",
                     (o["id"], o["next_n"], kind, day, json.dumps(data, ensure_ascii=False), user_id, iso()))
    except IntegrityError as e:
        conn.rollback()
        raise OrderClash("Someone else just changed this order. Look at it again.") from e
    return get(conn, o["id"])  # type: ignore[return-value]


def _still_open(o: dict[str, Any]) -> None:
    if not o["pending"]:
        raise OrderError("Nothing is left to send on this order")


def dispatch(conn: db.Conn, o: dict[str, Any], qty: dict[int, int], day: str | None, courier: str | None, tracking: str | None, user_id: int | None) -> dict[str, Any]:
    """Record what left the warehouse. An unpaid advance is shown as a warning on screen, not refused here: the goods have gone either way."""
    _still_open(o)
    qty = {i: q for i, q in qty.items() if q}
    if not qty:
        raise OrderError("Enter how many were sent")
    for i, q in qty.items():
        if not 0 <= i < len(o["lines"]):
            raise OrderError("That item is not on this order")
        if not 0 < q <= o["lines"][i]["pending"]:
            raise OrderError(f"Only {o['lines'][i]['pending']} x {_short(o['lines'][i]['name'])} left to send")
    made = datetime.fromisoformat(o["created_at"].replace("Z", "+00:00")).astimezone(IST).date()
    d = _day(day, made, today(), "The dispatch date") if day else today().isoformat()
    return _add(conn, o, "dispatch", d, {"qty": {str(i): q for i, q in sorted(qty.items())}, "courier": (courier or "").strip() or None, "tracking": (tracking or "").strip() or None}, user_id)


def pay(conn: db.Conn, o: dict[str, Any], amount: float, ref: str | None, user_id: int | None) -> dict[str, Any]:
    if o["status"] == "cancelled":
        raise OrderError("This order is cancelled")
    a = Decimal(str(amount)).quantize(Decimal("0.01"))
    if a <= 0 or a > Decimal(str(o["money"]["left"])):
        raise OrderError(f"Enter an amount up to {rupees(o['money']['left'])}, which is what is left to pay" if o["money"]["left"] else "This order is already paid in full")
    return _add(conn, o, "payment", today().isoformat(), {"amount": float(a), "ref": (ref or "").strip() or None}, user_id)


def promise(conn: db.Conn, o: dict[str, Any], to: str, reason: str, user_id: int | None) -> dict[str, Any]:
    _still_open(o)
    on = today()
    d = _day(to, on, on + timedelta(days=730), "The new date")
    if d == o["promised_date"]:
        raise OrderError("That is already the promised date")
    return _add(conn, o, "promise", on.isoformat(), {"from": o["promised_date"], "to": d, "reason": reason.strip()}, user_id)


def cancel(conn: db.Conn, o: dict[str, Any], reason: str, user_id: int | None) -> dict[str, Any]:
    _still_open(o)
    return _add(conn, o, "cancel", today().isoformat(), {"reason": reason.strip()}, user_id)


def undo(conn: db.Conn, o: dict[str, Any], user_id: int) -> tuple[dict[str, Any], str]:
    """Cross out the last entry that still counts."""
    last = next((e for e in reversed(o["history"]) if not e["undone"]), None)
    if not last:
        raise OrderError("There is nothing to undo")
    done = conn.execute("UPDATE order_events SET undone_at = ?, undone_by = ? WHERE order_id = ? AND n = ? AND undone_at IS NULL", (iso(), user_id, o["id"], last["n"]))
    if not done.rowcount:
        conn.rollback()
        raise OrderClash("Someone else just changed this order. Look at it again.")
    return get(conn, o["id"]), last["text"]  # type: ignore[return-value]


# --------------------------------------------------------------------------- demo
_DEMO = (
    # company, lines, terms, customer PO, made N days ago, promised in N days, [(days ago, kind, data)]
    ("Kaveri Institute of Technology", [("JETSON-ORIN-NANO-SUPER", 10), ("ARDUCAM-STEREO-IND", 4)], "ADVANCE_30", "KIT/ROB/118", 24, -4,
     [(23, "payment", {"amount": "advance"}), (9, "dispatch", {"qty": {"0": 6}, "courier": "Demo courier", "tracking": "DEMO-1001"})]),
    ("Swayam Mobility AI", [("LIDAR-SS-2D3D", 3)], "ADVANCE_50", "SMA-2207", 3, 9, []),
    ("Chakra Cobotics", [("COBOT-6DOF-KIT", 1), ("RPI5-8G-IND", 12)], "NET_30", "CC/PO/0451", 20, -6,
     [(8, "dispatch", {"qty": {"0": 1, "1": 12}, "courier": "Demo courier", "tracking": "DEMO-1002"})]),
)


def seed_demo(conn: db.Conn, accounts: dict[int, dict[str, Any]]) -> None:
    """Three made-up orders for the demo data: one late and part sent, one waiting for its advance, one sent in full."""
    on, now = today(), datetime.now(timezone.utc)
    for name, items, terms, po, made, promised, events in _DEMO:
        acc = next((a for a in accounts.values() if a["kind"] == "account" and a["name"].startswith(name)), None)
        if not acc:
            continue
        home = next((b["gstin"] for b in acc["gstin_branches"] if b["state_code"] == acc["state_code"] and b["valid"]), None)
        bill, _warn = bill_to(acc, home, acc["state_code"], acc["contacts"][0]["name"] if acc["contacts"] else None)
        calc = compute([{"sku": k, "qty": q} for k, q in items], acc["state_code"], terms)
        oid = _insert(conn, acc["account_id"], bill, calc["lines"], calc["totals"], terms, (on + timedelta(days=promised)).isoformat(), po, made=now - timedelta(days=made))
        for n, (ago, kind, data) in enumerate(events, 1):
            data = {**data, "amount": calc["schedule"][0]["amount"], "ref": None} if kind == "payment" else data
            conn.execute("INSERT INTO order_events(order_id, n, kind, day, data, created_at) VALUES (?,?,?,?,?,?)",
                         (oid, n, kind, (on - timedelta(days=ago)).isoformat(), json.dumps(data), iso(now - timedelta(days=ago))))
    conn.commit()
