"""Four evidence-backed B2B sales workflows: Account Briefs, Territory Queries,
Lead Discovery and Next-Need Signals. Everything is deterministic and offline."""
from __future__ import annotations

import json
import os
import re

import urllib.request
from collections import defaultdict
from datetime import date
from typing import Any

from . import database as db
from .gstin_utils import HONESTY_BADGE
from .pipeline import State
from .seed_data import CATALOG, HUBS, REFERENCE_DATE, list_price

NANO, NX, AGX = "JETSON-ORIN-NANO-SUPER", "JETSON-ORIN-NX-16", "JETSON-AGX-ORIN-64"
JETSONS = {NANO, NX, AGX}
VISION = {"ARDUCAM-STEREO-IND", "LIDAR-SS-2D3D"}
DRONE_SKUS = {"TR-0615-BLDC-4PK", "DRONE-SURVEY-KIT"}


def days_ago(d: str | None) -> int:
    if not d:
        return 10_000
    return (REFERENCE_DATE - date.fromisoformat(d[:10])).days


def inr(v: float) -> str:
    v = float(v)
    if v >= 1e7:
        return f"₹{v / 1e7:.2f} Cr"
    if v >= 1e5:
        return f"₹{v / 1e5:.2f} L"
    return f"₹{v:,.0f}"


def sku_card(sku: str) -> dict[str, Any]:
    c = CATALOG[sku]
    return {"sku": sku, "name": c["name"], "unit_price": list_price(sku), "category": c["category"]}


# ============================================================================ Workflow 4: Next-Need Signals
def _urgency(age: int) -> str:
    if age <= 30:
        return "Immediate 0-30d"
    if age <= 60:
        return "Near-Term 30-60d"
    return "Quarterly"


def account_signals(acc: dict[str, Any]) -> list[dict[str, Any]]:
    if acc["kind"] != "account":
        return []
    skus = {s["sku"]: s for s in acc["skus"]}
    out: list[dict[str, Any]] = []
    recent_triggers = [p for p in acc["public_signals"] if p["kind"] in ("Funding", "Hiring") and days_ago(p["date"]) <= 120]

    # Rule 1: Prototyping -> Production upgrade
    if NANO in skus and NX not in skus and AGX not in skus and recent_triggers:
        trig = sorted(recent_triggers, key=lambda p: days_ago(p["date"]))
        age = days_ago(trig[0]["date"])
        units = max(4, min(24, skus[NANO]["qty"]))
        value = units * list_price(NX) + list_price("SVC-PCB-STACK")
        conf = min(0.95, 0.62 + 0.3 * float(trig[0].get("confidence") or 0.7))
        out.append({
            "rule": "PROTOTYPE_TO_PRODUCTION", "title": "Prototyping-to-Production Upgrade",
            "rationale": f"Bought {skus[NANO]['qty']}× Jetson Orin Nano Super dev kits and just announced "
                         f"{' + '.join(sorted({p['kind'] for p in trig}))}. That is a typical moment to move from prototypes to production modules.",
            "trigger_evidence": skus[NANO]["evidence"][:3] + [p["ev"] for p in trig],
            "recommended": [sku_card(NX), sku_card(AGX), sku_card("SVC-PCB-STACK")],
            "est_value": round(value, 2), "urgency": _urgency(age), "confidence": round(conf, 2),
        })
    # Rule 2: Perception stack completion
    has_compute = [s for s in skus if s in JETSONS or s == "COBOT-6DOF-KIT"]
    if has_compute and not (VISION & set(skus)):
        units = max(2, min(8, sum(skus[s]["qty"] for s in has_compute)))
        value = units * (list_price("ARDUCAM-STEREO-IND") + list_price("LIDAR-SS-2D3D"))
        age = days_ago(acc["last_order_date"])
        out.append({
            "rule": "PERCEPTION_STACK", "title": "Perception Stack Completion",
            "rationale": f"Owns {', '.join(CATALOG[s]['name'].split(' (')[0] for s in has_compute)} but no stereo vision or LiDAR on record: "
                         "robots without ranging cannot navigate or pick reliably.",
            "trigger_evidence": [e for s in has_compute for e in skus[s]["evidence"][:2]],
            "recommended": [sku_card("ARDUCAM-STEREO-IND"), sku_card("LIDAR-SS-2D3D")],
            "est_value": round(value, 2), "urgency": "Near-Term 30-60d" if age <= 120 else "Quarterly",
            "confidence": 0.74 if age <= 120 else 0.63,
        })
    # Rule 3: Drone fleet scaling
    drone_invoices = [i for i in acc["invoices"] if any(l["sku"] in DRONE_SKUS for l in i["lines"])]
    if len(drone_invoices) >= 2:
        age = days_ago(drone_invoices[-1]["date"])
        value = list_price("SVC-BULK-SOURCING") + 2 * list_price("SVC-3DP-BATCH")
        out.append({
            "rule": "DRONE_FLEET_SCALING", "title": "Drone Fleet Scaling",
            "rationale": f"{len(drone_invoices)} repeat orders of brushless motor packs / survey drone kits. The fleet is scaling past hobby-volume buying.",
            "trigger_evidence": [i["ev"] for i in drone_invoices],
            "recommended": [sku_card("SVC-BULK-SOURCING"), sku_card("SVC-3DP-BATCH")],
            "est_value": round(value, 2), "urgency": "Immediate 0-30d" if age <= 45 else "Near-Term 30-60d",
            "confidence": round(min(0.9, 0.62 + 0.06 * len(drone_invoices)), 2),
        })
    # Rule 4: Lab & turnkey expansion
    grants = [p for p in acc["public_signals"] if p["kind"] in ("Grant",) or
              (acc["vertical"].startswith("STEAM") and p["kind"] == "Launch")]
    if grants:
        g = sorted(grants, key=lambda p: days_ago(p["date"]))[0]
        value = 2 * list_price("SVC-BUILDBOX") + 6 * list_price("YIHUA-938D")
        out.append({
            "rule": "LAB_TURNKEY_EXPANSION", "title": "Lab & Turnkey Expansion",
            "rationale": f"{g['kind']} announced {days_ago(g['date'])} days ago. New lab seats need turnkey kits and soldering benches.",
            "trigger_evidence": [g["ev"]] + [s["evidence"][0] for s in acc["skus"][:1]],
            "recommended": [sku_card("SVC-BUILDBOX"), sku_card("YIHUA-938D")],
            "est_value": round(value, 2), "urgency": _urgency(days_ago(g["date"])),
            "confidence": round(min(0.92, 0.6 + 0.3 * float(g.get("confidence") or 0.7)), 2),
        })
    critical = [t for t in acc["tickets"] if t["severity"] == "Critical" and t["status"] != "Resolved"]
    for i, s in enumerate(out):
        s["id"] = f"SIG-{acc['account_id']:03d}-{i + 1}"
        s["account_id"] = acc["account_id"]
        s["account_name"] = acc["name"]
        s["region"] = acc["region"]
        s["vertical"] = acc["vertical"]
        s["health"] = acc["health"]
        if critical:
            s["gate"] = "Resolve Support First"
            s["gate_evidence"] = [t["ev"] for t in critical]
            s["gate_detail"] = critical[0]["subject"]
        else:
            s["gate"] = None
            s["gate_evidence"] = []
        s["trigger_evidence"] = list(dict.fromkeys(s["trigger_evidence"]))
    return out


_URG_ORDER = {"Immediate 0-30d": 0, "Near-Term 30-60d": 1, "Quarterly": 2}


def next_need_signals(state: State) -> dict[str, Any]:
    sigs = [s for a in state.active_accounts() for s in account_signals(a)]
    sigs.sort(key=lambda s: (s["gate"] is not None, _URG_ORDER[s["urgency"]], -s["confidence"] * s["est_value"]))
    by_rule: dict[str, int] = defaultdict(int)
    for s in sigs:
        by_rule[s["title"]] += 1
    return {
        "signals": sigs,
        "summary": {
            "total": len(sigs), "pipeline_value": round(sum(s["est_value"] for s in sigs), 2),
            "immediate": sum(1 for s in sigs if s["urgency"].startswith("Immediate")),
            "gated": sum(1 for s in sigs if s["gate"]), "by_rule": dict(by_rule),
        },
    }


# ============================================================================ Workflow 1: Account Briefs
def _llm_enhance(markdown: str) -> dict[str, Any] | None:
    """Optional hook. Only runs when an API key is configured; failures fall back silently."""
    key_oa, key_g = os.environ.get("OPENAI_API_KEY"), os.environ.get("GEMINI_API_KEY")
    prompt = ("Rewrite this B2B account brief's Opening Hook into 2 crisp sentences for a sales rep. "
              "Keep every [EV-xxxx] citation.\n\n" + markdown[:6000])
    try:
        if key_oa:
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=json.dumps({"model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
                                 "messages": [{"role": "user", "content": prompt}], "max_tokens": 180}).encode(),
                headers={"Authorization": f"Bearer {key_oa}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                txt = json.loads(r.read())["choices"][0]["message"]["content"]
            return {"provider": "openai", "opening_hook": txt.strip()}
        if key_g:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={key_g}"
            req = urllib.request.Request(url, data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                txt = json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"]
            return {"provider": "gemini", "opening_hook": txt.strip()}
    except Exception:
        return None
    return None


def account_brief(state: State, account_id: int, enhance: bool = False) -> dict[str, Any] | None:
    acc = state.accounts.get(account_id)
    if not acc:
        return None
    signals = account_signals(acc)
    open_issues = [t for t in acc["tickets"] if t["status"] != "Resolved" and t["severity"] in ("High", "Critical")]
    open_rfqs = [r for r in acc["rfqs"] if r["status"] in ("Open", "Abandoned BOM")]
    quotes = [r for r in acc["rfqs"] if r["status"] == "Quoted"]
    top = acc["categories"][:3]
    last_inv = acc["invoices"][-1] if acc["invoices"] else None
    pub = acc["public_signals"][0] if acc["public_signals"] else None

    hook_parts, hook_ev = [], []
    if pub:
        hook_parts.append(f"Congratulate them on \"{pub['title']}\" ({days_ago(pub['date'])} days ago).")
        hook_ev.append(pub["ev"])
    if last_inv:
        names = ", ".join(l["name"].split(" (")[0] for l in last_inv["lines"][:2])
        hook_parts.append(f"Ask how the last order is working out: {names} ({inr(last_inv['amount'])}, {last_inv['date']}).")
        hook_ev.append(last_inv["ev"])
    if not hook_parts:
        hook_parts.append(f"Introduce what Think Robotics supplies for {acc['vertical']} teams.")
    opening = {"text": " ".join(hook_parts), "evidence": hook_ev}

    questions = []
    if any(s["sku"] in JETSONS for s in acc["skus"]):
        ev = [e for s in acc["skus"] if s["sku"] in JETSONS for e in s["evidence"][:1]]
        questions.append({"text": "Which JetPack / Isaac ROS version is your fleet standardised on, and are you planning a move to Orin NX or AGX production modules?", "evidence": ev})
    if any(s["sku"] == "COBOT-6DOF-KIT" for s in acc["skus"]):
        questions.append({"text": "What payload and cycle-time targets do the cobot cells need to hit next quarter?", "evidence": [s["evidence"][0] for s in acc["skus"] if s["sku"] == "COBOT-6DOF-KIT"]})
    if any(s["sku"] in DRONE_SKUS for s in acc["skus"]):
        questions.append({"text": "How many airframes are you building per month, and where are motors/frames sourced today?", "evidence": [s["evidence"][0] for s in acc["skus"] if s["sku"] in DRONE_SKUS]})
    if len(acc["gstin_branches"]) > 1:
        questions.append({"text": f"Does procurement for the {', '.join(b['state_name'] for b in acc['gstin_branches'][1:])} branch(es) run centrally from {acc['gstin_branches'][0]['state_name']}?",
                          "evidence": [f"EV-{state.records[b['record_ids'][0]]['seq']:04d}" for b in acc["gstin_branches"]]})
    if open_rfqs:
        questions.append({"text": f"RFQ {open_rfqs[0]['rfq_no']} is still {open_rfqs[0]['status'].lower()}. What is holding the decision?", "evidence": [open_rfqs[0]["ev"]]})
    for q in questions:
        q["evidence"] = list(dict.fromkeys(q["evidence"]))
    if not questions:
        questions.append({"text": f"What does the 2027 roadmap for your {acc['vertical']} programme look like?", "evidence": [acc["lineage"].get("vertical", {}).get("source_record_id", acc["record_ids"][0])]})

    risks = []
    for t in open_issues:
        risks.append({"text": f"Unresolved {t['severity']} ticket {t['ticket_no']}: {t['subject']}. Get a resolution ETA from support before any upsell.", "evidence": [t["ev"]]})
    for i in acc["invoices"]:
        if i["payment_status"] == "Overdue":
            risks.append({"text": f"Invoice {i['invoice_no']} ({inr(i['amount'])}) is overdue. Align with finance before quoting new credit terms.", "evidence": [i["ev"]]})
    if days_ago(acc["last_order_date"]) > 180 and acc["invoices"]:
        risks.append({"text": f"No order since {acc['last_order_date']}. Check who owns the budget now.", "evidence": [acc["invoices"][-1]["ev"]]})
    if not risks:
        risks.append({"text": "No open friction: no High/Critical tickets and no overdue invoices.", "evidence": [t["ev"] for t in acc["tickets"][:1]]})

    cross = [{"text": f"{s['title']}: {', '.join(r['name'] for r in s['recommended'])} (~{inr(s['est_value'])}, {s['urgency']})"
                      + (". Hold this until support is resolved" if s["gate"] else ""),
              "evidence": s["trigger_evidence"][:4]} for s in signals]
    if not cross and acc["kind"] == "account":
        cross.append({"text": "No clear next product yet. Check in each quarter about their plans.", "evidence": []})

    prep = {"opening_hook": opening, "discovery_questions": questions, "risk_mitigation": risks, "cross_sell": cross}
    md = brief_markdown(acc, prep, signals)
    llm = _llm_enhance(md) if enhance else None
    evidence_ids = sorted({e for sec in (questions + risks + cross + [opening]) for e in sec["evidence"]}
                          | {i["ev"] for i in acc["invoices"]} | {t["ev"] for t in acc["tickets"]}
                          | {p["ev"] for p in acc["public_signals"]} | {r["ev"] for r in acc["rfqs"]})
    return {
        "account": {k: acc[k] for k in ("account_id", "kind", "name", "legal_name", "pan", "entity_type", "vertical", "city", "area",
                                        "state_code", "state_name", "pin", "region", "domain", "phone", "health", "health_factors",
                                        "lifetime_revenue", "last_order_date", "open_rfq_value", "source_counts", "record_ids", "promoted")},
        "gstin_branches": acc["gstin_branches"], "gstin_badge": HONESTY_BADGE,
        "quarterly_spend": acc["quarterly_spend"], "categories": acc["categories"], "skus": acc["skus"][:8],
        "invoices": list(reversed(acc["invoices"])), "open_rfqs": open_rfqs, "active_quotes": quotes,
        "support_alerts": open_issues, "tickets": acc["tickets"], "contacts": acc["contacts"],
        "public_momentum": acc["public_signals"], "signals": signals, "meeting_prep": prep,
        "lineage": acc["lineage"], "markdown": md, "evidence_ids": evidence_ids,
        "llm": {"available": bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY")), "result": llm},
        "top_categories": top,
    }


def brief_markdown(acc: dict[str, Any], prep: dict[str, Any], signals: list[dict[str, Any]]) -> str:
    def cite(evs: list[str]) -> str:
        return " " + " ".join(f"[{e}]" for e in evs) if evs else ""
    lines = [f"# Account Brief — {acc['name']}", "",
             f"- **PAN / Entity:** {acc.get('pan') or 'n/a'} ({acc.get('entity_type') or 'n/a'})",
             f"- **GSTIN branches:** " + (", ".join(f"{b['gstin']} ({b['state_name']})" for b in acc["gstin_branches"]) or "none verified"),
             f"- **Vertical / Hub:** {acc['vertical']} · {acc.get('area')}, {acc.get('city')} {acc.get('pin')}",
             f"- **Lifetime revenue:** {inr(acc['lifetime_revenue'])} · **Health:** {acc['health']}/100",
             f"- _{HONESTY_BADGE}_", "", "## Opening Hook", prep["opening_hook"]["text"] + cite(prep["opening_hook"]["evidence"]), "",
             "## Technical Discovery Questions"]
    lines += [f"{i + 1}. {q['text']}{cite(q['evidence'])}" for i, q in enumerate(prep["discovery_questions"])]
    lines += ["", "## Risk Mitigation"] + [f"- {r['text']}{cite(r['evidence'])}" for r in prep["risk_mitigation"]]
    lines += ["", "## Cross-Sell Pitch"] + [f"- {c['text']}{cite(c['evidence'])}" for c in prep["cross_sell"]]
    lines += ["", "_Synthetic demo data — CODERED '26 · Think Robotics PS-01_"]
    return "\n".join(lines)


# ============================================================================ Workflow 2: Territory Queries
GEO_TERMS: list[tuple[str, dict[str, str]]] = [
    ("electronics city", {"kind": "pin", "value": "560100", "label": "Electronics City 560100"}),
    ("bhosari", {"kind": "pin", "value": "411026", "label": "Bhosari MIDC 411026"}),
    ("peenya", {"kind": "pin", "value": "560058", "label": "Peenya 560058"}),
    ("whitefield", {"kind": "pin", "value": "560066", "label": "Whitefield 560066"}),
    ("hitec city", {"kind": "pin", "value": "500081", "label": "HITEC City 500081"}),
    ("guindy", {"kind": "pin", "value": "600032", "label": "Guindy 600032"}),
    ("tamil nadu", {"kind": "state", "value": "33", "label": "Tamil Nadu (33)"}),
    ("uttar pradesh", {"kind": "state", "value": "09", "label": "Uttar Pradesh (09)"}),
    ("delhi ncr", {"kind": "region", "value": "NCR", "label": "NCR"}),
    ("karnataka", {"kind": "state", "value": "29", "label": "Karnataka (29)"}),
    ("maharashtra", {"kind": "state", "value": "27", "label": "Maharashtra (27)"}),
    ("telangana", {"kind": "state", "value": "36", "label": "Telangana (36)"}),
    ("haryana", {"kind": "state", "value": "06", "label": "Haryana (06)"}),
    ("bengaluru", {"kind": "region", "value": "Bengaluru", "label": "Bengaluru"}),
    ("bangalore", {"kind": "region", "value": "Bengaluru", "label": "Bengaluru"}),
    ("pune", {"kind": "region", "value": "Pune", "label": "Pune"}),
    ("hyderabad", {"kind": "region", "value": "Hyderabad", "label": "Hyderabad"}),
    ("chennai", {"kind": "region", "value": "Chennai", "label": "Chennai"}),
    ("gurugram", {"kind": "city", "value": "Gurugram", "label": "Gurugram"}),
    ("gurgaon", {"kind": "city", "value": "Gurugram", "label": "Gurugram"}),
    ("noida", {"kind": "city", "value": "Noida", "label": "Noida"}),
    ("delhi", {"kind": "state", "value": "07", "label": "Delhi (07)"}),
    ("ncr", {"kind": "region", "value": "NCR", "label": "NCR"}),
]
PRODUCT_TERMS: list[tuple[str, str, list[str]]] = [
    ("orin nano", "Jetson Orin Nano", [NANO]), ("orin-nx", "Jetson Orin NX", [NX]), ("orin nx", "Jetson Orin NX", [NX]),
    ("agx", "Jetson AGX Orin", [AGX]), ("jetson", "NVIDIA Jetson", sorted(JETSONS)), ("nvidia", "NVIDIA Jetson", sorted(JETSONS)),
    ("sima", "SiMa DevKit", ["SIMA-DEVKIT-3"]), ("lidar", "LiDAR", ["LIDAR-SS-2D3D"]),
    ("stereo camera", "Stereo Camera", ["ARDUCAM-STEREO-IND"]), ("arducam", "Stereo Camera", ["ARDUCAM-STEREO-IND"]),
    ("camera", "Stereo Camera", ["ARDUCAM-STEREO-IND"]), ("6-dof", "Cobot Arm", ["COBOT-6DOF-KIT"]),
    ("robotic arm", "Cobot Arm", ["COBOT-6DOF-KIT"]), ("cobot", "Cobot Arm", ["COBOT-6DOF-KIT"]),
    ("drone", "Drone Kits & Motors", sorted(DRONE_SKUS)), ("brushless", "Brushless Motors", ["TR-0615-BLDC-4PK"]),
    ("motor", "Brushless Motors", ["TR-0615-BLDC-4PK"]), ("pcb stack", "PCB Stack Service", ["SVC-PCB-STACK"]),
    ("pcb", "PCB Stack Service", ["SVC-PCB-STACK"]), ("3d print", "3D Printing", ["SVC-3DP-BATCH"]),
    ("esp32-s3", "ESP32-S3", ["ESP32-S3-AI-MIC"]), ("esp32", "ESP32-S3", ["ESP32-S3-AI-MIC"]),
    ("raspberry", "Raspberry Pi 5", ["RPI5-8G-IND"]), ("rpi", "Raspberry Pi 5", ["RPI5-8G-IND"]),
    ("soldering", "Soldering Station", ["YIHUA-938D"]), ("yihua", "Soldering Station", ["YIHUA-938D"]),
    ("build box", "Build Box Turnkey", ["SVC-BUILDBOX"]), ("turnkey", "Build Box Turnkey", ["SVC-BUILDBOX"]),
    ("bulk sourcing", "Bulk Sourcing", ["SVC-BULK-SOURCING"]), ("sourcing", "Bulk Sourcing", ["SVC-BULK-SOURCING"]),
    ("lcd", "Round LCD Display", ["WS-071-DUAL-EYE-LCD"]), ("display", "Round LCD Display", ["WS-071-DUAL-EYE-LCD"]),
]
VERTICAL_TERMS = [("warehouse", "Warehouse AMR"), ("amr", "Warehouse AMR"), ("agri", "Agri-Drones"),
                  ("factory", "Factory Automation"), ("automation", "Factory Automation"), ("defence", "Defense/Aerospace R&D"),
                  ("defense", "Defense/Aerospace R&D"), ("aerospace", "Defense/Aerospace R&D"),
                  ("university", "STEAM/University Robotics Labs"), ("steam", "STEAM/University Robotics Labs"),
                  ("college", "STEAM/University Robotics Labs"), ("medical", "Medical Robotics"), ("surgical", "Medical Robotics")]
TRIGGER_TERMS = [("funding", "Funding"), ("funded", "Funding"), ("raised", "Funding"), ("series a", "Funding"),
                 ("hiring", "Hiring"), ("grant", "Grant"), ("tender", "Tender"), ("launch", "Launch")]
STOP = {"accounts", "account", "buying", "buy", "buyers", "buyer", "customers", "customer", "with", "and", "or", "in", "from",
        "the", "who", "that", "have", "has", "recent", "open", "orders", "order", "spend", "spending", "spent", "no", "without",
        "of", "for", "a", "an", "any", "all", "show", "me", "list", "find", "tickets", "ticket", "support", "companies", "company",
        "labs", "lab", "plus", "&", "on", "at", "to", "is", "are", "than", "more", "less", "above", "below", "over", "under",
        "purchases", "purchased", "products", "product", "lifetime", "revenue", "value", "which", "where", "whose", "since", "last", "past", "days", "months", "complaints", "complaint", "lakh", "lakhs", "crore", "rs", "inr", "₹", "bought", "region", "hub", "hubs", "unresolved", "issues", "rma", "ltd", "pvt"}


def parse_territory_query(text: str) -> tuple[list[dict[str, Any]], str]:
    q = " " + (text or "").lower().replace("₹", " ") + " "
    facets: list[dict[str, Any]] = []
    consumed: list[tuple[int, int]] = []

    def take(m_start: int, m_end: int) -> None:
        consumed.append((m_start, m_end))

    def free(i: int, j: int) -> bool:
        return all(j <= a or i >= b for a, b in consumed)

    # spend thresholds
    for m in re.finditer(r"(?:spend|revenue|spent|lifetime|value)?\s*(>=|<=|>|<|above|over|more than|at least|below|under|less than)\s*(?:rs\.?|inr)?\s*([\d.]+)\s*(cr|crore|crores|l|lakh|lakhs|lac|k)?\b", q):
        op, num, unit = m.group(1), float(m.group(2)), (m.group(3) or "")
        mult = 1e7 if unit.startswith("cr") else 1e5 if unit in ("l", "lakh", "lakhs", "lac") else 1e3 if unit == "k" else 1
        val = num * mult
        kind = "min_spend" if op in (">", ">=", "above", "over", "more than", "at least") else "max_spend"
        facets.append({"type": kind, "value": val, "label": f"Spend {'≥' if kind == 'min_spend' else '≤'} {inr(val)}"})
        take(*m.span())
    # negated products
    for m in re.finditer(r"\b(?:no|without|never bought|not buying)\s+((?:[\w\-]+\s*){1,3})", q):
        span_txt = m.group(1)
        for term, label, skus in PRODUCT_TERMS:
            if term in span_txt:
                facets.append({"type": "exclude_product", "value": skus, "label": f"No {label} orders"})
                take(*m.span())
                break
    for term, label, skus in PRODUCT_TERMS:
        for m in re.finditer(r"(?<![\w-])" + re.escape(term) + r"s?(?![\w])", q):
            if free(*m.span()):
                if not any(f["type"] == "product" and f["label"] == label for f in facets):
                    facets.append({"type": "product", "value": skus, "label": label})
                take(*m.span())
    for term, geo in GEO_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", q):
            if free(*m.span()):
                if not any(f["type"] == "geo" and f["value"] == geo for f in facets):
                    facets.append({"type": "geo", "value": geo, "label": geo["label"]})
                take(*m.span())
    for term, vert in VERTICAL_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\w*", q):
            if free(*m.span()):
                if not any(f["type"] == "vertical" and f["value"] == vert for f in facets):
                    facets.append({"type": "vertical", "value": vert, "label": vert})
                take(*m.span())
    for term, kind in TRIGGER_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", q):
            if free(*m.span()):
                if not any(f["type"] == "trigger" and f["value"] == kind for f in facets):
                    facets.append({"type": "trigger", "value": kind, "label": f"Recent {kind} (≤120d)"})
                take(*m.span())
    # explicit PIN codes
    for m in re.finditer(r"\b([1-9]\d{5})\b", q):
        if free(*m.span()):
            geo = {"kind": "pin", "value": m.group(1), "label": f"PIN {m.group(1)}"}
            if not any(f["type"] == "geo" and f["value"] == geo for f in facets):
                facets.append({"type": "geo", "value": geo, "label": geo["label"]})
            take(*m.span())
    # purchase date window
    m = re.search(r"\b(?:in the |within the )?(?:last|past)\s+(\d{1,4})\s*(day|days|month|months|year|years)\b", q)
    if m and free(*m.span()):
        n, unit = int(m.group(1)), m.group(2)
        days = n * (365 if unit.startswith("year") else 30 if unit.startswith("month") else 1)
        facets.append({"type": "purchased_within_days", "value": days, "label": f"Purchased in last {n} {unit}"})
        take(*m.span())
    m = re.search(r"\b(?:since|after|from)\s+(20\d\d)(?:-(\d\d))?\b", q)
    if m and free(*m.span()):
        since = f"{m.group(1)}-{m.group(2) or '01'}-01"
        facets.append({"type": "purchased_since", "value": since, "label": f"Purchased since {since[:7]}"})
        take(*m.span())
    # customer status
    if re.search(r"\b(dormant|lapsed|inactive|churn\w*)\b", q):
        facets.append({"type": "status", "value": "dormant", "label": "Dormant (no order in 180d)"})
        take(*re.search(r"\b(dormant|lapsed|inactive|churn\w*)\b", q).span())
    elif re.search(r"\bactive (customers?|accounts?|buyers?)\b", q):
        facets.append({"type": "status", "value": "active", "label": "Active (ordered in 180d)"})
        take(*re.search(r"\bactive\b", q).span())
    if re.search(r"\b(no|without) (open )?(support )?(tickets?|complaints?|issues)\b", q):
        facets.append({"type": "no_open_tickets", "value": True, "label": "No open support tickets"})
        take(*re.search(r"\b(no|without) (open )?(support )?(tickets?|complaints?|issues)\b", q).span())
    elif re.search(r"open (support )?tickets?|unresolved|support issues|\brma\b|open rma|complaints?", q):
        facets.append({"type": "open_tickets", "value": True, "label": "Open support tickets"})
    residual = []
    for m in re.finditer(r"[^\s]+", q):
        if free(*m.span()):
            tok = m.group(0).strip(",.;:!?()")
            if tok and tok not in STOP and not re.fullmatch(r"[\d.]+|[<>=]+", tok):
                residual.append(tok)
    text_q = " ".join(residual)
    if text_q:
        facets.append({"type": "text", "value": text_q, "label": f"Keyword: {text_q}"})
    return facets, text_q


def _geo_match(acc: dict[str, Any], geo: dict[str, str]) -> bool:
    if geo["kind"] == "region":
        return acc["region"] == geo["value"]
    if geo["kind"] == "city":
        return (acc.get("city") or "") == geo["value"] or any(b.get("city") == geo["value"] for b in acc["gstin_branches"])
    if geo["kind"] == "pin":
        return acc.get("pin") == geo["value"] or any(b.get("pin") == geo["value"] for b in acc["gstin_branches"])
    if geo["kind"] == "state":
        return acc.get("state_code") == geo["value"] or any(b["state_code"] == geo["value"] for b in acc["gstin_branches"])
    return False


def territory_query(conn: db.Conn, state: State, query: str = "",
                    facets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if facets is None:
        facets, _ = parse_territory_query(query)
    text_terms = " ".join(str(f["value"]) for f in facets if f["type"] == "text")
    fts_q = db.sanitize_fts_query(text_terms)
    fts_ids = set(db.fts_search(conn, text_terms)) if fts_q else None
    sig_by_acc: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for s in next_need_signals(state)["signals"]:
        sig_by_acc[s["account_id"]].append(s)

    geos = [f["value"] for f in facets if f["type"] == "geo"]
    prods = {s for f in facets if f["type"] == "product" for s in f["value"]}
    excl = {s for f in facets if f["type"] == "exclude_product" for s in f["value"]}
    verts = {f["value"] for f in facets if f["type"] == "vertical"}
    trig = {f["value"] for f in facets if f["type"] == "trigger"}
    mins = [float(f["value"]) for f in facets if f["type"] == "min_spend"]
    maxs = [float(f["value"]) for f in facets if f["type"] == "max_spend"]
    need_tickets = any(f["type"] == "open_tickets" for f in facets)
    no_tickets = any(f["type"] == "no_open_tickets" for f in facets)
    within = [int(f["value"]) for f in facets if f["type"] == "purchased_within_days"]
    since = [str(f["value"]) for f in facets if f["type"] == "purchased_since"]
    statuses = {f["value"] for f in facets if f["type"] == "status"}

    rows = []
    for acc in state.active_accounts():
        bought = {s["sku"] for s in acc["skus"]}
        if geos and not any(_geo_match(acc, g) for g in geos):
            continue
        if prods and not (prods & bought):
            continue
        if excl and (excl & bought):
            continue
        if verts and acc["vertical"] not in verts:
            continue
        if trig and not any(p["kind"] in trig and days_ago(p["date"]) <= 120 for p in acc["public_signals"]):
            continue
        if mins and acc["lifetime_revenue"] < max(mins):
            continue
        if maxs and acc["lifetime_revenue"] > min(maxs):
            continue
        open_t = [t for t in acc["tickets"] if t["status"] != "Resolved"]
        if need_tickets and not open_t:
            continue
        if no_tickets and open_t:
            continue
        if within and days_ago(acc["last_order_date"]) > min(within):
            continue
        if since and not any(i["date"] >= max(since) for i in acc["invoices"]):
            continue
        if "dormant" in statuses and days_ago(acc["last_order_date"]) <= 180:
            continue
        if "active" in statuses and days_ago(acc["last_order_date"]) > 180:
            continue
        if fts_ids is not None and acc["account_id"] not in fts_ids:
            continue
        sigs = sig_by_acc.get(acc["account_id"], [])
        evidence = ([s["evidence"][0] for s in acc["skus"] if not prods or s["sku"] in prods][:3]
                    + [t["ev"] for t in open_t][:2] + [p["ev"] for p in acc["public_signals"]][:2])
        rows.append({
            "account_id": acc["account_id"], "name": acc["name"], "region": acc["region"], "city": acc["city"],
            "area": acc["area"], "pin": acc["pin"], "state_code": acc["state_code"], "vertical": acc["vertical"],
            "revenue": acc["lifetime_revenue"], "last_order": acc["last_order_date"], "health": acc["health"],
            "open_tickets": len(open_t), "signals": len(sigs), "branches": len(acc["gstin_branches"]),
            "top_categories": [c["category"] for c in acc["categories"][:2]],
            "open_pipeline": round(acc["open_rfq_value"] + sum(s["est_value"] for s in sigs), 2),
            "evidence": evidence,
        })
    rows.sort(key=lambda r: -r["revenue"])
    hub: dict[str, dict[str, Any]] = {}
    for r in rows:
        h = hub.setdefault(r["region"], {"region": r["region"], "revenue": 0.0, "accounts": 0})
        h["revenue"] += r["revenue"]; h["accounts"] += 1
    hp = sum(1 for r in rows for s in sig_by_acc.get(r["account_id"], []) if s["urgency"].startswith("Immediate") or s["gate"])
    return {
        "query": query, "facets": facets, "fts_query": fts_q,
        "kpis": {"matching_accounts": len(rows), "total_revenue": round(sum(r["revenue"] for r in rows), 2),
                 "high_priority_signals": hp, "open_pipeline": round(sum(r["open_pipeline"] for r in rows), 2)},
        "hub_revenue": sorted(({**h, "revenue": round(h["revenue"], 2)} for h in hub.values()), key=lambda h: -h["revenue"]),
        "rows": rows,
    }


def territory_summary(conn: db.Conn, state: State) -> dict[str, Any]:
    res = territory_query(conn, state, "", [])
    return {"kpis": res["kpis"], "hub_revenue": res["hub_revenue"],
            "examples": ["Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L",
                         "Hyderabad drone or LiDAR buyers with open support tickets",
                         "NCR accounts with recent funding and no PCB Stack orders",
                         "ESP32-S3 or 6-DOF cobot buyers in Bengaluru"]}


# ============================================================================ Workflow 3: Lead Discovery
KIND_WEIGHT = {"Funding": 1.0, "Enquiry": 0.95, "Tender": 0.9, "Grant": 0.85, "Hiring": 0.8, "Launch": 0.7, "List": 0.3}
KEYWORD_FIT = ["jetson", "orin", "lidar", "ros2", "isaac", "drone", "cobot", "6-dof", "edge-ai", "edge ai", "stereo", "perception",
               "soldering", "brushless", "embedded vision", "tensorrt", "deepstream"]


def _recency(age: int) -> float:
    return 1.0 if age <= 30 else 0.8 if age <= 60 else 0.6 if age <= 90 else 0.4


def _budget_from_text(txt: str) -> tuple[float, str]:
    m = re.search(r"₹\s*([\d.]+)\s*cr", txt.lower())
    if m:
        cr = float(m.group(1))
        return min(20.0, 8 + cr * 0.3), f"Disclosed raise of ₹{m.group(1)} Cr"
    return 0.0, ""


def discover_leads(state: State) -> dict[str, Any]:
    active = state.active_accounts()
    by_vert: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in active:
        by_vert[a["vertical"]].append(a)
    max_vert_rev = max((sum(x["lifetime_revenue"] for x in v) / len(v) for v in by_vert.values()), default=1.0)
    leads: list[dict[str, Any]] = []

    for p in state.accounts.values():
        if p["kind"] != "prospect":
            continue
        text = " ".join(f"{s['title']} {s['excerpt']}" for s in p["public_signals"]).lower()
        peers = by_vert.get(p["vertical"], [])
        avg = sum(x["lifetime_revenue"] for x in peers) / len(peers) if peers else 0
        kw = [k for k in KEYWORD_FIT if k in text]
        fit = min(30.0, 12 * (avg / max_vert_rev if max_vert_rev else 0) + 6 + 4 * len(kw))
        best = max(p["public_signals"], key=lambda s: KIND_WEIGHT.get(s["kind"], 0.5) * float(s["confidence"] or 0.6) * _recency(days_ago(s["date"])))
        trig = min(30.0, 30 * KIND_WEIGHT.get(best["kind"], 0.5) * float(best["confidence"] or 0.6) * _recency(days_ago(best["date"]))
                   + 3 * (len(p["public_signals"]) - 1))
        same_area = [a for a in active if p.get("pin") and a.get("pin") == p["pin"]]
        same_region = [a for a in active if p["region"] != "Other" and a["region"] == p["region"]]
        hub = min(20.0, 6 * len(same_area) + 1.0 * len(same_region))
        b_txt, b_note = _budget_from_text(text)
        budget = b_txt or {"Funding": 14, "Tender": 15, "Grant": 12, "Hiring": 10, "Launch": 9, "Enquiry": 12}.get(best["kind"], 6)
        if not b_note:
            b_note = {"List": "Budget not known", "Enquiry": "They asked for this, budget not known"}.get(best["kind"], f"{best['kind']} news usually means there is a budget")
        look = sorted([a for a in same_region if a["vertical"] == p["vertical"]] or peers, key=lambda a: -a["lifetime_revenue"])[:3]
        bundle_counts: dict[str, float] = defaultdict(float)
        for a in look:
            for s in a["skus"][:4]:
                bundle_counts[s["sku"]] += s["amount"]
        asked = [s for s, c in CATALOG.items() if any(e["kind"] == "Enquiry" and c["name"] in e["title"] for e in p["public_signals"])]
        bundle = [sku_card(s) for s in asked or [s for s, _ in sorted(bundle_counts.items(), key=lambda x: -x[1])[:3]]]
        reasoning = []
        if same_area:
            reasoning.append(f"{len(same_area)} {'customer' if len(same_area) == 1 else 'customers'} in the same PIN {p['pin']}: " + ", ".join(a["name"] for a in same_area[:3]).rstrip(".") + ".")
        if look:
            reasoning.append(f"Most like {look[0]['name']} ({look[0]['vertical']}), who bought {inr(look[0]['lifetime_revenue'])} so far"
                             + (f", mostly {look[0]['categories'][0]['category']}." if look[0]["categories"] else "."))
        if kw:
            reasoning.append("The text mentions " + ", ".join(kw[:5]) + ", which fits our products.")
        score = round(fit + trig + hub + budget)
        leads.append({
            "lead_id": f"LEAD-P-{p['account_id']}", "type": "New company", "account_id": p["account_id"],
            "name": p["name"], "vertical": p["vertical"], "region": p["region"], "city": p["city"], "area": p["area"], "pin": p["pin"],
            "domain": p["domain"], "score": score,
            "breakdown": [
                {"factor": "Fits what we sell", "score": round(fit, 1), "max": 30},
                {"factor": "Strong and recent reason", "score": round(trig, 1), "max": 30},
                {"factor": "Customers nearby", "score": round(hub, 1), "max": 20},
                {"factor": "Likely budget", "score": round(budget, 1), "max": 20},
            ],
            "budget_note": b_note, "reasoning": reasoning, "recommended_bundle": bundle,
            "lookalikes": [{"account_id": a["account_id"], "name": a["name"]} for a in look],
            "evidence": [s["ev"] for s in p["public_signals"]], "triggers": p["public_signals"],
            "est_value": round(sum(b["unit_price"] * (4 if b["unit_price"] < 100000 else 1) for b in bundle), 2),
            "promotable": True,
        })

    # Expansion whitespace: categories that region+vertical peers adopt but this account has not
    peer_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for a in active:
        peer_groups[(a["region"], a["vertical"])].append(a)
    ws = []
    for a in active:
        mine = {c["category"] for c in a["categories"]}
        peers = [x for x in by_vert[a["vertical"]] if x["account_id"] != a["account_id"]]
        if len(peers) < 2:
            continue
        adopt: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for x in peers:
            for c in x["categories"]:
                adopt[c["category"]].append(x)
        for cat, users in adopt.items():
            share = len(users) / len(peers)
            if cat in mine or share < 0.5:
                continue
            branch_gap = [b for b in a["gstin_branches"][1:]]
            fit = round(min(30.0, 30 * share), 1)
            recent = [p for p in a["public_signals"] if days_ago(p["date"]) <= 120]
            trig = round(min(30.0, 12 + 18 * max((_recency(days_ago(p["date"])) * float(p["confidence"] or 0.6) for p in recent), default=0)), 1)
            corridor = [x for x in peer_groups[(a["region"], a["vertical"])] if x["account_id"] != a["account_id"]]
            hub = round(min(20.0, 8 + 4 * len([u for u in users if u["region"] == a["region"]]) + 2 * len(branch_gap)), 1)
            budget = round(min(20.0, a["lifetime_revenue"] / 150000), 1)
            sku = next((s for s, c in CATALOG.items() if c["category"] == cat and any(s in [k["sku"] for k in u["skus"]] for u in users)), None)
            if not sku:
                continue
            top_users = sorted(users, key=lambda u: -u["lifetime_revenue"])[:3]
            reasoning = [f"{len(users)} of {len(peers)} other {a['vertical']} customers buy {cat}. {a['name']} never has.",
                         "They include " + ", ".join(u["name"] for u in top_users).rstrip(".") + "."]
            if corridor:
                reasoning.append(f"{len(corridor)} of the same kind in {a['region']}.")
            if branch_gap:
                reasoning.append("They also have GSTIN branches in " + ", ".join(b["state_name"] for b in branch_gap) + ".")
            ev = [s["evidence"][0] for s in a["skus"][:2]] + [p["ev"] for p in recent[:1]]
            ev += [next(s["evidence"][0] for s in u["skus"] if CATALOG[s["sku"]]["category"] == cat) for u in top_users[:2]]
            ws.append({
                "lead_id": f"LEAD-W-{a['account_id']}-{re.sub(r'[^A-Z]', '', cat.upper())[:6]}", "type": "Could buy more",
                "account_id": a["account_id"], "name": a["name"], "vertical": a["vertical"], "region": a["region"],
                "city": a["city"], "area": a["area"], "pin": a["pin"], "domain": a["domain"],
                "score": round(fit + trig + hub + budget), "category": cat,
                "breakdown": [
                    {"factor": "Fits what we sell", "score": fit, "max": 30},
                    {"factor": "Strong and recent reason", "score": trig, "max": 30},
                    {"factor": "Customers nearby", "score": hub, "max": 20},
                    {"factor": "Likely budget", "score": budget, "max": 20},
                ],
                "budget_note": f"Has bought {inr(a['lifetime_revenue'])} so far", "reasoning": reasoning,
                "recommended_bundle": [sku_card(sku)], "lookalikes": [{"account_id": u["account_id"], "name": u["name"]} for u in top_users],
                "evidence": list(dict.fromkeys(ev)), "triggers": recent, "est_value": round(list_price(sku) * (3 if list_price(sku) < 100000 else 1), 2),
                "promotable": False,
            })
    ws.sort(key=lambda l: -l["score"])
    seen: set[int] = set()
    ws_top = []
    for l in ws:
        if l["account_id"] in seen:
            continue
        seen.add(l["account_id"])
        ws_top.append(l)
        if len(ws_top) >= 12:
            break
    leads.sort(key=lambda l: -l["score"])
    return {"prospects": leads, "whitespace": ws_top,
            "summary": {"net_new": len(leads), "whitespace": len(ws_top),
                        "est_value": round(sum(l["est_value"] for l in leads + ws_top), 2)}}


def find_lead(state: State, lead_id: str) -> dict[str, Any] | None:
    data = discover_leads(state)
    return next((l for l in data["prospects"] + data["whitespace"] if l["lead_id"] == lead_id), None)


def outreach_brief(state: State, lead_id: str) -> dict[str, Any] | None:
    lead = find_lead(state, lead_id)
    if not lead:
        return None
    trig = lead["triggers"][0] if lead["triggers"] else None
    bundle = ", ".join(b["name"] for b in lead["recommended_bundle"])
    news = trig if trig and trig["kind"] not in ("List", "Enquiry") else None
    subject = (f"{lead['name']}: congratulations on the {news['kind'].lower()}" if news else f"{lead['name']}: {lead.get('category') or 'robotics and edge AI hardware'} for your team")
    lines = [f"**Subject:** {subject}", "", f"Hi {lead['name'].split(' ')[0]} team,", ""]
    if news:
        lines.append(f"Saw \"{news['title']}\" ({news['date']}). Congratulations.")
    # The reasons stay with us: they name other customers and what they spend.
    lines += ["", f"Teams like yours typically pair this stage with **{bundle}**. Think Robotics can supply the hardware along with PCB, "
              f"3D-printing and Build Box services, so you deal with one supplier. A pilot bundle would be about "
              f"{inr(lead['est_value'])}; we will confirm stock and the delivery date for {lead.get('area') or lead.get('city')} in the quote.", "",
              "Open to a 20-minute technical call this week?", "", "Think Robotics", "",
              "Evidence: " + " ".join(f"[{e}]" for e in lead["evidence"])]
    return {"lead_id": lead_id, "subject": subject, "markdown": "\n".join(lines), "evidence": lead["evidence"]}


# ============================================================================ Command center
def dashboard(conn: db.Conn, state: State) -> dict[str, Any]:
    active = state.active_accounts()
    sig = next_need_signals(state)
    m = state.metrics
    hub: dict[str, dict[str, Any]] = {}
    for a in active:
        h = hub.setdefault(a["region"], {"region": a["region"], "revenue": 0.0, "accounts": 0})
        h["revenue"] += a["lifetime_revenue"]; h["accounts"] += 1
    top = max(active, key=lambda a: a["lifetime_revenue"]) if active else None
    multi = sorted([a for a in active if len(a["gstin_branches"]) > 1], key=lambda a: -len(a["gstin_branches"]))
    vert: dict[str, float] = defaultdict(float)
    for a in active:
        vert[a["vertical"]] += a["lifetime_revenue"]
    return {
        "kpis": {
            "accounts": len(active), "prospects": sum(1 for a in state.accounts.values() if a["kind"] == "prospect"),
            "lifetime_revenue": round(sum(a["lifetime_revenue"] for a in active), 2),
            "open_pipeline": round(sig["summary"]["pipeline_value"] + sum(a["open_rfq_value"] for a in active), 2),
            "raw_records": m.get("raw_records"), "gstin_branches": sum(len(a["gstin_branches"]) for a in active),
            "open_critical": sum(a["open_critical"] for a in active), "signals": sig["summary"]["total"],
        },
        "trust": {k: m.get(k) for k in ("resolution_trust_score", "pairwise_precision", "pairwise_recall", "pairwise_f1",
                                        "cluster_purity", "over_merged_clusters", "pending_review_pairs", "flagged_invalid_gstins",
                                        "auto_merged_pairs")},
        "priority_signals": sig["signals"][:6],
        "hub_revenue": sorted(({**h, "revenue": round(h["revenue"], 2)} for h in hub.values()), key=lambda h: -h["revenue"]),
        "vertical_revenue": sorted(({"vertical": k, "revenue": round(v, 2)} for k, v in vert.items()), key=lambda x: -x["revenue"]),
        "quick_launch": {
            "top_account": {"account_id": top["account_id"], "name": top["name"]} if top else None,
            "multi_state_account": {"account_id": multi[0]["account_id"], "name": multi[0]["name"],
                                    "branches": len(multi[0]["gstin_branches"])} if multi else None,
            "territory_example": "Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L",
        },
        "status": {"accounts": len(active), "over_merges": m.get("over_merged_clusters", 0), "label": "Mod-36 Verified"},
        "hubs": [{"key": k, **v} for k, v in HUBS.items()],
    }
