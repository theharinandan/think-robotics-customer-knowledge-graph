"""Verified offline GSTIN engine: Luhn mod-36 check digit, structural validation,
PAN taxpayer-status decoding and state-code decoding.

Honesty note: this validates FORMAT + CHECKSUM only. Whether a GSTIN is actively
registered can only be confirmed through the official GSTN portal.
"""
from __future__ import annotations

import random
import re
from typing import Any

B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

HONESTY_BADGE = (
    "Offline Format & Mod-36 Checksum Verified "
    "(Live GSTN Active Registration Requires Official Portal Lookup)"
)

STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "25": "Daman & Diu", "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh (Old)", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman & Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh", "97": "Other Territory", "99": "Centre Jurisdiction",
}

PAN_STATUS: dict[str, str] = {
    "C": "Company", "P": "Individual/Person", "H": "Hindu Undivided Family (HUF)",
    "F": "Firm/LLP", "A": "Association of Persons (AOP)", "T": "Trust",
    "B": "Body of Individuals (BOI)", "L": "Local Authority",
    "J": "Artificial Juridical Person", "G": "Government",
}

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
ENTITY_RE = re.compile(r"^[1-9A-Z]$")


def gstin_check_digit(first14: str) -> str:
    total = 0
    for idx, ch in enumerate(first14):
        val = B36.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        q, r = divmod(val * factor, 36)
        total += q + r
    return B36[(36 - (total % 36)) % 36]


def decode_pan_status(pan: str) -> str:
    if len(pan) < 4:
        return "Unknown"
    return PAN_STATUS.get(pan[3], "Unknown")


def state_name(code: str) -> str:
    return STATE_CODES.get(code, "Unknown")


def validate_gstin(raw: str | None) -> dict[str, Any]:
    """Return a full diagnostic report for a GSTIN string."""
    gstin = (raw or "").strip().upper().replace(" ", "")
    errors: list[str] = []
    result: dict[str, Any] = {
        "gstin": gstin, "valid": False, "errors": errors, "state_code": None,
        "state_name": None, "pan": None, "pan_status": None, "entity_number": None,
        "badge": HONESTY_BADGE,
    }
    if not gstin:
        errors.append("Empty GSTIN")
        return result
    if len(gstin) != 15:
        errors.append(f"Invalid length: expected 15, got {len(gstin)}")
        return result
    if any(ch not in B36 for ch in gstin):
        errors.append("Illegal characters: only 0-9 and A-Z allowed")
        return result
    sc, pan, ent, z, chk = gstin[:2], gstin[2:12], gstin[12], gstin[13], gstin[14]
    result.update(state_code=sc, state_name=state_name(sc), pan=pan,
                  pan_status=decode_pan_status(pan), entity_number=ent)
    if sc not in STATE_CODES:
        errors.append(f"Invalid state code: {sc}")
    if not PAN_RE.match(pan):
        errors.append(f"Embedded PAN malformed: {pan}")
    if not ENTITY_RE.match(ent):
        errors.append(f"Invalid entity counter: {ent}")
    if z != "Z":
        errors.append(f"Position 14 mismatch: expected Z, got {z}")
    expected = gstin_check_digit(gstin[:14])
    if expected != chk:
        errors.append(f"Checksum mismatch: expected {expected}, got {chk}")
    result["valid"] = not errors
    return result


def is_valid_gstin(raw: str | None) -> bool:
    return validate_gstin(raw)["valid"]


def make_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    first14 = f"{state_code}{pan}{entity}Z"
    return first14 + gstin_check_digit(first14)


def make_pan(rng: random.Random, status: str, name_initial: str) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    head = "".join(rng.choice(letters) for _ in range(3))
    digits = "".join(rng.choice("0123456789") for _ in range(4))
    return f"{head}{status}{name_initial.upper()}{digits}{rng.choice(letters)}"


def corrupt_gstin(gstin: str, mode: str) -> str:
    """Produce an intentionally broken GSTIN for quarantine test fixtures."""
    if mode == "checksum":
        bad = B36[(B36.index(gstin[14]) + 7) % 36]
        return gstin[:14] + bad
    if mode == "pos14":
        return gstin[:13] + "Y" + gstin[14]
    if mode == "digit":
        # flip one PAN digit, keep old checksum -> checksum mismatch
        d = gstin[7]
        nd = str((int(d) + 3) % 10)
        return gstin[:7] + nd + gstin[8:]
    raise ValueError(mode)
