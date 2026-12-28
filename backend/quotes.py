"""GST-ready quotations and the proforma invoice made from them. Neither is a tax invoice, and both say so.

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

# advance: % to confirm the order. days: credit on the rest, counted from the last dispatch; 0 means it is due before dispatch.
TERMS: dict[str, dict[str, Any]] = {
    "ADVANCE_100": {"label": "Full payment in advance", "advance": 100, "days": 0},
    "ADVANCE_50": {"label": "50% advance, 50% before dispatch", "advance": 50, "days": 0},
    "ADVANCE_30": {"label": "30% advance, 70% before dispatch", "advance": 30, "days": 0},
    "ADVANCE_30_NET_30": {"label": "30% advance, 70% within 30 days of dispatch", "advance": 30, "days": 30},
    "NET_30": {"label": "Full payment within 30 days of dispatch", "advance": 0, "days": 30},
}
DEFAULT_TERMS = "ADVANCE_100"


class QuoteError(ValueError):
    pass


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


def terms_list() -> list[dict[str, Any]]:
    return [{"key": k, "label": t["label"], "credit_days": t["days"]} for k, t in TERMS.items()]


def schedule(terms: str | None, total: float) -> list[dict[str, Any]]:
    """What is paid when. The parts always add up to the total."""
    t = TERMS.get(terms or "")
    if not t:
        return []
    whole = Decimal(str(total))
    first = _r(whole * t["advance"] / 100)
    parts = [("advance", "To confirm the order", first), ("rest", f"Within {t['days']} days of dispatch" if t["days"] else "Before dispatch", whole - first)]
    return [{"part": k, "when": when, "amount": float(v)} for k, when, v in parts if v > 0]


def approval_for(max_discount: float, terms: str | None) -> list[str]:
    """What a manager has to agree to before this can go out."""
    days = TERMS.get(terms or "", {}).get("days", 0)
    return ([f"{max_discount:g}% discount"] if max_discount > get_settings().discount_approval_above else []) + ([f"{days} days of credit"] if days else [])


_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen")
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _words(n: int) -> list[str]:
    if n < 20:
        return [_ONES[n]] if n else []
    if n < 100:
        return [_TENS[n // 10], *_words(n % 10)]
    for size, name in ((10_000_000, "Crore"), (100_000, "Lakh"), (1000, "Thousand"), (100, "Hundred")):
        if n >= size:
            return [*_words(n // size), name, *_words(n % size)]
    return []


def in_words(amount: float) -> str:
    """12345.6 -> Rupees Twelve Thousand Three Hundred Forty Five and Sixty Paise only"""
    d = _r(Decimal(str(amount)))
    rupees, paise = int(d), int((d % 1) * 100)
    return "Rupees " + " ".join(_words(rupees) or ["Zero"]) + (f" and {' '.join(_words(paise))} Paise" if paise else "") + " only"


def financial_year(day: datetime) -> str:
    y = day.year if day.month >= 4 else day.year - 1
    return f"{y % 100:02d}-{(y + 1) % 100:02d}"


def price_list() -> list[dict[str, Any]]:
    return [{"sku": k, "name": c["name"], "category": c["category"], "unit_price": list_price(k),
             "price_from": "thinkrobotics.com, 24 Dec 2026" if k in LIST_PRICES else "demo price"} for k, c in CATALOG.items()]


def compute(lines: list[dict[str, Any]], delivery_state: str, terms: str = DEFAULT_TERMS) -> dict[str, Any]:
    s = get_settings()
    if terms not in TERMS:
        raise QuoteError("Choose the payment terms from the list")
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
    ask = approval_for(worst, terms)
    return {"lines": out, "totals": totals, "max_discount": worst, "needs_approval": bool(ask), "approval_for": ask, "approval_above": s.discount_approval_above,
            "terms": terms, "terms_label": TERMS[terms]["label"], "schedule": schedule(terms, totals["total"])}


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
    d["approval_for"] = approval_for(d["max_discount"], d["terms"])
    d["needs_approval"] = bool(d["approval_for"]) and not d["approved_by"]
    d["approval_above"] = s.discount_approval_above
    d["terms_label"] = TERMS[d["terms"]]["label"] if d["terms"] in TERMS else None
    d["schedule"] = schedule(d["terms"], d["total"])
    d["supplier"] = {"name": s.supplier_name, "state_code": s.supplier_state, "state": state_name(s.supplier_state), "gstin": s.supplier_gstin, "address": s.supplier_address}
    d["proforma"] = {"no": d["proforma_no"], "at": d["proforma_at"], "total_words": in_words(d["total"]),
                     "bank": [x.strip() for x in s.bank_details.split("|") if x.strip()] if s.bank_details else []} if d["proforma_no"] else None
    return d


_SELECT = ("SELECT q.*, c.name AS created_by_name, a.name AS approved_by_name, o.id AS order_id, o.order_no AS order_no FROM quotes q LEFT JOIN users c ON c.id = q.created_by "
           "LEFT JOIN users a ON a.id = q.approved_by LEFT JOIN orders o ON o.quote_id = q.id ")


def load(conn: db.Conn, visible: set[int] | None = None) -> list[dict[str, Any]]:
    rows = [_row(r) for r in conn.execute(_SELECT + "ORDER BY q.id DESC").fetchall()]
    return rows if visible is None else [r for r in rows if r["account_id"] in visible]


def get(conn: db.Conn, qid: int) -> dict[str, Any] | None:
    r = conn.execute(_SELECT + "WHERE q.id = ?", (qid,)).fetchone()
    return _row(r) if r else None


def create(conn: db.Conn, acc: dict[str, Any], calc: dict[str, Any], bill: dict[str, Any], user_id: int, play: str | None, note: str | None) -> dict[str, Any]:
    n = int(conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM quotes").fetchone()["m"]) + 1
    now = datetime.now(timezone.utc)
    no = f"TR/QT/{financial_year(now)}/{n:04d}"
    conn.execute("INSERT INTO quotes(quote_no, account_id, status, play, bill_to, lines, totals, note, total, max_discount, terms, created_by, created_at, valid_until) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (no, acc["account_id"], "draft", play, json.dumps(bill, ensure_ascii=False), json.dumps(calc["lines"], ensure_ascii=False), json.dumps(calc["totals"], ensure_ascii=False), note,
                  calc["totals"]["total"], calc["max_discount"], calc["terms"], user_id, iso(), (now + timedelta(days=get_settings().quote_validity_days)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return get(conn, int(conn.execute("SELECT id FROM quotes WHERE quote_no = ?", (no,)).fetchone()["id"]))  # type: ignore[return-value]


NEXT = {"draft": {"sent", "lost"}, "sent": {"won", "lost"}, "won": set(), "lost": set()}


def move(conn: db.Conn, q: dict[str, Any], status: str) -> dict[str, Any]:
    if status not in NEXT[q["status"]]:
        raise QuoteError(f"A {q['status']} quote cannot become {status}")
    if status == "sent" and q["needs_approval"]:
        raise QuoteError(f"A manager has to approve the {' and '.join(q['approval_for'])} first")
    conn.execute("UPDATE quotes SET status = ?, sent_at = CASE WHEN ? = 'sent' THEN ? ELSE sent_at END, closed_at = CASE WHEN ? IN ('won','lost') THEN ? ELSE closed_at END WHERE id = ?",
                 (status, status, iso(), status, iso(), q["id"]))
    return get(conn, q["id"])  # type: ignore[return-value]


def issue_proforma(conn: db.Conn, q: dict[str, Any]) -> dict[str, Any]:
    """A buyer's office needs this paper to raise a purchase order or release an advance. Asking twice gives the same one."""
    if q["proforma_no"]:
        return q
    if q["status"] not in ("sent", "won"):
        raise QuoteError("Mark the quote as sent first" if q["status"] == "draft" else "This quote was lost")
    if q["status"] == "sent" and q["valid_until"] and q["valid_until"] < iso():
        raise QuoteError("This quote has expired. Make a new one so the prices are current.")
    if not q["schedule"]:
        raise QuoteError("This quote has no payment terms. Make a new one and choose them.")
    conn.execute("UPDATE quotes SET proforma_no = ?, proforma_at = ? WHERE id = ?", (q["quote_no"].replace("/QT/", "/PI/"), iso(), q["id"]))
    return get(conn, q["id"])  # type: ignore[return-value]
