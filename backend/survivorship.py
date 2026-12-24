"""Field-level survivorship: source-trust golden records with full provenance lineage."""
from __future__ import annotations

from typing import Any, Callable

from . import confidence
from .entity_resolution import normalize_name
from .gstin_utils import decode_pan_status, state_name
from .seed_data import REFERENCE_DATE

SOURCE_TRUST = {"ERP_GST_INVOICE": 5, "CRM_MASTER": 4, "SUPPORT_TICKET": 3, "WEB_RFQ": 2, "PUBLIC_EVIDENCE": 1}
# Field-level trust override: CRM is the system of record for HQ address & account vertical.
LOCATION_TRUST = {"CRM_MASTER": 5, "ERP_GST_INVOICE": 4, "SUPPORT_TICKET": 3, "WEB_RFQ": 2, "PUBLIC_EVIDENCE": 1}

FIELDS: list[tuple[str, str, Callable[[dict[str, Any]], Any], dict[str, int]]] = [
    ("legal_name", "Legal Name", lambda r: r.get("name"), SOURCE_TRUST),
    ("primary_email_domain", "Primary Email Domain", lambda r: r["_domain"], SOURCE_TRUST),
    ("phone", "Primary Phone", lambda r: r["_phone"], LOCATION_TRUST),
    ("city", "HQ City", lambda r: r.get("city"), LOCATION_TRUST),
    ("area", "HQ Hub / Area", lambda r: r.get("area"), LOCATION_TRUST),
    ("pin", "HQ PIN Code", lambda r: r.get("pin"), LOCATION_TRUST),
    ("state_code", "HQ State Code", lambda r: r.get("state_code"), LOCATION_TRUST),
    ("vertical", "Industry Vertical", lambda r: r.get("vertical"), LOCATION_TRUST),
    ("website", "Website", lambda r: r.get("website"), LOCATION_TRUST),
]


def _rank(rec: dict[str, Any], trust: dict[str, int]) -> tuple[int, str, str]:
    return (trust.get(rec["source"], 0), rec.get("event_date") or "", rec["record_id"])


def build_golden(records: list[dict[str, Any]], features: dict[str, dict[str, Any]]) -> dict[str, Any]:
    enriched = []
    for r in records:
        f = features[r["record_id"]]
        e = dict(r)
        e["_domain"] = f["domain"]
        e["_phone"] = f["phone"] if not f["phone_shared"] else None
        enriched.append(e)

    lineage: dict[str, dict[str, Any]] = {}
    golden: dict[str, Any] = {}
    for key, label, getter, trust in FIELDS:
        cands = [(e, getter(e)) for e in enriched if getter(e)]
        if not cands:
            golden[key] = None
            continue
        cands.sort(key=lambda x: _rank(x[0], trust), reverse=True)
        win, val = cands[0]
        golden[key] = val
        lineage[key] = {
            "field": key, "label": label, "golden_value": val, "winning_source": win["source"],
            "source_record_id": win["record_id"], "updated_at": win.get("event_date"),
            "trust_rank": trust.get(win["source"], 0),
            "rule": "Field trust (CRM system-of-record for HQ/vertical) then recency" if trust is LOCATION_TRUST
                    else "Source trust ERP>CRM>SUPPORT>RFQ>PUBLIC then recency",
            "competing_values": [
                {"value": v, "source": e["source"], "record_id": e["record_id"], "updated_at": e.get("event_date"),
                 "trust_rank": trust.get(e["source"], 0)}
                for e, v in cands[1:]
            ],
        }
        norm = lambda x: str(x).strip().lower()  # noqa: E731
        agree = sum(1 for _, v in cands if norm(v) == norm(val))
        lineage[key]["conflict"] = agree < len(cands)
        lineage[key]["distinct_values"] = len({norm(v) for _, v in cands})
        # Agreement between independent systems raises confidence; contradiction and age lower it.
        lineage[key].update(confidence.fact(key, val, [{"value": v, "source": e["source"], "observed": e.get("event_date")}
                                                       for e, v in cands], REFERENCE_DATE))

    # display name: the non-uppercase spelling that normalizes to the golden legal name
    legal = golden.get("legal_name") or (records[0].get("name") if records else "")
    target = normalize_name(legal)
    display = None
    for e in sorted(enriched, key=lambda x: _rank(x, SOURCE_TRUST), reverse=True):
        n = e.get("name") or ""
        if normalize_name(n) == target and not n.isupper():
            display = n
            break
    if not display:
        display = " ".join(w if len(w) <= 3 and w.isupper() and w not in ("PVT",) else w.capitalize() for w in legal.split())
    golden["display_name"] = display.replace("Private Limited", "Pvt. Ltd.")

    # GSTIN branches (only checksum-valid GSTINs) and PAN
    branches: dict[str, dict[str, Any]] = {}
    pan = None
    for e in enriched:
        f = features[e["record_id"]]
        if f["gstin"]:
            pan = pan or f["pan"]
            b = branches.setdefault(f["gstin"], {
                "gstin": f["gstin"], "state_code": f["gstin"][:2], "state_name": state_name(f["gstin"][:2]),
                "pan": f["pan"], "valid": True, "city": e.get("city"), "area": e.get("area"), "pin": e.get("pin"),
                "record_ids": [],
            })
            b["record_ids"].append(e["record_id"])
    golden["pan"] = pan
    golden["entity_type"] = decode_pan_status(pan) if pan else None
    if pan:
        src = sorted(branches.values(), key=lambda b: b["record_ids"][0])[0]
        lineage["pan"] = {"field": "pan", "label": "PAN (embedded in GSTIN)", "golden_value": pan,
                          "winning_source": "ERP_GST_INVOICE", "source_record_id": src["record_ids"][0],
                          "updated_at": None, "trust_rank": 5, "rule": "Derived from checksum-valid GSTIN characters 3-12",
                          "confidence": 0.98, "level": "Confirmed", "unknown": 0.02, "agree": ["ERP_GST_INVOICE"], "disagree": [],
                          "single_source": True, "conflict": False,
                          "competing_values": []}
    hq_state = golden.get("state_code")
    golden["gstin_branches"] = sorted(branches.values(), key=lambda b: (b["state_code"] != hq_state, b["state_code"]))
    golden["state_name"] = state_name(hq_state) if hq_state else None
    golden["lineage"] = lineage
    golden["unknown_fields"] = [label for key, label, _g, _t in FIELDS if key not in lineage] + ([] if pan else ["PAN / GSTIN"])
    return golden
