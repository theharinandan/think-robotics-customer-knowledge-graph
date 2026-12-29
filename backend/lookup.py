"""One box that takes whatever the salesperson has: a half-remembered name, a GSTIN read over the phone,
an e-mail, a phone number, a PIN or a plain question.

The answer is always one of three: ``found``, ``maybe`` (with the reason and what would settle it) or
``unknown`` (with what was checked). It never picks one company when the evidence fits several.
"""
from __future__ import annotations

import re
from typing import Any

from . import confidence, pins
from . import database as db
from .entity_resolution import BLOCKED_DOMAINS, CITY_ALIASES, LEGAL_STOP, extract_domain, name_similarity, normalize_name, normalize_phone
from .gstin_utils import state_name, validate_gstin
from .pipeline import State
from .places import edit_distance as _edit
from .dataset import CATALOG, on_change
from .seed_data import HUBS
from .workflows import FILLER, GEO_TERMS, PRODUCT_TERMS, STOP, VERTICAL_TERMS, account_signals, discover_leads, inr, parse_territory_query, territory_query

FOUND, MAYBE, UNKNOWN = "found", "maybe", "unknown"


def _day(d: str) -> str:
    y, m, day = d[:10].split("-")
    return f"{int(day)} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(m) - 1]} {y}"


def _hit(a: dict[str, Any], conf: float, why: list[str]) -> dict[str, Any]:
    return {"account_id": a["account_id"], "kind": a["kind"], "name": a["name"], "vertical": a["vertical"], "area": a.get("area"),
            "city": a.get("city"), "pin": a.get("pin"), "revenue": a["lifetime_revenue"], "confidence": round(conf, 2), "level": confidence.label(conf), "why": why}


def _answer(kind: str, status: str, headline: str, hits: list[dict[str, Any]] = (), checked: list[str] = (),
            settle: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"read_as": kind, "status": status, "headline": headline, "matches": list(hits), "checked": list(checked), "settle": settle, **extra}


def _named(state: State) -> list[dict[str, Any]]:
    return [a for a in state.accounts.values() if a["kind"] != "unresolved"]


# --------------------------------------------------------------------------- identifiers
def _gstin(state: State, raw: str) -> dict[str, Any]:
    g = re.sub(r"[\s\-.]", "", raw).upper()
    rep = validate_gstin(g)
    checked = [f"GSTIN format and check digit: {'pass' if rep['valid'] else 'fail (' + '; '.join(rep['errors']) + ')'}"]
    accs = _named(state)
    if rep["valid"]:
        for a in accs:
            if any(b["gstin"] == g for b in a["gstin_branches"]):
                return _answer("GSTIN", FOUND, a["name"], [_hit(a, 0.98, [f"GSTIN {g} is on their records"])], checked)
        checked.append("Exact GSTIN in every source: none")
        for a in accs:
            if a.get("pan") == rep["pan"]:
                return _answer("GSTIN", FOUND, a["name"], [_hit(a, 0.92, [f"Same PAN {rep['pan']}", f"New branch: we have no record of them in {state_name(g[:2])} yet"])],
                               checked + ["PAN inside the GSTIN: match"], new_branch=True)
        return _answer("GSTIN", UNKNOWN, "A valid GSTIN, but nobody we know", [], checked + ["PAN inside the GSTIN: none"],
                       "Ask for the company name and look it up on the GST portal.")
    near = []
    for a in accs:
        for b in a["gstin_branches"]:
            d = _edit(g, b["gstin"], 2)
            if 0 < d <= 2:
                near.append((d, a, b["gstin"]))
    near.sort(key=lambda x: (x[0], x[1]["account_id"]))
    if near:
        hits, seen = [], set()
        for d, a, k in near:
            if a["account_id"] not in seen:
                seen.add(a["account_id"])
                diff = [i + 1 for i, (x, y) in enumerate(zip(g, k)) if x != y] if len(g) == len(k) else []
                hits.append(_hit(a, 0.80 if d == 1 else 0.60, [f"{d} character{'s' if d > 1 else ''} away from their GSTIN {k}" + (f" (position {', '.join(map(str, diff))})" if diff else "")]))
        return _answer("GSTIN", MAYBE, "That GSTIN has a typing mistake. Did you mean:", hits[:3], checked, "Read the GSTIN back to them and confirm the highlighted character.")
    return _answer("GSTIN", UNKNOWN, "That is not a valid GSTIN and nothing close to it is on file", [], checked + ["GSTINs one or two characters away: none"],
                   "Ask them to resend it. The 15th character is a check digit, so a mistake always shows.")


def _pan(state: State, raw: str) -> dict[str, Any]:
    p = raw.upper()
    for a in _named(state):
        if a.get("pan") == p:
            return _answer("PAN", FOUND, a["name"], [_hit(a, 0.96, [f"PAN {p}, {len(a['gstin_branches'])} GST registration(s)"])])
    return _answer("PAN", UNKNOWN, "No customer has that PAN", [], ["PAN inside every valid GSTIN: none"], "Ask for the full GSTIN.")


def _email(state: State, full: State, raw: str) -> dict[str, Any]:
    e = raw.strip().lower()
    dom = e.split("@", 1)[1]
    owners = {aid for rid, r in full.records.items() if (r.get("email") or "").lower() == e for aid in [full.account_of.get(rid)] if aid}
    owners |= {a["account_id"] for a in _named(full) for c in a["contacts"] if c["email"].lower() == e}
    free = dom in BLOCKED_DOMAINS
    checked = [f"This exact e-mail on any record: {len(owners) or 'none'}"]
    if len(owners) > 1:
        hits = [_hit(state.accounts[o], 0.45, ["Their records carry this same e-mail"]) for o in sorted(owners) if o in state.accounts]
        return _answer("e-mail", UNKNOWN, f"{len(owners)} different customers have used this e-mail, so it cannot say which one", hits[:5], checked,
                       "Ask for the company name or GSTIN.")
    if len(owners) == 1:
        o = next(iter(owners))
        if o in state.accounts:
            a = state.accounts[o]
            return _answer("e-mail", FOUND if not free else MAYBE, a["name"] if not free else "Probably this customer:",
                           [_hit(a, 0.75 if free else 0.95, ["Personal e-mail, seen only on this customer's records" if free else "A known contact of theirs"])], checked,
                           "It is a personal address. Confirm the company before you share prices." if free else None)
    if free:
        return _answer("e-mail", UNKNOWN, f"{dom} is a free or reseller address, so it says nothing about the company", [], checked + ["Company domain: not usable"],
                       "Ask which company they work for.")
    users = [a for a in _named(full) if any((full.records[r].get("email") or "").lower().endswith("@" + dom) for r in a["record_ids"]) or a.get("domain") == dom]
    checked.append(f"Company domain {dom}: {len(users) or 'none'}")
    if len(users) == 1 and users[0]["account_id"] in state.accounts:
        return _answer("e-mail", FOUND, users[0]["name"], [_hit(users[0], 0.85, [f"New person on their own e-mail domain {dom}"])], checked, new_contact=True)
    if len(users) > 1:
        return _answer("e-mail", UNKNOWN, f"{len(users)} companies share the domain {dom}", [_hit(a, 0.45, ["Uses this domain"]) for a in users if a["account_id"] in state.accounts][:5], checked, "Ask for the GSTIN.")
    return _domain(state, dom, "e-mail", checked)


def _domain(state: State, dom: str, kind: str = "website", checked: list[str] = ()) -> dict[str, Any]:
    checked = list(checked)
    if kind == "website":
        hits = [a for a in _named(state) if dom in {a.get("domain"), extract_domain(None, a.get("website"))}]
        if len(hits) == 1:
            return _answer(kind, FOUND, hits[0]["name"], [_hit(hits[0], 0.9, [f"Their domain is {dom}"])])
        checked.append(f"Domain {dom}: none")
    near = sorted(((d, a["account_id"], a) for a in _named(state) if a.get("domain") and 0 < (d := _edit(dom, a["domain"], 2)) <= 2), key=lambda x: x[:2])
    if near:
        return _answer(kind, MAYBE, "Not an exact match. Did you mean:", [_hit(a, 0.7 if d == 1 else 0.5, [f"Their domain {a['domain']} differs by {d} character{'s' if d > 1 else ''}"]) for d, _i, a in near[:3]],
                       checked, "Check the spelling. Look-alike domains are also used for fraud.")
    return _answer(kind, UNKNOWN, "Nobody we know uses that address", [], checked + ["Domains one or two characters away: none"], "Treat it as a new lead and ask for the GSTIN.")


def _phone(state: State, full: State, raw: str) -> dict[str, Any]:
    ph = normalize_phone(raw)
    owners: dict[int, list[str]] = {}
    for rid, r in full.records.items():
        if ph and normalize_phone(r.get("phone")) == ph and full.account_of.get(rid):
            owners.setdefault(full.account_of[rid], []).append(r["source"])
    checked = [f"This number on any record: {len(owners) or 'none'}"]
    if len(owners) > 1:
        return _answer("phone number", UNKNOWN, f"{len(owners)} different customers list this number (a shared reception or an agent), so it cannot say who is calling",
                       [_hit(state.accounts[o], 0.45, ["Lists this shared number"]) for o in owners if o in state.accounts][:5], checked, "Ask which company they are calling from.")
    if owners:
        o, src = next(iter(owners.items()))
        if o in state.accounts:
            n = len(set(src))
            return _answer("phone number", FOUND, state.accounts[o]["name"], [_hit(state.accounts[o], min(0.95, 0.8 + 0.07 * (n - 1)), [f"On file in {n} system{'s' if n > 1 else ''}, and used by no other customer"])], checked)
        return _answer("phone number", UNKNOWN, "Not a customer in your territory", [], checked, "Ask your manager who owns this account.")
    near = {}
    for rid, r in state.records.items():
        q = normalize_phone(r.get("phone"))
        if q and ph and _edit(ph, q, 1) == 1 and state.account_of.get(rid):
            near[state.account_of[rid]] = q
    if near:
        return _answer("phone number", MAYBE, "Not on file, but one digit away from:", [_hit(state.accounts[a], 0.5, [f"Their number is {q}"]) for a, q in sorted(near.items())][:3], checked, "Read the number back.")
    return _answer("phone number", UNKNOWN, "That number is not on any record", [], checked + ["Numbers one digit away: none"], "Ask for the company name.")


def _pin(state: State, raw: str) -> dict[str, Any]:
    known: dict[str, int] = {}
    for a in state.active_accounts():
        if a.get("pin"):
            known[a["pin"]] = known.get(a["pin"], 0) + 1
    chk = pins.check(raw, customer_pins=known)
    if chk["status"] != "ok":
        reg = chk.get("region") or {}
        head = f"PIN {raw} does not look real" + (f". {reg['prefix']}xxx is {reg.get('district') or ''}{', ' if reg.get('district') else ''}{reg['state']}" if reg else "")
        return _answer("PIN code", MAYBE if chk["suggestions"] else UNKNOWN, head, [], [chk["note"]], "Pick the PIN you meant, or ask for the area name.", pin=chk)
    near = pins.nearest(raw, [a["pin"] for a in _named(state) if a.get("pin")], 8.0)
    dist = dict(near)
    hits = sorted((a for a in _named(state) if a.get("pin") in dist), key=lambda a: (dist[a["pin"]], -a["lifetime_revenue"]))
    matches = [_hit(a, a.get("identity", {}).get("confidence", 0.6), [f"{dist[a['pin']]:g} km away" if dist[a["pin"]] else "In this PIN"]) for a in hits[:12]]
    where = f"{chk['district']}, {chk['state']}"
    return _answer("PIN code", FOUND if hits else UNKNOWN, f"{len(hits)} compan{'y' if len(hits) == 1 else 'ies'} within 8 km of {raw} ({where})" if hits else f"{raw} is in {where}. We have no customers within 8 km", matches,
                   [f"PIN {raw} is a real India Post PIN in {where}"], None if hits else "Open the visit plan and widen the distance.", pin=chk)


# --------------------------------------------------------------------------- names and questions
def _score_names(state: State, q: str) -> list[tuple[float, dict[str, Any], str]]:
    out = []
    toks = set(normalize_name(q))
    compact = "".join(normalize_name(q))
    for a in _named(state):
        names = {a["name"], a.get("legal_name") or ""} | {state.records[r].get("name") or "" for r in a["record_ids"]}
        best, via = 0.0, a["name"]
        for n in names:
            nt = normalize_name(n)
            s = name_similarity(q, n)
            if toks and len(toks) == 1 and nt and len(nt) > 1:
                # one word typed: how well does it fit the most distinctive (first) word of the name
                s = max(min(s, 0.9), 0.9 * name_similarity(q, nt[0]) if len(compact) > 3 else 0.0)
            if compact and compact == "".join(nt):
                s = max(s, 0.97)
            if s > best:
                best, via = s, n
        if best >= 0.5:
            out.append((round(best, 3), a, via))
    return sorted(out, key=lambda x: (-x[0], -x[1]["lifetime_revenue"]))


# Words that show a customer search is meant, not the name of one company.
_SEARCH = re.compile(r"\b(customers?|clients?|accounts?|companies|firms|buy(s|ing|ers?)?|bought|purchas\w*|order(s|ed|ing)?|spen[dt]\w*|us(es|ing)|"
                     r"with|without|not?|never|except|excluding|\w+n['\u2019]?t|who|which|whose|where|top|biggest|largest|visit)\b", re.I)
_AT = re.compile(r"\b(in|near|nearby|around|within|from|at)\b", re.I)
_SMALL = {"in", "near", "nearby", "around", "within", "from", "at", "find", "show", "me", "for"}
_LEGAL_FORM = re.compile(r"\b(pvt|private|ltd|limited|llp|inc)\b", re.I)


def _words(texts: Any) -> set[str]:
    return {w for t in texts for w in re.findall(r"[a-z0-9]+", t.lower())}


# Words that say what a company does or where it is. Many companies share them, so they never identify one.
_TRADE: set[str] = set()


def _trade() -> None:
    _TRADE.clear()
    _TRADE.update(_words([*FILLER, *(t for t, _, _ in PRODUCT_TERMS), *(t for t, _ in VERTICAL_TERMS), *(c["name"] for c in CATALOG.values())]))


on_change(_trade)
_PLACE = _words([*(t for t, _ in GEO_TERMS), *(h["area"] for h in HUBS.values()), *CITY_ALIASES, *CITY_ALIASES.values()])


def _telling(words: list[str], common: set[str]) -> list[str]:
    return [w for w in words if w not in common and w.rstrip("s") not in common]


def _is_name(q: str, facets: list[dict[str, Any]]) -> bool:
    """'Tata Motors' is a company, although 'motors' is also a product. 'Pune drones' and 'who buys motors' are searches."""
    if _SEARCH.search(q) or any(f["type"] not in ("text", "product", "vertical", "geo") for f in facets):
        return False
    left = [w for f in facets if f["type"] == "text" for w in re.findall(r"[a-z0-9]+", str(f["value"]))]
    if not _AT.search(q) and len(q.split()) > 1:  # 'Delphi Automation' is not a search in Delhi
        left += [f["guessed"] for f in facets if f.get("guessed")]
    telling = _telling(left, _TRADE | _PLACE | _SMALL)
    if _AT.search(q):  # 'Tata Motors in Pune' starts with the name; 'drones in Coimbtore' ends with a misspelt place
        first = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in _SMALL][:1]
        telling = [w for w in telling if w in first]
    return bool(_LEGAL_FORM.search(q) or telling)


def _fits(word: str, names: list[str]) -> bool:
    return any(name_similarity(word, n) >= 0.7 for n in names) or (len(word) > 3 and word in "".join(names))


def _question(conn: db.Conn, state: State, q: str) -> dict[str, Any]:
    ql = q.strip().lower()
    people = [(a, c) for a in _named(state) for c in a["contacts"] if ql and c["name"].lower() == ql]
    if people:
        hits = [_hit(a, 0.9 if len(people) == 1 else 0.5, [f"{c['name']}, {c.get('title') or 'contact'}"]) for a, c in people]
        return _answer("person", FOUND if len(people) == 1 else MAYBE, hits[0]["name"] if len(people) == 1 else f"{len(people)} contacts have that name", hits[:5], [], None if len(people) == 1 else "Ask which company they are from.")
    scored = _score_names(state, q)
    facets, _ = parse_territory_query(q)
    structured = [f for f in facets if f["type"] != "text"]
    top = scored[0][0] if scored else 0.0
    is_name = _is_name(q, facets)
    alike, closest = scored, "No name on file is even half similar"
    if is_name or not structured:
        # Sharing only 'Automation' or 'Pune' does not make two names alike: a word that tells companies apart has to fit too.
        own = [w for w in normalize_name(q) if w not in _SMALL]
        own = _telling(own, _TRADE | _PLACE) or _telling(own, FILLER | LEGAL_STOP)
        if own:
            scored = [x for x in scored if x[0] >= 0.97 and "".join(normalize_name(q)) == "".join(normalize_name(x[2])) or any(_fits(w, normalize_name(x[2])) for w in own)]
        top = scored[0][0] if scored else 0.0
        if alike and not scored:
            closest = f"No name on file has a word like '{own[0]}' in it"
    if structured and not is_name and (top < 0.85 or len(structured) >= 2):
        res = territory_query(conn, state, q, structured)
        ignored = [f["value"] for f in facets if f["type"] == "text"]
        read = " + ".join(f["label"] for f in structured)
        n = len(res["rows"])
        hits = [_hit(state.accounts[r["account_id"]], state.accounts[r["account_id"]].get("identity", {}).get("confidence", 0.6), [f"{inr(r['revenue'])} lifetime" + (f", last order {_day(r['last_order'])}" if r["last_order"] else "")]) for r in res["rows"][:25]]
        notes = [f"Did not understand: {' '.join(ignored)}"] if ignored else []
        if not _SEARCH.search(q) and not _AT.search(q) and any(f["type"] != "geo" for f in structured):
            notes.append(f"No company on file is called '{q.strip()}', so this was read as a search")
        if n and len(q.split()) == 1 and structured[0].get("guessed"):
            return _answer("question", MAYBE, f"Did you mean {structured[0]['value']['label']}? {n} customer{'s' if n != 1 else ''} there", hits, [], "If it is a company, ask for its GSTIN.", facets=structured)
        return _answer("question", FOUND if n else UNKNOWN, f"{n} customer{'s' if n != 1 else ''}: {read}" if n else f"No customer matches: {read}", hits,
                       notes, None if n else "Remove one condition.", facets=structured)
    if scored:
        second = next((s for s, a, _v in scored[1:] if a["account_id"] != scored[0][1]["account_id"]), 0.0)
        # 'Medical Devices India' is not proof of 'Sthira Medical Devices': the first word, the one that names them, has to be there.
        led = _fits(normalize_name(scored[0][2])[0], normalize_name(q)) if normalize_name(scored[0][2]) else False
        if top >= 0.80 and top - second >= 0.08 and led:
            s, a, via = scored[0]
            why = [f"Name match {s:.0%}" + (f" with '{via}'" if normalize_name(via) != normalize_name(q) else "")]
            return _answer("company name", FOUND, a["name"], [_hit(a, min(0.95, s), why)], also=[_hit(b, t, [f"Name match {t:.0%}"]) for t, b, _v in scored[1:3] if t >= 0.6])
        close = [(s, a, v) for s, a, v in scored if s >= max(0.6, top - 0.2)][:4]
        if close:
            return _answer("company name", MAYBE, "More than one company fits. Which one?" if len(close) > 1 else "Closest name on file:",
                           [_hit(a, min(s, 0.8) * (0.9 if len(close) > 1 else 1), [f"Name match {s:.0%} with '{v}'"]) for s, a, v in close], [], "The city, PIN or GSTIN will settle it.")
    if scored:
        closest = f"Closest name on file is only {top:.0%} similar ({scored[0][1]['name']})"
    checked = [closest, "Company names, short names, contacts: none"]
    if structured:
        checked.append(f"To search instead, ask for: customers with {' + '.join(f['label'] for f in structured)}")
    return _answer("company name", UNKNOWN, "We have no record of that company", [], checked, "Ask for the GSTIN or website, or add it as a new lead.")


# --------------------------------------------------------------------------- questions about the day, one customer, or new companies
_TODAY = re.compile(r"\b(?:who|whom|what|which)\b.*\b(?:call|visit|meet|contact|do|focus)\b.*\b(?:today|now|first|next|tomorrow|this week)\b|^(?:today|my day|priorit(?:y|ies)|(?:today'?s |my )?(?:calls?|call list|to-?do(?: list)?|tasks?|plan))$|^who (?:should|do|must|can) (?:i|we) (?:call|visit|meet|contact)$", re.I)
_ABOUT: list[tuple[str, re.Pattern[str]]] = [(k, re.compile(p, re.I)) for k, p in (
    ("pitch", r"^what (?:should|can|could|do|to) ?(?:i|we)? ?(?:pitch|sell|offer|recommend|suggest|say)(?: next)? (?:to|for) (.+)$|^(?:pitch|next needs?|what next) (?:to|for|of) (.+)$|^what (?:does|do|will|would) (.+?) (?:need|want|buy)(?: next)?$"),
    ("bought", r"^what (?:did|has|have|does|do) (.+?) (?:buy|bought|purchased?|ordered|order|own)(?: from us| so far| before| last)?$|^(?:purchases?|orders?|order history|last order) (?:of|by|for|from) (.+)$|^(.+?)(?:'s)? (?:purchases|order history|last order)$"),
    ("gstin", r"^(?:gst(?:in)?|gst number|tax id)(?: no| number)? (?:of|for) (.+)$|^(.+?)(?:'s)? (?:gstin|gst(?: no| number)?)$"),
    ("contact", r"^(?:contacts?|contact person|who is the (?:contact|buyer)|whom? (?:do|should) (?:i|we) (?:call|speak to|contact|meet)) (?:of|at|for|in|from) (.+)$|^(.+?)(?:'s)? (?:contacts?|contact person)$"),
    ("like", r"^(?:find |show )?(?:me )?(?:companies|company|customers|firms|others|leads) (?:like|similar to|same as) (.+)$|^(?:similar to|more like) (.+)$"),
    ("brief", r"^(?:tell me (?:more )?about|who (?:is|are)|show(?: me)?|open|find|brief (?:for|on|of|me on)|meeting with|prepare (?:me )?for|details (?:of|for|on)|about) (.+)$"),
)]
_LEADS = re.compile(r"\b(?:new |more )?(?:leads|prospects?)\b|\bnew lead\b|\bnew (?:customers|companies)\b|\bnever (?:ordered|bought)\b", re.I)


def _today(state: State, items: list[dict[str, Any]]) -> dict[str, Any]:
    hits = [_hit(state.accounts[x["account_id"]], x["sure"], [f"{x['play_name']}: {x['headline']}", *x["why"][:1]]) for x in items[:5] if x["account_id"] in state.accounts]
    return _answer("question about today", FOUND if hits else UNKNOWN, f"Call {hits[0]['name']} first" if hits else "Nothing is waiting today", hits, [], "Open Today for the full list and the sum behind each amount." if hits else None)


def _new_companies(state: State, q: str) -> dict[str, Any] | None:
    """'new leads in Hyderabad': companies that never ordered, not customers."""
    rest = _LEADS.sub(" ", q)
    facets, _ = parse_territory_query(rest)
    facets = [f for f in facets if f["type"] in ("geo", "vertical")]
    words = [w for w in re.findall(r"[a-z]+", rest.lower()) if w not in STOP and w not in FILLER and w not in _SMALL and len(w) > 2]
    if words and not facets:
        return None  # a company may be called 'Lead Robotics'
    from .places import matches
    out = []
    for p in discover_leads(state)["prospects"]:
        a = state.accounts.get(p["account_id"])
        if not a or any(f["type"] == "vertical" and f["value"] != a["vertical"] for f in facets):
            continue
        geos = [f["value"] for f in facets if f["type"] == "geo"]
        if geos and not any(g["value"] in (a.get("region"), a.get("city"), a.get("state_code")) or a.get("pin") and g["kind"] not in ("region", "city", "state") and matches(g, a["pin"]) for g in geos):
            continue
        out.append(_hit(a, a.get("identity", {}).get("confidence", 0.6), [t["title"] for t in a["public_signals"][:1]] or ["Has never ordered from us"]))
    read = " + ".join(f["label"] for f in facets)
    return _answer("question about new companies", FOUND if out else UNKNOWN, f"{len(out)} compan{'y' if len(out) == 1 else 'ies'} that never ordered" + (f": {read}" if read else "") if out else f"No new company found: {read}", out[:25], [],
                   "Open Find new customers to see why each one fits." if out else "Remove one condition.", facets=facets)


def _about(conn: db.Conn, state: State, q: str) -> dict[str, Any] | None:
    """A question about one customer: find the customer first, then add the answer. If the name is not certain, only the name question is answered."""
    for what, pattern in _ABOUT:
        m = pattern.match(q.strip(" ?.!"))
        name = next((g for g in m.groups() if g), None) if m else None
        if not name or _SEARCH.search(name):
            continue
        res = _question(conn, state, name)
        if what == "brief" and res["status"] == MAYBE and re.match(r"show|open|find", q.strip(), re.I):
            return None  # 'show me agri' is a search
        if res["read_as"] not in ("company name", "person") or res["status"] == UNKNOWN and what == "brief":
            asks_who = what != "brief" or re.match(r"who|tell|brief|meeting|prepare|about", q.strip(), re.I)
            return res if res["read_as"] == "company name" and asks_who else None
        if res["status"] != FOUND:
            return res
        a, say = state.accounts[res["matches"][0]["account_id"]], []
        if what == "pitch":
            sigs = account_signals(a, state.graph) if a["kind"] == "account" else []
            say = [f"Offer {s['recommended'][0]['name']}: {s['rationale']}" for s in sigs[:3] if s["recommended"]] or ["Nothing on file points to a next need. Ask what they are building next."]
        elif what == "bought":
            say = [f"{s['name']}: {s['qty']}" for s in a["skus"][:6]] or ["They have never ordered from us"]
            if a["last_order_date"]:
                say.insert(0, f"Last order {_day(a['last_order_date'])}")
        elif what == "gstin":
            say = [f"{b['gstin']} ({b['state_name']})" for b in a["gstin_branches"]] or ["No valid GSTIN on file. Ask them for it."]
        elif what == "contact":
            say = [f"{c['name']}" + (f", {c['title']}" if c.get("title") and c["title"] != "—" else "") for c in a["contacts"][:4]] or ["No contact name on file"]
        elif what == "like":
            same = sorted((b for b in _named(state) if b["vertical"] == a["vertical"] and b["account_id"] != a["account_id"]), key=lambda b: (b["kind"] == "account", -b["lifetime_revenue"]))
            own = {s["sku"] for s in a["skus"]}
            hits = []
            for b in same[:12]:
                both = [s["name"] for s in b["skus"] if s["sku"] in own]
                hits.append(_hit(b, b.get("identity", {}).get("confidence", 0.6), ["Never ordered from us" if b["kind"] != "account" else f"Also bought {', '.join(both[:2])}" if both else "Same industry"]))
            n = sum(1 for b in same if b["kind"] != "account")
            return _answer("question", FOUND if hits else UNKNOWN, f"{len(same)} like {a['name']}: {n} new, {len(same) - n} already customers" if hits else f"Nobody else on file is in {a['vertical']}", hits, [f"Same industry as {a['name']} ({a['vertical']})"])
        res["matches"][0]["why"] = say or res["matches"][0]["why"]
        res["read_as"] = "question about one customer"
        return res
    return None


def _sources(a: dict[str, Any], state: State) -> dict[str, Any]:
    """Where an answer comes from: the newest record of each system, and when we last saw the customer."""
    newest: dict[str, tuple[str, str]] = {}
    for rid in a["record_ids"]:
        r = state.records[rid]
        newest[r["source"]] = max(newest.get(r["source"], ("", "")), (r.get("event_date") or "", rid))
    top = sorted(newest.values(), reverse=True)
    ident = a.get("identity") or {}
    return {"records": len(a["record_ids"]), "joined": round(ident["confidence"], 2) if len(a["record_ids"]) > 1 and ident.get("confidence") else None, "systems": len(newest), "last_seen": top[0][0] or None if top else None, "evidence": ["EV-" + rid.split("-")[1] for _, rid in top[:3]]}


def ask(conn: db.Conn, state: State, full: State, q: str, today: Any = None) -> dict[str, Any]:
    q = (q or "").strip()
    compact = re.sub(r"[\s\-.()]", "", q)
    up = compact.upper()
    if not q:
        res = _answer("nothing", UNKNOWN, "Type a name, GSTIN, phone, e-mail, PIN or a question")
    elif re.fullmatch(r"(EV|SRC)-?\d{1,6}", up):
        k = re.sub(r"^(EV|SRC)-?", r"\1-", up)
        rid = state.ev_index.get(k) or (k if k in state.records else None)
        a = state.accounts.get(state.account_of.get(rid, -1)) if rid else None
        res = (_answer("evidence id", FOUND, f"{k} belongs to {a['name']}", [_hit(a, 0.98, [f"{state.records[rid]['source'].replace('_', ' ').title()} record"])], evidence=k) if a
               else _answer("evidence id", UNKNOWN, f"No record {k}"))
    elif "@" in q and re.fullmatch(r"\S+@\S+\.\S+", q):
        res = _email(state, full, q)
    elif re.fullmatch(r"\+?\d{10,13}", compact):
        res = _phone(state, full, compact)
    elif re.fullmatch(r"(PIN(CODE)?:?)?\d{6}", up):
        res = _pin(state, compact[-6:])
    elif re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", up):
        res = _pan(state, up)
    elif 13 <= len(up) <= 16 and up.isalnum() and sum(c.isdigit() for c in up) >= 5 and re.match(r"[0-9OIlSBZ]{2}", up):
        res = _gstin(state, up)
    elif " " not in q and re.fullmatch(r"(https?://)?([\w-]+\.)+[a-z]{2,}(/\S*)?", q.lower()):
        res = _domain(state, extract_domain(None, q) or q)
    elif today and _TODAY.search(q.strip(" ?.!")):
        res = _today(state, today())
    else:
        res = _about(conn, state, q) or (_new_companies(state, q) if _LEADS.search(q) else None) or _question(conn, state, q)
    res["query"] = q
    for m in [*res["matches"], *res.get("also", [])]:
        if m["account_id"] in state.accounts:
            m["from"] = _sources(state.accounts[m["account_id"]], state)
    if len(state.accounts) < len(full.accounts):
        res["checked"] = [*res["checked"], "Only your territory was searched"]
    return res
