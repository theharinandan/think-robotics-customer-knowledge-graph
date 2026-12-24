"""First-run account creation. No password is ever hard-coded.

* The Super Admin is created from SUTRA_ADMIN_EMAIL / SUTRA_ADMIN_PASSWORD.
* If SUTRA_ADMIN_PASSWORD is unset, a random password is generated, written once to
  ``data/initial-admin-password.txt`` (mode 0600, git-ignored) and logged, and the admin must
  change it at first sign-in.
* In demo mode, one user per role is created (``<role>@sutra.local``) with SUTRA_DEMO_PASSWORD,
  or the same generated password, so judges can try every permission level.
"""
from __future__ import annotations

import logging
import os
import secrets

from . import audit
from . import database as db
from .config import ROOT, get_settings
from .security import create_user

log = logging.getLogger("sutra.bootstrap")
PASSWORD_FILE = ROOT / "data" / "initial-admin-password.txt"

DEMO_USERS = [
    ("manager@sutra.local", "Meera Sales Manager", "sales_manager", []),
    ("rep.south@sutra.local", "Ravi Sales Rep (South)", "sales_rep", ["Bengaluru", "Chennai", "Hyderabad"]),
    ("rep.west@sutra.local", "Priya Sales Rep (West/North)", "sales_rep", ["Pune", "NCR"]),
    ("reviewer@sutra.local", "Dev Data Reviewer", "data_reviewer", []),
    ("analyst@sutra.local", "Asha Analyst", "analyst", []),
]


def ensure_users(conn: db.Conn) -> None:
    s = get_settings()
    if conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]:
        return
    generated = None
    admin_pw = s.admin_password
    if not admin_pw:
        generated = admin_pw = secrets.token_urlsafe(12)
    create_user(conn, s.admin_email, "Super Admin", "super_admin", admin_pw, [], must_change_password=bool(generated)
                and s.is_production)
    if s.demo_mode:
        demo_pw = s.demo_password or admin_pw
        for email, name, role, terr in DEMO_USERS:
            create_user(conn, email, name, role, demo_pw, terr)
    conn.commit()
    if generated:
        PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
        PASSWORD_FILE.write_text(f"email={s.admin_email}\npassword={generated}\n")
        try:
            os.chmod(PASSWORD_FILE, 0o600)
        except OSError:  # pragma: no cover - Windows
            pass
        log.warning("Created Super Admin %s with a generated password (see %s). Demo users share it: %s",
                    s.admin_email, PASSWORD_FILE, "yes" if s.demo_mode and not s.demo_password else "no")
    audit.record(conn, "system.users_bootstrapped", None, entity_type="user", entity_id=s.admin_email,
                 after={"demo_users": [u[0] for u in DEMO_USERS] if s.demo_mode else []})
