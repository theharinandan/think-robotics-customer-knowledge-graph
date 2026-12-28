"""Configurable retention and deletion.

* Sessions and reset tokens: removed after ``SUTRA_RETENTION_DAYS_SESSIONS`` days.
* Webhook payloads: processed events older than ``SUTRA_RETENTION_DAYS_WEBHOOKS`` days are deleted
  (failed events are kept until resolved, so nothing is lost silently).
* Raw records: if ``SUTRA_RETENTION_DAYS_RAW`` > 0, imported/connector/webhook/news records whose
  event date is older are deleted and the graph is rebuilt. Off (0) by default: invoices are usually
  needed for statutory periods, so set this deliberately.
* ``erase_account``: removes every raw record of one customer (a deletion request). The audit log
  keeps only record IDs, never the erased values.

The audit log itself is append-only and is never purged by SUTRA.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from . import audit
from . import database as db
from .config import get_settings
from .security import User, iso


def _cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def purge(conn: db.Conn, user: User | None) -> dict[str, int]:
    s = get_settings()
    out = {"sessions": 0, "reset_tokens": 0, "webhook_events": 0, "raw_records": 0}
    c = _cutoff(s.retention_days_sessions)
    out["sessions"] = conn.execute("DELETE FROM sessions WHERE expires_at < ? OR (revoked_at IS NOT NULL AND revoked_at < ?)",
                                   (c, c)).rowcount
    out["reset_tokens"] = conn.execute("DELETE FROM password_resets WHERE expires_at < ?", (c,)).rowcount
    if s.retention_days_webhooks > 0:
        out["webhook_events"] = conn.execute("DELETE FROM webhook_events WHERE status IN ('processed','duplicate','rejected') "
                                             "AND received_at < ?", (_cutoff(s.retention_days_webhooks),)).rowcount
    if s.retention_days_raw > 0:
        day = _cutoff(s.retention_days_raw)[:10]
        conn.execute("DELETE FROM record_cluster WHERE record_id IN (SELECT record_id FROM raw_records WHERE origin != 'synthetic' "
                     "AND event_date < ?)", (day,))
        out["raw_records"] = conn.execute("DELETE FROM raw_records WHERE origin != 'synthetic' AND event_date < ?", (day,)).rowcount
    db.set_meta(conn, "last_retention_run", iso())
    conn.commit()
    if out["raw_records"]:
        from .pipeline import run_pipeline
        run_pipeline(conn)
    audit.record(conn, "retention.purged", user, entity_type="system", after=out)
    return out


def erase_account(conn: db.Conn, account_id: int, user: User, reason: str, ip: str | None) -> dict[str, Any]:
    from .pipeline import get_state, run_pipeline
    st = get_state(conn)
    acc = st.accounts.get(account_id)
    if not acc:
        raise LookupError("Account not found")
    rids = list(acc["record_ids"])
    for i in range(0, len(rids), 500):
        chunk = rids[i:i + 500]
        params = {f"r{j}": r for j, r in enumerate(chunk)}
        ph = ", ".join(f":r{j}" for j in range(len(chunk)))
        conn.execute(f"DELETE FROM record_cluster WHERE record_id IN ({ph})", params)  # noqa: S608
        conn.execute(f"UPDATE import_rows SET raw = '{{}}', normalized = '{{}}' WHERE record_id IN ({ph})", params)  # noqa: S608
        conn.execute(f"DELETE FROM raw_records WHERE record_id IN ({ph})", params)  # noqa: S608
    conn.execute("DELETE FROM field_overrides WHERE anchor = ?", (acc["anchor"],))
    conn.execute("DELETE FROM signal_feedback WHERE account_id = ?", (account_id,))
    conn.execute("DELETE FROM order_events WHERE order_id IN (SELECT id FROM orders WHERE account_id = ?)", (account_id,))
    conn.execute("DELETE FROM orders WHERE account_id = ?", (account_id,))
    conn.execute("DELETE FROM quotes WHERE account_id = ?", (account_id,))
    conn.executemany("DELETE FROM web_sessions WHERE session_id = ?", [(v["session_id"],) for v in st.visits(account_id)])
    conn.commit()
    run_pipeline(conn)
    audit.record(conn, "privacy.account_erased", user, entity_type="account", entity_id=account_id,
                 after={"records_deleted": len(rids)}, reason=reason, related=rids[:200], ip=ip)
    return {"erased_records": len(rids)}
