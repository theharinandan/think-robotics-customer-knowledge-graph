"""How sure are we? Evidence combination for facts and identities.

Each source has a reliability, which fades with age. Sources that agree reinforce each other;
sources that disagree take belief away. The combination rule is Dempster-Shafer for a yes/no
question, so three numbers come out: support, contradiction, and what is simply *unknown*.

    support(v)   = 1 - product(1 - w_s)      over independent sources that say v
    belief(v)    = S (1 - C) / (1 - S C)     S = support, C = support for anything else
    unknown      = (1 - S) (1 - C) / (1 - S C)

Ten invoices from the ERP are one source, not ten: repeats inside one system never add support.
Reliabilities are stated assumptions, not measurements. Replace them once real outcomes exist.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Iterable

RELIABILITY = {"ERP_GST_INVOICE": 0.90, "CRM_MASTER": 0.75, "SUPPORT_TICKET": 0.65, "WEB_RFQ": 0.55, "PUBLIC_EVIDENCE": 0.50,
               "MANUAL_CORRECTION": 0.97}
# Days after which half of a fact's freshness is gone. People move faster than companies are renamed.
HALF_LIFE = {"legal_name": 1460, "vertical": 1460, "primary_email_domain": 1460, "website": 1095, "state_code": 1095,
             "city": 900, "area": 730, "pin": 730, "phone": 540}
FRESH_FLOOR = 0.45  # an old fact is weaker, not worthless
CONFIRMED, LIKELY, WEAK = 0.85, 0.65, 0.40


def label(p: float) -> str:
    return "Confirmed" if p >= CONFIRMED else "Likely" if p >= LIKELY else "Weak" if p >= WEAK else "Unknown"


def freshness(field: str, observed: str | None, as_of: date) -> float:
    if not observed:
        return FRESH_FLOOR
    age = max(0, (as_of - date.fromisoformat(observed[:10])).days)
    return FRESH_FLOOR + (1 - FRESH_FLOOR) * 0.5 ** (age / HALF_LIFE.get(field, 900))


def _canon(field: str, value: Any) -> str:
    from .entity_resolution import fold_name, normalize_phone
    v = str(value).strip().lower()
    if field == "legal_name":
        return " ".join(sorted(fold_name(v))) or v
    if field == "phone":
        return normalize_phone(v) or v
    if field == "website":
        return re.sub(r"^(https?://)?(www\.)?", "", v).split("/")[0]
    return v


def _noisy_or(ws: Iterable[float]) -> float:
    p = 1.0
    for w in ws:
        p *= 1 - w
    return 1 - p


def combine(support: float, against: float) -> tuple[float, float]:
    """(belief, unknown) after weighing support against contradiction."""
    k = 1 - support * against
    if k <= 1e-9:
        return 0.5, 0.0
    return support * (1 - against) / k, (1 - support) * (1 - against) / k


def fact(field: str, value: Any, observations: list[dict[str, Any]], as_of: date) -> dict[str, Any]:
    """``observations``: [{value, source, observed}]. Returns belief, label, freshness and the sources."""
    target = _canon(field, value)
    agree: dict[str, tuple[float, str | None]] = {}
    oppose: dict[str, tuple[float, str | None]] = {}
    for o in observations:
        w = RELIABILITY.get(o["source"], 0.5) * freshness(field, o.get("observed"), as_of)
        side = agree if _canon(field, o["value"]) == target else oppose
        if w > side.get(o["source"], (0.0, None))[0]:
            side[o["source"]] = (w, o.get("observed"))
    s, c = _noisy_or(w for w, _ in agree.values()), _noisy_or(w for w, _ in oppose.values())
    belief, unknown = combine(s, c)
    last = max((d for _, d in agree.values() if d), default=None)
    return {"confidence": round(belief, 2), "level": label(belief), "unknown": round(unknown, 2),
            "agree": sorted(agree), "disagree": sorted(oppose), "last_seen": last,
            "age_days": (as_of - date.fromisoformat(last[:10])).days if last else None,
            "single_source": len(agree) == 1 and not oppose}


def identity(record_ids: list[str], pairs: list[dict[str, Any]], has_tax_id: bool) -> dict[str, Any]:
    """Confidence that all records under one account really are one company.

    A chain is as strong as its weakest necessary link, so this is the smallest edge of the
    strongest spanning tree over the merge evidence. Each link carries the number the matching
    engine gave it (see ``senzing_engine.STRENGTH``). A person's approval counts 0.97.
    """
    def strength(e: dict[str, Any]) -> float:
        return 0.97 if e["status"] == "approved" else e["score"]
    n = len(record_ids)
    if n == 1:
        c = 0.9 if has_tax_id else 0.6
        return {"confidence": c, "level": label(c), "weakest": None, "links": 0,
                "why": "One record with a checksum-valid GSTIN" if has_tax_id else "One record and no tax ID: nothing has confirmed it yet"}
    parent = {r: r for r in record_ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    used: list[dict[str, Any]] = []
    for p in sorted(pairs, key=lambda e: -strength(e)):
        if p["rec_a"] not in parent or p["rec_b"] not in parent or p["status"] in ("rejected", "split") or p["band"] == "conflict":
            continue
        a, b = find(p["rec_a"]), find(p["rec_b"])
        if a != b:
            parent[a] = b
            used.append(p)
            if len(used) == n - 1:
                break
    if not used:
        return {"confidence": 0.6, "level": label(0.6), "weakest": None, "links": 0, "why": "No scored link between the records"}
    w = used[-1]
    c = round(min(0.99, strength(w)), 2)
    top = next((r for r in w["reasons"] if r["weight"]), None)
    return {"confidence": c, "level": label(c), "links": len(used),
            "weakest": {"rec_a": w["rec_a"], "rec_b": w["rec_b"], "score": w["score"], "status": w["status"],
                        "reasons": [r for r in w["reasons"] if r["weight"]]},
            "why": f"{n} records joined; the weakest link scores {c:.2f}" + (f" ({top['detail'] if top['signal'] in ('SENZING_MATCH', 'SAME_PAN_RULE') else top['signal'].replace('_', ' ').lower()})" if top else "")}
