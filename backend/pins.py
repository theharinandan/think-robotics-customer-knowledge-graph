"""India Post PIN reasoning: place a PIN, repair a mistyped one, measure distance between PINs.

Everything is offline. A repaired PIN is always returned as a *suggestion with a reason*, never
silently written over what the source system said.
"""
from __future__ import annotations

import csv
import gzip
import io
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from .gstin_utils import STATE_CODES

DATA = Path(__file__).resolve().parent / "data" / "pincodes.csv.gz"
_ALIASES = {"jammu and kashmir": "01", "odisha": "21", "andaman and nicobar islands": "35",
            "the dadra and nagar haveli and daman and diu": "26", "andhra pradesh": "37"}


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z]+", " ", (s or "").lower().replace("&", "and")).strip()


_STATE_TO_CODE = {_norm(v): k for k, v in STATE_CODES.items() if int(k) < 90} | _ALIASES
# Everyday city names that differ from the India Post district name.
CITY_DISTRICTS = {
    "bengaluru": ("bengaluru",), "bangalore": ("bengaluru",), "gurugram": ("gurugram", "gurgaon"), "gurgaon": ("gurugram", "gurgaon"),
    "noida": ("gautam buddha nagar",), "greater noida": ("gautam buddha nagar",), "new delhi": ("delhi", "new delhi"),
    "delhi": ("delhi", "new delhi"), "hyderabad": ("hyderabad", "medchal", "ranga reddy", "rangareddy", "k v rangareddy"),
    "mumbai": ("mumbai",), "navi mumbai": ("raigarh", "thane"), "chennai": ("chennai",), "pune": ("pune",), "ahmedabad": ("ahmadabad", "ahmedabad"), "kochi": ("ernakulam",), "kolkata": ("kolkata",),
    "coimbatore": ("coimbatore",), "mysuru": ("mysore", "mysuru"), "mangaluru": ("dakshina kannada",), "hubballi": ("dharwad",), "belagavi": ("belagavi", "belgaum"), "vadodara": ("vadodara",),
    "visakhapatnam": ("visakhapatnam",), "thiruvananthapuram": ("thiruvananthapuram",), "tiruchirappalli": ("tiruchirappalli",), "prayagraj": ("prayagraj", "allahabad"), "chandigarh": ("chandigarh",),
}


@lru_cache(maxsize=1)
def directory() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with gzip.open(DATA, "rt", encoding="utf-8") as fh:
        for r in csv.DictReader(io.StringIO(fh.read())):
            out[r["pin"]] = {"pin": r["pin"], "district": r["district"] or None, "state": r["state"] or None,
                             "state_code": _STATE_TO_CODE.get(_norm(r["state"])),
                             "lat": float(r["lat"]) if r["lat"] else None, "lon": float(r["lon"]) if r["lon"] else None, "approx": r["approx"] == "1"}
    return out


@lru_cache(maxsize=1)
def _prefix_index() -> dict[str, Counter]:
    idx: dict[str, Counter] = {}
    for p, d in directory().items():
        for n in (3, 2):
            idx.setdefault(p[:n], Counter())[(d["district"], d["state"], d["state_code"])] += 1
    return idx


def clean(pin: str | None) -> str:
    return re.sub(r"\D", "", pin or "")


def lookup(pin: str | None) -> dict[str, Any] | None:
    return directory().get(clean(pin))


def _in_city(d: dict[str, Any], city: str | None) -> bool:
    c = _norm(city)
    if not c:
        return False
    names = CITY_DISTRICTS.get(c, (c,))
    dist = _norm(d.get("district")) + " " + _norm(d.get("state") if c in ("delhi", "new delhi") else "")
    return any(n in dist for n in names)


@lru_cache(maxsize=1)
def _city_states() -> dict[str, str]:
    seen: dict[str, set[str]] = {}
    for d in directory().values():
        if d["district"] and d["state_code"]:
            seen.setdefault(_norm(d["district"]), set()).add(d["state_code"])
    out = {c: next(iter(s)) for c, s in seen.items() if len(s) == 1}
    for city, names in CITY_DISTRICTS.items():
        codes = {out[n] for n in names if n in out}
        if len(codes) == 1:
            out[city] = codes.pop()
    return out


def state_of(pin: str | None, city: str | None) -> str | None:
    """The state a PIN or a city is in, for a record that does not say. None when a name exists in two states."""
    d = lookup(pin)
    return (d["state_code"] if d else None) or _city_states().get(_norm(city))


def region_guess(pin: str) -> dict[str, Any] | None:
    """What the first digits alone still tell us: useful even when the full PIN does not exist."""
    p = clean(pin)
    for n in (3, 2):
        c = _prefix_index().get(p[:n])
        if c:
            total = sum(c.values())
            (district, state, code), hits = c.most_common(1)[0]
            states = Counter()
            for (_d, s, k), v in c.items():
                states[(s, k)] += v
            (st, sc), st_hits = states.most_common(1)[0]
            return {"prefix": p[:n], "district": district if n == 3 else None, "district_share": round(hits / total, 2) if n == 3 else None,
                    "state": st, "state_code": sc, "state_share": round(st_hits / total, 2)}
    return None


def repair(pin: str | None, state_code: str | None = None, city: str | None = None,
           customer_pins: dict[str, int] | None = None, limit: int = 3) -> list[dict[str, Any]]:
    """Real PINs one typo away (one wrong digit, or two neighbouring digits swapped), best first."""
    p = clean(pin)
    if len(p) != 6:
        return []
    known, customer_pins = directory(), customer_pins or {}
    cands: dict[str, str] = {}
    for i in range(6):
        for ch in "0123456789":
            q = p[:i] + ch + p[i + 1:]
            if ch != p[i] and q in known:
                cands.setdefault(q, f"digit {i + 1} read as {p[i]}, should be {ch}")
    for i in range(5):
        q = p[:i] + p[i + 1] + p[i] + p[i + 2:]
        if q != p and q in known:
            cands[q] = f"digits {i + 1} and {i + 2} swapped"
    scored = []
    for q, how in cands.items():
        d = known[q]
        s, why = 1.0, [how]
        if "swapped" in how:
            s += 0.5
        if state_code:
            if d["state_code"] == state_code:
                s += 2; why.append(f"matches the record's state ({d['state']})")
            else:
                s *= 0.15
        if city:
            if _in_city(d, city):
                s += 3; why.append(f"matches the record's city ({city})")
            else:
                s *= 0.3
        if q in customer_pins:
            s += 1 + min(1.5, 0.5 * customer_pins[q]); why.append(f"{customer_pins[q]} known customer(s) there")
        scored.append((s, q, why))
    total = sum(s for s, _, _ in scored) or 1.0
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{**known[q], "confidence": round(min(0.95, s / total), 2), "why": why} for s, q, why in scored[:limit]]


def check(pin: str | None, state_code: str | None = None, city: str | None = None,
          customer_pins: dict[str, int] | None = None) -> dict[str, Any]:
    """Classify a PIN against the rest of its record: ok | conflict | unlisted | missing."""
    p = clean(pin)
    if not p:
        return {"status": "missing", "pin": None}
    d = lookup(p)
    if d and (not state_code or not d["state_code"] or d["state_code"] == state_code):
        return {"status": "ok", "pin": p, **{k: d[k] for k in ("district", "state", "state_code", "lat", "lon")}}
    out = {"status": "conflict" if d else "unlisted", "pin": p, "region": region_guess(p),
           "suggestions": repair(p, state_code, city, customer_pins)}
    if d:
        out.update({"district": d["district"], "state": d["state"],
                    "note": f"PIN {p} is in {d['district']}, {d['state']}, but the record says {STATE_CODES.get(state_code or '', '?')}"})
    else:
        out["note"] = f"PIN {p} is not in the offline India Post list ({len(directory()):,} PINs), so it is probably mistyped"
    return out


def km(a: str | None, b: str | None) -> float | None:
    """Straight-line distance between two PINs (not road distance)."""
    x, y = lookup(a), lookup(b)
    if not x or not y or x["lat"] is None or y["lat"] is None:
        return None
    la1, lo1, la2, lo2 = map(math.radians, (x["lat"], x["lon"], y["lat"], y["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return round(2 * 6371 * math.asin(math.sqrt(h)), 1)


def nearest(origin: str, pins: Iterable[str], within_km: float) -> list[tuple[str, float]]:
    out = [(p, d) for p in set(pins) if (d := km(origin, p)) is not None and d <= within_km]
    return sorted(out, key=lambda x: x[1])
