"""Shared test setup. Runs on SQLite by default; set TEST_DATABASE_URL to run the same suite on PostgreSQL."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="sutra_test_")
os.environ.pop("DATABASE_URL", None)
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
else:
    os.environ["KG_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ["SUTRA_ADMIN_PASSWORD"] = ADMIN_PW = "Test-Admin-Pass-1"
os.environ["SUTRA_DEMO_MODE"] = "true"
os.environ["SUTRA_BACKGROUND_JOBS"] = "false"
os.environ["SUTRA_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["SUTRA_LOGIN_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["SUTRA_ALLOW_INSECURE_CONNECTORS"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import jobs  # noqa: E402
from backend.config import reset_settings_cache  # noqa: E402

reset_settings_cache()
jobs.SYNC_MODE = True

from backend.main import app  # noqa: E402

ADMIN = "admin@sutra.local"


def with_senzing() -> bool:
    """The suite passes with either engine: Senzing where it is installed, else the backup rules (or SUTRA_ENGINE=rules)."""
    from backend import senzing_engine
    return senzing_engine.engine_for(238) == "Senzing"


def login(c: TestClient, email: str = ADMIN, password: str = ADMIN_PW) -> TestClient:
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        login(c)
        c.post("/api/admin/reset")
        yield c


@pytest.fixture()
def anon():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def as_user():
    """Factory: a fresh client signed in as the given demo user."""
    opened = []

    def make(email: str) -> TestClient:
        c = TestClient(app)
        c.__enter__()
        opened.append(c)
        return login(c, email)
    yield make
    for c in opened:
        c.__exit__(None, None, None)
