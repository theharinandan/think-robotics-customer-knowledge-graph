"""The merge, step by step, on a handful of records: what the "Watch it merge" screen plays.

Nothing here is staged. The records go through the same ``Resolver`` that matches customers when Senzing is not installed,
in memory only, and every number on the screen is read back from it. Nothing is saved.
"""
from __future__ import annotations

from typing import Any

from .entity_resolution import Resolver, corp_domain, normalize_name, normalize_phone, score_pair
from .gstin_utils import gstin_check_digit, validate_gstin
from .survivorship import SOURCE_TRUST

MAX_EXTRA = 4

CLUE = {
    "EXACT_VALID_GSTIN": "Same GSTIN", "SAME_PAN_MULTI_STATE": "Same PAN inside the GSTIN", "CORPORATE_DOMAIN": "Same company e-mail domain",
    "SHARED_DOMAIN": "Same domain, but several companies use it", "SAME_PERSONAL_EMAIL": "Same e-mail address", "NAME_SIMILARITY": "Similar name",
    "DIRECT_PHONE": "Same phone number", "DIFFERENT_BUSINESS_WORD": "Different line of business in the name", "CITY_PIN_PROXIMITY": "Same city and PIN",
}


def _gstin(first14: str) -> str:
    return first14 + gstin_check_digit(first14)


def example() -> list[dict[str, Any]]:
    """One company in six systems' words, and two other companies that look like it. All invented."""
    here = {"city": "Bengaluru", "pin": "560058", "state_code": "29"}
    rows = [
        {"source": "ERP_GST_INVOICE", "what": "Placed an order", "name": "ABC Robotics Pvt Ltd", "gstin": _gstin("29AAKCA4821M1Z"), "email": "accounts@abcrobotics.in", "amount": 420000, **here},
        {"source": "CRM_MASTER", "what": "Made a website account", "name": "ABC Robotics", "email": "ravi@abcrobotics.in", "phone": "98450 11223", **here, "city": "Bangalore"},
        {"source": "WEB_RFQ", "what": "Sent an enquiry", "name": "ABC Robotics", "email": "abcrobotics@gmail.com", "phone": "+91-9845011223", "city": "Bengaluru", "state_code": "29"},
        {"source": "ERP_GST_INVOICE", "what": "Goods shipped", "name": "A.B.C. Robotics", **here},
        {"source": "ERP_GST_INVOICE", "what": "Ordered again, from Pune", "name": "ABC Robotics India", "gstin": _gstin("27AAKCA4821M1Z"), "amount": 185000, "city": "Pune", "pin": "411026", "state_code": "27"},
        {"source": "SUPPORT_TICKET", "what": "Raised a support ticket", "name": "ABC Rob.", "phone": "09845011223", **here},
        {"source": "ERP_GST_INVOICE", "what": "Another company nearby", "name": "ABC Rubber Industries", "gstin": _gstin("29AABCR7310K1Z"), "amount": 96000, **here},
        {"source": "CRM_MASTER", "what": "A company with almost the same name", "name": "New ABC Robotics", "phone": "98450 11223", **here},
    ]
    return rows


def _clean(r: dict[str, Any], f: dict[str, Any]) -> list[dict[str, str]]:
    """What changed when the record was tidied, for comparing only. The original is never altered."""
    out = []

    def row(field: str, before: Any, after: Any, note: str = "") -> None:
        if before and (note or str(before) != str(after)):
            out.append({"field": field, "before": str(before), "after": str(after or ""), "note": note})
    row("Name", r.get("name"), " ".join(normalize_name(r.get("name"))))
    row("Phone", r.get("phone"), normalize_phone(r.get("phone")) or "", "" if normalize_phone(r.get("phone")) else "Not a full number, so it is not used")
    if f["city"] and f["city"] != (r.get("city") or "").strip().lower():
        row("City", r.get("city"), f["city"].title())
    if r.get("email"):
        free = not corp_domain(r)
        row("E-mail", r["email"], f["raw_domain"] or "", "Free mailbox: its domain says nothing about the company" if free else "Company domain")
    if r.get("gstin"):
        rep = validate_gstin(r["gstin"])
        row("GSTIN", r["gstin"], rep["pan"] if rep["valid"] else "", "Valid. The PAN inside names the legal company" if rep["valid"] else "Wrong check digit, so it is not used")
    return out


def _why(rows: dict[tuple[str, str], dict[str, Any]], key: tuple[str, str], same: bool, score: float, line: float) -> tuple[str, str]:
    """(result, one sentence) for a pair, given where its records ended up."""
    p = rows.get(key)
    last = p["reasons"][-1] if p else None
    if last and last["signal"] == "DECIDED":
        text = last["detail"].split(": ", 1)[1]
        return ("joined" if p["band"] == "auto" else "apart"), text[0].upper() + text[1:] + "."
    if last and last["signal"] == "ONLY_CANDIDATE":
        return "joined", "Same name in the same state, nothing disagrees, and no other company there has this name."
    if p and p["reasons"][0]["signal"] == "CONFLICTING_VALID_PAN" or (score == 0 and not same):
        return "apart", "Their PANs differ, so by law they are two companies. No other clue can overrule that."
    if score >= line and same:
        return "joined", "The clues add up to more than the joining line."
    if same:
        return "indirect", "Too little on its own. They end up together through another record that matches both."
    return "apart", "The clues do not reach the joining line."


def run(extra: list[dict[str, Any]] | None = None, config: dict[str, float] | None = None) -> dict[str, Any]:
    rows = example() + [{"source": "WEB_RFQ", "what": "Typed in by you", "mine": True, **x} for x in (extra or [])[:MAX_EXTRA]]
    recs = [{k: r.get(k) for k in ("gstin", "email", "phone", "website", "city", "area", "pin", "state_code", "name", "source")} | {"record_id": f"R{i:02d}", "seq": i} for i, r in enumerate(rows, 1)]
    for r in recs:  # a typed GSTIN carries its own state
        if r["gstin"] and not r["state_code"] and validate_gstin(r["gstin"])["valid"]:
            r["state_code"] = r["gstin"].strip()[:2]
    engine = Resolver(config)
    engine.update(recs)
    res = engine.result()
    line = engine.cfg["auto_merge"]
    where = {rid: i for i, c in enumerate(res["clusters"]) for rid in c}
    kept = {(p["rec_a"], p["rec_b"]): p for p in res["pairs"]}

    pairs = []
    for a, b in sorted({(a, b) for a in engine.partners for b in engine.partners[a] if a < b} | set(kept)):
        score, reasons = score_pair(engine.feats[a], engine.feats[b], engine.recs[a], engine.recs[b], engine.cfg)
        result, why = _why(kept, (a, b), where[a] == where[b], score, line)
        pairs.append({"a": a, "b": b, "score": score, "result": result, "why": why,
                      "clues": [{"label": CLUE[x["signal"]], "points": x["weight"], "detail": x["detail"]} for x in reasons if x["signal"] in CLUE]})
    # the clearest pairs first, the way a person would explain it; the traps last
    order = {"joined": 0, "indirect": 1, "apart": 2}
    pairs.sort(key=lambda p: (order[p["result"]], -p["score"], p["a"], p["b"]))

    groups = []
    for c in sorted(res["clusters"], key=lambda c: (-len(c), c[0])):
        mine = [rows[int(r[1:]) - 1] for r in c]
        best = min(mine, key=lambda r: -SOURCE_TRUST.get(r["source"], 0))
        groups.append({"records": c, "name": best["name"], "total": sum(r.get("amount", 0) for r in mine),
                       "places": list(dict.fromkeys(engine.feats[r]["city"].title() for r in c if engine.feats[r]["city"])),
                       "pan": next((engine.feats[r]["pan"] for r in c if engine.feats[r]["pan"]), None),
                       "phones": sorted({engine.feats[r]["phone"] for r in c if engine.feats[r]["phone"]}),
                       "emails": [r["email"] for r in mine if r.get("email")],
                       "history": [{"record": rid, "what": r["what"], "name": r["name"], "amount": r.get("amount")} for rid, r in zip(c, mine)]})
    n = len(recs)
    return {
        "line": line, "max_extra": MAX_EXTRA,
        "records": [{"id": x["record_id"], "source": x["source"], "what": r["what"], "mine": r.get("mine", False), "name": x["name"], "email": x["email"], "phone": x["phone"], "gstin": x["gstin"],
                     "city": x["city"], "pin": x["pin"], "clean": _clean(x, engine.feats[x["record_id"]])} for x, r in zip(recs, rows)],
        "pairs": pairs, "groups": groups,
        "funnel": {"records": n, "possible": n * (n - 1) // 2, "compared": len(pairs), "joined": sum(p["result"] == "joined" for p in pairs), "customers": len(groups)},
    }
