"""Append-only, hash-chained audit log.

Every event stores the SHA-256 of the previous event, so editing or deleting a row anywhere in
the chain is detectable by ``verify_chain``. The database itself refuses UPDATE and DELETE on
``audit_events`` (triggers created by the initial migration).
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any, Iterable

from . import database as db
from .security import User, iso

GENESIS = "0" * 64
_LOCK = threading.Lock()


def _digest(prev: str, ev: dict[str, Any]) -> str:
    body = json.dumps({k: ev.get(k) for k in ("ts", "user_id", "user_email", "action", "entity_type", "entity_id",
                                              "before", "after", "reason", "related", "ip")},
                      sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256((prev + body).encode()).hexdigest()


def record(conn: db.Conn, action: str, user: User | None = None, *, entity_type: str | None = None,
           entity_id: Any = None, before: Any = None, after: Any = None, reason: str | None = None,
           related: Iterable[str] = (), ip: str | None = None, commit: bool = True) -> str:
    """Append one audit event (in the caller's transaction) and return its hash."""
    with _LOCK:
        if conn.dialect == "postgresql":
            conn.execute("SELECT pg_advisory_xact_lock(424243)")
        row = conn.execute("SELECT hash FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()
        prev = row["hash"] if row else GENESIS
        ev = {
            "ts": iso(), "user_id": user.id if user else None, "user_email": user.email if user else "system",
            "action": action, "entity_type": entity_type, "entity_id": None if entity_id is None else str(entity_id),
            "before": json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
            "after": json.dumps(after, ensure_ascii=False, default=str) if after is not None else None,
            "reason": reason, "related": json.dumps(list(related)), "ip": ip,
        }
        h = _digest(prev, ev)
        conn.execute(
            "INSERT INTO audit_events(ts, user_id, user_email, action, entity_type, entity_id, before, after, reason, "
            "related, ip, prev_hash, hash) VALUES (:ts, :user_id, :user_email, :action, :entity_type, :entity_id, "
            ":before, :after, :reason, :related, :ip, :prev_hash, :hash)", {**ev, "prev_hash": prev, "hash": h})
        if commit:
            conn.commit()
        return h


def verify_chain(conn: db.Conn) -> dict[str, Any]:
    prev = GENESIS
    n = 0
    for r in conn.execute("SELECT * FROM audit_events ORDER BY id").fetchall():
        ev = dict(r)
        if ev["prev_hash"] != prev or _digest(prev, ev) != ev["hash"]:
            return {"ok": False, "checked": n, "broken_at": ev["id"]}
        prev = ev["hash"]
        n += 1
    return {"ok": True, "checked": n, "head": prev}


def query(conn: db.Conn, *, action: str | None = None, entity_type: str | None = None, entity_id: str | None = None,
          user_email: str | None = None, q: str | None = None, since: str | None = None, until: str | None = None,
          page: int = 1, page_size: int = 50) -> dict[str, Any]:
    where, params = [], {}
    if action:
        where.append("action = :action"); params["action"] = action
    if entity_type:
        where.append("entity_type = :etype"); params["etype"] = entity_type
    if entity_id:
        where.append("entity_id = :eid"); params["eid"] = entity_id
    if user_email:
        where.append("user_email = :email"); params["email"] = user_email.lower()
    if since:
        where.append("ts >= :since"); params["since"] = since
    if until:
        where.append("ts <= :until"); params["until"] = until
    if q:
        where.append("(LOWER(COALESCE(reason,'')) LIKE :q OR LOWER(COALESCE(entity_id,'')) LIKE :q "
                     "OR LOWER(action) LIKE :q OR LOWER(COALESCE(related,'')) LIKE :q)")
        params["q"] = f"%{q.lower()[:100]}%"
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    page_size = max(1, min(200, page_size))
    page = max(1, page)
    total = conn.execute(f"SELECT COUNT(*) AS n FROM audit_events{clause}", params).fetchone()["n"]  # noqa: S608
    rows = conn.execute(f"SELECT * FROM audit_events{clause} ORDER BY id DESC LIMIT :lim OFFSET :off",  # noqa: S608
                        {**params, "lim": page_size, "off": (page - 1) * page_size}).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        for k in ("before", "after", "related"):
            if d.get(k):
                try:
                    d[k] = json.loads(d[k])
                except json.JSONDecodeError:
                    pass
        items.append(d)
    actions = [r["action"] for r in conn.execute("SELECT DISTINCT action FROM audit_events ORDER BY action").fetchall()]
    return {"items": items, "total": total, "page": page, "page_size": page_size, "actions": actions}
