"""Four evidence-backed B2B sales workflows: Account Briefs, Territory Queries,
Lead Discovery and Next-Need Signals. Everything is deterministic and offline."""
from __future__ import annotations

import json
import os
import re
import statistics

import urllib.request
from collections import defaultdict
from datetime import date
from typing import Any

from . import database as db
from . import places
from .entity_resolution import CITY_ALIASES
from .gstin_utils import HONESTY_BADGE
from .knowledge import KnowledgeGraph
from .pipeline import State
from .dataset import CATALOG, INDUSTRIES, is_sample, list_price, on_change, today
from .seed_data import HUBS

NANO, NX, AGX = "JETSON-ORIN-NANO-SUPER", "JETSON-ORIN-NX-16", "JETSON-AGX-ORIN-64"
JETSONS = {NANO, NX, AGX}
VISION = {"ARDUCAM-STEREO-IND", "LIDAR-SS-2D3D"}
DRONE_SKUS = {"TR-0615-BLDC-4PK", "DRONE-SURVEY-KIT"}


def days_ago(d: str | None) -> int:
    if not d:
        return 10_000
    return (today() - date.fromisoformat(d[:10])).days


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


def _peer_pattern(acc: dict[str, Any], kg: KnowledgeGraph, already: set[str]) -> dict[str, Any] | None:
    """What most similar customers buy and this one does not. Similar: same industry and at least one product in common."""
    mine = {s["sku"]: s for s in acc["skus"]}
    peers = kg.similar(acc["account_id"], acc["vertical"], mine)
    if len(peers) < MIN_PEERS:
        return None
    best = None
    for sku in CATALOG:
        if sku in mine or sku in already:
            continue
        users = peers & kg.buyers([sku])
        share = len(users) / len(peers)
        usual = len(kg.buyers([sku]) & kg.ids()) / len(kg.ids())
        if len(users) >= MIN_PEERS and share >= PEER_SHARE and share >= PEER_LIFT * usual and (best is None or (share, share / usual) > best[0]):
            best = ((share, share / usual), sku, users, usual)
    if not best:
        return None
    (share, _), sku, ids, usual = best
    users = sorted(kg.accounts(only=ids), key=lambda a: (-a["lifetime_revenue"], a["account_id"]))
    shared = next(s for s in mine if any(s == k["sku"] for u in users for k in u["skus"]))
    bought = [next(k for k in u["skus"] if k["sku"] == sku) for u in users]

    def first(a: dict[str, Any], what: set[str]) -> str:
        return min(i["date"] for i in a["invoices"] if any(l["sku"] in what for l in i["lines"]))
    later = sum(1 for u in users if first(u, {sku}) > first(u, set(mine)))
    units = max(1, round(statistics.median(b["qty"] / b["orders"] for b in bought)))
    age = days_ago(acc["last_order_date"])
    return {
        "rule": "PEER_PATTERN", "title": "Similar Customers Buy This",
        "rationale": f"{len(users)} of {len(peers)} similar {acc['vertical']} customers (same industry, at least one product in common) also buy "
                     f"{CATALOG[sku]['name'].split(' (')[0]}, against {usual:.0%} of all customers. They have not."
                     + (f" {later} of the {len(users)} bought it after a product they share." if later else ""),
        "trigger_evidence": mine[shared]["evidence"][:1] + [b["evidence"][0] for b in bought[:4]],
        "peers": [{"account_id": u["account_id"], "name": u["name"]} for u in users[:4]],
        "recommended": [sku_card(sku)], "est_value": round(units * list_price(sku), 2),
        "urgency": "Near-Term 30-60d" if age <= 60 else "Quarterly", "confidence": round(min(0.8, 0.35 + 0.35 * share + 0.02 * len(users)), 2),
    }


def _external_demand(acc: dict[str, Any], already: set[str]) -> dict[str, Any] | None:
    """A tender or an import record that names something we supply."""
    news = sorted((p for p in acc["public_signals"] if p["kind"] in ("Tender", "Import") and days_ago(p["date"]) <= 120), key=lambda p: days_ago(p["date"]))
    for p in news:
        text = f"{p['title']} {p['excerpt'] or ''}".lower()
        skus = list(dict.fromkeys(s[0] for term, _, s in PRODUCT_TERMS if s[0] not in already and re.search(r"(?<![\w-])" + re.escape(term) + r"s?(?![\w])", text)))[:1 if p["kind"] == "Import" else 3]
        if not skus:
            continue
        n = max(0, days_ago(p["date"]))
        why = (f"\"{p['title']}\" ({n} days ago). The tender names products we supply, so they need prices before they bid or deliver." if p["kind"] == "Tender" else
               f"\"{p['title']}\" ({n} days ago). They buy this from abroad today. We can quote the same kind of product with a GST invoice and local support.")
        return {
            "rule": "EXTERNAL_DEMAND", "title": "Tender or Import Demand", "rationale": why, "trigger_evidence": [p["ev"]],
            "recommended": [sku_card(s) for s in skus], "est_value": round(sum(list_price(s) * (4 if list_price(s) < 100000 else 1) for s in skus), 2),
            "urgency": _urgency(n), "confidence": round(min(0.85, 0.45 + 0.35 * float(p.get("confidence") or 0.7)), 2),
        }
    return None


MIN_PEERS = 3  # fewer than this is an anecdote, not a pattern
PEER_SHARE, PEER_LIFT = 0.6, 1.5  # most similar customers buy it, and clearly more often than customers in general


def account_signals(acc: dict[str, Any], kg: KnowledgeGraph) -> list[dict[str, Any]]:
    if acc["kind"] != "account":
        return []
    skus = {s["sku"]: s for s in acc["skus"]}
    out: list[dict[str, Any]] = []
    recent_triggers = [p for p in acc["public_signals"] if p["kind"] in ("Funding", "Hiring") and days_ago(p["date"]) <= 120]

    # Rule 1: Prototyping -> Production upgrade
    if NANO in skus and NX not in skus and AGX not in skus and recent_triggers and {NX, AGX, "SVC-PCB-STACK"} <= set(CATALOG):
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
    if has_compute and not (VISION & set(skus)) and VISION <= set(CATALOG):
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
    if len(drone_invoices) >= 2 and {"SVC-BULK-SOURCING", "SVC-3DP-BATCH"} <= set(CATALOG):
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
    if grants and {"SVC-BUILDBOX", "YIHUA-938D"} <= set(CATALOG):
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
    # Rules 5 and 6 only add what the rules above have not already suggested.
    for rule in (lambda had: _external_demand(acc, had), lambda had: _peer_pattern(acc, kg, had)):
        found = rule({r["sku"] for s in out for r in s["recommended"]})
        if found:
            out.append(found)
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
    sigs = [s for a in state.graph.accounts() for s in account_signals(a, state.graph)]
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


def _day(d: str | None) -> str:
    return date.fromisoformat(d[:10]).strftime("%d %b %Y").lstrip("0") if d else "a date we do not have"


def _when(d: str | None) -> str:
    n = max(0, days_ago(d))
    return "today" if n == 0 else "yesterday" if n == 1 else f"{n} days ago"


def account_brief(state: State, account_id: int, enhance: bool = False) -> dict[str, Any] | None:
    acc = state.graph.account(account_id)
    if not acc:
        return None
    signals = account_signals(acc, state.graph)
    open_issues = [t for t in acc["tickets"] if t["status"] != "Resolved" and t["severity"] in ("High", "Critical")]
    open_rfqs = [r for r in acc["rfqs"] if r["status"] in ("Open", "Abandoned BOM")]
    quotes = [r for r in acc["rfqs"] if r["status"] == "Quoted"]
    top = acc["categories"][:3]
    last_inv = acc["invoices"][-1] if acc["invoices"] else None
    pub = next((p for p in acc["public_signals"] if p["kind"] != "Import"), None)  # nobody is congratulated on a customs entry

    hook_parts, hook_ev = [], []
    if pub:
        hook_parts.append(f"Congratulate them on \"{pub['title']}\" ({_when(pub['date'])}).")
        hook_ev.append(pub["ev"])
    if last_inv:
        names = ", ".join(l["name"].split(" (")[0] for l in last_inv["lines"][:2])
        hook_parts.append(f"Ask how the last order is working out: {names} ({inr(last_inv['amount'])}, {_day(last_inv['date'])}).")
        hook_ev.append(last_inv["ev"])
    if not hook_parts:
        hook_parts.append(f"Introduce what we supply for {acc['vertical']} teams." if acc["vertical"] != "Unclassified" else "Introduce what we supply, and ask what they build.")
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
        questions.append({"text": f"Does procurement for the {', '.join(b['state_name'] for b in acc['gstin_branches'][1:])} offices run centrally from {acc['gstin_branches'][0]['state_name']}?",
                          "evidence": [f"EV-{state.records[b['record_ids'][0]]['seq']:04d}" for b in acc["gstin_branches"]]})
    if open_rfqs:
        questions.append({"text": f"Their enquiry {open_rfqs[0]['rfq_no']} is still open. What is holding the decision?", "evidence": [open_rfqs[0]["ev"]]})
    for q in questions:
        q["evidence"] = list(dict.fromkeys(q["evidence"]))
    if len(questions) < 3:
        from . import needs  # it reads this module
        asked = {"REORDER": "Is it time for more {}?", "ALSO_BUY": "Do you also need {}? Similar customers bought it.", "NEWS": "Does the news mean you need {}?", "ENGINEER": "Is {} the next step for you?"}
        for n in needs.for_account(state, acc, 3):
            if n["kind"] in asked and len(questions) < 3:
                questions.append({"text": asked[n["kind"]].format(n["name"]), "evidence": n["reasons"][0]["evidence"][:3]})
        if len(questions) < 3:
            first = acc["record_ids"][0]
            questions.append({"text": "Which projects are planned for the next three months, and who decides on parts?", "evidence": [f"EV-{state.records[first]['seq']:04d}"]})

    risks = []
    for t in open_issues:
        risks.append({"text": f"Open problem, {t['severity'].lower()} ({t['ticket_no']}): {t['subject']}. Get a date from support before you sell more.", "evidence": [t["ev"]]})
    for i in acc["invoices"]:
        if i["payment_status"] == "Overdue":
            risks.append({"text": f"Invoice {i['invoice_no']} ({inr(i['amount'])}) is overdue. Talk to finance before you offer credit.", "evidence": [i["ev"]]})
    if days_ago(acc["last_order_date"]) > 180 and acc["invoices"]:
        risks.append({"text": f"No order since {_day(acc['last_order_date'])}. Check who owns the budget now.", "evidence": [acc["invoices"][-1]["ev"]]})
    if not risks:
        risks.append({"text": "Nothing serious: no urgent support ticket and no overdue invoice.", "evidence": [t["ev"] for t in acc["tickets"][:1]]})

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
    ("new delhi", {"kind": "state", "value": "07", "label": "Delhi (07)"}),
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
# Words people use for a whole product category.
CATEGORY_TERMS = {
    "Edge AI Compute": ["edge ai compute", "edge ai", "edge-ai", "ai compute"],
    "Dev Boards & Displays": ["dev board", "development board", "single board computer", "sbc", "microcontroller"],
    "Vision & LiDAR": ["vision", "sensor", "perception"],
    "Robotic Arms": ["robot arm"],
    "Tools & Soldering": ["tool"],
    "Fabrication Services": ["fabrication service", "fabrication"],
}
PRODUCT_TERMS[:0] = [("3d printing service", "3D Printing", ["SVC-3DP-BATCH"]), ("3d printing", "3D Printing", ["SVC-3DP-BATCH"])]
PRODUCT_TERMS += [(t, cat, sorted(k for k, c in CATALOG.items() if c["category"] == cat)) for cat, terms in CATEGORY_TERMS.items() for t in terms]
VERTICAL_TERMS = [("industrial automation", "Factory Automation"), ("warehouse", "Warehouse AMR"), ("amr", "Warehouse AMR"), ("agri", "Agri-Drones"),
                  ("factory", "Factory Automation"), ("automation", "Factory Automation"), ("defence", "Defense/Aerospace R&D"),
                  ("defense", "Defense/Aerospace R&D"), ("aerospace", "Defense/Aerospace R&D"),
                  ("university", "STEAM/University Robotics Labs"), ("steam", "STEAM/University Robotics Labs"),
                  ("college", "STEAM/University Robotics Labs"), ("medical", "Medical Robotics"), ("surgical", "Medical Robotics")]
TRIGGER_TERMS = [("funding", "Funding"), ("funded", "Funding"), ("raised", "Funding"), ("series a", "Funding"),
                 ("hiring", "Hiring"), ("grant", "Grant"), ("tender", "Tender"), ("launch", "Launch"), ("import", "Import"), ("imports", "Import"), ("importing", "Import"), ("importers", "Import")]
STOP = {"accounts", "account", "buying", "buy", "buyers", "buyer", "customers", "customer", "with", "and", "or", "in", "from",
        "the", "who", "that", "have", "has", "recent", "open", "orders", "order", "spend", "spending", "spent", "no", "without",
        "of", "for", "a", "an", "any", "all", "show", "me", "list", "find", "tickets", "ticket", "support", "companies", "company",
        "labs", "lab", "plus", "&", "on", "at", "to", "is", "are", "than", "more", "less", "above", "below", "over", "under",
        "purchases", "purchased", "products", "product", "lifetime", "revenue", "value", "which", "where", "whose", "since", "last", "past", "days", "months", "complaints", "complaint", "lakh", "lakhs", "crore", "rs", "inr", "₹", "bought", "region", "hub", "hubs", "unresolved", "issues", "rma", "ltd", "pvt"}


STOP |= {"pin", "pins", "pincode", "pincodes", "code", "codes", "district", "districts", "top", "best", "biggest", "largest", "highest", "near",
         "nearby", "around", "within", "across", "by", "please", "give", "need", "want", "our", "my", "i", "we", "do", "does", "get", "see", "visit", "call"}
# Say nothing once an industry or product is already understood: 'warehouse robots', 'medical robotics companies'.
FILLER = {"robot", "robots", "robotic", "robotics", "firm", "firms", "maker", "makers", "manufacturer", "manufacturers", "startup", "startups",
          "industry", "industries", "sector", "segment", "business", "businesses", "city", "state", "area", "areas"}


# One-word cities and states a misspelling may stand for, with the older names people still type.
_CITIES = {t: g for t, g in GEO_TERMS if " " not in t and len(t) > 3 and g["kind"] != "pin"}
_CITIES |= {old: _CITIES[new] for old, new in CITY_ALIASES.items() if new in _CITIES}
_LONG_CITIES = {t: g for t, g in _CITIES.items() if len(t) > 4}  # 'prune' is a word, not Pune

# "without lidar", "but not lidar", "haven't bought any lidar yet". Only the words listed here may stand between the "not" and the
# product, so a place, an industry or "not only" after it is never swallowed.
_TERM, _NOT_PRODUCT = "", re.compile("")
_BASE_PRODUCTS, _BASE_VERTICALS = list(PRODUCT_TERMS), list(VERTICAL_TERMS)
_COMMON_WORDS = {"kit", "kits", "module", "board", "boards", "service", "services", "pack", "set", "sets", "unit", "units", "pro", "plus", "mini", "new", "for", "and", "with", "the", "industrial",
                 "smart", "digital", "standard", "type", "model", "series", "size", "other", "others", "general", "misc", "system", "systems", "robot", "robots", "robotics", "robotic"}


_ALSO = {"cobot": r"cobot|collaborative", "drone": r"drone|uav|propeller|flight controller", "stereo": r"stereo|depth cam"}


def _vocabulary() -> None:
    """The words a question may use for a product or an industry, from the catalogue in use."""
    global _TERM, _NOT_PRODUCT
    terms = [(t, label, [k for k in skus if k in CATALOG]) for t, label, skus in _BASE_PRODUCTS]
    terms = [t for t in terms if t[2]]
    known = {t for t, _, _ in terms}
    if not is_sample():
        by_cat: dict[str, list[str]] = defaultdict(list)
        by_word: dict[str, list[str]] = defaultdict(list)
        for sku, c in list(CATALOG.items())[:1500]:
            by_cat[c["category"]].append(sku)
            for t in {c["name"].lower(), sku.lower()}:
                if t not in known and len(t) > 2:
                    known.add(t); terms.append((t, c["name"], [sku]))
            for w in set(re.findall(r"[a-z][a-z0-9-]{2,}", c["name"].lower())) - _COMMON_WORDS - STOP:
                by_word[w].append(sku)
        for cat, skus in by_cat.items():
            for t in {cat.lower(), cat.lower().rstrip("s")}:
                if cat != "Other" and t not in known:
                    known.add(t); terms.append((t, cat, sorted(skus)))
        # everyday words for things the price list names differently: "lidar" for RPLIDAR, "cobot" for a collaborative arm
        for t, label, _ in _BASE_PRODUCTS:
            also = _ALSO.get(t, re.escape(t) if t.isalpha() and len(t) >= 4 else None)
            skus = [k for k, c in CATALOG.items() if also and re.search(also, c["name"], re.I)]
            if t not in known and skus:
                known.add(t); terms.append((t, label, skus))
        for w, skus in by_word.items():
            if w not in known and len(skus) <= max(3, len(CATALOG) // 3):
                known.add(w); terms.append((w, CATALOG[skus[0]]["name"] if len(skus) == 1 else w.title(), sorted(skus)))
        terms.sort(key=lambda t: -len(t[0]))
    PRODUCT_TERMS[:] = terms
    fields = [(t, v) for t, v in _BASE_VERTICALS if is_sample() or v in INDUSTRIES]
    if not is_sample():
        words: dict[str, set[str]] = defaultdict(set)
        for v in INDUSTRIES:
            fields.append((v.lower(), v))
            for w in set(re.findall(r"[a-z]{4,}", v.lower())) - _COMMON_WORDS - STOP:
                words[w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w].add(v)
        fields += [(w, next(iter(vs))) for w, vs in words.items() if len(vs) == 1]
        fields = sorted(dict.fromkeys(fields), key=lambda f: -len(f[0]))
    VERTICAL_TERMS[:] = fields
    _TERM = r"(?:" + "|".join(re.escape(t) for t in sorted({t for t, _, _ in PRODUCT_TERMS} or {"\0"}, key=lambda t: (-len(t), t))) + r")s?(?![\w])"
    _NOT_PRODUCT = re.compile(
        r"(?:\bbut\s+)?\b(?:(?:no|not|without|never|except|excluding|(?:do|does|did|have|has|had|are|is)n['\u2019]?t)\s+|non[\s-]+)"
        r"(?:(?:yet|ever|been|have|has|had|buy|buys|buying|bought|purchase|purchases|purchased|purchasing|order|orders|ordered|ordering|of|for|any|a|an|the|our|new|recent|industrial|2d|3d)\s+)*"
        r"(" + _TERM + r"(?:(?:\s*,\s*|\s+)(?:(?:or|and|nor)\s+)?(?:any\s+)?" + _TERM + r")*)"
        r"(?:\s+(?:kit|module|station|sensor|board|camera|service|device|product|order|purchase)s?\b)?(?:\s+(?:yet|before|so far)\b)?")


on_change(_vocabulary)


# "customers not in agri", "everyone except colleges"
_NOT_FIELD = re.compile(r"(?:\bbut\s+)?\b(?:not|non|except|excluding|without|outside|other than|apart from)[\s-]+(?:(?:in|from|of|for|the|any|customers?|companies|firms)\s+)*$")
# "have not ordered in 6 months", "no orders for 90 days", "quiet since a year"
_QUIET = re.compile(r"\b(?:(?:not|no|never|nothing|without|haven['\u2019]?t|hasn['\u2019]?t|didn['\u2019]?t|did not|stopped)\s+(?:(?:have|has|had|been|yet|ever|placed?|placing|made|given|an?|any|new|single|fresh|recent)\s+)*(?:order\w*|b[ou]\w*y\w*|bought|purchas\w*)(?:\s+(?:anything|from us|again))*|quiet|silent|inactive|dormant)"
                    r"\s+(?:in|for|since|over|within|from)?\s*(?:the\s+)?(?:last|past|more than|over)?\s*(\d{1,4}|an?|two|three|six|nine)?\s*(day|week|month|year)s?\b")
_NUMBER = {"a": 1, "an": 1, "two": 2, "three": 3, "six": 6, "nine": 9, None: 1}


def _products_in(text: str) -> list[tuple[str, list[str]]]:
    """Products named in ``text``. In 'jetson orin nano' only the exact one counts, not the whole Jetson family."""
    said: list[tuple[str, list[str]]] = []
    for m in re.finditer(r"(?<![\w-])" + _TERM, text):
        said += [(label, skus) for term, label, skus in PRODUCT_TERMS if m.group(0) in (term, term + "s")][:1]
    return [x for i, x in enumerate(said) if x not in said[:i] and not any(set(y[1]) < set(x[1]) for y in said)]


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
    m = _QUIET.search(q)
    if m:
        n = int(m.group(1)) if (m.group(1) or "").isdigit() else _NUMBER[m.group(1)]
        days = n * {"day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)]
        facets.append({"type": "not_ordered_days", "value": days, "label": f"No order in the last {n} {m.group(2)}{'s' if n > 1 else ''}"})
        take(*m.span())
    m = re.search(r"\b(?:overdue|unpaid|outstanding(?=\s+(?:payments?|invoices?|bills?|dues))|not paid|haven['\u2019]?t paid|owes?|owing)\b(?:\s+(?:us|payments?|invoices?|bills?|money|dues))*|\b(?:pending|late)\s+(?:payments?|invoices?|bills?|dues)\b|\bpayments?\s+(?:pending|due|late|overdue)\b", q)
    if m:
        facets.append({"type": "overdue", "value": True, "label": "Payment overdue"})
        take(*m.span())
    # negated products
    for m in _NOT_PRODUCT.finditer(q):
        for label, skus in _products_in(m.group(1)):
            facets.append({"type": "exclude_product", "value": skus, "label": f"No {label} orders"})
        take(*m.span())
    fields: list[tuple[int, int, str]] = []
    for term, vert in VERTICAL_TERMS:  # "drone companies" are companies in that industry, not buyers of drones
        for m in re.finditer(r"\b" + re.escape(term) + r"\w*(?=\s+(?:companies|company|firms?|makers?|manufacturers?|start-?ups?|industry|sector|businesses)\b)", q):
            if free(*m.span()):
                fields.append((*m.span(), vert))
                take(*m.span())
    for term, label, skus in PRODUCT_TERMS:
        for m in re.finditer(r"(?<![\w-])" + re.escape(term) + r"s?(?![\w])", q):
            if free(*m.span()):
                if not any(f["type"] == "product" and f["label"] == label for f in facets):
                    facets.append({"type": "product", "value": skus, "label": label})
                take(*m.span())
    words = [w for w in re.findall(r"[^\s,.;:!?()]+", q) if w not in STOP]
    only_place = " ".join(words) in places.districts()
    spots = places.parse(q, free, take, only_place)
    geo_at = len(facets)
    for term, geo in GEO_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", q):
            if free(*m.span()):
                spots.append((geo, *m.span()))
                take(*m.span())
    for term, vert in VERTICAL_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\w*", q):
            if free(*m.span()):
                fields.append((*m.span(), vert))
                take(*m.span())
    no, end = False, 0
    for start, stop, vert in sorted(fields):
        said = _NOT_FIELD.search(q[:start])
        if said:
            take(*said.span())
        no = bool(said) or no and bool(re.fullmatch(r"\s*(?:,|\bor\b|\band\b|\bnor\b)\s*(?:in\s+)?", q[end:start]))  # 'not in agri or medical'
        kind, end = "exclude_vertical" if no else "vertical", stop
        if not any(f["type"] == kind and f["value"] == vert for f in facets):
            facets.append({"type": kind, "value": vert, "label": f"Not {vert}" if no else vert})
    for term, kind in TRIGGER_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", q):
            if free(*m.span()):
                if not any(f["type"] == "trigger" and f["value"] == kind for f in facets):
                    facets.append({"type": "trigger", "value": kind, "label": f"Recent {kind} (≤120d)"})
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
    if any(f["type"] == "not_ordered_days" for f in facets):
        pass
    elif re.search(r"\b(dormant|lapsed|inactive|churn\w*)\b", q):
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
    # Words nobody has understood yet: a misspelt city anywhere, a misspelt district only after 'in', 'near' and the like.
    guessed: dict[int, str] = {}
    for m in re.finditer(r"[a-z]{5,}", q):
        word = m.group(0)
        if free(*m.span()) and word not in STOP and word not in FILLER and word not in places.districts():
            before = re.search(r"\b(in|from|near|around|at|within|outside|except|excluding)\s+$", q[:m.start()])
            geo = places.guess(word, _CITIES if before else _LONG_CITIES) or (places.guess(word, places.district_geos(), 10) if before else None)
            if geo:
                guessed[len(spots)] = word
                new = re.search(r"\bnew\s+$", q[:m.start()])
                spots.append((geo, new.start() if new and geo["value"] == "07" else m.start(), m.end()))
                take(*spots[-1][1:])
    out = places.excluded(q, spots, take)
    geo_facets: list[dict[str, Any]] = []
    for i, (geo, _, _) in enumerate(spots):
        kind = "exclude_geo" if i in out else "geo"
        if not any(f["type"] == kind and f["value"] == geo for f in geo_facets):
            f = {"type": kind, "value": geo, "label": ("Not in " if i in out else "") + geo["label"]}
            if i in guessed:
                f.update(guessed=guessed[i], label=f"{f['label']} (you typed \"{guessed[i]}\")")
            geo_facets.append(f)
    facets[geo_at:geo_at] = geo_facets
    residual = []
    for m in re.finditer(r"[^\s]+", q):
        if free(*m.span()):
            tok = m.group(0).strip(",.;:!?()")
            if tok and tok not in STOP and not (tok in FILLER and facets) and not re.fullmatch(r"[<>=]+|\d+\.?", tok):
                residual.append(tok)
    text_q = " ".join(residual)
    if text_q:
        facets.append({"type": "text", "value": text_q, "label": f"Keyword: {text_q}"})
    return facets, text_q


def _drop_unknown_words(conn: db.Conn, state: State, facets: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """A word found on no customer must not empty an otherwise clear question. It is left out and reported, never hidden.
    When it is the whole question it stays, so nonsense still finds nobody."""
    if all(f["type"] == "text" for f in facets):
        return facets, []
    out, ignored = [], []
    for f in facets:
        if f["type"] == "text":
            known = [w for w in str(f["value"]).split() if any(a in state.accounts for a in db.fts_search(conn, w, 100_000))]
            ignored += [w for w in str(f["value"]).split() if w not in known]
            if not known:
                continue
            f = {**f, "value": " ".join(known), "label": f"Keyword: {' '.join(known)}"}
        out.append(f)
    return out, ignored


def territory_query(conn: db.Conn, state: State, query: str = "",
                    facets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if facets is None:
        facets, _ = parse_territory_query(query)
    facets, ignored = _drop_unknown_words(conn, state, facets)
    text_terms = " ".join(str(f["value"]) for f in facets if f["type"] == "text")
    fts_q = db.sanitize_fts_query(text_terms)
    fts_ids = set(db.fts_search(conn, text_terms)) if fts_q else None
    sig_by_acc: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for s in next_need_signals(state)["signals"]:
        sig_by_acc[s["account_id"]].append(s)

    geos = [f["value"] for f in facets if f["type"] == "geo"]
    not_geos = [f["value"] for f in facets if f["type"] == "exclude_geo"]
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

    # Follow the links of the graph first: place -> customers, product -> buyers, industry -> customers.
    kg = state.graph
    found = kg.ids()
    if geos:
        found = found & set().union(*(kg.at(g) for g in geos))
    if not_geos:
        found = found - set().union(*(kg.at(g) for g in not_geos))
    if prods:
        found = found & kg.buyers(prods)
    if excl:
        found = found - kg.buyers(excl)
    if verts:
        found = found & set().union(*(kg.industry(v) for v in verts))
    for f in facets:
        if f["type"] == "exclude_vertical":
            found = found - kg.industry(f["value"])
    quiet = max((int(f["value"]) for f in facets if f["type"] == "not_ordered_days"), default=None)
    overdue = any(f["type"] == "overdue" for f in facets)

    rows = []
    for acc in kg.accounts(only=found):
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
        if quiet is not None and days_ago(acc["last_order_date"]) <= quiet:
            continue
        if overdue and not any(i["payment_status"] == "Overdue" for i in acc["invoices"]):
            continue
        if "active" in statuses and days_ago(acc["last_order_date"]) > 180:
            continue
        if fts_ids is not None and acc["account_id"] not in fts_ids:
            continue
        sigs = sig_by_acc.get(acc["account_id"], [])
        ships = [s for s in acc["ship_to_sites"] if any(g["kind"] not in ("region", "city", "state") and places.matches(g, s["pin"]) for g in geos)]
        evidence = ([s["ev"] for s in ships][:1] + [s["evidence"][0] for s in acc["skus"] if not prods or s["sku"] in prods][:3]
                    + [t["ev"] for t in open_t][:2] + [p["ev"] for p in acc["public_signals"]][:2])
        rows.append({
            "account_id": acc["account_id"], "name": acc["name"], "region": acc["region"], "city": acc["city"],
            "area": acc["area"], "pin": acc["pin"], "state_code": acc["state_code"], "vertical": acc["vertical"],
            "revenue": acc["lifetime_revenue"], "last_order": acc["last_order_date"], "health": acc["health"],
            "open_tickets": len(open_t), "signals": len(sigs), "branches": len(acc["gstin_branches"]),
            "top_categories": [c["category"] for c in acc["categories"][:2]],
            "open_pipeline": round(acc["open_rfq_value"] + sum(s["est_value"] for s in sigs), 2),
            "evidence": evidence, "delivers_here": [{"pin": s["pin"], "area": s["area"], "orders": s["orders"]} for s in ships],
        })
    rows.sort(key=lambda r: -r["revenue"])
    hub: dict[str, dict[str, Any]] = {}
    for r in rows:
        h = hub.setdefault(r["region"], {"region": r["region"], "revenue": 0.0, "accounts": 0})
        h["revenue"] += r["revenue"]; h["accounts"] += 1
    hp = sum(1 for r in rows for s in sig_by_acc.get(r["account_id"], []) if s["urgency"].startswith("Immediate") or s["gate"])
    return {
        "query": query, "facets": facets, "ignored": ignored, "fts_query": fts_q,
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
KIND_WEIGHT = {"Funding": 1.0, "Enquiry": 0.95, "Tender": 0.9, "Grant": 0.85, "Hiring": 0.8, "Launch": 0.7, "Import": 0.85, "List": 0.3}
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
    kg = state.graph
    active = kg.accounts()
    by_vert = {v: kg.accounts(only=kg.industry(v)) for v in {a["vertical"] for a in active}}
    max_vert_rev = max((sum(x["lifetime_revenue"] for x in v) / len(v) for v in by_vert.values()), default=1.0)
    leads: list[dict[str, Any]] = []

    for p in kg.accounts("prospect"):
        text = " ".join(f"{s['title']} {s['excerpt']}" for s in p["public_signals"]).lower()
        peers = by_vert.get(p["vertical"], [])
        avg = sum(x["lifetime_revenue"] for x in peers) / len(peers) if peers else 0
        kw = [k for k in KEYWORD_FIT if k in text]
        fit = min(30.0, 12 * (avg / max_vert_rev if max_vert_rev else 0) + 6 + 4 * len(kw))
        best = max(p["public_signals"], key=lambda s: KIND_WEIGHT.get(s["kind"], 0.5) * float(s["confidence"] or 0.6) * _recency(days_ago(s["date"])))
        trig = min(30.0, 30 * KIND_WEIGHT.get(best["kind"], 0.5) * float(best["confidence"] or 0.6) * _recency(days_ago(best["date"]))
                   + 3 * (len(p["public_signals"]) - 1))
        same_area = kg.accounts(only=kg.at_pin(p["pin"], head_office=True)) if p.get("pin") else []
        same_region = kg.accounts(only=kg.region(p["region"])) if p["region"] != "Other" else []
        hub = min(20.0, 6 * len(same_area) + 1.0 * len(same_region))
        b_txt, b_note = _budget_from_text(text)
        budget = b_txt or {"Funding": 14, "Tender": 15, "Grant": 12, "Hiring": 10, "Launch": 9, "Import": 14, "Enquiry": 12}.get(best["kind"], 6)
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
            ev += [next(s["evidence"][0] for s in u["skus"] if CATALOG.get(s["sku"], {}).get("category") == cat) for u in top_users[:2]]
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
    news = trig if trig and trig["kind"] not in ("List", "Enquiry", "Import") else None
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
                                        "cluster_purity", "over_merged_clusters", "self_decided_joined", "self_decided_apart", "flagged_invalid_gstins",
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
