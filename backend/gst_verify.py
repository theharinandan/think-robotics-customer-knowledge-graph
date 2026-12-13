"""GSTIN verification tiers and the optional live-registration provider.

Three separate facts, never conflated:
  1. ``format_valid``    15 characters, state code, embedded PAN shape, entity digit, 'Z'.
  2. ``checksum_valid``  the GSTN mod-36 check digit matches.
  3. ``registration``    whether the GSTIN is actively registered. Only an authorised source
                         (a GST Suvidha Provider / GSTN API) can say this. Without credentials the
                         status is ``unavailable``. SUTRA never scrapes the GST portal.

Provider contract (``SUTRA_GST_PROVIDER=http``): SUTRA sends
``GET {SUTRA_GST_API_URL}?gstin=<GSTIN>`` with ``Authorization: Bearer <key>`` (key read from the
env var named by ``SUTRA_GST_API_KEY_ENV``) and expects JSON with at least
``{"status": "Active"|"Cancelled"|"Suspended"|"Inactive", "legal_name": "...", "trade_name": "..."}``.
Most GSPs need a thin adapter to that shape; write it in ``_normalise`` when a GSP is contracted.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any

from . import database as db
from .config import get_settings
from .gstin_utils import B36, STATE_CODES, gstin_check_digit, validate_gstin
from .security import User, iso

STATUS_MAP = {"active": "active", "cancelled": "cancelled", "canceled": "cancelled", "suspended": "suspended",
              "inactive": "inactive", "provisional": "active", "not found": "not_found"}


def tiers(gstin: str) -> dict[str, Any]:
    rep = validate_gstin(gstin)
    g = rep["gstin"]
    fmt_errors = [e for e in rep["errors"] if not e.startswith("Checksum mismatch")]
    format_valid = len(g) == 15 and not fmt_errors
    checksum_valid = (len(g) == 15 and all(c in B36 for c in g) and gstin_check_digit(g[:14]) == g[14])
    return {"gstin": g, "format_valid": format_valid, "checksum_valid": checksum_valid, "offline_valid": rep["valid"],
            "errors": rep["errors"], "state_code": rep["state_code"], "state_name": rep["state_name"],
            "state_known": rep["state_code"] in STATE_CODES if rep["state_code"] else False,
            "pan": rep["pan"], "pan_status": rep["pan_status"], "entity_number": rep["entity_number"]}


def provider_configured() -> bool:
    s = get_settings()
    return s.gst_provider == "http" and bool(s.gst_api_url) and bool(os.environ.get(s.gst_api_key_env))


def _normalise(data: dict[str, Any]) -> dict[str, Any]:
    status = str(data.get("status") or data.get("sts") or "").strip().lower()
    return {"registration_status": STATUS_MAP.get(status, "unknown"), "legal_name": data.get("legal_name") or data.get("lgnm"),
            "trade_name": data.get("trade_name") or data.get("tradeNam"), "raw_status": status or None}


def live_lookup(gstin: str) -> dict[str, Any]:
    s = get_settings()
    if not provider_configured():
        return {"registration_status": "unavailable", "provider": "none",
                "detail": "No authorised GSTN/GSP provider is configured, so registration status is unknown. "
                          "A valid checksum does not mean the GSTIN is registered or active."}
    url = f"{s.gst_api_url}?{urllib.parse.urlencode({'gstin': gstin})}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ[s.gst_api_key_env]}",
                                               "Accept": "application/json", "User-Agent": "SUTRA/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - admin-configured https URL
            data = json.loads(resp.read(1_000_000))
        return {**_normalise(data), "provider": "http"}
    except Exception as e:  # network or provider error: report it, don't guess
        return {"registration_status": "error", "provider": "http", "detail": f"Provider lookup failed: {type(e).__name__}"}


def verify(conn: db.Conn, gstin: str, user: User | None = None, live: bool = True, record_id: str | None = None) -> dict[str, Any]:
    t = tiers(gstin)
    reg = live_lookup(t["gstin"]) if (live and t["offline_valid"]) else {
        "registration_status": "unavailable" if t["offline_valid"] else "not_checked", "provider": "none",
        "detail": "Live lookup skipped" if t["offline_valid"] else "Offline checks failed; live lookup not attempted"}
    conn.execute("INSERT INTO gstin_verifications(gstin, checked_at, format_valid, checksum_valid, registration_status, provider, "
                 "detail, user_id, record_id) VALUES (?,?,?,?,?,?,?,?,?)",
                 (t["gstin"][:20], iso(), t["format_valid"], t["checksum_valid"], reg["registration_status"], reg["provider"],
                  json.dumps(reg, default=str), user.id if user else None, record_id))
    conn.commit()
    return {**t, "registration": reg, "summary": summary_label(t, reg["registration_status"])}


def summary_label(t: dict[str, Any], reg: str) -> str:
    if not t["format_valid"]:
        return "Invalid format"
    if not t["checksum_valid"]:
        return "Format OK, checksum failed"
    if reg == "active":
        return "Checksum valid · Registration verified active"
    if reg in ("cancelled", "suspended", "inactive"):
        return f"Checksum valid · Registration {reg}"
    return "Checksum valid · Registration not verified"


def history(conn: db.Conn, gstin: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    if gstin:
        rows = conn.execute("SELECT * FROM gstin_verifications WHERE gstin = ? ORDER BY id DESC LIMIT ?",
                            (gstin.upper()[:20], limit)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM gstin_verifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]
