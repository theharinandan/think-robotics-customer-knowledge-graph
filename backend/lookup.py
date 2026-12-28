"""One box that takes whatever the salesperson has: a half-remembered name, a GSTIN read over the phone,
an e-mail, a phone number, a PIN, an order number or a plain question.

The answer is always one of three: ``found``, ``maybe`` (with the reason and what would settle it) or
``unknown`` (with what was checked). It never picks one company when the evidence fits several.
"""
from __future__ import annotations

import re
from typing import Any

from . import confidence, orders, pins
from . import database as db
from .entity_resolution import BLOCKED_DOMAINS, extract_domain, name_similarity, normalize_name, normalize_phone
from .gstin_utils import state_name, validate_gstin
from .pipeline import State
from .workflows import inr, parse_territory_query, territory_query

FOUND, MAYBE, UNKNOWN = "found", "maybe", "unknown"


def _edit(a: str, b: str, cap: int = 3) -> int:
    """Edit distance counting a swap of two neighbours as one mistake."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                v = min(v, prev2[j - 2] + 1)
            cur.append(v)
        prev2, prev = prev, cur
    return prev[-1]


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
    if structured and (top < 0.85 or len(structured) >= 2):
        res = territory_query(conn, state, q, structured)
        ignored = [f["value"] for f in facets if f["type"] == "text"]
        read = " + ".join(f["label"] for f in structured)
        n = len(res["rows"])
        hits = [_hit(state.accounts[r["account_id"]], state.accounts[r["account_id"]].get("identity", {}).get("confidence", 0.6), [f"{inr(r['revenue'])} lifetime" + (f", last order {r['last_order']}" if r["last_order"] else "")]) for r in res["rows"][:25]]
        return _answer("question", FOUND if n else UNKNOWN, f"{n} customer{'s' if n != 1 else ''}: {read}" if n else f"No customer matches: {read}", hits,
                       [f"Did not understand: {' '.join(ignored)}"] if ignored else [], None if n else "Remove one condition.", facets=structured)
    if scored:
        second = next((s for s, a, _v in scored[1:] if a["account_id"] != scored[0][1]["account_id"]), 0.0)
        if top >= 0.80 and top - second >= 0.08:
            s, a, via = scored[0]
            why = [f"Name match {s:.0%}" + (f" with '{via}'" if normalize_name(via) != normalize_name(q) else "")]
            return _answer("company name", FOUND, a["name"], [_hit(a, min(0.95, s), why)], also=[_hit(b, t, [f"Name match {t:.0%}"]) for t, b, _v in scored[1:3] if t >= 0.6])
        close = [(s, a, v) for s, a, v in scored if s >= max(0.6, top - 0.2)][:4]
        if close:
            return _answer("company name", MAYBE, "More than one company fits. Which one?" if len(close) > 1 else "Closest name on file:",
                           [_hit(a, min(s, 0.8) * (0.9 if len(close) > 1 else 1), [f"Name match {s:.0%} with '{v}'"]) for s, a, v in close], [], "The city, PIN or GSTIN will settle it.")
    closest = f"Closest name on file is only {top:.0%} similar ({scored[0][1]['name']})" if scored else "No name on file is even half similar"
    return _answer("company name", UNKNOWN, "We have no record of that company", [], [closest, "Company names, short names, contacts: none"], "Ask for the GSTIN or website, or add it as a new lead.")


def _order(state: State, o: dict[str, Any], q: str) -> dict[str, Any]:
    a = state.accounts[o["account_id"]]
    if o["pending"]:
        where = f"{o['pending']} of {o['qty']} items still to send, promised for {o['promised_text']}" + (f" ({o['when']})" if o["late"] else "")
    else:
        where = o["status_label"].lower() + (f" on {orders.day_text(o['last_sent'])}" if o["status"] == "sent" else "")
    return _answer("order number" if q.upper() == o["order_no"] else "quote or purchase order number", FOUND, f"{o['order_no']}: {where}", [_hit(a, 0.98, [f"{q.upper()} is on this order"])],
                   open={"to": f"/orders/{o['id']}", "label": "Open the order"})


def ask(conn: db.Conn, state: State, full: State, q: str) -> dict[str, Any]:
    q = (q or "").strip()
    compact = re.sub(r"[\s\-.()]", "", q)
    up = compact.upper()
    order = orders.find(conn, q) if 3 <= len(q) <= 64 and any(c.isdigit() for c in q) else None
    if not q:
        res = _answer("nothing", UNKNOWN, "Type a name, GSTIN, phone, e-mail, PIN or a question")
    elif order and order["account_id"] in state.accounts:
        res = _order(state, order, q)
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
    elif re.fullmatch(r"\d{6}", compact):
        res = _pin(state, compact)
    elif re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", up):
        res = _pan(state, up)
    elif 13 <= len(up) <= 16 and up.isalnum() and sum(c.isdigit() for c in up) >= 5 and re.match(r"[0-9OIlSBZ]{2}", up):
        res = _gstin(state, up)
    elif " " not in q and re.fullmatch(r"(https?://)?([\w-]+\.)+[a-z]{2,}(/\S*)?", q.lower()):
        res = _domain(state, extract_domain(None, q) or q)
    else:
        res = _question(conn, state, q)
    res["query"] = q
    if len(state.accounts) < len(full.accounts):
        res["checked"] = [*res["checked"], "Only your territory was searched"]
    return res
