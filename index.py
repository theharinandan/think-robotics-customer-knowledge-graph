"""Start file for Vercel. It runs the same app as run.bat and Docker; only the settings below differ.

Set these in Vercel > Settings > Environment Variables:
    DATABASE_URL           a PostgreSQL address (Vercel Marketplace > Neon sets it for you). Without it nothing you upload is kept.
    SUTRA_ADMIN_PASSWORD   the first administrator's password
    SUTRA_DEMO_PASSWORD    password of the sample users (manager@sutra.local and others); leave it out to keep them locked
    SUTRA_NEWSAPI_KEY or SUTRA_GNEWS_KEY   optional: adds a news API to Project Radar
"""
import hashlib
import os

env = os.environ
if not env.get("DATABASE_URL"):
    env["DATABASE_URL"] = env.get("POSTGRES_URL", "")
if env["DATABASE_URL"]:
    env.setdefault("SUTRA_ENV", "production")
    env.setdefault("SUTRA_DB_POOL_SIZE", "2")
    env.setdefault("SUTRA_DB_MAX_OVERFLOW", "3")
else:
    del env["DATABASE_URL"]
    env.setdefault("KG_DB_PATH", "/tmp/sutra.db")  # the only folder Vercel lets us write to; it is emptied without notice
if not env.get("SUTRA_ADMIN_PASSWORD"):
    raise RuntimeError("Set SUTRA_ADMIN_PASSWORD in Vercel > Settings > Environment Variables, then deploy again.")
# one key for every copy of the function; the usual key file cannot be written here
env.setdefault("SUTRA_HASH_KEY", hashlib.sha256(("sutra-hash:" + env["SUTRA_ADMIN_PASSWORD"]).encode()).hexdigest())
env.setdefault("SUTRA_COOKIE_SECURE", "true")
env.setdefault("SUTRA_BACKGROUND_JOBS", "false")  # a function has no background: work runs inside the request
env.setdefault("SUTRA_MAX_UPLOAD_MB", "4")        # Vercel refuses requests above 4.5 MB

from backend.main import app  # noqa: E402, F401
