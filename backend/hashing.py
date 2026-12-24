"""Keyed one-way hashes for identifiers SUTRA must recognise again but must not store."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from functools import lru_cache

from .config import ROOT, get_settings

KEY_FILE = ROOT / "data" / "hash.key"


@lru_cache(maxsize=1)
def _key() -> bytes:
    k = get_settings().hash_key
    if k:
        return k.encode()
    if not KEY_FILE.is_file():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    return KEY_FILE.read_text().strip().encode()


def keyed(kind: str, value: str) -> str:
    return hmac.new(_key(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def hash_ip(ip: str | None) -> str | None:
    return keyed("ip", ip.strip()) if ip and ip.strip() else None


def norm_identifier(value: str | None) -> tuple[str, str] | None:
    """('email'|'phone', canonical value) or None."""
    v = (value or "").strip().lower()
    if "@" in v:
        return "email", v
    d = re.sub(r"\D", "", v)
    return ("phone", d[-10:]) if len(d) >= 10 else None
