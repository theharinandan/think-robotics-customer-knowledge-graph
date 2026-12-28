"""Database access for SUTRA: SQLAlchemy 2.x engine (PostgreSQL or SQLite), Alembic
migrations, a thin connection wrapper, and engine-specific full-text search.

The analytical pipeline was written against ``sqlite3`` with ``?`` placeholders. ``Conn``
keeps that calling convention (``conn.execute(sql, params)``, ``row["col"]``) while running
every statement through SQLAlchemy, so the same code works on PostgreSQL with pooled
connections and bound parameters (no string-built SQL anywhere).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Iterable, Sequence

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from .config import ROOT, get_settings

log = logging.getLogger("sutra.db")

DEFAULT_DB = ROOT / "data" / "knowledge_graph.db"
_ENGINE: Engine | None = None
_ENGINE_URL: str | None = None
_ENGINE_LOCK = threading.Lock()
_MIGRATED: set[str] = set()


def db_path() -> Path:
    """SQLite file path (local/demo mode). Kept for backwards compatibility."""
    url = get_settings().database_url
    return Path(url.replace("sqlite:///", "", 1)) if url.startswith("sqlite") else DEFAULT_DB


# ============================================================================ engine
def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=10000")
    cur.close()


def get_engine() -> Engine:
    global _ENGINE, _ENGINE_URL
    s = get_settings()
    with _ENGINE_LOCK:
        if _ENGINE is not None and _ENGINE_URL == s.database_url:
            return _ENGINE
        if _ENGINE is not None:
            _ENGINE.dispose()
        if s.is_sqlite:
            Path(s.database_url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)
            eng = create_engine(s.database_url, connect_args={"check_same_thread": False, "timeout": 30},
                                poolclass=NullPool, future=True)
            event.listen(eng, "connect", _sqlite_pragmas)
        else:
            eng = create_engine(s.database_url, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow,
                                pool_pre_ping=True, pool_recycle=1800, future=True)
        _ENGINE, _ENGINE_URL = eng, s.database_url
        return eng


def dispose_engine() -> None:
    global _ENGINE, _ENGINE_URL
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            _ENGINE.dispose()
        _ENGINE, _ENGINE_URL = None, None


def is_postgres() -> bool:
    return get_engine().dialect.name == "postgresql"


# ============================================================================ connection wrapper
_QMARK = re.compile(r"\?")


def _bind(sql: str, params: Sequence[Any] | dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    if params is None:
        return sql, {}
    if isinstance(params, dict):
        return sql, params
    names = iter(range(10_000))
    out = _QMARK.sub(lambda _m: f":p{next(names)}", sql)
    return out, {f"p{i}": v for i, v in enumerate(params)}


class _Result:
    def __init__(self, res):
        self._res = res

    def fetchone(self):
        return self._res.mappings().fetchone() if self._res.returns_rows else None

    def fetchall(self):
        return self._res.mappings().fetchall() if self._res.returns_rows else []

    def scalar(self):
        return self._res.scalar()

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def rowcount(self) -> int:
        return self._res.rowcount


class Conn:
    """sqlite3-style facade over a SQLAlchemy Connection (``?`` or ``:name`` parameters)."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self.sa = engine.connect()
        self.dialect = engine.dialect.name

    # -- statements
    def execute(self, sql: str, params: Sequence[Any] | dict[str, Any] | None = None) -> _Result:
        q, p = _bind(sql, params)
        return _Result(self.sa.execute(text(q), p))

    def executemany(self, sql: str, rows: Iterable[Sequence[Any] | dict[str, Any]]) -> None:
        rows = list(rows)
        if not rows:
            return
        q, _ = _bind(sql, rows[0])
        bound = [_bind(sql, r)[1] for r in rows]
        self.sa.execute(text(q), bound)

    def run(self, stmt) -> Any:
        """Execute a SQLAlchemy Core statement."""
        return self.sa.execute(stmt)

    def commit(self) -> None:
        self.sa.commit()

    def rollback(self) -> None:
        self.sa.rollback()

    def close(self) -> None:
        try:
            self.sa.close()
        except Exception:  # pragma: no cover
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect(path: Path | None = None) -> Conn:  # path kept for signature compatibility
    return Conn(get_engine())


# ============================================================================ migrations
def migrate() -> None:
    """Bring the schema to Alembic head. Legacy (pre-Alembic) SQLite demo DBs are set aside."""
    from alembic import command
    from alembic.config import Config

    s = get_settings()
    if s.database_url in _MIGRATED:
        return
    eng = get_engine()
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    if "raw_records" in tables and "alembic_version" not in tables:
        if s.is_sqlite:
            p = db_path()
            dispose_engine()
            backup = p.with_suffix(".legacy.db")
            log.warning("Legacy pre-migration demo database found; moving it to %s and re-seeding", backup)
            for suffix in ("", "-wal", "-shm"):
                src = Path(str(p) + suffix)
                if src.exists():
                    src.replace(Path(str(backup) + suffix))
            eng = get_engine()
        else:
            raise RuntimeError("Database has SUTRA tables but no alembic_version. Run `alembic stamp` deliberately.")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["engine"] = eng
    command.upgrade(cfg, "head")
    _MIGRATED.add(s.database_url)


def init_schema(conn: Conn | None = None) -> None:
    """Backwards-compatible name: applies migrations."""
    migrate()


# ============================================================================ helpers
def upsert(conn: Conn, table: str, keys: dict[str, Any], values: dict[str, Any]) -> None:
    """Portable INSERT ... ON CONFLICT DO UPDATE (SQLite 3.24+ and PostgreSQL)."""
    cols = list(keys) + list(values)
    placeholders = ", ".join(f":{c}" for c in cols)
    sets = ", ".join(f"{c} = excluded.{c}" for c in values) or None
    conflict = ", ".join(keys)
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) ON CONFLICT ({conflict}) "
    sql += f"DO UPDATE SET {sets}" if sets else "DO NOTHING"
    conn.execute(sql, {**keys, **values})


def set_meta(conn: Conn, key: str, value: Any) -> None:
    upsert(conn, "meta", {"key": key}, {"value": json.dumps(value)})


def get_meta(conn: Conn, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def executemany(conn: Conn, sql: str, rows: Iterable[tuple]) -> None:
    conn.executemany(sql, list(rows))


def pipeline_lock(conn: Conn) -> None:
    """Serialise pipeline runs across processes (PostgreSQL advisory lock for this transaction)."""
    if conn.dialect == "postgresql":
        conn.execute("SELECT pg_advisory_xact_lock(424242)")


# ============================================================================ full-text search
_FTS_TOKEN = re.compile(r"[^\s]+")
_FTS_STRIP = re.compile(r'["()\[\]{}^:*+\\~]')
_FTS_KEYWORDS = {"AND", "OR", "NOT", "NEAR"}


def sanitize_fts_query(text_: str) -> str:
    """Turn arbitrary user text into a syntax-safe FTS5 MATCH expression.

    Every FTS5 operator character is stripped, bare operator keywords are dropped,
    and each surviving token is wrapped in double quotes with a trailing ``*`` so
    hyphenated SKUs such as ``ESP32-S3`` or ``6-DOF`` become prefix phrase queries.
    Returns an empty string when nothing searchable remains.
    """
    parts: list[str] = []
    for tok in _FTS_TOKEN.findall(text_ or ""):
        cleaned = _FTS_STRIP.sub(" ", tok).replace("'", " ").strip(" -.,;!?/|&<>=%$#@`")
        if not cleaned or cleaned.upper() in _FTS_KEYWORDS:
            continue
        if not re.search(r"[0-9A-Za-z\u0080-￿]", cleaned):
            continue
        cleaned = re.sub(r"\s+", " ", cleaned)
        parts.append(f'"{cleaned}"*')
    return " ".join(parts)


def pg_tsquery(text_: str) -> str:
    """Equivalent safe query for PostgreSQL ``to_tsquery('simple', ...)``: AND of prefix lexemes.

    Only ``[0-9a-z]`` survive, so no tsquery operator can be injected."""
    groups: list[str] = []
    for phrase in re.findall(r'"([^"]+)"\*', sanitize_fts_query(text_)):
        lex = [w for w in re.split(r"[^0-9a-z]+", phrase.lower()) if w]
        if lex:
            groups.append(" & ".join(f"{w}:*" for w in lex))
    return " & ".join(f"({g})" for g in groups)


def fts_search(conn: Conn, text_: str, limit: int = 200) -> list[int]:
    if conn.dialect == "postgresql":
        q = pg_tsquery(text_)
        if not q:
            return []
        rows = conn.execute(
            "SELECT account_id FROM accounts_fts WHERE tsv @@ to_tsquery('simple', :q) "
            "ORDER BY ts_rank(tsv, to_tsquery('simple', :q)) DESC LIMIT :lim", {"q": q, "lim": limit}).fetchall()
        return [int(r["account_id"]) for r in rows]
    q = sanitize_fts_query(text_)
    if not q:
        return []
    rows = conn.execute("SELECT account_id FROM accounts_fts WHERE accounts_fts MATCH ? ORDER BY rank LIMIT ?",
                        (q, limit)).fetchall()
    return [int(r["account_id"]) for r in rows]
