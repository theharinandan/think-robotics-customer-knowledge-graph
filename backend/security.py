"""Authentication, sessions, CSRF, role-based permissions, territory scoping, rate limiting
and PII masking.

* Passwords: scrypt (RFC 7914) from the standard library, per-user random salt, constant-time
  comparison. Hash format ``scrypt$n$r$p$salt_b64$hash_b64`` so parameters can be raised later.
* Sessions: 256-bit random token in an HttpOnly, SameSite=Strict cookie; only its SHA-256 is
  stored server-side, so a database leak does not leak live sessions. Sessions expire and can
  be revoked.
* CSRF: every state-changing request must echo the per-session CSRF token in ``X-CSRF-Token``
  (double-submit). Bearer tokens are not accepted from browsers, so cookies are the only path.
"""
from __future__ import annotations

import os
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from fastapi import Depends, HTTPException, Request

from . import database as db
from .config import get_settings

SESSION_COOKIE = "sutra_session"
CSRF_COOKIE = "sutra_csrf"
CSRF_HEADER = "X-CSRF-Token"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# ============================================================================ roles & permissions
ROLES: dict[str, dict[str, Any]] = {
    "super_admin": {"label": "Super Admin", "scope": "all"},
    "sales_manager": {"label": "Sales Manager", "scope": "all"},
    "sales_rep": {"label": "Sales Representative", "scope": "territory"},
    "data_reviewer": {"label": "Data Reviewer", "scope": "all"},
    "analyst": {"label": "Read-only Analyst", "scope": "all"},
}

PERMISSIONS: dict[str, str] = {
    "accounts:view": "View accounts, briefs, graph and signals",
    "accounts:edit": "Correct golden-record fields, promote prospects",
    "signals:act": "Accept, dismiss and record outcomes of signals",
    "records:import": "Import files and run ingestion",
    "data:replace": "Replace the loaded data with a new file",
    "connectors:manage": "Manage connectors, webhooks and news sources",
    "merges:approve": "Approve, reject, split and revoke matches",
    "audit:view": "View audit history and data lineage",
    "data:export": "Export customer data (CSV / JSON bundles)",
    "users:manage": "Manage users, roles, territories and assignments",
    "quotes:approve": "Approve quotes with a large discount",
    "privacy:manage": "Find and delete one person's data",
    "system:admin": "System settings, demo reset, retention purge",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "super_admin": set(PERMISSIONS),
    "sales_manager": {"accounts:view", "accounts:edit", "signals:act", "records:import", "data:replace", "audit:view", "data:export", "quotes:approve", "privacy:manage"},
    "sales_rep": {"accounts:view", "signals:act"},
    "data_reviewer": {"accounts:view", "accounts:edit", "records:import", "merges:approve", "audit:view"},
    "analyst": {"accounts:view", "audit:view", "data:export"},
}


@dataclass
class User:
    id: int
    email: str
    name: str
    role: str
    territories: list[str] = field(default_factory=list)
    must_change_password: bool = False
    csrf_token: str | None = None
    session_hash: str | None = None
    assigned_accounts: set[int] = field(default_factory=set)

    @property
    def permissions(self) -> set[str]:
        return ROLE_PERMISSIONS.get(self.role, set())

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    @property
    def territory_scoped(self) -> bool:
        return ROLES.get(self.role, {}).get("scope") == "territory"

    @property
    def masks_pii(self) -> bool:
        return self.role in get_settings().mask_pii_for_roles

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "email": self.email, "name": self.name, "role": self.role,
                "role_label": ROLES[self.role]["label"], "territories": self.territories,
                "permissions": sorted(self.permissions), "must_change_password": self.must_change_password,
                "territory_scoped": self.territory_scoped, "masks_pii": self.masks_pii,
                "assigned_accounts": sorted(self.assigned_accounts)}


# ============================================================================ passwords
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 15, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, maxmem=64 * 1024 * 1024)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${b(salt)}${b(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


_DUMMY_HASH: str | None = None


def dummy_verify(password: str) -> None:
    """Spend the same time on unknown e-mails as on real ones (no user enumeration by timing)."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY_HASH)


def password_problems(pw: str) -> list[str]:
    out = []
    if len(pw) < 10:
        out.append("at least 10 characters")
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"[0-9]", pw):
        out.append("letters and digits")
    if len(pw) > 256:
        out.append("at most 256 characters")
    return out


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ============================================================================ users & sessions
def _row_to_user(conn: db.Conn, row) -> User:
    assigned = {int(r["account_id"]) for r in conn.execute(
        "SELECT account_id FROM account_assignments WHERE user_id = ?", (row["id"],)).fetchall()}
    return User(id=row["id"], email=row["email"], name=row["name"], role=row["role"],
                territories=json.loads(row["territories"] or "[]"), must_change_password=bool(row["must_change_password"]),
                assigned_accounts=assigned)


def get_user(conn: db.Conn, user_id: int) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _row_to_user(conn, row) if row else None


def create_user(conn: db.Conn, email: str, name: str, role: str, password: str, territories: Iterable[str] = (),
                must_change_password: bool = False) -> int:
    if role not in ROLES:
        raise ValueError(f"Unknown role {role}")
    conn.execute(
        """INSERT INTO users(email, name, password_hash, role, territories, is_active, must_change_password,
           failed_logins, created_at) VALUES (?,?,?,?,?,?,?,0,?)""",
        (email.strip().lower(), name.strip(), hash_password(password), role, json.dumps(list(territories)), True,
         must_change_password, iso()))
    return int(conn.execute("SELECT id FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()["id"])


def authenticate(conn: db.Conn, email: str, password: str) -> tuple[User | None, str | None]:
    s = get_settings()
    row = conn.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone()
    if not row:
        dummy_verify(password)
        return None, "Invalid email or password"
    locked = parse_iso(row["locked_until"])
    if locked and locked > utcnow():
        return None, "Account temporarily locked after repeated failed sign-ins. Try again later."
    if not row["is_active"]:
        dummy_verify(password)
        return None, "Invalid email or password"
    if not verify_password(password, row["password_hash"]):
        fails = int(row["failed_logins"]) + 1
        lock = iso(utcnow() + timedelta(minutes=s.lockout_minutes)) if fails >= s.max_failed_logins else None
        conn.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                     (0 if lock else fails, lock, row["id"]))
        conn.commit()
        return None, "Invalid email or password"
    conn.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = ? WHERE id = ?", (iso(), row["id"]))
    conn.commit()
    return _row_to_user(conn, row), None


def create_session(conn: db.Conn, user: User, ip: str | None, ua: str | None) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    now = utcnow()
    conn.execute(
        "INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at, ip, user_agent) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sha256(token), user.id, csrf, iso(now), iso(now + timedelta(hours=get_settings().session_hours)), iso(now),
         (ip or "")[:64], (ua or "")[:255]))
    conn.commit()
    return token, csrf


def revoke_session(conn: db.Conn, token_hash: str) -> None:
    conn.execute("UPDATE sessions SET revoked_at = ? WHERE token_hash = ?", (iso(), token_hash))
    conn.commit()


def revoke_user_sessions(conn: db.Conn, user_id: int, except_hash: str | None = None) -> None:
    conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL AND token_hash != ?",
                 (iso(), user_id, except_hash or ""))


def session_user(conn: db.Conn, token: str | None) -> User | None:
    if not token or len(token) > 128:
        return None
    h = sha256(token)
    row = conn.execute(
        "SELECT s.csrf_token, s.expires_at, s.revoked_at, s.last_seen_at, u.* FROM sessions s "
        "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (h,)).fetchone()
    if not row or row["revoked_at"] or not row["is_active"]:
        return None
    if (parse_iso(row["expires_at"]) or utcnow()) <= utcnow():
        return None
    last = parse_iso(row["last_seen_at"])
    if not last or (utcnow() - last).total_seconds() > 300:
        conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (iso(), h))
        conn.commit()
    u = _row_to_user(conn, row)
    u.csrf_token = row["csrf_token"]
    u.session_hash = h
    return u


def create_reset_token(conn: db.Conn, user_id: int, created_by: int | None, hours: int = 2) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO password_resets(token_hash, user_id, created_at, expires_at, created_by) VALUES (?,?,?,?,?)",
                 (sha256(token), user_id, iso(), iso(utcnow() + timedelta(hours=hours)), created_by))
    conn.commit()
    return token


def consume_reset_token(conn: db.Conn, token: str) -> int | None:
    row = conn.execute("SELECT * FROM password_resets WHERE token_hash = ?", (sha256(token or ""),)).fetchone()
    if not row or row["used_at"] or (parse_iso(row["expires_at"]) or utcnow()) <= utcnow():
        return None
    conn.execute("UPDATE password_resets SET used_at = ? WHERE token_hash = ?", (iso(), row["token_hash"]))
    return int(row["user_id"])


# ============================================================================ FastAPI dependencies
def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def client_ip(request: Request) -> str:
    if os.environ.get("VERCEL") and (real := request.headers.get("x-real-ip")):
        return real  # Vercel sets this itself and overwrites what a visitor sends
    return request.client.host if request.client else "unknown"


def current_user(request: Request, conn: db.Conn = Depends(get_conn)) -> User:
    user = session_user(conn, request.cookies.get(SESSION_COOKIE))
    if not user:
        raise HTTPException(401, "Not signed in")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get(CSRF_HEADER) or ""
        if not user.csrf_token or not hmac.compare_digest(sent, user.csrf_token):
            raise HTTPException(403, "Missing or invalid CSRF token")
    request.state.user = user
    return user


def require(*perms: str):
    def dep(user: User = Depends(current_user)) -> User:
        missing = [p for p in perms if not user.can(p)]
        if missing:
            raise HTTPException(403, f"Your role ({ROLES[user.role]['label']}) lacks permission: {', '.join(missing)}")
        if user.must_change_password and perms:
            raise HTTPException(403, "Password change required before continuing")
        return user
    return dep


# ============================================================================ territory scoping
def account_visible(user: User, acc: dict[str, Any]) -> bool:
    if not user.territory_scoped:
        return True
    if acc["account_id"] in user.assigned_accounts:
        return True
    terr = {t.lower() for t in user.territories}
    if not terr:
        return False
    keys = {str(acc.get("region") or "").lower(), str(acc.get("state_code") or "").lower(),
            str(acc.get("state_name") or "").lower(), str(acc.get("city") or "").lower()}
    keys |= {str(b.get("state_code") or "").lower() for b in acc.get("gstin_branches", [])}
    keys |= {str(b.get("state_name") or "").lower() for b in acc.get("gstin_branches", [])}
    return bool(terr & keys)


# ============================================================================ PII masking
def mask_email(e: str | None) -> str | None:
    if not e or "@" not in e:
        return e
    local, dom = e.split("@", 1)
    return (local[:1] + "•••") + "@" + dom


def mask_phone(p: str | None) -> str | None:
    if not p:
        return p
    digits = re.sub(r"\D", "", p)
    return "•••••" + digits[-4:] if len(digits) >= 4 else "•••"


_EMAIL_KEYS = {"email"}
_PHONE_KEYS = {"phone"}
_CONTACT_ID = re.compile(r"contact:[^\s@]+@[\w.]+(?:-[\w]+)*[\w.]*")


def mask_pii(obj: Any) -> Any:
    """Recursively mask contact e-mail addresses and phone numbers (for roles configured to see masked PII)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _EMAIL_KEYS and isinstance(v, str):
                out[k] = mask_email(v)
            elif k in _PHONE_KEYS and isinstance(v, str):
                out[k] = mask_phone(v)
            else:
                out[k] = mask_pii(v)
        return out
    if isinstance(obj, list):
        return [mask_pii(x) for x in obj]
    if isinstance(obj, str) and "contact:" in obj:  # graph node and edge ids are built from the address
        return _CONTACT_ID.sub(lambda m: "contact:" + sha256(m[0])[:12], obj)
    return obj


# ============================================================================ rate limiting
class RateLimiter:
    """Sliding-window limiter, in-process. Behind several workers, put a shared limiter (e.g. at the
    reverse proxy) in front as well: each worker enforces its own window."""

    def __init__(self):
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:  # bound memory
                for k in list(self._hits)[:10_000]:
                    if not self._hits[k]:
                        del self._hits[k]
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
