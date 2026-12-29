"""Finding new customers: check a list of companies against the ones we know, rank the new ones, say what to
pitch first, and say where to look for more. Checking a list saves nothing."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache
from statistics import median
from typing import Any

from . import opportunities, pins
from .entity_resolution import BLOCKED_DOMAINS, CITY_ALIASES, different_business, different_town, fold_name, name_similarity, normalize_phone, resolve
from .gstin_utils import STATE_CODES, validate_gstin
from .importer import SYNONYMS, STATE_BY_NAME, ImportError_, _norm_header, parse_file
from .pipeline import State
from .dataset import CATALOG
from .workflows import days_ago, inr

MAX_ROWS = 1000
BATCH = 50
FIELDS = ("name", "gstin", "email", "phone", "city", "state", "pin", "contact_name", "contact_title", "vertical", "website", "note")
NOTE_HEADERS = {"note", "notes", "remark", "remarks", "requirement", "requirements", "interest", "interested in", "looking for", "enquiry", "inquiry", "query", "message",
                "comment", "comments", "product", "product name", "item", "description", "subject", "news"}

# What the words in a row say about the kind of buyer. Schools first: "drone academy" teaches, it does not farm.
FIELD_WORDS: list[tuple[str, str]] = [
    ("STEAM/University Robotics Labs", r"school|college|universit|institut|academy|polytechnic|vidyala|education|\bstea?m\b|tinkering|\blabs? setup|\biit\b|\bnit\b|student"),
    ("Medical Robotics", r"medic|health|surgi|hospital|rehab|diagnost|biotech|prosthe"),
    ("Defense/Aerospace R&D", r"defen[cs]e|\bdrdo\b|aerospace|\baero\b|space|satellite|missile|military|surveillance"),
    ("Warehouse AMR", r"warehous|logistic|\bamrs?\b|\bagvs?\b|fulfil|intralog|mobile robot"),
    ("Agri-Drones", r"drone|\buavs?\b|agri|farm|crop|survey|spray"),
    ("Factory Automation", r"automat|factory|industr|machine|manufactur|weld|assembl|inspect|cobot|\bplc\b"),
]
ANY_ROBOTS = r"robotic|robots?\b"  # says nothing about which kind, so it is only used when nothing else fits
WANTS: list[tuple[str, str]] = [
    ("JETSON-AGX-ORIN-64", r"\bagx\b"), ("JETSON-ORIN-NX-16", r"orin nx|jetson nx"), ("JETSON-ORIN-NANO-SUPER", r"jetson|orin nano|edge ai|gpu board"), ("SIMA-DEVKIT-3", r"\bsima\b"),
    ("RPI5-8G-IND", r"raspberry|\brpi\b"), ("ESP32-S3-AI-MIC", r"esp ?-?32|microcontroller|iot board"), ("LIDAR-SS-2D3D", r"\blidars?\b"), ("ARDUCAM-STEREO-IND", r"stereo|depth camera|machine vision|arducam"),
    ("COBOT-6DOF-KIT", r"cobot|robot(ic)? arm|6.?dof"), ("DRONE-SURVEY-KIT", r"\b(drone|uav) (kit|frame)s?|(needs?|wants?|buy|looking for) [\w ]{0,20}(drone|uav)|^\W*(survey )?(drone|uav)s?\b"), ("TR-0615-BLDC-4PK", r"bldc|brushless|drone motor"), ("YIHUA-938D", r"solder"),
    ("SVC-3DP-BATCH", r"3d.?print"), ("SVC-PCB-STACK", r"\bpcbs?\b"), ("SVC-BUILDBOX", r"\blab setup|turnkey|kits? for (students|school|lab)"), ("SVC-BULK-SOURCING", r"bulk sourc|sourcing contract"),
]
MONEY = r"funding|raised|series [a-d]\b|seed round|grant|tender|expan|new (plant|lab|facility|campus)|hiring|budget"
WHY = {"SAME_PAN_RULE": "same PAN", "EXACT_VALID_GSTIN": "same GSTIN", "SAME_PAN_MULTI_STATE": "same PAN, another state", "CORPORATE_DOMAIN": "same e-mail domain", "SAME_PERSONAL_EMAIL": "same e-mail address",
       "NAME_SIMILARITY": "similar name", "DIRECT_PHONE": "same phone", "CITY_PIN_PROXIMITY": "same area", "ONLY_CANDIDATE": "same name in the same state, and nobody else fits",
       "SAME_NAME_UNCLEAR": "same name, but nothing else to prove it", "CONFLICTING_VALID_PAN": "looks alike, but the GSTIN belongs to a different company", "DIFFERENT_BUSINESS_WORD": "different kind of business in the name"}

# Public places to find buyers. Facts were read on the linked pages on 24 Dec 2026.
PLACES: list[dict[str, Any]] = [
    {"who": "Schools getting an Atal Tinkering Lab", "fits": "STEAM/University Robotics Labs",
     "why": "The government is adding 50,000 labs over five years from 2025. Each school can get up to ₹10 lakh to set one up, and the list includes robotics kits, drone kits, controller boards and a 3D printer.",
     "links": [{"label": "Government note, Dec 2025", "url": "https://pib.gov.in/PressReleasePage.aspx?PRID=2199237"},
               {"label": "Lab guidelines, May 2026", "url": "https://aimapp2.aim.gov.in/atl_application_frp/download/Guidlines%20for%20Setting%20Up%20Lab%20_AIM%208_May_2026_V3.pdf"}]},
    {"who": "Engineering colleges with an AICTE IDEA Lab", "fits": "STEAM/University Robotics Labs",
     "why": "AICTE published the first 49 colleges with city and state in 2021, and invited 150 more to apply in 2022-23. Robocraze already has a page for these colleges.",
     "links": [{"label": "First list", "url": "https://aicte.gov.in/sites/default/files/IDEALAB_RESULT.pdf"}]},
    {"who": "Government buyers on GeM", "fits": None, "why": "Open tenders are public. Search for robot, drone, 3D printer, Jetson and lab equipment.",
     "links": [{"label": "GeM tenders", "url": "https://eprocure.gov.in/cppp/gemtender"}]},
    {"who": "Startups in robotics, drones and AI", "fits": "Warehouse AMR", "why": "The Startup India directory lists recognised startups by state and city.",
     "links": [{"label": "Startup India directory", "url": "https://www.startupindia.gov.in/content/sih/en/search.html"}]},
    {"who": "Your own IndiaMART enquiries and trade fair visitors", "fits": None, "why": "They already showed interest. Export them and check the list here before anyone else calls.", "links": []},
]


# --------------------------------------------------------------------------- reading a list
def _field_of(header: str) -> str | None:
    n = _norm_header(header)
    if n in NOTE_HEADERS:
        return "note"
    for f in FIELDS[:-1]:
        if n == f.replace("_", " ") or n in SYNONYMS.get(f, []):
            return f
    return None


@lru_cache(maxsize=1)
def _cities() -> dict[str, str | None]:
    """Lower-case city or district name -> state code. A name found in two states keeps no state."""
    out: dict[str, str | None] = {}
    for p in pins.directory().values():
        d = (p["district"] or "").lower()
        if len(d) > 2:
            out[d] = p["state_code"] if out.get(d, p["state_code"]) == p["state_code"] else None
    for name, districts in pins.CITY_DISTRICTS.items():
        out[name] = next((code for d, code in list(out.items()) if code and d.startswith(districts)), None)
    for alias, real in CITY_ALIASES.items():
        out.setdefault(alias, out.get(real))
    return out


def _loose_line(line: str) -> dict[str, str]:
    """'Shree Drones, Coimbatore, 98xxxxxx10, wants LiDAR': the name comes first, the rest is recognised by its shape."""
    row: dict[str, str] = {}
    notes: list[str] = []
    for i, part in enumerate(p.strip() for p in re.split(r"[\t,;|]| - ", line)):
        if not part:
            continue
        squeezed = re.sub(r"[\s-]", "", part)
        if "@" in part and re.fullmatch(r"\S+@\S+\.\w+", part):
            row.setdefault("email", part)
        elif re.fullmatch(r"\d{2}[A-Za-z]{5}\d{4}[A-Za-z]\w{3}", squeezed):
            row.setdefault("gstin", squeezed)
        elif re.fullmatch(r"[1-9]\d{5}", squeezed):
            row.setdefault("pin", squeezed)
        elif re.fullmatch(r"\+?\d{10,13}", squeezed):
            row.setdefault("phone", part)
        elif "name" not in row:
            row["name"] = part
        elif part.lower() in _cities() and "city" not in row:
            row["city"] = part
        else:
            notes.append(part)
    if notes:
        row["note"] = ", ".join(notes)
    return row


def read_list(text: str | None = None, filename: str | None = None, content: bytes | None = None) -> list[dict[str, str]]:
    """Rows with our field names. Raises ImportError_ with a sentence the person can act on."""
    if content is None:
        text = (text or "").strip()
        if not text:
            raise ImportError_("Paste some companies or choose a file first")
        first = re.split(r"[\t,;|]", text.splitlines()[0])
        if sum(1 for h in first if _field_of(h)) < 2 and _field_of(first[0]) != "name":
            lines = [x for x in text.splitlines() if x.strip()]
            if len(lines) > MAX_ROWS:
                raise ImportError_(f"That is more than {MAX_ROWS} companies. Split the list")
            return [_loose_line(x) for x in lines]
        filename, content = "list.csv", text.encode()
    headers, body = parse_file(filename or "list.csv", content, MAX_ROWS + 1)
    cols: dict[str, str] = {}
    for h in headers:
        f = _field_of(h)
        if f and f not in cols:
            cols[f] = h
    if "name" not in cols:
        raise ImportError_("No company name column was found. Name one column Company")
    return [{f: (r.get(h) or "").strip() for f, h in cols.items() if (r.get(h) or "").strip()} for r in body]


def _record(i: int, row: dict[str, str]) -> dict[str, Any]:
    gstin = re.sub(r"[\s-]", "", row.get("gstin", "")).upper() or None
    pin = pins.clean(row.get("pin")) or None
    city = row.get("city")
    known = pins.lookup(pin)
    state = STATE_BY_NAME.get(row.get("state", "").lower()) or (gstin[:2] if gstin and validate_gstin(gstin)["valid"] else None) or (known or {}).get("state_code") or _cities().get((city or "").lower())
    email = (row.get("email") or "").lower()
    return {"record_id": f"ROW-{i:05d}", "seq": 10_000_000 + i, "source": "PUBLIC_EVIDENCE", "name": row.get("name", "")[:255], "gstin": gstin, "email": email if re.fullmatch(r"\S+@\S+\.\w+", email) else None,
            "phone": normalize_phone(row.get("phone")), "city": city, "area": None, "state_code": state, "pin": pin, "contact_name": row.get("contact_name"), "contact_title": row.get("contact_title"),
            "vertical": row.get("vertical"), "website": re.sub(r"^https?://", "", (row.get("website") or "").lower()).split("/")[0] or None, "payload": {}, "note": row.get("note", "")[:1000]}


# --------------------------------------------------------------------------- what similar customers did
def profiles(state: State) -> dict[str, dict[str, Any]]:
    """Per industry: how customers there started and what became of them."""
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in state.active_accounts():
        if a["invoices"]:
            by[a["vertical"]].append(a)
    out = {}
    for v, accs in by.items():
        if v == "Unclassified":
            continue
        firsts = [min(a["invoices"], key=lambda i: i["date"]) for a in accs]
        started = Counter(s for f in firsts for s in {l["sku"] for l in f["lines"]} if s in CATALOG)
        out[v] = {"vertical": v, "customers": len(accs), "first_order": round(median(f["amount"] for f in firsts), 2), "lifetime": round(median(a["lifetime_revenue"] for a in accs), 2),
                  "again": sum(1 for a in accs if len(a["invoices"]) > 1), "starts_with": [{"sku": s, "name": CATALOG[s]["name"], "count": n} for s, n in started.most_common(3)],
                  "cities": dict(Counter(a["region"] for a in accs).most_common())}
    return out


def _guess_field(rec: dict[str, Any]) -> tuple[str | None, str]:
    """(industry, where it came from)."""
    for text, how in ((rec.get("vertical") or "", "list"), (rec["name"], "name"), (rec["note"], "note")):
        t = text.lower()
        for v, words in FIELD_WORDS:
            if t and (t == v.lower() or re.search(words, t)):
                return v, how
    return ("Factory Automation", "name") if re.search(ANY_ROBOTS, rec["name"].lower()) else (None, "")


def _same_name(state: State, rec: dict[str, Any], index: dict[str, list[tuple[str, int]]]) -> int | None:
    """An account with almost the same name, whatever its city. Not proof, but enough to look before calling them new."""
    folded = fold_name(rec["name"])
    best = max(((name_similarity(rec["name"], n), aid) for n, aid in index.get(folded[0][:4] if folded else "", []) if not different_business(folded, fold_name(n)) and not different_town(folded, fold_name(n))), default=(0.0, 0))
    return best[1] if best[0] >= 0.9 else None


def _friend(state: State, rec: dict[str, Any], vertical: str | None) -> dict[str, Any] | None:
    """A satisfied customer in the same field nearby: someone who could introduce us."""
    best = None
    for a in state.active_accounts():
        if a["vertical"] != vertical or not a["invoices"] or any(t["status"] != "Resolved" for t in a["tickets"]):
            continue
        km = pins.km(rec["pin"], a.get("pin"))
        near = km is not None and km <= 60 or bool(rec["city"]) and CITY_ALIASES.get(rec["city"].lower(), rec["city"].lower()) == (a.get("city") or "").lower()
        if near and (best is None or (km or 0, -a["lifetime_revenue"]) < best[0]):
            best = ((km or 0, -a["lifetime_revenue"]), {"account_id": a["account_id"], "name": a["name"], "km": round(km, 1) if km is not None else None})
    return best[1] if best else None


def _rate(state: State, rec: dict[str, Any], prof: dict[str, dict[str, Any]]) -> dict[str, Any]:
    vertical, how = _guess_field(rec)
    p = prof.get(vertical or "")
    note = rec["note"].lower()
    asked = [s for s, w in WANTS if re.search(w, note)]
    if "JETSON-AGX-ORIN-64" in asked or "JETSON-ORIN-NX-16" in asked:
        asked = [s for s in asked if s != "JETSON-ORIN-NANO-SUPER"]
    asked = asked[:3]
    pts, why = 0.0, []
    if asked:
        pts += 35; why.append("Asked for " + " and ".join(opportunities._short(CATALOG[s]["name"]) for s in asked) + ", which we sell")
    if p:
        pts += 10 + 15 * p["lifetime"] / max(x["lifetime"] for x in prof.values())
        why.append(f"{'Their list says' if how == 'list' else 'The ' + how + ' suggests'} {vertical}. We have {p['customers']} such customers and {p['again']} of them ordered again")
    if re.search(MONEY, note):
        pts += 15; why.append("The note mentions new money or growth")
    friend = _friend(state, rec, vertical)
    if friend:
        pts += 15; why.append(f"{friend['name']} is in the same field nearby and has no open problem, so ask them for an introduction")
    work_mail = bool(rec["email"]) and rec["email"].split("@")[-1] not in BLOCKED_DOMAINS
    pts += 5 * work_mail + 5 * bool(rec["phone"])
    if not rec["phone"] and not rec["email"]:
        why.append("No phone or e-mail in the list")
    skus = asked or [s["sku"] for s in (p or {}).get("starts_with", [])[:2]]
    basis = "asked" if asked else "similar" if skus else None
    return {"score": round(min(100, pts)), "level": "Call first" if pts >= 55 else "Worth a call" if pts >= 30 else "Later", "why": why, "vertical": vertical, "vertical_from": how or None,
            "pitch": [{"sku": s, "name": CATALOG[s]["name"]} for s in skus], "pitch_from": basis, "first_order": p["first_order"] if p else None, "introducer": friend,
            "message": opportunities.message("LEAD_ASKED" if asked else "LEAD_LIST", {}, {"headline": " and ".join(opportunities._short(CATALOG[s]["name"]) for s in skus[:2]) or "robotics and edge AI hardware"}, rec["contact_name"])}


# --------------------------------------------------------------------------- the check
def _repeats(recs: list[dict[str, Any]]) -> list[list[str]]:
    """Rows of the list that are the same company: same name in the same state, or a shared GSTIN, phone or e-mail
    with a similar name. Uses lookups, not every pair, so 1,000 schools called 'Government School ...' stay quick."""
    head: dict[str, str] = {}

    def root(x: str) -> str:
        while head[x] != x:
            x = head[x]
        return x

    by_id, seen = {r["record_id"]: r for r in recs}, {}
    for r in recs:
        rid = r["record_id"]
        head[rid] = rid
        name = " ".join(["".join(t.rstrip("s") for t in fold_name(r["name"])), *re.findall(r"\d+", r["name"])]).strip()
        for key in (("name", name, r["state_code"]), ("gstin", r["gstin"]), ("phone", r["phone"]), ("email", r["email"])):
            if not all(key[:2]):
                continue
            other = seen.setdefault(key, rid)
            if key[0] == "name" or name_similarity(r["name"], by_id[other]["name"]) >= 0.6:
                a, b = sorted((root(rid), root(other)))
                head[b] = a
    out: dict[str, list[str]] = defaultdict(list)
    for rid in head:
        out[root(rid)].append(rid)
    return list(out.values())


def _merge(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = dict(rows[0])
    for r in rows[1:]:
        for k in ("email", "phone", "city", "state_code", "pin", "contact_name", "contact_title", "vertical", "gstin", "website"):
            out[k] = out[k] or r[k]
        if r["note"] and r["note"] not in out["note"]:
            out["note"] = f"{out['note']}, {r['note']}".strip(", ")
    return out


def _match(state: State, recs: list[dict[str, Any]], decisions: list[dict[str, Any]], config: dict[str, float] | None) -> tuple[dict[str, list[str]], dict[str, list[dict[str, Any]]]]:
    """({row: our records it was joined to}, {row: compared pairs}). Goes in small batches, because the engine compares
    every pair with a similar start and the rows do not need comparing with each other again."""
    known = list(state.records.values())
    ours: dict[str, list[str]] = {}
    pairs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for i in range(0, len(recs), BATCH):
        batch = {r["record_id"] for r in recs[i:i + BATCH]}
        res = resolve([*known, *recs[i:i + BATCH]], decisions, config)
        for c in res["clusters"]:
            for rid in batch.intersection(c):
                ours[rid] = [m for m in c if m in state.account_of]
        for p in res["pairs"]:
            for a, b in ((p["rec_a"], p["rec_b"]), (p["rec_b"], p["rec_a"])):
                if a in batch:
                    pairs[a].append({**p, "other": b})
    return ours, pairs


def check(state: State, visible: State, rows: list[dict[str, str]], decisions: list[dict[str, Any]], config: dict[str, float] | None) -> dict[str, Any]:
    """Run the list through the same matching engine as everything else. ``visible`` is what this user may see."""
    recs = [_record(i, r) for i, r in enumerate(rows, 1)]
    named = {r["record_id"]: r for r in recs if len(re.sub(r"\W", "", r["name"])) >= 2}
    group = _repeats(list(named.values()))
    merged = {g[0]: _merge([named[m] for m in g]) for g in group}
    first_of = {m: g[0] for g in group for m in g}
    ours_of, pairs = _match(state, list(merged.values()), decisions, config)
    prof = profiles(state)
    items = []
    index: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for n, aid in {(r["name"], state.account_of[rid]) for rid, r in state.records.items() if r.get("name") and rid in state.account_of}:
        if folded := fold_name(n):
            index[folded[0][:4]].append((n, aid))

    def reasons(ps: list[dict[str, Any]]) -> str:
        best = max(ps, key=lambda p: p["score"], default=None)
        return ", ".join(dict.fromkeys(WHY.get(r["signal"]) or r["detail"][0].lower() + r["detail"][1:] for r in best["reasons"] if r["signal"] in WHY or r["signal"].startswith("SENZING"))) if best else ""

    def account(aid: int) -> dict[str, Any]:
        a = visible.accounts.get(aid)
        return {"account_id": aid, "name": a["name"], "kind": a["kind"]} if a else {"account_id": None, "name": None, "kind": state.accounts[aid]["kind"]}

    for i, r in enumerate(recs, 1):
        rid = r["record_id"]
        base = {"row": i, "name": r["name"], "city": r["city"], "note": r["note"], "contact": r["contact_name"], "gstin_ok": validate_gstin(r["gstin"])["valid"] if r["gstin"] else None,
                "given": {k: v for k, v in rows[i - 1].items() if v}}
        if rid not in named:
            items.append({**base, "status": "skipped", "why": ["No company name in this row"]})
            continue
        head = first_of[rid]
        ours = ours_of.get(head, [])
        if ours:
            aid = Counter(state.account_of[m] for m in ours).most_common(1)[0][0]
            acc = account(aid)
            via = reasons([p for p in pairs[head] if p["other"] in ours])
            items.append({**base, "status": "customer" if acc["kind"] == "account" else "known", "account": acc, "why": [via[:1].upper() + via[1:] if via else "Linked through another record of theirs"]})
            continue
        if head != rid:
            row = int(head.split("-")[1])
            items.append({**base, "status": "repeat", "same_as": row, "why": [f"Same company as row {row}"]})
            continue
        maybe = [p for p in pairs[rid] if p["other"] in state.account_of and p["band"] in ("apart", "conflict")]
        rated = _rate(visible, merged[rid], prof)
        for m in sorted((m for m, h in first_of.items() if h == rid and m != rid)):  # a repeat may hold the phone or e-mail that this row lacks
            base["given"] = {**{k: v for k, v in rows[int(m.split("-")[1]) - 1].items() if v}, **base["given"]}
        if merged[rid]["note"]:
            base["given"]["note"] = base["note"] = merged[rid]["note"]
        if maybe:
            best = max(maybe, key=lambda p: p["score"])
            acc = account(state.account_of[best["other"]])
            different = best["band"] == "conflict"
            say = f"{'Looks like' if different else 'Could be'} {acc['name'] or 'a customer of another team'}: {reasons([best])}"
            items.append({**base, **rated, "status": "new" if different else "unsure", "account": None if different else acc, "why": [say, *rated["why"]]})
        elif twin := _same_name(state, r, index):
            acc = account(twin)
            place = state.accounts[twin].get("city")
            items.append({**base, **rated, "status": "unsure", "account": acc, "why": [f"Could be {acc['name'] or 'a customer of another team'}: almost the same name" + (f", but ours is in {place}" if acc["name"] and place else ""), *rated["why"]]})
        else:
            items.append({**base, **rated, "status": "new"})
    n = Counter(x["status"] for x in items)
    new = sorted((x for x in items if x["status"] == "new"), key=lambda x: (-x["score"], x["row"]))
    order = {"new": 0, "unsure": 1, "customer": 2, "known": 3, "repeat": 4, "skipped": 5}
    items.sort(key=lambda x: (order[x["status"]], -x.get("score", 0), x["row"]))
    return {"items": items, "summary": {"rows": len(rows), "new": n["new"], "unsure": n["unsure"], "customer": n["customer"], "known": n["known"], "repeat": n["repeat"], "skipped": n["skipped"],
                                        "call_first": sum(1 for x in new if x["level"] == "Call first")}}


def to_records(items: list[dict[str, Any]], list_name: str) -> list[dict[str, Any]]:
    """New companies as source records, so they enter the graph with their origin written on them."""
    out = []
    for x in items:
        r = _record(x["row"], x["given"])
        asked = x["pitch_from"] == "asked"
        title = ("Asked for " + " and ".join(p["name"] for p in x["pitch"])) if asked else f"On the list: {list_name}"
        out.append({k: r[k] for k in ("source", "name", "gstin", "email", "phone", "city", "state_code", "pin", "contact_name", "contact_title", "website")}
                   | {"vertical": x["vertical"], "_origin": "list", "_raw": x["given"],
                      "payload": {"kind": "Enquiry" if asked else "List", "title": title[:300], "excerpt": f"{x['note']} (list: {list_name})".strip(), "url": None, "confidence": 0.7 if asked else 0.5, "verification": "unverified"}})
    return out


# --------------------------------------------------------------------------- where to find more
def where(state: State) -> dict[str, Any]:
    prof = sorted(profiles(state).values(), key=lambda p: -p["lifetime"])
    asks = []
    for a in state.active_accounts():
        if len(a["invoices"]) < 3 or any(t["status"] != "Resolved" for t in a["tickets"]) or any(i["payment_status"] == "Overdue" for i in a["invoices"]) or days_ago(a["last_order_date"]) > 180:
            continue
        who = a["contacts"][0]["name"] if a["contacts"] else None
        asks.append({"account_id": a["account_id"], "name": a["name"], "vertical": a["vertical"], "city": a["city"], "contact": who, "orders": len(a["invoices"]), "lifetime": a["lifetime_revenue"], "last_days": days_ago(a["last_order_date"]),
                     "why": f"{len(a['invoices'])} orders worth {inr(a['lifetime_revenue'])}, last one {days_ago(a['last_order_date'])} days ago, no open problem, nothing overdue",
                     "message": opportunities.message("REFERRAL", {}, {"headline": a["vertical"]}, who)})
    asks.sort(key=lambda x: -x["lifetime"])
    return {"profiles": prof, "introductions": asks[:8], "places": PLACES, "states": len(STATE_CODES)}


SAMPLE = """Company,Contact,Phone,Email,City,Looking for
VAAYU AUTONOMUS SYSTEMS,Ananya,,,Bangalore,Orin NX modules
Kinetix Warehouse Robotic,,,stores@kinetixwarehouserobotics.in,Bengaluru,
Nilgiri Drone Works,Fathima R,+91 70000 10001,fathima@nilgiridrones.example,Coimbatore,"LiDAR for survey drones, just raised seed round"
nilgiri drones works pvt ltd,,+91 70000 10001,,Coimbatore,
St. Xavier Higher Secondary School,Anita Rao,+91 70000 10002,,Pune,"Tinkering lab setup, robotics kits for students"
Sahyadri Institute of Engineering,Prof. Kale,,robotics@sahyadri-engg.example,Pune,"3D printer and Jetson boards, new lab"
Ganga Medical Devices,Imran,+91 70000 10003,imran@gangamedical.example,Lucknow,
Trident Warehouse Solutions,Joel,+91 70000 10004,joel@tridentwh.example,Chennai,"Lidar and Orin Nano for 12 AMRs"
Om Sai Enterprises,,,,Pune,
Rudra Robotics,,,,Bengaluru,
Bharat Precision Tools,Harpreet,+91 70000 10005,bharatprecision@gmail.com,Ludhiana,Robot arm for machine tending
Quick Print Shop,,+91 70000 10006,,Indore,visiting cards
Garuda Aerial Intelligence,,,,Bengaluru,
,Unknown visitor,+91 70000 10007,,Delhi,left without name
Malabar Marine Robotics,Sreya,+91 70000 10008,sreya@malabarmarine.example,Kochi,"Orin NX, underwater inspection, DRDO grant"
"""
