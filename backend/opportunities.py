"""The money list: one next action per customer, ranked by expected rupees.

    expected value = order value x win rate x how soon it matters x how sure we are it is this customer

Win rates start as stated assumptions and move with the team's own won/lost results (a Beta prior
worth ``PRIOR_WEIGHT`` past deals). A customer with an unresolved Critical ticket gets FIX_FIRST, and a
customer with a late order gets DELIVERY, before anything is sold to them.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from statistics import median
from typing import Any
from urllib.parse import quote as urlquote

from . import buying_stage
from .pipeline import State
from .seed_data import CATALOG, REFERENCE_DATE, list_price
from .workflows import account_signals, days_ago, discover_leads, inr

PRIOR_WEIGHT = 10
PLAYS: dict[str, dict[str, Any]] = {
    "FIX_FIRST": {"name": "Fix first", "rate": 0.50, "go": "ticket", "about": "A Critical problem is open. Solve it before selling anything."},
    "DELIVERY": {"name": "Delivery update", "rate": 0.50, "go": "order", "about": "An order is late, almost due, or has no delivery date. Tell the customer before they have to ask."},
    "STALE_QUOTE": {"name": "Send or chase the quote", "rate": 0.35, "go": "quote", "about": "They asked for a price and are still waiting, or have a quote and have gone quiet."},
    "REORDER_DUE": {"name": "Reorder due", "rate": 0.40, "go": "quote", "about": "They buy this at a regular interval and the next order is due."},
    "COLLECT": {"name": "Collect payment", "rate": 0.60, "go": "message", "about": "An invoice is overdue. Money already earned."},
    "BROWSING": {"name": "On the website now", "rate": 0.20, "go": "quote", "about": "They looked at a product recently and have not ordered."},
    "NEXT_NEED": {"name": "Next need", "rate": 0.25, "go": "quote", "about": "What they own points to what they will need next."},
    "WIN_BACK": {"name": "Win back", "rate": 0.12, "go": "message", "about": "Used to buy, silent for six months or more."},
    "WHITESPACE": {"name": "Never bought", "rate": 0.10, "go": "message", "about": "Similar customers buy this. They never have."},
    "NEW_LEAD": {"name": "New company", "rate": 0.06, "go": "message", "about": "Not a customer yet, but the news or their own enquiry fits what we sell."},
}


def rates(outcomes: list[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    """``outcomes``: [(play, 'won'|'lost')]. Starting guess blended with what actually happened."""
    c = Counter(outcomes)
    out = {}
    for k, p in PLAYS.items():
        w, l = c[(k, "won")], c[(k, "lost")]
        out[k] = {"start": p["rate"], "won": w, "lost": l, "rate": round((p["rate"] * PRIOR_WEIGHT + w) / (PRIOR_WEIGHT + w + l), 3)}
    return out


def play_of_rule(rule: str) -> str:
    """Older next-need feedback is stored per rule; it all counts toward the NEXT_NEED play."""
    return rule[5:] if rule.startswith("PLAY:") else "NEXT_NEED"


def reorder_cycles(acc: dict[str, Any]) -> list[dict[str, Any]]:
    """Products bought on two or more days, with the usual gap between orders."""
    by: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for i in acc["invoices"]:
        for ln in i["lines"]:
            if ln["sku"] in CATALOG and not ln["sku"].startswith("SVC-"):
                by[ln["sku"]].append((i["date"], int(ln["qty"]), i["ev"]))
    out = []
    for sku, rows in by.items():
        days = sorted({r[0] for r in rows})
        if len(days) < 2:
            continue
        gap = median((date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:]))
        if gap < 14:
            continue
        since = days_ago(days[-1])
        out.append({"sku": sku, "name": CATALOG[sku]["name"], "gap": int(gap), "since": since, "orders": len(days),
                    "qty": int(median(r[1] for r in rows)), "due_in": int(gap) - since, "evidence": [r[2] for r in rows]})
    return sorted(out, key=lambda c: c["due_in"])


def _line(sku: str, qty: int) -> dict[str, Any]:
    return {"sku": sku, "name": CATALOG[sku]["name"], "qty": max(1, int(qty)), "unit_price": list_price(sku)}


def _worth(lines: list[dict[str, Any]]) -> float:
    return round(sum(l["qty"] * l["unit_price"] for l in lines), 2)


def _short(name: str) -> str:
    return name.split(" (")[0].split(" — ")[0]


def candidates(acc: dict[str, Any], visits: list[dict[str, Any]], quotes: list[dict[str, Any]],
               whitespace: dict[str, Any] | None = None, orders: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(play: str, value: float, urgency: float, headline: str, why: list[str], ev: list[str], lines: list[dict[str, Any]] = (), sure: float = 1.0) -> None:
        out.append({"play": play, "value": round(value, 2), "urgency": urgency, "sure": round(sure, 2), "headline": headline, "why": why,
                    "evidence": list(dict.fromkeys(ev))[:5], "lines": list(lines)})

    n = len(acc["invoices"])
    avg = acc["lifetime_revenue"] / n if n else 0.0
    crit = [t for t in acc["tickets"] if t["severity"] == "Critical" and t["status"] != "Resolved"]
    due_out = sorted((o for o in orders if o["late"] or o["due_soon"]), key=lambda o: o["days_left"])
    undated = [q for q in quotes if q["status"] == "won" and not q["order_id"]]
    if due_out:
        o = due_out[0]
        add("DELIVERY", o["pending_value"], 1.5 if o["late"] else 1.2, f"{o['pending']} of {o['qty']} items still to send",
            [f"{o['order_no']} was promised for {o['promised_text']}, {o['when']}"] + ([f"{len(due_out) - 1} more order{'s' if len(due_out) > 2 else ''} to update"] if len(due_out) > 1 else []), [])
        out[-1] |= {"open": {"to": f"/orders/{o['id']}", "label": "Open order"}, "message": o["message"], "answer_first": o["late"] and not crit}
    elif undated:
        q = undated[0]
        add("DELIVERY", q["total"], 1.2, "Order won, no delivery date yet", [f"Quote {q['quote_no']} was won. Give the customer a date"], [])
        out[-1]["open"] = {"to": f"/quotes/{q['id']}", "label": "Set the date"}
    if crit:
        t = crit[-1]
        span = max(1.0, (days_ago(acc["invoices"][0]["date"]) - days_ago(acc["invoices"][-1]["date"])) / 365) if n else 1.0
        year = max(sum(i["amount"] for i in acc["invoices"] if days_ago(i["date"]) <= 365), acc["lifetime_revenue"] / span)
        add("FIX_FIRST", year or avg, 1.5, t["subject"], [f"Critical ticket {t['ticket_no']} open for {days_ago(t['date'])} days", f"{inr(year or avg)} of yearly business is at risk"], [t["ev"]])
        return out
    waiting = [r for r in acc["rfqs"] if r["status"] in ("Open", "Quoted", "Abandoned BOM") and days_ago(r["date"]) <= 120
               and not buying_stage.answered(r, quotes)]
    mine = [q for q in quotes if q["status"] in ("draft", "sent")]
    unanswered = sorted((r for r in waiting if r["status"] == "Open"), key=lambda r: r["date"])
    if unanswered and not mine:
        # several open enquiries become one quote
        need: dict[str, int] = defaultdict(int)
        for r in unanswered:
            for i in r["items"]:
                if i["sku"] in CATALOG:
                    need[i["sku"]] += int(i["qty"])
        lines = [_line(k, v) for k, v in need.items()]
        d, newest = days_ago(unanswered[0]["date"]), days_ago(unanswered[-1]["date"])
        nos = ", ".join(r["rfq_no"] for r in unanswered)
        add("STALE_QUOTE", _worth(lines) or sum(r["est_value"] for r in unanswered), 1.5 if newest <= 14 else 1.2 if newest <= 45 else 0.8,
            ", ".join(_short(l["name"]) for l in lines[:2]) + (f" and {len(lines) - 2} more" if len(lines) > 2 else "") or "Enquiry",
            [f"{nos} {'has' if len(unanswered) == 1 else 'have'} no quote yet. {'It has' if len(unanswered) == 1 else 'The oldest has'} waited {d} day{'s' if d != 1 else ''}"], [r["ev"] for r in unanswered], lines)
        out[-1]["answer_first"] = newest <= 30
    elif waiting and not mine:
        r = max(waiting, key=lambda x: x["date"])
        d = days_ago(r["date"])
        lines = [_line(i["sku"], i["qty"]) for i in r["items"] if i["sku"] in CATALOG]
        verb = {"Quoted": "was quoted, no answer yet", "Abandoned BOM": "was left unfinished"}[r["status"]]
        add("STALE_QUOTE", _worth(lines) or r["est_value"], 1.4 if d <= 14 else 1.2 if d <= 45 else 0.8, ", ".join(_short(l["name"]) for l in lines[:2]) or "Enquiry",
            [f"{r['rfq_no']} {verb} for {d} day{'s' if d != 1 else ''}"], [r["ev"]], lines)
    for q in mine:
        d = days_ago((q["sent_at"] or q["created_at"])[:10])
        add("STALE_QUOTE", q["total"], 1.2, f"Quote {q['quote_no']}", [f"Quote {q['quote_no']} is a {q['status']}" if q["status"] == "draft" else f"Sent {max(0, d)} days ago, no answer recorded"], [], q["lines"])
    due = [c for c in reorder_cycles(acc) if c["since"] >= 0.85 * c["gap"] and c["since"] <= 2.5 * c["gap"]]
    if due:
        c = due[0]
        late = c["since"] - c["gap"]
        ln = [_line(c["sku"], c["qty"])]
        add("REORDER_DUE", _worth(ln), 1.3 if late >= 0 else 1.1, f"{c['qty']} x {_short(c['name'])}",
            [f"Bought {c['orders']} times, about every {c['gap']} days", f"Last order {c['since']} days ago, so it is " + (f"{late} days late" if late > 0 else f"due in {-late} days" if late < 0 else "due today")], c["evidence"], ln)
    overdue = [i for i in acc["invoices"] if i["payment_status"] == "Overdue"]
    if overdue:
        add("COLLECT", sum(i["amount"] for i in overdue), 1.0, f"{len(overdue)} overdue invoice{'s' if len(overdue) > 1 else ''}",
            [f"{i['invoice_no']}: {inr(i['amount'])}, {days_ago(i['date'])} days old" for i in overdue[:2]], [i["ev"] for i in overdue])
    recent = [v for v in visits if days_ago(v["started_at"]) <= 14 and v["items"]]
    if recent:
        v = max(recent, key=lambda x: (x["cart_value"], x["started_at"]))
        i = max(v["items"], key=lambda x: x["seconds"])
        qty = max(1, round(v["cart_value"] / CATALOG[i["sku"]]["price"])) if v["cart_value"] else 1
        ln = [_line(i["sku"], qty)]
        d = days_ago(v["started_at"])
        add("BROWSING", _worth(ln), (1.5 if v["cart_value"] else 1.0) * (1.2 if d <= 3 else 1.0), _short(CATALOG[i["sku"]]["name"]),
            [f"Looked at it {i['views']} time{'s' if i['views'] > 1 else ''} {'today' if d == 0 else f'{d} day' + ('s' if d > 1 else '') + ' ago'}" + (f", {inr(v['cart_value'])} left in the cart" if v["cart_value"] else ""), v["reason"]], [], ln, v["confidence"])
    for s in account_signals(acc)[:1]:
        lines = [_line(r["sku"], 1) for r in s["recommended"][:2]]
        add("NEXT_NEED", s["est_value"], 1.2 if s["urgency"].startswith("Imm") else 1.0 if s["urgency"].startswith("Near") else 0.7, _short(s["recommended"][0]["name"]), [s["rationale"]], s["trigger_evidence"], lines, s["confidence"])
    if n and days_ago(acc["last_order_date"]) > 180:
        add("WIN_BACK", avg, 0.8, f"Silent for {days_ago(acc['last_order_date'])} days", [f"{n} orders worth {inr(acc['lifetime_revenue'])}, then nothing"], [acc["invoices"][-1]["ev"]])
    if whitespace:
        b = whitespace["recommended_bundle"][0]
        add("WHITESPACE", whitespace["est_value"], 0.7, _short(b["name"]), [whitespace["reasoning"][0]], whitespace["evidence"], [_line(b["sku"], 1)])
    return out


# --------------------------------------------------------------------------- ready-to-send messages
def message(play: str, acc: dict[str, Any], c: dict[str, Any], who: str | None) -> dict[str, str]:
    """Plain, editable text. No price promise, no stock promise, no claim about who we are partnered with."""
    item = c["headline"]
    en = {
        "FIX_FIRST": f"I am following up on the open issue: {item}. I am checking with our support team now and will come back to you today with a clear date for the fix.",
        "DELIVERY": "Thank you for your order. I am confirming the delivery date with our warehouse and will send it to you today.",
        "STALE_QUOTE": f"You had asked us for a price on {item}. Is this still needed? I can send a GST quotation today. If the quantity or delivery city has changed, just reply here.",
        "REORDER_DUE": f"You usually order {item} around this time. Shall I prepare a quotation with the same quantity, or has the requirement changed?",
        "COLLECT": f"A gentle reminder about {item} on your account. Is anything holding up the payment, such as a missing document or a correction in the invoice? I can sort it out today.",
        "BROWSING": f"If you are comparing options for {item}, I can share the datasheet, lead time and a GST quotation. What will you be using it for?",
        "NEXT_NEED": f"Based on what your team already uses, {item} may be the next thing you need. Would a 15 minute call with our technical team be useful this week?",
        "WIN_BACK": "It has been a while since your last order with us. Has the project moved on, or was there something we could have done better? An honest answer helps us.",
        "WHITESPACE": f"Teams doing similar work have started using {item}. Would it be useful if I share how they use it?",
        "NEW_LEAD": f"I read about your recent news: {item}. Think Robotics supplies robotics and edge AI hardware to teams like yours. Who looks after hardware buying at your side?",
        "LEAD_ASKED": f"Thank you for your interest in {item}. Is this still needed? Tell me the quantity and the delivery city, and I can send a GST quotation today.",
        "LEAD_LIST": f"Think Robotics supplies robotics and edge AI hardware in India. Teams in your field often start with {item}. Are you planning anything like this in the next three months?",
        "REFERRAL": "Thank you for buying from us again. Do you know another team that could use the same kind of hardware? If you introduce us, I will look after them personally.",
    }[play]
    hi = {
        "FIX_FIRST": f"आपकी समस्या ({item}) के बारे में लिख रहा हूँ। हमारी सपोर्ट टीम से बात कर रहे हैं और आज ही आपको ठीक होने की तारीख बताएँगे।",
        "DELIVERY": "आपके ऑर्डर के लिए धन्यवाद। हम अपने वेयरहाउस से डिलीवरी की तारीख पक्की कर रहे हैं और आज ही आपको बताएँगे।",
        "STALE_QUOTE": f"आपने {item} का दाम पूछा था। क्या अभी भी ज़रूरत है? GST कोटेशन आज ही भेज सकते हैं। मात्रा या डिलीवरी शहर बदला हो तो यहीं बता दीजिए।",
        "REORDER_DUE": f"आप आम तौर पर इसी समय {item} मँगाते हैं। क्या उतनी ही मात्रा का कोटेशन बना दें, या ज़रूरत बदल गई है?",
        "COLLECT": f"आपके खाते में {item} बाकी है। क्या भुगतान में कोई दिक्कत है, जैसे कोई काग़ज़ या बिल में सुधार? आज ही ठीक करवा देंगे।",
        "BROWSING": f"अगर आप {item} देख रहे हैं तो डेटाशीट, डिलीवरी समय और GST कोटेशन भेज सकते हैं। आप इसे किस काम में लेंगे?",
        "NEXT_NEED": f"आपकी टीम जो इस्तेमाल कर रही है, उसके हिसाब से अगली ज़रूरत {item} हो सकती है। क्या इस हफ़्ते 15 मिनट की बात हो सकती है?",
        "WIN_BACK": "काफ़ी समय से आपका ऑर्डर नहीं आया। क्या प्रोजेक्ट बदल गया, या हमसे कोई कमी रह गई? आपकी सीधी राय से हमें मदद मिलेगी।",
        "WHITESPACE": f"आप जैसा काम करने वाली टीमें {item} इस्तेमाल करने लगी हैं। क्या बताऊँ कि वे इसे कैसे काम में लेती हैं?",
        "NEW_LEAD": f"आपकी ताज़ा ख़बर पढ़ी: {item}। Think Robotics रोबोटिक्स और एज AI हार्डवेयर देता है। आपके यहाँ हार्डवेयर की ख़रीद कौन देखते हैं?",
        "LEAD_ASKED": f"{item} में रुचि दिखाने के लिए धन्यवाद। क्या अभी भी ज़रूरत है? मात्रा और डिलीवरी शहर बता दीजिए, GST कोटेशन आज ही भेज सकते हैं।",
        "LEAD_LIST": f"Think Robotics भारत में रोबोटिक्स और एज AI हार्डवेयर देता है। आपके क्षेत्र की टीमें अक्सर {item} से शुरुआत करती हैं। क्या अगले तीन महीनों में ऐसी कोई योजना है?",
        "REFERRAL": "हमसे दोबारा ख़रीदने के लिए धन्यवाद। क्या आप किसी और टीम को जानते हैं जिसे ऐसा हार्डवेयर चाहिए? आप मिलवा दें तो उनका पूरा ध्यान हम रखेंगे।",
    }[play].replace("लिख रहा हूँ", "लिख रहे हैं")
    return pack(who, en, hi, item)


def pack(who: str | None, en: str, hi: str, subject: str) -> dict[str, str]:
    """Greeting, signature and the links that open WhatsApp or mail with the text filled in."""
    words = (who or "").split()
    first = " ".join(words[:2] if words and words[0].lower().rstrip(".") in ("prof", "dr", "mr", "mrs", "ms", "shri", "smt") else words[:1])
    e = f"{f'Hi {first},' if first else 'Hello,'}\n\n{en}\n\nThink Robotics"
    h = f"{f'नमस्ते {first} जी,' if first else 'नमस्ते,'}\n\n{hi}\n\nThink Robotics"
    # Text only: the demo's phone numbers are made up and could belong to a real person, so no number is ever put in the link.
    return {"en": e, "hi": h, "whatsapp_en": "https://wa.me/?text=" + urlquote(e), "whatsapp_hi": "https://wa.me/?text=" + urlquote(h),
            "mail": f"mailto:?subject={urlquote('Think Robotics: ' + subject[:60])}&body={urlquote(e)}"}


def lead_message(lead: dict[str, Any]) -> dict[str, str]:
    """First message to a company in New leads. It never names another customer or what they spend."""
    items = " and ".join(_short(b["name"]) for b in lead["recommended_bundle"][:2]) or "robotics and edge AI hardware"
    t = lead["triggers"][0] if lead["triggers"] else None
    if not lead["promotable"]:
        return message("WHITESPACE", {}, {"headline": items}, None)
    if t and t["kind"] == "Enquiry":
        return message("LEAD_ASKED", {}, {"headline": t["title"].removeprefix("Asked for ")}, None)
    if t and t["kind"] != "List":
        return message("NEW_LEAD", {}, {"headline": t["title"]}, None)
    return message("LEAD_LIST", {}, {"headline": items}, None)


# --------------------------------------------------------------------------- the list
def money_list(state: State, quotes: list[dict[str, Any]], outcomes: list[tuple[str, str]],
               hidden: set[tuple[int, str]] = frozenset(), worked: set[tuple[int, str]] = frozenset(), orders: list[dict[str, Any]] = ()) -> dict[str, Any]:
    rt = rates(outcomes)
    o_by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for o in orders:
        o_by[o["account_id"]].append(o)
    q_by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for q in quotes:
        q_by[q["account_id"]].append(q)
    v_by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for v in state.sessions:
        if v["account_id"]:
            v_by[v["account_id"]].append(v)
    leads = discover_leads(state)
    ws = {l["account_id"]: l for l in leads["whitespace"]}
    items: list[dict[str, Any]] = []
    for acc in state.active_accounts():
        aid = acc["account_id"]
        cs = candidates(acc, v_by[aid], q_by[aid], ws.get(aid), o_by[aid])
        for c in cs:
            r = rt[c["play"]]["rate"]
            c["rate"] = r
            c["expected"] = round(c["value"] * r * c["sure"], 2)
            c["score"] = c["expected"] * c["urgency"]
        cs = sorted((c for c in cs if (aid, c["play"]) not in hidden), key=lambda c: (not c.pop("answer_first", False), -c["score"]))  # someone waiting for goods or a price comes before any new pitch
        if not cs:
            continue
        best = cs[0]
        who = acc["contacts"][0]["name"] if acc["contacts"] else None
        items.append({**best, "id": f"{aid}:{best['play']}", "account_id": aid, "name": acc["name"], "kind": "account", "vertical": acc["vertical"], "area": acc.get("area"),
                      "city": acc.get("city"), "pin": acc.get("pin"), "health": acc["health"], "contact": who, "play_name": PLAYS[best["play"]]["name"], "go": PLAYS[best["play"]]["go"],
                      "working": (aid, best["play"]) in worked, "stage": buying_stage.infer(acc, v_by[aid], q_by[aid]), "identity": acc["identity"]["level"],
                      "also": [{"play": c["play"], "play_name": PLAYS[c["play"]]["name"], "headline": c["headline"], "expected": c["expected"]} for c in cs[1:4]],
                      "message": best.get("message") or message(best["play"], acc, best, who)})
    for l in leads["prospects"]:
        aid = l["account_id"]
        if (aid, "NEW_LEAD") in hidden or not l["triggers"]:
            continue
        r, t = rt["NEW_LEAD"]["rate"], l["triggers"][0]
        val, sure = l["est_value"], round(l["score"] / 100, 2)
        c = {"play": "NEW_LEAD", "value": val, "urgency": 1.2 if days_ago(t["date"]) <= 30 else 0.9, "sure": sure, "headline": t["title"], "why": l["reasoning"][:2], "evidence": l["evidence"][:4],
             "lines": [_line(b["sku"], 1) for b in l["recommended_bundle"][:2]], "rate": r, "expected": round(val * r * sure, 2)}
        items.append({**c, "score": c["expected"] * c["urgency"], "id": f"{aid}:NEW_LEAD", "account_id": aid, "name": l["name"], "kind": "prospect", "vertical": l["vertical"], "area": l["area"], "city": l["city"],
                      "pin": l["pin"], "health": None, "contact": None, "play_name": PLAYS["NEW_LEAD"]["name"], "go": "message", "working": (aid, "NEW_LEAD") in worked, "stage": None, "identity": None, "also": [],
                      "message": lead_message(l)})
    items.sort(key=lambda i: (-i["score"], i["account_id"]))
    for n, i in enumerate(items, 1):
        i["rank"] = n
        i["score"] = round(i["score"])
    by: dict[str, dict[str, Any]] = {}
    for i in items:
        b = by.setdefault(i["play"], {"play": i["play"], "name": i["play_name"], "about": PLAYS[i["play"]]["about"], "count": 0, "value": 0.0, "expected": 0.0, **rt[i["play"]]})
        b["count"] += 1; b["value"] += i["value"]; b["expected"] += i["expected"]
    top = items[:10]
    return {"as_of": REFERENCE_DATE.isoformat(), "items": items, "plays": sorted(by.values(), key=lambda b: -b["expected"]), "rates": rt, "prior_weight": PRIOR_WEIGHT,
            "summary": {"actions": len(items), "expected_total": round(sum(i["expected"] for i in items), 2), "expected_top10": round(sum(i["expected"] for i in top), 2),
                        "value_top10": round(sum(i["value"] for i in top), 2), "stuck": sum(1 for i in items if i["play"] == "FIX_FIRST"),
                        "stuck_value": round(sum(i["value"] for i in items if i["play"] == "FIX_FIRST"), 2)}}
