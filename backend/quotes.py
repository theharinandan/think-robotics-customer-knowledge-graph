"""GST-ready quotations. A quote is a proposal, not a tax invoice, and says so.

Tax split: supplier and delivery in the same state is CGST + SGST, otherwise IGST. The rate defaults to
18% per line and stays editable, because the right HSN code and rate are the accountant's call.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import database as db
from .config import get_settings
from .gstin_utils import STATE_CODES, state_name, validate_gstin
from .seed_data import CATALOG, LIST_PRICES, list_price
from .security import iso

GST_RATE = 18.0
ALLOWED_RATES = {0.0, 5.0, 12.0, 18.0, 28.0, 40.0}


class QuoteError(ValueError):
    pass


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


def price_list() -> list[dict[str, Any]]:
    return [{"sku": k, "name": c["name"], "category": c["category"], "unit_price": list_price(k),
             "price_from": "thinkrobotics.com, 24 Dec 2026" if k in LIST_PRICES else "demo price"} for k, c in CATALOG.items()]


def compute(lines: list[dict[str, Any]], delivery_state: str) -> dict[str, Any]:
    s = get_settings()
    if not lines:
        raise QuoteError("Add at least one item")
    if delivery_state not in STATE_CODES:
        raise QuoteError("Choose the delivery state")
    same = delivery_state == s.supplier_state
    out, taxable, tax, gross = [], Decimal(0), Decimal(0), Decimal(0)
    for ln in lines:
        c = CATALOG.get(ln["sku"])
        if not c:
            raise QuoteError(f"Unknown item {ln['sku']}")
        qty, disc, rate = int(ln["qty"]), Decimal(str(ln.get("discount") or 0)), float(ln.get("gst_rate", GST_RATE))
        if not 1 <= qty <= 100_000 or not 0 <= disc <= 100:
            raise QuoteError("Quantity must be 1 or more and discount between 0 and 100")
        if rate not in ALLOWED_RATES:
            raise QuoteError(f"{rate:g}% is not a GST rate this app knows")
        price = Decimal(str(ln.get("unit_price") if ln.get("unit_price") is not None else list_price(ln["sku"])))
        if price <= 0:
            raise QuoteError("Price must be above zero")
        full = _r(price * qty)
        net = _r(full * (100 - disc) / 100)
        half = _r(net * Decimal(str(rate)) / 200)  # CGST and SGST must be equal, so round the half first
        t = half * 2 if same else _r(net * Decimal(str(rate)) / 100)
        gross += full; taxable += net; tax += t
        # a price typed below the list price is a discount too, and needs the same approval
        real = 1 - (net / qty) / Decimal(str(list_price(ln["sku"])))
        out.append({"sku": ln["sku"], "name": c["name"], "qty": qty, "unit_price": float(price), "discount": float(disc), "effective_discount": round(max(0.0, float(real) * 100), 1),
                    "gst_rate": rate, "taxable": float(net), "tax": float(t), "amount": float(net + t)})
    cgst = tax / 2 if same else Decimal(0)
    totals = {"gross": float(gross), "discount": float(gross - taxable), "taxable": float(taxable), "split": "CGST + SGST" if same else "IGST",
              "cgst": float(cgst), "sgst": float(tax - cgst) if same else 0.0, "igst": 0.0 if same else float(tax), "tax": float(tax), "total": float(taxable + tax),
              "why": f"Supply from {state_name(s.supplier_state)} to {state_name(delivery_state)}: " + ("same state, so CGST + SGST" if same else "different states, so IGST")}
    worst = max(l["effective_discount"] for l in out)
    return {"lines": out, "totals": totals, "max_discount": worst, "needs_approval": worst > s.discount_approval_above, "approval_above": s.discount_approval_above}


def bill_to(acc: dict[str, Any], gstin: str | None, delivery_state: str, contact: str | None) -> tuple[dict[str, Any], list[str]]:
    warn: list[str] = []
    g = (gstin or "").strip().upper() or None
    if g:
        rep = validate_gstin(g)
        if not rep["valid"]:
            raise QuoteError("That GSTIN fails its check digit. Correct it, or leave it blank.")
        if acc.get("pan") and rep["pan"] != acc["pan"]:
            raise QuoteError(f"That GSTIN belongs to a different PAN than {acc['name']}")
        if g[:2] != delivery_state:
            warn.append(f"Billing GSTIN is registered in {state_name(g[:2])} but delivery is to {state_name(delivery_state)}. Confirm this is intended.")
    else:
        warn.append("No GSTIN on this quote. The buyer cannot claim input tax credit until one is added.")
    if acc.get("identity", {}).get("level") not in ("Confirmed", None):
        warn.append("We are not fully sure all records under this customer are one company. Confirm the legal name before sending.")
    pc = acc.get("pin_check") or {}
    if pc.get("status") in ("conflict", "unlisted"):
        warn.append(pc["note"])
    return {"name": acc.get("legal_name") or acc["name"], "gstin": g, "contact": contact, "area": acc.get("area"), "city": acc.get("city"), "pin": acc.get("pin"),
            "delivery_state": delivery_state, "delivery_state_name": state_name(delivery_state)}, warn


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("bill_to", "lines", "totals"):
        d[k] = json.loads(d[k])
    s = get_settings()
    d["needs_approval"] = d["max_discount"] > s.discount_approval_above and not d["approved_by"]
    d["approval_above"] = s.discount_approval_above
    d["supplier"] = {"name": s.supplier_name, "state_code": s.supplier_state, "state": state_name(s.supplier_state)}
    return d


_SELECT = ("SELECT q.*, c.name AS created_by_name, a.name AS approved_by_name FROM quotes q LEFT JOIN users c ON c.id = q.created_by "
           "LEFT JOIN users a ON a.id = q.approved_by ")


def load(conn: db.Conn, visible: set[int] | None = None) -> list[dict[str, Any]]:
    rows = [_row(r) for r in conn.execute(_SELECT + "ORDER BY q.id DESC").fetchall()]
    return rows if visible is None else [r for r in rows if r["account_id"] in visible]


def get(conn: db.Conn, qid: int) -> dict[str, Any] | None:
    r = conn.execute(_SELECT + "WHERE q.id = ?", (qid,)).fetchone()
    return _row(r) if r else None


def create(conn: db.Conn, acc: dict[str, Any], calc: dict[str, Any], bill: dict[str, Any], user_id: int, play: str | None, note: str | None) -> dict[str, Any]:
    n = int(conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM quotes").fetchone()["m"]) + 1
    now = datetime.now(timezone.utc)
    fy = now.year if now.month >= 4 else now.year - 1
    no = f"TR/QT/{fy % 100:02d}-{(fy + 1) % 100:02d}/{n:04d}"
    conn.execute("INSERT INTO quotes(quote_no, account_id, status, play, bill_to, lines, totals, note, total, max_discount, created_by, created_at, valid_until) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (no, acc["account_id"], "draft", play, json.dumps(bill, ensure_ascii=False), json.dumps(calc["lines"], ensure_ascii=False), json.dumps(calc["totals"], ensure_ascii=False), note,
                  calc["totals"]["total"], calc["max_discount"], user_id, iso(), (now + timedelta(days=get_settings().quote_validity_days)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return get(conn, int(conn.execute("SELECT id FROM quotes WHERE quote_no = ?", (no,)).fetchone()["id"]))  # type: ignore[return-value]


NEXT = {"draft": {"sent", "lost"}, "sent": {"won", "lost"}, "won": set(), "lost": set()}


def move(conn: db.Conn, q: dict[str, Any], status: str) -> dict[str, Any]:
    if status not in NEXT[q["status"]]:
        raise QuoteError(f"A {q['status']} quote cannot become {status}")
    if status == "sent" and q["needs_approval"]:
        raise QuoteError(f"A discount above {q['approval_above']:g}% needs a manager's approval first")
    conn.execute("UPDATE quotes SET status = ?, sent_at = CASE WHEN ? = 'sent' THEN ? ELSE sent_at END, closed_at = CASE WHEN ? IN ('won','lost') THEN ? ELSE closed_at END WHERE id = ?",
                 (status, status, iso(), status, iso(), q["id"]))
    return get(conn, q["id"])  # type: ignore[return-value]
