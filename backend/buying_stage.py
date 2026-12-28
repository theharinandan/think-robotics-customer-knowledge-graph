"""Where is this customer in the buying journey? Inferred from dated behaviour, always with the reason,
and 'Unknown' when the evidence is too thin to say."""
from __future__ import annotations

from typing import Any

from .workflows import days_ago, inr

ORDER = ["Unknown", "Dormant", "Budget opening", "Researching", "Ready to buy", "Waiting for a price", "Deciding on our quote", "Just bought"]


def answered(rfq: dict[str, Any], quotes: list[dict[str, Any]]) -> bool:
    """A quote that left draft, was made on or after the enquiry and shares an item with it has answered it."""
    skus = {i["sku"] for i in rfq["items"]}
    return any(q["status"] != "draft" and q["created_at"][:10] >= rfq["date"] and (not skus or skus & {l["sku"] for l in q["lines"]}) for q in quotes)


def infer(acc: dict[str, Any], visits: list[dict[str, Any]], quotes: list[dict[str, Any]] = ()) -> dict[str, Any]:
    def stage(name: str, why: str, evidence: list[str], confidence: float, do: str) -> dict[str, Any]:
        return {"stage": name, "step": ORDER.index(name), "why": why, "evidence": evidence, "confidence": round(confidence, 2), "do": do}

    last = acc["invoices"][-1] if acc["invoices"] else None
    sent = [q for q in quotes if q["status"] == "sent"]
    if sent:
        q = sent[0]
        return stage("Deciding on our quote", f"Quote {q['quote_no']} for {inr(q['total'])} is with them", [], 0.9, "Ask what is holding the decision")
    rfqs = [r for r in acc["rfqs"] if not answered(r, quotes)]
    quoted = [r for r in rfqs if r["status"] == "Quoted" and days_ago(r["date"]) <= 120]
    if quoted:
        r = quoted[-1]
        return stage("Deciding on our quote", f"{r['rfq_no']} was quoted ({inr(r['est_value'])}, enquiry {days_ago(r['date'])} days ago)", [r["ev"]], 0.8,
                     "Ask what is holding the decision")
    open_ = sorted((r for r in rfqs if r["status"] in ("Open", "Abandoned BOM") and days_ago(r["date"]) <= 90), key=lambda r: r["date"])
    if open_:
        r = open_[-1]
        return stage("Waiting for a price", f"{r['rfq_no']} asked for a price {days_ago(r['date'])} days ago and has no quote", [r["ev"]], 0.85, "Send the quote today")
    won = [q for q in quotes if q["status"] == "won" and days_ago(q["created_at"][:10]) <= 21]
    if won:
        return stage("Just bought", f"Won quote {won[0]['quote_no']} for {inr(won[0]['total'])}", [], 0.9, "Check delivery and set-up before selling more")
    recent = [v for v in visits if days_ago(v["started_at"]) <= 14]
    cart = [v for v in recent if v["cart_value"]]
    if cart:
        v = cart[0]
        return stage("Ready to buy", f"Left {inr(v['cart_value'])} in the website cart {days_ago(v['started_at'])} days ago", [], v["confidence"] * 0.85, "Offer a GST quote for the cart")
    if last and days_ago(last["date"]) <= 21:
        return stage("Just bought", f"Ordered {inr(last['amount'])} {days_ago(last['date'])} days ago", [last["ev"]], 0.9, "Check delivery and set-up before selling more")
    if recent:
        v = recent[0]
        return stage("Researching", f"{len(recent)} website visit(s) in 14 days", [], v["confidence"] * 0.7, "Offer help choosing, with one datasheet")
    sig = [p for p in acc["public_signals"] if p["kind"] in ("Funding", "Grant", "Tender") and days_ago(p["date"]) <= 90]
    if sig:
        return stage("Budget opening", f"{sig[0]['kind']} news {days_ago(sig[0]['date'])} days ago", [sig[0]["ev"]], 0.55, "Ask what the new money is for")
    if last and days_ago(last["date"]) > 180:
        return stage("Dormant", f"Last order was {days_ago(last['date'])} days ago", [last["ev"]], 0.75, "Find out if the project ended or moved to another supplier")
    return stage("Unknown", "No enquiry, quote, website visit or news recent enough to tell", [], 0.0, "Ask directly: what are you building next?")
