"""Background work without extra infrastructure.

* ``request_pipeline()`` marks the graph dirty; a worker thread re-runs resolution at most once
  every few seconds, so a burst of webhooks triggers one recompute, not hundreds.
* A scheduler tick runs due connector syncs, news fetches (hourly) and the retention purge (daily).

This runs inside the API process. With several API workers, run exactly one with
``SUTRA_BACKGROUND_JOBS=true`` (or a dedicated ``python -m backend.worker`` process) and the rest
with it off; PostgreSQL advisory locks keep pipeline runs from overlapping regardless.
A queue such as Redis/RQ is only worth adding when syncs take longer than the polling interval.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from . import database as db
from .config import get_settings

log = logging.getLogger("sutra.jobs")
_dirty = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
SYNC_MODE = False  # tests set this so work happens inline
DEBOUNCE_S = 2.0
TICK_S = 30.0


def request_pipeline() -> None:
    if SYNC_MODE or not get_settings().background_jobs:
        from .pipeline import run_pipeline
        conn = db.connect()
        try:
            run_pipeline(conn)
        finally:
            conn.close()
        return
    _dirty.set()


def _loop() -> None:
    last_tick = 0.0
    while not _stop.is_set():
        if _dirty.wait(timeout=1.0):
            time.sleep(DEBOUNCE_S)
            _dirty.clear()
            _safe("pipeline", _run_pipeline)
        if time.monotonic() - last_tick > TICK_S:
            last_tick = time.monotonic()
            _safe("scheduler", tick)


def _safe(name: str, fn) -> None:
    try:
        fn()
    except Exception:  # pragma: no cover - logged, never crashes the worker
        log.exception("Background job %s failed", name)


def _run_pipeline() -> None:
    from .pipeline import run_pipeline
    conn = db.connect()
    try:
        run_pipeline(conn)
    finally:
        conn.close()


def tick() -> dict[str, int]:
    from . import connectors, news, retention
    conn = db.connect()
    done = {"connectors": 0, "news": 0, "purged": 0}
    try:
        for cid in connectors.due_connectors(conn):
            connectors.run(conn, cid, "sync")
            done["connectors"] += 1
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in conn.execute("SELECT id FROM news_sources WHERE enabled = ? AND (last_fetched_at IS NULL OR last_fetched_at < ?)",
                              (True, cutoff)).fetchall():
            news.fetch_source(conn, int(r["id"]))
            done["news"] += 1
        last = db.get_meta(conn, "last_retention_run")
        if not last or last < (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"):
            done["purged"] = sum(retention.purge(conn, None).values())
    finally:
        conn.close()
    return done


def start() -> None:
    global _thread
    if SYNC_MODE or not get_settings().background_jobs or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="sutra-jobs", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    _dirty.set()
