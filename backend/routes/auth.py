"""Sign-in, sign-out, password change/reset, user and territory management."""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import audit
from .. import database as db
from ..config import get_settings
from ..security import (CSRF_COOKIE, PERMISSIONS, ROLE_PERMISSIONS, ROLES, SESSION_COOKIE, User, authenticate,
                        client_ip, consume_reset_token, create_reset_token, create_session, create_user, current_user,
                        get_conn, get_user, hash_password, limiter, password_problems, require, revoke_session,
                        revoke_user_sessions, iso, verify_password)

log = logging.getLogger("sutra.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/users", tags=["users"])


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class ForgotRequest(BaseModel):
    email: str = Field(max_length=254)


class ResetRequest(BaseModel):
    token: str = Field(max_length=128)
    new_password: str = Field(max_length=256)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=1, max_length=120)
    role: str
    territories: list[str] = Field(default_factory=list, max_length=50)
    password: Optional[str] = Field(default=None, max_length=256)


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    role: Optional[str] = None
    territories: Optional[list[str]] = Field(default=None, max_length=50)
    is_active: Optional[bool] = None
    reason: Optional[str] = Field(default=None, max_length=500)


class AssignRequest(BaseModel):
    account_ids: list[int] = Field(max_length=5000)


def _set_cookies(resp: Response, token: str, csrf: str) -> None:
    s = get_settings()
    age = s.session_hours * 3600
    resp.set_cookie(SESSION_COOKIE, token, max_age=age, httponly=True, secure=s.cookie_secure, samesite="strict", path="/")
    # readable by the SPA so it can echo it in X-CSRF-Token
    resp.set_cookie(CSRF_COOKIE, csrf, max_age=age, httponly=False, secure=s.cookie_secure, samesite="strict", path="/")


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response, conn: db.Conn = Depends(get_conn)):
    ip = client_ip(request)
    s = get_settings()
    if not limiter.hit(f"login:{ip}", s.login_rate_limit_per_minute) or \
            not limiter.hit(f"login-user:{req.email.lower()}", s.login_rate_limit_per_minute):
        raise HTTPException(429, "Too many sign-in attempts. Wait a minute and try again.")
    user, err = authenticate(conn, req.email, req.password)
    if not user:
        audit.record(conn, "auth.login_failed", None, entity_type="user", entity_id=req.email.lower()[:254], ip=ip)
        raise HTTPException(401, err or "Invalid email or password")
    token, csrf = create_session(conn, user, ip, request.headers.get("user-agent"))
    _set_cookies(response, token, csrf)
    audit.record(conn, "auth.login", user, entity_type="user", entity_id=user.id, ip=ip)
    return {"user": user.public(), "csrf_token": csrf}


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), conn: db.Conn = Depends(get_conn)):
    if user.session_hash:
        revoke_session(conn, user.session_hash)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    audit.record(conn, "auth.logout", user, entity_type="user", entity_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"user": user.public(), "csrf_token": user.csrf_token,
            "roles": {k: {**v, "permissions": sorted(ROLE_PERMISSIONS[k])} for k, v in ROLES.items()},
            "permissions": PERMISSIONS}


@router.post("/change-password")
def change_password(req: ChangePasswordRequest, request: Request, user: User = Depends(current_user),
                    conn: db.Conn = Depends(get_conn)):
    row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user.id,)).fetchone()
    if not verify_password(req.current_password, row["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    probs = password_problems(req.new_password)
    if probs:
        raise HTTPException(400, "New password needs " + ", ".join(probs))
    conn.execute("UPDATE users SET password_hash = ?, must_change_password = ?, updated_at = ? WHERE id = ?",
                 (hash_password(req.new_password), False, iso(), user.id))
    revoke_user_sessions(conn, user.id, except_hash=user.session_hash)
    audit.record(conn, "auth.password_changed", user, entity_type="user", entity_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.post("/forgot")
def forgot(req: ForgotRequest, request: Request, conn: db.Conn = Depends(get_conn)):
    """Always answers the same way (no account enumeration). Without SMTP configured, the reset link
    is written to the server log for an administrator; admins can also issue links from User Management."""
    if not limiter.hit(f"forgot:{client_ip(request)}", 5):
        raise HTTPException(429, "Too many requests")
    row = conn.execute("SELECT id, is_active FROM users WHERE email = ?", (req.email.strip().lower(),)).fetchone()
    if row and row["is_active"]:
        token = create_reset_token(conn, int(row["id"]), None)
        link = f"{get_settings().public_base_url}/reset-password?token={token}"
        # Mail delivery requires SUTRA_SMTP_URL; never pretend an e-mail was sent.
        log.warning("Password reset requested for user %s. Deliver this link securely: %s", row["id"], link)
        audit.record(conn, "auth.reset_requested", None, entity_type="user", entity_id=row["id"], ip=client_ip(request))
    return {"ok": True, "message": "If that account exists, a reset link has been issued to an administrator or by e-mail."}


@router.post("/reset")
def reset_password(req: ResetRequest, request: Request, conn: db.Conn = Depends(get_conn)):
    if not limiter.hit(f"reset:{client_ip(request)}", 10):
        raise HTTPException(429, "Too many requests")
    probs = password_problems(req.new_password)
    if probs:
        raise HTTPException(400, "New password needs " + ", ".join(probs))
    uid = consume_reset_token(conn, req.token)
    if not uid:
        raise HTTPException(400, "Reset link is invalid or has expired")
    conn.execute("UPDATE users SET password_hash = ?, must_change_password = ?, failed_logins = 0, locked_until = NULL, "
                 "updated_at = ? WHERE id = ?", (hash_password(req.new_password), False, iso(), uid))
    revoke_user_sessions(conn, uid)
    audit.record(conn, "auth.password_reset", None, entity_type="user", entity_id=uid, ip=client_ip(request))
    return {"ok": True}


# ============================================================================ user management
def _user_row(conn: db.Conn, r) -> dict[str, Any]:
    assigned = [int(x["account_id"]) for x in conn.execute(
        "SELECT account_id FROM account_assignments WHERE user_id = ?", (r["id"],)).fetchall()]
    return {"id": r["id"], "email": r["email"], "name": r["name"], "role": r["role"], "role_label": ROLES[r["role"]]["label"],
            "territories": json.loads(r["territories"] or "[]"), "is_active": bool(r["is_active"]),
            "must_change_password": bool(r["must_change_password"]), "created_at": r["created_at"],
            "last_login_at": r["last_login_at"], "locked": bool(r["locked_until"]), "assigned_accounts": assigned}


@users_router.get("")
def list_users(user: User = Depends(require("users:manage")), conn: db.Conn = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    return {"users": [_user_row(conn, r) for r in rows],
            "roles": {k: {**v, "permissions": sorted(ROLE_PERMISSIONS[k])} for k, v in ROLES.items()},
            "permissions": PERMISSIONS}


@users_router.post("")
def add_user(req: UserCreate, request: Request, user: User = Depends(require("users:manage")),
             conn: db.Conn = Depends(get_conn)):
    if req.role not in ROLES:
        raise HTTPException(400, "Unknown role")
    if conn.execute("SELECT 1 FROM users WHERE email = ?", (req.email.lower(),)).fetchone():
        raise HTTPException(409, "A user with that e-mail already exists")
    import secrets
    temp = req.password or secrets.token_urlsafe(12)
    if req.password:
        probs = password_problems(req.password)
        if probs:
            raise HTTPException(400, "Password needs " + ", ".join(probs))
    uid = create_user(conn, req.email, req.name, req.role, temp, req.territories, must_change_password=True)
    audit.record(conn, "user.created", user, entity_type="user", entity_id=uid,
                 after={"email": req.email.lower(), "role": req.role, "territories": req.territories}, ip=client_ip(request))
    out = _user_row(conn, conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
    return {"user": out, "temporary_password": None if req.password else temp}


@users_router.patch("/{user_id}")
def update_user(user_id: int, req: UserUpdate, request: Request, user: User = Depends(require("users:manage")),
                conn: db.Conn = Depends(get_conn)):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "User not found")
    before = _user_row(conn, row)
    if req.role is not None and req.role not in ROLES:
        raise HTTPException(400, "Unknown role")
    if user_id == user.id and ((req.role and req.role != "super_admin") or req.is_active is False):
        raise HTTPException(400, "You cannot demote or deactivate yourself")
    if (req.role and req.role != "super_admin" or req.is_active is False) and row["role"] == "super_admin":
        admins = conn.execute("SELECT COUNT(*) AS n FROM users WHERE role = 'super_admin' AND is_active = ?", (True,)).fetchone()["n"]
        if admins <= 1:
            raise HTTPException(400, "At least one active Super Admin must remain")
    sets, params = [], []
    if req.name is not None:
        sets.append("name = ?"); params.append(req.name.strip())
    if req.role is not None:
        sets.append("role = ?"); params.append(req.role)
    if req.territories is not None:
        sets.append("territories = ?"); params.append(json.dumps([t.strip() for t in req.territories if t.strip()]))
    if req.is_active is not None:
        sets.append("is_active = ?"); params.append(req.is_active)
    if sets:
        sets.append("updated_at = ?"); params.append(iso())
        conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", (*params, user_id))  # noqa: S608
        if req.is_active is False or req.role is not None:
            revoke_user_sessions(conn, user_id)
    after = _user_row(conn, conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())
    audit.record(conn, "user.updated", user, entity_type="user", entity_id=user_id, before=before, after=after,
                 reason=req.reason, ip=client_ip(request))
    return {"user": after}


@users_router.post("/{user_id}/reset-link")
def admin_reset_link(user_id: int, request: Request, user: User = Depends(require("users:manage")),
                     conn: db.Conn = Depends(get_conn)):
    if not get_user(conn, user_id):
        raise HTTPException(404, "User not found")
    token = create_reset_token(conn, user_id, user.id, hours=24)
    audit.record(conn, "user.reset_link_issued", user, entity_type="user", entity_id=user_id, ip=client_ip(request))
    return {"reset_url": f"{get_settings().public_base_url}/reset-password?token={token}", "expires_in_hours": 24}


@users_router.put("/{user_id}/assignments")
def set_assignments(user_id: int, req: AssignRequest, request: Request, user: User = Depends(require("users:manage")),
                    conn: db.Conn = Depends(get_conn)):
    if not get_user(conn, user_id):
        raise HTTPException(404, "User not found")
    known = {int(r["account_id"]) for r in conn.execute("SELECT account_id FROM account_keys").fetchall()}
    bad = [a for a in req.account_ids if a not in known]
    if bad:
        raise HTTPException(400, f"Unknown account ids: {bad[:10]}")
    before = [int(r["account_id"]) for r in conn.execute("SELECT account_id FROM account_assignments WHERE user_id = ?",
                                                         (user_id,)).fetchall()]
    conn.execute("DELETE FROM account_assignments WHERE user_id = ?", (user_id,))
    conn.executemany("INSERT INTO account_assignments(user_id, account_id, assigned_at, assigned_by) VALUES (?,?,?,?)",
                     [(user_id, a, iso(), user.id) for a in sorted(set(req.account_ids))])
    audit.record(conn, "user.assignments_changed", user, entity_type="user", entity_id=user_id, before=before,
                 after=sorted(set(req.account_ids)), ip=client_ip(request))
    return {"ok": True, "assigned": sorted(set(req.account_ids))}
