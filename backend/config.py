"""Environment-based configuration. Every secret comes from the environment, never from source."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        # Accept Heroku/Render style URLs and pin the psycopg 3 driver.
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url
    legacy = os.environ.get("KG_DB_PATH")  # backwards compatible with the hackathon build
    path = Path(legacy) if legacy else ROOT / "data" / "knowledge_graph.db"
    return f"sqlite:///{path}"


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("SUTRA_ENV", "development"))
    database_url: str = field(default_factory=_database_url)
    db_pool_size: int = field(default_factory=lambda: _int("SUTRA_DB_POOL_SIZE", 10))
    db_max_overflow: int = field(default_factory=lambda: _int("SUTRA_DB_MAX_OVERFLOW", 20))
    auto_migrate: bool = field(default_factory=lambda: _bool("SUTRA_AUTO_MIGRATE", True))
    # Seed the deterministic synthetic dataset into an empty database (demo / local dev).
    demo_mode: bool = field(default_factory=lambda: _bool("SUTRA_DEMO_MODE", True))

    # ---- auth
    session_hours: int = field(default_factory=lambda: _int("SUTRA_SESSION_HOURS", 12))
    cookie_secure: bool = field(default_factory=lambda: _bool("SUTRA_COOKIE_SECURE", False))
    admin_email: str = field(default_factory=lambda: os.environ.get("SUTRA_ADMIN_EMAIL", "admin@sutra.local"))
    admin_password: str | None = field(default_factory=lambda: os.environ.get("SUTRA_ADMIN_PASSWORD"))
    demo_password: str | None = field(default_factory=lambda: os.environ.get("SUTRA_DEMO_PASSWORD"))
    max_failed_logins: int = field(default_factory=lambda: _int("SUTRA_MAX_FAILED_LOGINS", 5))
    lockout_minutes: int = field(default_factory=lambda: _int("SUTRA_LOCKOUT_MINUTES", 15))
    public_base_url: str = field(default_factory=lambda: os.environ.get("SUTRA_PUBLIC_URL", "http://127.0.0.1:8000"))

    # ---- http
    cors_origins: list[str] = field(default_factory=lambda: _list("SUTRA_CORS_ORIGINS"))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("SUTRA_RATE_LIMIT_PER_MINUTE", 600))
    login_rate_limit_per_minute: int = field(default_factory=lambda: _int("SUTRA_LOGIN_RATE_LIMIT_PER_MINUTE", 10))
    max_upload_mb: int = field(default_factory=lambda: _int("SUTRA_MAX_UPLOAD_MB", 10))
    max_import_rows: int = field(default_factory=lambda: _int("SUTRA_MAX_IMPORT_ROWS", 50_000))

    # ---- privacy
    retention_days_raw: int = field(default_factory=lambda: _int("SUTRA_RETENTION_DAYS_RAW", 0))  # 0 = keep
    retention_days_webhooks: int = field(default_factory=lambda: _int("SUTRA_RETENTION_DAYS_WEBHOOKS", 90))
    retention_days_sessions: int = field(default_factory=lambda: _int("SUTRA_RETENTION_DAYS_SESSIONS", 30))
    mask_pii_for_roles: list[str] = field(default_factory=lambda: _list("SUTRA_MASK_PII_ROLES", "analyst"))

    # Key for one-way hashes of IP addresses and erased identifiers. Set it explicitly when running
    # more than one instance; otherwise a random key is created once in data/hash.key.
    hash_key: str | None = field(default_factory=lambda: os.environ.get("SUTRA_HASH_KEY"))

    # ---- quoting
    supplier_name: str = field(default_factory=lambda: os.environ.get("SUTRA_SUPPLIER_NAME", "Think Robotics (Atlantis Robotics Pvt. Ltd.)"))
    supplier_state: str = field(default_factory=lambda: os.environ.get("SUTRA_SUPPLIER_STATE", "07"))  # GST state code; registered office is in Delhi
    discount_approval_above: float = field(default_factory=lambda: float(os.environ.get("SUTRA_DISCOUNT_APPROVAL_ABOVE", "8")))
    quote_validity_days: int = field(default_factory=lambda: _int("SUTRA_QUOTE_VALIDITY_DAYS", 15))
    # Printed on proforma invoices. Left empty the invoice says they are missing; the app never makes them up.
    supplier_gstin: str | None = field(default_factory=lambda: os.environ.get("SUTRA_SUPPLIER_GSTIN") or None)
    supplier_address: str | None = field(default_factory=lambda: os.environ.get("SUTRA_SUPPLIER_ADDRESS") or None)
    bank_details: str | None = field(default_factory=lambda: os.environ.get("SUTRA_BANK_DETAILS") or None)  # lines split by |

    # ---- integrations (all optional)
    gst_provider: str = field(default_factory=lambda: os.environ.get("SUTRA_GST_PROVIDER", "none"))
    gst_api_url: str | None = field(default_factory=lambda: os.environ.get("SUTRA_GST_API_URL"))
    gst_api_key_env: str = field(default_factory=lambda: os.environ.get("SUTRA_GST_API_KEY_ENV", "SUTRA_GST_API_KEY"))
    smtp_url: str | None = field(default_factory=lambda: os.environ.get("SUTRA_SMTP_URL"))
    background_jobs: bool = field(default_factory=lambda: _bool("SUTRA_BACKGROUND_JOBS", True))

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
