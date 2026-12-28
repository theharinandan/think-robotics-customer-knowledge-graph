"""Find and delete one person's data, across every table, and prove it is gone (DPDP Act 2023, erasure on request).

What goes: the person's e-mail, phone, name and job title, wherever they are stored.
What stays: the company's own records (invoices, GSTIN, items, amounts, company e-mail domain), which are
business records, not personal data, and are often needed for tax. The audit log is append-only and stores
only a keyed hash of who was erased. The same hash stops the person coming back in a later import.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from . import audit
from . import database as db
from .entity_resolution import BLOCKED_DOMAINS
from .hashing import keyed, norm_identifier
from .pipeline import State
from .security import User, iso

GONE = "[removed]"
_PHONE = re.compile(r"\+?\d[\d\s\-()]{8,16}\d")
_SUBMITTED = {"WEB_RFQ", "SUPPORT_TICKET"}  # forms a person fills in: the phone on them is theirs

# every place outside raw_records where a person can turn up: table, id column, text columns, plain-English name
PLACES: list[tuple[str, str, tuple[str, ...], str]] = [
    ("import_rows", "id", ("raw", "normalized", "errors", "warnings"), "Uploaded file rows"),
    ("webhook_events", "id", ("payload", "error"), "Webhook deliveries"),
    ("web_sessions", "id", ("email",), "Website visits"),
    ("quotes", "id", ("bill_to", "note"), "Quotes"),
    ("orders", "id", ("bill_to", "customer_po"), "Orders"),
    ("order_events", "id", ("data",), "Order history"),
    ("news_items", "id", ("title", "summary", "match_detail"), "News items"),
    ("field_overrides", "id", ("value", "previous_value", "reason"), "Manual corrections"),
    ("review_decisions", "id", ("note", "reason", "reasons_at_decision"), "Review decisions"),
    ("signal_feedback", "id", ("note", "evidence"), "Sales feedback"),
]
_RAW_TEXT = ("payload", "raw_values", "transformations")
_NAMED = {"quotes", "orders", "order_events"}  # our own papers: a contact's name on them is theirs


class Person:
    """A set of e-mails and phones (and the names seen with them) to look for."""

    def __init__(self, ids: Iterable[tuple[str, str]], names: Iterable[str] = ()):
        self.emails = {v for k, v in ids if k == "email"}
        self.phones = {v for k, v in ids if k == "phone"}
        self.names = {n.strip() for n in names if n and len(n.strip()) > 3}

    def is_phone(self, text: str | None) -> bool:
        return re.sub(r"\D", "", text or "")[-10:] in self.phones if text else False

    def is_email(self, text: str | None) -> bool:
        return (text or "").strip().lower() in self.emails

    def scrub(self, text: str | None, names: bool = False) -> tuple[str | None, int]:
        if not text:
            return text, 0
        n = 0
        for e in self.emails:
            text, k = re.subn(r"(?<![\w.+-])" + re.escape(e) + r"(?![\w-])", GONE, text, flags=re.I)
            n += k

        def ph(m: re.Match[str]) -> str:
            nonlocal n
            if re.sub(r"\D", "", m.group(0))[-10:] in self.phones:
                n += 1
                return GONE
            return m.group(0)
        if self.phones:
            text = _PHONE.sub(ph, text)
        if names:
            for nm in sorted(self.names, key=len, reverse=True):
                text, k = re.subn(r"(?<!\w)" + re.escape(nm) + r"(?!\w)", GONE, text, flags=re.I)
                n += k
        return text, n


def _expand(state: State, start: tuple[str, str]) -> tuple[Person, dict[str, Any]]:
    """The other addresses that the records themselves tie to this person, inside the same company."""
    seed = Person([start])
    names: dict[int, set[str]] = {}
    rids: set[str] = set()
    for rid, r in state.records.items():
        aid = state.account_of.get(rid, 0)
        if seed.is_email(r.get("email")) or seed.is_phone(r.get("phone")):
            rids.add(rid)
            if r.get("contact_name") and seed.is_email(r.get("email")):
                names.setdefault(aid, set()).add(r["contact_name"])
        for c in r["payload"].get("contacts", []) if isinstance(r["payload"], dict) else []:
            if seed.is_email(c.get("email")) or seed.is_phone(c.get("phone")):
                rids.add(rid)
                names.setdefault(aid, set()).add(c.get("name") or "")
    related: dict[tuple[str, str], str] = {}
    all_names = {n for ns in names.values() for n in ns if n}
    for aid, ns in names.items():
        for rid, r in state.records.items():
            if state.account_of.get(rid) != aid:
                continue
            pairs = [(r.get("contact_name"), r.get("email"))] + [(c.get("name"), c.get("email")) for c in (r["payload"].get("contacts") or [])]
            for n, e in pairs:
                k = norm_identifier(e)
                if n in ns and k and k != start:
                    related[k] = f"Same name ({n}) at the same company"
    person = Person([start, *related], all_names)
    return person, {"names": sorted(all_names), "related": [{"kind": k, "value": v, "why": w} for (k, v), w in related.items()],
                    "accounts": sorted({state.account_of[r] for r in rids if r in state.account_of})}


def _scan(conn: db.Conn, person: Person, linked: set[str]) -> dict[str, list[dict[str, Any]]]:
    """Every stored row that still mentions the person, by place. ``linked``: record ids where the name counts too."""
    found: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute("SELECT record_id, seq, source, name, email, phone, contact_name, contact_title, payload, raw_values, transformations FROM raw_records ORDER BY seq").fetchall():
        near = r["record_id"] in linked
        what = []
        if person.is_email(r["email"]):
            what.append("e-mail")
        if person.is_phone(r["phone"]):
            what.append("phone")
        if r["contact_name"] and r["contact_name"] in person.names and (near or "e-mail" in what):
            what.append("name")
        if any(person.scrub(r[c], near)[1] for c in _RAW_TEXT):
            what.append("details")
        if what:
            found.setdefault("Source records", []).append({"id": f"EV-{r['seq']:04d}", "record_id": r["record_id"], "what": what, "where": r["source"].replace("_", " ").title(), "company": r["name"]})
    for table, key, cols, label in PLACES:
        for r in conn.execute(f"SELECT {key}, {', '.join(cols)} FROM {table}").fetchall():  # noqa: S608 - fixed names
            hit = [c for c in cols if person.scrub(r[c], table in _NAMED)[1]]
            if hit:
                found.setdefault(label, []).append({"id": str(r[key]), "what": hit, "where": label, "company": None})
    n = sum(1 for r in conn.execute("SELECT data FROM accounts").fetchall() if person.scrub(r["data"])[1])
    if n:
        found["Company profiles and search index"] = [{"id": str(n), "what": ["rebuilt from the records"], "where": "Derived", "company": None}]
    return found


def _linked(state: State, person: Person, accounts: list[int]) -> set[str]:
    return {rid for a in accounts if a in state.accounts for rid in state.accounts[a]["record_ids"]}


def find(conn: db.Conn, state: State, identifier: str) -> dict[str, Any]:
    start = norm_identifier(identifier)
    if not start:
        raise ValueError("Type a full e-mail address or a 10-digit phone number")
    staff = conn.execute("SELECT 1 FROM users WHERE LOWER(email) = ?", (start[1],)).fetchone() if start[0] == "email" else None
    person, info = _expand(state, start)
    places = _scan(conn, person, _linked(state, person, info["accounts"]))
    supp = conn.execute("SELECT created_at FROM privacy_suppressions WHERE identifier_hash = ?", (keyed(*start),)).fetchone()
    return {"identifier": start[1], "kind": start[0], **info, "accounts": [{"account_id": a, "name": state.accounts[a]["name"]} for a in info["accounts"] if a in state.accounts],
            "places": [{"place": k, "count": len(v) if k != "Company profiles and search index" else int(v[0]["id"]), "items": v[:50]} for k, v in places.items()],
            "total": sum(len(v) for k, v in places.items() if k != "Company profiles and search index"),
            "staff_user": bool(staff), "erased_before": supp["created_at"] if supp else None,
            "keeps": ["Company name, GSTIN, invoices, items and amounts", "The company's e-mail domain", "An audit entry with a one-way hash, not the person's details"]}


def erase(conn: db.Conn, state: State, identifier: str, user: User, reason: str, ip: str | None) -> dict[str, Any]:
    from .pipeline import run_pipeline
    before = find(conn, state, identifier)
    if before["staff_user"]:
        raise ValueError("This e-mail belongs to a SUTRA user. Disable the user under Users first.")
    start = norm_identifier(identifier)
    assert start
    person, info = _expand(state, start)
    linked = _linked(state, person, info["accounts"])
    changed = 0
    for r in conn.execute("SELECT record_id, source, email, phone, website, contact_name, payload, raw_values, transformations FROM raw_records").fetchall():
        rid, near = r["record_id"], r["record_id"] in linked
        mine = person.is_email(r["email"])
        named = bool(r["contact_name"] and r["contact_name"] in person.names and (near or mine))
        new = {"email": None if mine else r["email"], "phone": r["phone"], "contact_name": r["contact_name"], "website": r["website"]}
        if person.is_phone(r["phone"]) or (mine and r["source"] in _SUBMITTED):
            new["phone"] = None
        if mine or named or (person.is_phone(r["phone"]) and r["source"] in _SUBMITTED):
            new["contact_name"] = None
        if mine and not r["website"]:
            dom = (r["email"] or "").split("@")[-1].lower()
            new["website"] = None if dom in BLOCKED_DOMAINS else dom  # the company's domain is not personal data
        payload = json.loads(r["payload"] or "{}")
        if isinstance(payload.get("contacts"), list):
            payload["contacts"] = [c for c in payload["contacts"] if not (person.is_email(c.get("email")) or person.is_phone(c.get("phone")) or (near and c.get("name") in person.names))]
        texts = {"payload": person.scrub(json.dumps(payload, ensure_ascii=False), near)[0], "raw_values": person.scrub(r["raw_values"], near)[0], "transformations": person.scrub(r["transformations"], near)[0]}
        if any(new[k] != r[k] for k in new) or json.loads(texts["payload"] or "{}") != json.loads(r["payload"] or "{}") or texts["raw_values"] != r["raw_values"] or texts["transformations"] != r["transformations"]:
            changed += 1
            conn.execute("UPDATE raw_records SET email = ?, phone = ?, contact_name = ?, contact_title = CASE WHEN ? = 0 THEN NULL ELSE contact_title END, website = ?, payload = ?, raw_values = ?, transformations = ? WHERE record_id = ?",
                         (new["email"], new["phone"], new["contact_name"], 0 if new["contact_name"] is None else 1, new["website"], texts["payload"], texts["raw_values"], texts["transformations"], rid))
    visits = 0
    for table, key, cols, _label in PLACES:
        for r in conn.execute(f"SELECT {key}, {', '.join(cols)} FROM {table}").fetchall():  # noqa: S608
            upd = {c: v for c in cols for v, n in [person.scrub(r[c], table in _NAMED)] if n}
            if not upd:
                continue
            changed += 1
            if table == "web_sessions":  # browsing history is about the person: the whole visit goes
                conn.execute("DELETE FROM web_sessions WHERE id = ?", (r[key],))
                visits += 1
            else:
                conn.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in upd)} WHERE {key} = ?", (*upd.values(), r[key]))  # noqa: S608
    hashes = [(k, keyed(k, v)) for k, v in ([("email", e) for e in person.emails] + [("phone", p) for p in person.phones])]
    for k, h in hashes:
        if not conn.execute("SELECT 1 FROM privacy_suppressions WHERE identifier_hash = ?", (h,)).fetchone():
            conn.execute("INSERT INTO privacy_suppressions(identifier_hash, kind, created_at, user_id) VALUES (?,?,?,?)", (h, k, iso(), user.id))
    conn.commit()
    run_pipeline(conn)
    left = _scan(conn, person, linked)
    remaining = sum(len(v) for v in left.values())
    in_audit = sum(1 for r in conn.execute("SELECT before, after, reason FROM audit_events").fetchall() if any(person.scrub(r[c])[1] for c in ("before", "after", "reason")))
    ref = keyed(*start)[:12]
    audit.record(conn, "privacy.person_erased", user, entity_type="person", entity_id=ref, after={"rows_changed": changed, "visits_deleted": visits, "places": [p["place"] for p in before["places"]], "remaining": remaining},
                 reason=Person(set([start]) | {(k, v) for k, v in [("email", e) for e in person.emails] + [("phone", p) for p in person.phones]}, person.names).scrub(reason, True)[0], ip=ip)
    return {"receipt": ref, "rows_changed": changed, "visits_deleted": visits, "identifiers": len(hashes), "remaining": remaining, "verified": remaining == 0, "left_in_audit": in_audit,
            "blocked_from_return": True, "at": iso()}


# --------------------------------------------------------------------------- keep erased people out
def suppressed(conn: db.Conn) -> set[str]:
    return {r["identifier_hash"] for r in conn.execute("SELECT identifier_hash FROM privacy_suppressions").fetchall()}


def person_in(text: str, blocked: set[str]) -> Person | None:
    """The erased people mentioned in a piece of incoming text, or None."""
    ids = {("email", e.lower()) for e in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)} | {("phone", re.sub(r"\D", "", p)[-10:]) for p in _PHONE.findall(text)}
    hit = [i for i in ids if keyed(*i) in blocked]
    return Person(hit) if hit else None


def filter_incoming(conn: db.Conn, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip erased people from new records before they are stored."""
    blocked = suppressed(conn)
    if not blocked:
        return items
    out = []
    for it in items:
        p = person_in(json.dumps(it, ensure_ascii=False, default=str), blocked)
        if not p:
            out.append(it)
            continue
        names = {it.get("contact_name")} if p.is_email(it.get("email")) or p.is_phone(it.get("phone")) else set()
        pl = it.get("payload") if isinstance(it.get("payload"), dict) else {}
        names |= {c.get("name") for c in pl.get("contacts", []) if p.is_email(c.get("email")) or p.is_phone(c.get("phone"))}
        p.names = {n for n in names if n and len(n) > 3}
        dom = (it.get("email") or "").split("@")[-1].lower() if p.is_email(it.get("email")) else ""
        clean = json.loads(p.scrub(json.dumps(it, ensure_ascii=False, default=str), True)[0] or "{}")
        for k in ("email", "phone", "contact_name"):
            if clean.get(k) == GONE:
                clean[k] = None
        if not clean.get("contact_name"):
            clean["contact_title"] = None
        if dom and dom not in BLOCKED_DOMAINS and not clean.get("website"):
            clean["website"] = dom
        if isinstance(clean.get("payload"), dict) and isinstance(clean["payload"].get("contacts"), list):
            clean["payload"]["contacts"] = [c for c in clean["payload"]["contacts"] if GONE not in (c.get("email"), c.get("phone"), c.get("name"))]
        clean["_transformations"] = [*(clean.get("_transformations") or []), {"field": "contact", "from": None, "to": None, "rule": "Personal details dropped: this person asked to be deleted"}]
        out.append(clean)
    return out


def filter_text(conn: db.Conn, text: str) -> str:
    """Same protection for raw text (uploaded rows, webhook bodies) stored next to the records."""
    blocked = suppressed(conn)
    p = person_in(text, blocked) if blocked else None
    return p.scrub(text)[0] or text if p else text
