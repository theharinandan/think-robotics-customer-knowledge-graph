"""Project Radar: a public tender in, a sales opportunity out.

    text -> facts, each with the line it came from -> who is it (the same matching engine as everything else)
         -> parts list -> what they already bought from us -> lines for a quote

Plain rules, no language model, so the same text always gives the same answer and every line can be checked.
What the tender says and what we suggest are never mixed: a suggestion is marked as one and starts unticked.
A tendered quantity is never reduced because the buyer owns some already: a bid has to match what was asked.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any

from . import pins
from .gstin_utils import validate_gstin
from .pipeline import State
from .prospecting import _cities, _guess_field, _record
from .dataset import CATALOG, list_price, today
from .workflows import inr

MAX_TEXT = 60_000
MAX_ITEMS = 60

# Peak AI performance and memory (GB) from nvidia.com, read 29 Dec 2026.
BOARDS = [("JETSON-ORIN-NANO-SUPER", 67, 8), ("JETSON-ORIN-NX-16", 157, 16), ("JETSON-AGX-ORIN-64", 275, 64)]

# What a tender calls it -> what we sell. The first match in the item's own words wins.
SELL: list[tuple[str, str]] = [
    ("JETSON-AGX-ORIN-64", r"\bagx\b"), ("JETSON-ORIN-NX-16", r"orin[\s-]?nx|jetson[\s-]nx"), ("JETSON-ORIN-NANO-SUPER", r"orin[\s-]?nano"), ("SIMA-DEVKIT-3", r"\bsima\b"),
    ("COMPUTE", r"jetson|edge[\s-]?(?:ai|comput\w*)|embedded (?:ai|gpu)|ai (?:comput\w*|accelerator|development|edge|inference)|gpu (?:develop\w*|board|module|kit)|\d+\s*tops\b"),
    ("RPI5-8G-IND", r"raspberry|\brpi\b|single[\s-]board comp\w*|\bsbcs?\b"), ("ESP32-S3-AI-MIC", r"esp[\s-]?32|micro[\s-]?controller|iot (?:dev\w*|board|kit)"),
    ("LIDAR-SS-2D3D", r"\bli-?dars?\b|laser (?:range|scanner)"), ("ARDUCAM-STEREO-IND", r"stereo|depth camera|rgb-?d|3d camera|machine vision camera|arducam"),
    ("COBOT-6DOF-KIT", r"cobots?\b|collaborative robot\w*|robot(?:ic)?s?[\s-](?:arm|manipulator)s?|(?:6|six)[\s-]?(?:dof|axis)"),
    ("DRONE-SURVEY-KIT", r"\bdrones?\b|\buavs?\b|quad-?copter|unmanned aerial"), ("TR-0615-BLDC-4PK", r"\bbldc\b|brushless"), ("YIHUA-938D", r"solder\w*"),
    ("SVC-3DP-BATCH", r"3d[\s-]?print(?:ing|ed)? (?:service|part|job|component)s?"), ("SVC-PCB-STACK", r"\bpcbs? (?:fabricat\w*|assembl\w*|stack\w*|prototyp\w*|manufactur\w*)"),
    ("WS-071-DUAL-EYE-LCD", r"round (?:lcd|display)|(?:double|dual)[\s-]eye"),
]
NEAR = [(r"3d[\s-]?printers?\b", "SVC-3DP-BATCH", "We print parts as a service, but we do not sell the printer")]

# "Also worth offering": only when the tender's own words point to it, and only if they never bought one.
COMPANIONS: list[tuple[str, str, str]] = [
    ("LIDAR-SS-2D3D", r"\bslam\b|navigat\w*|mapping|mobile robot|\bamrs?\b|\bagvs?\b|obstacle", "The project mentions robots that move or map a space, which usually need LiDAR"),
    ("ARDUCAM-STEREO-IND", r"computer vision|machine vision|visual inspection|object detection|pick[\s-]and[\s-]place|bin[\s-]picking", "The project mentions computer vision, which needs a camera"),
    ("JETSON-ORIN-NANO-SUPER", r"\bslam\b|computer vision|deep learning|machine learning|object detection|\bros ?2?\b", "The project mentions AI or ROS work, which needs a computer on the robot"),
    ("YIHUA-938D", r"electronics (?:lab|bench)|circuits?\b|\bpcbs?\b", "Students will build circuits, which needs soldering"),
    ("SVC-3DP-BATCH", r"prototyp\w*|3d[\s-]?print|custom (?:part|mount|chassis)", "The project mentions prototypes, and we can print the parts"),
]

CHECKS: list[tuple[str, str]] = [
    ("Deposit (EMD)", r"\bemd\b|earnest money|bid security"), ("Past experience", r"similar (?:works?|suppl\w*|equipment|items?|goods|projects?)\b|years? of experience|experience of|past (?:experience|performance)"),
    ("Turnover", r"turn-?over"), ("Maker's authorisation", r"authori[sz]ation|\bmaf\b|authori[sz]ed (?:dealer|distributor|reseller)"),
    ("Local content", r"make in india|local (?:content|supplier)|class[\s-]*i\b"), ("Warranty", r"warrant\w*|\bamc\b"),
    ("Delivery time", r"deliver\w* .{0,40}\b(?:days|weeks|months)\b|\b(?:days|weeks) .{0,30}(?:purchase order|supply order)"), ("Installation and training", r"installation|commissioning|training"),
]

_LABELS: dict[str, str] = {
    "title": r"(?:tender |bid |project )?(?:title|subject|name of (?:the )?(?:work|project|supply)|work description|description of work)",
    "org": r"(?:name of (?:the )?)?(?:organi[sz]ation|institution|institute|buyer|purchaser|tender(?:ing)? (?:inviting )?authority|issued by|client|department|company)(?: name)?",
    "ref": r"(?:tender|bid|nit|niq|enquiry|reference|ref)\.?\s*(?:id|no|number|ref(?:erence)?)?\.?(?: no\.?)?",
    "closes": r"(?:bid |tender |last |closing |due |submission |end )*(?:submission|closing|last|due|end) ?(?:date|deadline|end date)?(?: (?:and|&) time)?(?: (?:of|for) (?:bid |tender |online )?(?:submission|receipt)(?: of (?:bids?|tenders?))?)?",
    "published": r"(?:publish\w*|issue|start|tender|bid)(?: start)? date|date of (?:issue|publication)|dated?",
    "budget": r"(?:total |approx\w* )?(?:estimated|project|tender|approx\w*|sanctioned)? ?(?:cost|value|budget|amount|grant)(?: of (?:the )?(?:work|project|tender))?(?: \((?:rs\.?|inr|₹)[^)]*\))?",
    "place": r"(?:delivery|consignee|project)? ?(?:location|address|place(?: of (?:delivery|supply))?|site)|deliver(?:y)? (?:to|at)",
    "contact": r"contact(?: person)?|enquiries",
}
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s./-]+(\d{1,2}|[A-Za-z]{3,9})\.?,?[\s./-]+(\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")
_MONEY = re.compile(r"(₹|\brs\.?|\binr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?|l\b)?", re.I)
# How a quantity is written, surest first: "Raspberry Pi 5 kit, 10 Nos" is ten kits, not five.
_QTY = [re.compile(x, re.I) for x in (
    r"\b(?:qty|quantity)\b\.?\s*(?:\([^)]*\))?\s*[:=\-–]?\s*(\d{1,5})\b", r"\b(\d{1,5})\s*(?:nos?\b\.?|numbers?\b|units?\b|sets?\b|pcs\b\.?|pieces?\b|each\b|ea\b)",
    r"(?<![\w.])[×x]\s?(\d{1,5})\b(?!\s*\w*(?:mm|cm|px|p\b))", r"(?<!pi )\b(\d{1,5})\s*(?:kits?|packs?)\b")]


def _qty(text: str) -> re.Match[str] | None:
    return next((m for x in _QTY if (m := x.search(text))), None)


_BULLET = re.compile(r"^\s*(?:item\s*)?(?:\(?\d{1,2}[.)]|\d{1,2}\s*[|\t]|[-•*▪●]|[a-z][.)])\s*", re.I)
_SKIP = re.compile(r"\bnot (?:required|needed|in scope|part of)\b|\bexclud\w*|\balready (?:available|installed|procured)\b|\bwill be (?:provided|arranged) by (?:the )?(?:buyer|institute|college|department)\b|\bnot to be (?:quoted|supplied)\b", re.I)
_TAIL = re.compile(r"\s+(?:for|with|compatible|suitable|including|used|to (?:be )?(?:mount|hold|connect|carry))\b", re.I)
_ORG_WORDS = r"institut\w*|college|universit\w*|polytechnic|school|academy|foundation|laborator\w*|corporation|authority|limited|ltd|department of|council"


def _money(text: str) -> float | None:
    for sign, num, unit in _MONEY.findall(text):
        v = float(num.replace(",", "")) if num.replace(",", "").replace(".", "", 1).isdigit() else 0.0
        u = unit.lower()
        v *= 1e7 if u.startswith("cr") else 1e5 if u.startswith("l") else 1
        if v >= 1000 and (sign or u or "," in num or v >= 10_000):
            return v
    return None


def _date(text: str) -> str | None:
    """Indian order: day, month, year."""
    for d, m, y, y2, m2, d2 in _DATE.findall(text):
        try:
            if y2:
                return date(int(y2), int(m2), int(d2)).isoformat()
            month = int(m) if m.isdigit() else _MONTHS.get(m[:3].lower(), 0)
            return date(int(y), month, int(d)).isoformat()
        except ValueError:
            continue
    return None


def _labelled(lines: list[str]) -> dict[str, tuple[str, str]]:
    """field -> (value, the whole line). The value may sit on the line below its label."""
    out: dict[str, tuple[str, str]] = {}
    for i, line in enumerate(lines):
        for k, label in _LABELS.items():
            if k in out:
                continue
            m = re.match(rf"\s*(?:\d{{1,2}}[.)]\s*)?(?:{label})\s*(?:[:|\t]|\s[-–]\s)\s*(.*)$", line, re.I)
            if not m:
                continue
            value = m[1].strip(" |:-\t")
            if not value and i + 1 < len(lines) and ":" not in lines[i + 1]:
                value = lines[i + 1].strip()
            if k in ("closes", "published") and not _date(value) or k == "budget" and not _money(value) or not value:
                continue
            out[k] = (value, line.strip())
            break
    return out


def _board(text: str) -> tuple[str | None, str]:
    """The cheapest board that meets the asked TOPS and memory, and one sentence on why."""
    t = re.search(r"(\d{2,4})\s*(?:\+\s*)?tops", text, re.I)
    g = re.search(r"(\d{1,3})\s*gb\b(?!\s*(?:ssd|nvme|emmc|storage|sd\b|micro))", text, re.I)
    tops, gb = int(t[1]) if t else 0, int(g[1]) if g else 0
    if not tops and not gb:
        return BOARDS[0][0], "No performance figure was found, so this is the entry board. Check the specification"
    asked = " and ".join(x for x in (f"{tops} TOPS" if tops else "", f"{gb} GB memory" if gb else "") if x)
    for sku, has, mem in BOARDS:
        if has >= tops and mem >= gb:
            return sku, f"Asked for {asked}. This is our cheapest board that meets it ({has} TOPS, {mem} GB)"
    return None, f"Asked for {asked}, and none of our boards reaches that"


def _ours(sku: str) -> str | None:
    """The product as the loaded catalogue has it: the same code, or the first product whose name fits the same words."""
    if sku in CATALOG:
        return sku
    words = dict(SELL).get(sku)
    return next((k for k, c in CATALOG.items() if words and re.search(words, c["name"], re.I)), None)


def _sku(text: str) -> tuple[str | None, str] | None:
    """What an item line asks for, judged by the thing itself and not by what it is for."""
    head = _TAIL.split(text, maxsplit=1)[0]
    if any(re.search(w, head, re.I) for w, _, _ in NEAR):
        return None
    hits = [(m.start(), sku) for sku, w in SELL if (m := re.search(w, head, re.I))]
    if not hits:
        return None
    sku = min(hits, key=lambda h: h[0])[1]
    named = next((s for _, s in sorted(hits) if s in {b[0] for b in BOARDS}), None)
    if sku == "COMPUTE" and not named:
        return _board(text)
    return (named if sku == "COMPUTE" and named else sku), ""


def _items(lines: list[str], used: set[str]) -> list[dict[str, Any]]:
    """Lines that ask for something. A quantity makes a line an item; so does a bullet that names something we sell."""
    out: list[dict[str, Any]] = []
    for line in lines:
        if line.strip() in used or len(out) >= MAX_ITEMS:
            continue
        bullet = _BULLET.match(line)
        body = line[bullet.end():].strip() if bullet else line.strip()
        cells = [c.strip() for c in re.split(r"\s*[|\t]\s*", body) if c.strip()]
        # in a table the quantity has its own cell, so the description is searched last
        q = next((m for c in sorted(cells, key=len) if (m := _qty(c))), None) if len(cells) > 1 else _qty(body)
        qty = int(q[1]) if q else None
        if qty is None and bullet and len(cells) > 1:  # a table whose heading says "Qty"
            qty = next((int(c) for c in reversed(cells) if re.fullmatch(r"\d{1,5}", c)), None)
        text = max(cells, key=len) if len(cells) > 1 else body
        if q and len(cells) <= 1:
            text = (body[:q.start()] + " " + body[q.end():]).strip()
        text = re.sub(r"\s{2,}", " ", text).strip(" ,;:-–.")
        if not text or not re.search(r"[A-Za-z]{3}", text) or qty == 0:
            continue
        found = _sku(text)
        if any(re.search(w, text, re.I) for _, w in CHECKS) and not found:
            continue
        if _SKIP.search(body):
            if found or qty:
                out.append({"text": text, "quote": line.strip(), "qty": qty, "sku": found[0] if found else None, "state": "skipped", "note": "The tender says this is not needed"})
            continue
        if qty is None and not (bullet and found):
            continue
        if found and found[0]:
            out.append({"text": text, "quote": line.strip(), "qty": qty or 1, "sku": found[0], "state": "sell", "note": found[1], "qty_given": qty is not None})
            continue
        near = next(((s, why) for w, s, why in NEAR if re.search(w, text, re.I)), None)
        tail = next((CATALOG[s]["name"] for s, w in SELL if s in CATALOG and re.search(w, text, re.I)), None)
        out.append({"text": text, "quote": line.strip(), "qty": qty, "sku": None, "state": "other", "note": found[1] if found else near[1] if near else f"It mentions something like our {tail}, but asks for a different thing" if tail else "Not in our catalogue"})
    if any(x["state"] == "sell" for x in out):
        return out
    # a notice in sentences: "supply of 5 LiDAR sensors and 10 Jetson boards"
    for sentence in re.split(r"(?<=[.;])\s+|\n", "\n".join(x for x in lines if x.strip() not in used)):
        if _SKIP.search(sentence):
            out += [{"text": sentence.strip()[:300], "quote": sentence.strip()[:300], "qty": None, "sku": sku, "state": "skipped", "note": "The tender says this is not needed"} for sku, w in SELL if re.search(w, sentence, re.I)][:1]
            continue
        for sku, w in SELL:
            m = re.search(rf"\b(\d{{1,4}})\s+(?:[\w-]+\s+){{0,3}}?(?:{w})", sentence, re.I)
            if m and not re.search(r"\d\s*(?:tops|gb|kg|dof|axis)", m[0], re.I):
                boards = {b[0] for b in BOARDS}
                if sku == "COMPUTE" and any(o["sku"] in boards for o in out):
                    continue  # "Jetson Orin NX" was already read by its full name
                s, note = _board(sentence) if sku == "COMPUTE" else (sku, "")
                if s and not any(o["sku"] == s for o in out):
                    out.append({"text": m[0], "quote": sentence.strip()[:300], "qty": int(m[1]), "sku": s, "state": "sell", "note": note, "qty_given": True})
    return out


def _in_catalogue(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for i in items:
        if i["sku"]:
            i["sku"] = _ours(i["sku"])
            if not i["sku"] and i["state"] == "sell":
                i.update(state="other", note="Not in our catalogue")
    return items


def read(text: str) -> dict[str, Any]:
    """What the tender says. Every fact keeps the line it was read from."""
    lines = [x.rstrip() for x in text[:MAX_TEXT].replace("\r", "").split("\n") if x.strip()]
    found = _labelled(lines)
    if "org" not in found:
        top = next((x.strip() for x in lines[:12] if re.search(rf"\b(?:{_ORG_WORDS})\b", x, re.I) and (len(x) < 140 and not _qty(x) or re.search(r"\binvit", x, re.I))), None)
        if top:
            found["org"] = (top, top)
    for k, words, ok in (("budget", r"(?:estimated|tender|project) (?:cost|value)|budget", _money), ("closes", r"(?:last|closing|due) date|on or before|not later than", _date)):
        if k not in found:  # not on a line of its own
            for x in lines:
                m = re.search(rf"\b(?:{words})\b([^\n]{{0,80}})", x, re.I)
                if m and ok(m[1]):
                    found[k] = (m[1], x.strip())
                    break
    org = found.get("org", ("", ""))[0]
    whole = "\n".join(lines)
    pin = next((p for p in re.findall(r"(?<!\d)([1-9]\d{2}\s?\d{3})(?!\d)", " ".join([found.get("place", ("", ""))[0], org, whole])) if pins.lookup(pins.clean(p))), None)
    cities = _cities()
    near = " ".join([org, found.get("place", ("", ""))[0]]).lower()
    city = next((w for w in re.findall(r"[a-z]+(?: [a-z]+)?", near) + re.findall(r"[a-z]+", near) if len(w) > 3 and cities.get(w)), None)
    org = re.split(r"\s+(?:invites?|requires?|proposes?|intends?|is inviting|has invited)\b", org, maxsplit=1, flags=re.I)[0]
    org = re.sub(r"^(?:office of )?(?:the )?(?:registrar|principal|director|dean|head|chairman|secretary|(?:purchase|stores?|procurement) (?:officer|section|department|in-?charge))\s*(?:,|\bof\b|-)\s*(?:the )?", "", org, flags=re.I) or org
    while (m := re.search(r"^(.{4,}?)\s*[,(-]\s*([A-Za-z ]+)\)?\s*$", org)) and m[2].strip().lower() in cities:
        org = m[1]  # "Kaveri Instt. of Technology, Bangalore": the place is not part of the name
    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", whole)
    gstin = next((g for g in re.findall(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\w{3}\b", whole) if validate_gstin(g)["valid"]), None)
    phone = re.search(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", whole)
    title = found.get("title", ("", ""))[0] or next((x.strip() for x in lines if re.search(r"\b(?:supply|procurement|tender for|setting up|establishment)\b", x, re.I) and len(x) < 220), "")
    closes = _date(found["closes"][0]) if "closes" in found else None
    used = {v[1] for v in found.values() if not re.search(r"\binvit", v[1], re.I)}  # a notice in one sentence also names the goods
    return {"title": title, "org": re.sub(r"\s+", " ", org).strip(" ,.-"), "ref": found.get("ref", ("", ""))[0], "closes": closes, "days_left": (date.fromisoformat(closes) - today()).days if closes else None,
            "published": _date(found["published"][0]) if "published" in found else None, "budget": _money(found["budget"][0]) if "budget" in found else None,
            "city": city.title() if city else None, "pin": pins.clean(pin) if pin else None, "email": email[0].lower() if email else None, "phone": phone[0] if phone else None, "gstin": gstin,
            "from": {k: v[1] for k, v in found.items()}, "items": _in_catalogue(_items(lines, used)),
            "checks": [{"what": what, "line": line.strip()[:300]} for what, w in CHECKS if (line := next((x for x in lines if re.search(w, x, re.I) and not _sku(x)), None))]}


def fingerprint(text: str) -> str:
    return hashlib.sha256(re.sub(r"\W+", " ", text.lower()).strip().encode()).hexdigest()[:24]


def saved_as(state: State, text: str) -> str | None:
    """The record made from this same tender, if someone saved it before."""
    fp = fingerprint(text)
    return next((rid for rid, r in state.records.items() if (r.get("payload") or {}).get("tender") == fp), None)


def row(t: dict[str, Any]) -> dict[str, str]:
    """The organisation as one row for the matching engine."""
    return {k: v for k, v in {"name": t["org"], "city": t["city"], "pin": t["pin"], "email": t["email"], "phone": t["phone"], "gstin": t["gstin"], "note": t["title"][:500]}.items() if v}


def plan(t: dict[str, Any], text: str, acc: dict[str, Any] | None) -> dict[str, Any]:
    """The parts list beside what this customer already bought from us."""
    have = {s["sku"]: s for s in (acc or {}).get("skus", [])}
    waiting = {i["sku"] for r in (acc or {}).get("rfqs", []) if r["status"] in ("Open", "Quoted", "Abandoned BOM") for i in r["items"]}

    def line(sku: str, qty: int, **more: Any) -> dict[str, Any]:
        h = have.get(sku)
        return {"sku": sku, "name": CATALOG[sku]["name"], "qty": qty, "unit_price": list_price(sku), "owned": h["qty"] if h else 0, "evidence": h["evidence"][:1] if h else [], "waiting": sku in waiting, **more}
    parts: dict[str, dict[str, Any]] = {}
    for i in t["items"]:
        if i["state"] != "sell":
            continue
        if i["sku"] in parts:  # asked for on two lines
            parts[i["sku"]]["qty"] += i["qty"]
            parts[i["sku"]]["asked"].append(i["quote"])
        else:
            parts[i["sku"]] = line(i["sku"], i["qty"], asked=[i["quote"]], note=i["note"], qty_given=i["qty_given"])
    extra, has = [], []
    compute = {_ours(c) for c in [*(b[0] for b in BOARDS), "SIMA-DEVKIT-3"]} - {None}
    unwanted = {i["sku"] for i in t["items"] if i["state"] == "skipped"}
    for code, words, why in COMPANIONS:
        m, sku = re.search(words, text, re.I), _ours(code)
        if not m or not sku or sku in parts or sku in unwanted or sku in compute and compute & set(parts):
            continue
        same = [s for s in (compute if sku in compute else {sku}) if s in have]
        if same:
            has.append({"sku": same[0], "name": CATALOG[same[0]]["name"], "owned": have[same[0]]["qty"], "evidence": have[same[0]]["evidence"][:1]})
        else:
            extra.append(line(sku, 1, note=f"{why} (“{m[0]}”)"))
    return {"parts": list(parts.values()), "extra": extra, "has": has, "others": [{k: i[k] for k in ("text", "qty", "note", "quote")} for i in t["items"] if i["state"] == "other"],
            "skipped": [{k: i[k] for k in ("text", "quote")} for i in t["items"] if i["state"] == "skipped"]}


def to_record(t: dict[str, Any], text: str) -> dict[str, Any]:
    """The tender as a public-evidence record, so it joins the customer's graph with its origin written on it."""
    r = _record(1, row(t))
    names = list(dict.fromkeys(CATALOG[i["sku"]]["name"] for i in t["items"] if i["state"] == "sell"))
    seen = t["published"] if t["published"] and t["published"] <= today().isoformat() else today().isoformat()
    excerpt = "; ".join(x for x in (f"Closes {t['closes']}" if t["closes"] else "", f"Budget {inr(t['budget'])}" if t["budget"] else "", f"Asks for {', '.join(names)}" if names else "", f"Ref {t['ref']}" if t["ref"] else "") if x)
    return {k: r[k] for k in ("source", "name", "gstin", "email", "phone", "city", "state_code", "pin", "website")} | {
        "vertical": _guess_field(r)[0], "event_date": seen, "_origin": "manual", "_raw": row(t),
        "payload": {"kind": "Tender", "title": (t["title"] or f"Tender from {t['org']}")[:300], "excerpt": excerpt[:1000], "url": None, "confidence": 0.8, "verification": "unverified", "tender": fingerprint(text)}}


SAMPLE = """NOTICE INVITING TENDER
Name of Organisation: Kaveri Instt. of Technology, Bangalore
Tender No: KIT/ROB/2026/017
Name of Work: Supply of equipment for a new Autonomous Robotics Teaching Laboratory
Published Date: 01-12-2026
Bid Submission End Date: 15-01-2027 03:00 PM
Estimated Cost: Rs. 28,00,000
Delivery Location: Centre for Robotics, Bellandur, Bengaluru 560103

About the project
The laboratory will train 60 students a year in ROS 2, SLAM and navigation for mobile robots, computer vision and object detection.
Ten student workstations will be set up. Students will build and test their own prototypes.

Schedule of Requirements
Sl. No | Description | Quantity
1 | Edge AI computing kit, minimum 60 TOPS, 8 GB memory | 10 Nos
2 | 2D/3D LiDAR sensor, solid state, for mobile robot navigation | 4 Nos
3 | 6-axis collaborative robot arm for teaching | 1 No
4 | Raspberry Pi 5 kit, 8 GB | 10 Nos
5 | 3D printer, FDM, build volume 250 mm or more | 2 Nos
6 | Student workbench with power outlets | 10 Nos
7 | Soldering stations: not required, already available in the laboratory

Terms and Conditions
EMD of Rs. 56,000 to be submitted as a demand draft before bid opening.
The bidder must submit the manufacturer's authorisation for items 1 to 3.
Bidder should have supplied similar equipment to at least two institutions in the last three years.
Delivery and installation within 45 days of the purchase order.
Warranty of at least 12 months on all items.
"""
