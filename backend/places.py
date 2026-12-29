"""Places in a plain question: PINs, PIN ranges, districts, cities and states, using the offline India Post list."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Callable

from . import pins
from .gstin_utils import STATE_CODES

# Everyday or older names -> India Post district(s). "|" means any of them.
RENAMED = {
    "mysore": "Mysuru", "belgaum": "Belagavi", "mangalore": "Dakshina Kannada", "mangaluru": "Dakshina Kannada",
    "kochi": "Ernakulam", "cochin": "Ernakulam", "trivandrum": "Thiruvananthapuram", "calicut": "Kozhikode",
    "vizag": "Visakhapatanam", "visakhapatnam": "Visakhapatanam", "baroda": "Vadodara", "trichy": "Tiruchirappalli",
    "secunderabad": "Hyderabad", "mumbai": "Mumbai|Mumbai Suburban", "bombay": "Mumbai|Mumbai Suburban",
    "bengaluru": "Bengaluru Urban|Bengaluru Rural", "bangalore": "Bengaluru Urban|Bengaluru Rural",
    "bangalore urban": "Bengaluru Urban", "bangalore rural": "Bengaluru Rural", "gurgaon": "Gurugram",
    "noida": "Gautam Buddha Nagar", "greater noida": "Gautam Buddha Nagar",
}
# Handled as hubs by the territory parser, so on their own they mean the hub, not the district.
HUB_WORDS = {"bengaluru", "bangalore", "pune", "hyderabad", "chennai", "gurugram", "gurgaon", "noida", "delhi", "new delhi"}
_BEFORE = r"\b(?:in|from|near|around|at|across|within|and|or|for|outside|except|excluding)\s+"
_PIN = r"(?:pin\s*codes?|pincodes?|pins?|postal\s+codes?)"

Free = Callable[[int, int], bool]
Take = Callable[[int, int], None]


@lru_cache(maxsize=1)
def districts() -> dict[str, str]:
    """Lower-case name -> district name(s) as India Post spells them."""
    out = {d["district"].lower(): d["district"] for d in pins.directory().values() if d["district"]}
    known = set(out.values())
    out.update({k: v for k, v in RENAMED.items() if set(v.split("|")) <= known})
    return out


@lru_cache(maxsize=1)
def _district_pattern() -> str:
    return "|".join(re.escape(n) for n in sorted(districts(), key=lambda n: (-len(n), n)))


def district_of(pin: str | None) -> str | None:
    d = pins.lookup(pin)
    return d["district"] if d else None


def edit_distance(a: str, b: str, cap: int = 3) -> int:
    """Edit distance counting a swap of two neighbours as one mistake."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                v = min(v, prev2[j - 2] + 1)
            cur.append(v)
        prev2, prev = prev, cur
    return prev[-1]

Spot = tuple[dict[str, str], int, int]  # a place, and where in the question it was read


def guess(word: str, near: dict[str, dict[str, str]], two_from: int = 8) -> dict[str, str] | None:
    """The one place in ``near`` that ``word`` is a misspelling of. Two places that fit equally well give no answer.
    Two wrong letters are allowed from ``two_from`` letters on."""
    allowed = 0 if len(word) < 5 else 1 if len(word) < two_from else 2
    best: dict[int, list[dict[str, str]]] = {}
    for name, geo in near.items():
        if allowed and name[0] == word[0]:
            d = edit_distance(word, name, allowed)
            if d <= allowed and geo not in best.setdefault(d, []):
                best[d].append(geo)
    closest = best[min(best)] if best else []
    return closest[0] if len(closest) == 1 else None


@lru_cache(maxsize=1)
def district_geos() -> dict[str, dict[str, str]]:
    return {n: {"kind": "district", "value": v, "label": v.replace("|", " / ") + " district"} for n, v in districts().items() if " " not in n and len(n) >= 6 and n not in HUB_WORDS}


_NOT = re.compile(r"(?:\bbut\s+)?\b(?:not|outside|except|excluding|(?:is|are|do|does)n['\u2019]?t)\s+(?:(?:in|from|near|around|at|within|based|located|of|for|the|any|customers?|accounts?|companies|city|state|district)\s+|%s\s+)*$" % _PIN)
_JOIN = re.compile(r"^(?:\s+districts?)?\s*(?:,|\bor\b|\band\b|\bnor\b)\s*(?:(?:in|from|near)\s+)?(?:%s\s+)?$" % _PIN)


def excluded(q: str, spots: list[Spot], take: Take) -> set[int]:
    """Which places the question rules out: 'not in Pune or Chennai'. Marks the 'not' as used."""
    out: set[int] = set()
    order = sorted(range(len(spots)), key=lambda i: spots[i][1])
    for n, i in enumerate(order):
        start = spots[i][1]
        m = _NOT.search(q[:start])
        if m:
            take(m.start(), start)
            out.add(i)
        elif n and order[n - 1] in out and _JOIN.match(q[spots[order[n - 1]][2]:start]):
            out.add(i)
    return out


def parse(q: str, free: Free, take: Take, only_place: bool) -> list[Spot]:
    """Places in ``q`` (lower case), marking the words used. ``only_place`` is true when the question is nothing
    but one name, so a bare district such as 'Mysuru' can safely be read as a place."""
    found: list[Spot] = []

    def add(kind: str, value: str, label: str, span: tuple[int, int]) -> None:
        found.append(({"kind": kind, "value": value, "label": label}, *span))

    # 560001-560100, "560001 to 560100"
    for m in re.finditer(r"(?:" + _PIN + r"\s*)?\b([1-9]\d{5})\s*(?:-|–|to)\s*([1-9]\d{5})\b", q):
        if free(*m.span()):
            lo, hi = sorted(m.groups())
            add("pin_range", f"{lo}-{hi}", f"PIN {lo} to {hi}", m.span())
            take(*m.span())
    for m in re.finditer(r"\b([1-9]\d{5})\b", q):
        if free(*m.span()):
            add("pin", m.group(1), f"PIN {m.group(1)}", m.span())
            take(*m.span())
    # 560xxx, 560*, "PIN starting with 560", or just "560"
    starts = [r"\b([1-9]\d{1,4})(?:x+|\*+)(?!\w)", _PIN + r"\s+(?:(?:starting|beginning|starts?|begins?)\s+(?:with\s+)?)?([1-9]\d{1,4})\b", r"^\s*([1-9]\d{2,4})\s*$"]
    for pat in starts:
        for m in re.finditer(pat, q):
            if free(*m.span()):
                add("pin_prefix", m.group(1), f"PIN {m.group(1)}…", m.span())
                take(*m.span())
    names = _district_pattern()
    for pat in (r"\b(" + names + r")\s+districts?\b", r"\bdistricts?\s+(?:of\s+)?(" + names + r")\b"):
        for m in re.finditer(pat, q):
            if free(*m.span()):
                add("district", districts()[m.group(1)], districts()[m.group(1)].replace("|", " / ") + " district", m.span())
                take(*m.span())
    for pat in ([r"\b(" + names + r")\b"] if only_place else [_BEFORE + r"(" + names + r")\b", r"\b(bengaluru urban|bengaluru rural|bangalore urban|bangalore rural)\b"]):
        for m in re.finditer(pat, q):
            if m.group(1) not in HUB_WORDS and free(*m.span(1)):
                add("district", districts()[m.group(1)], districts()[m.group(1)].replace("|", " / ") + " district", m.span(1))
                take(*m.span(1))
    for code, name in STATE_CODES.items():
        if int(code) < 90 and code != "28":
            for m in re.finditer(r"\b" + re.escape(name.lower()).replace(r"\&", r"(?:&|and)") + r"\b", q):
                if name != "Delhi" and free(*m.span()):  # Delhi has its own rule: 'Delhi NCR' is wider than Delhi
                    add("state", code, f"{name} ({code})", m.span())
                    take(*m.span())
    return found


def matches(geo: dict[str, str], pin: str | None) -> bool:
    """Is ``pin`` inside this PIN, range, prefix or district?"""
    p, v = pins.clean(pin), geo["value"]
    if not p:
        return False
    if geo["kind"] == "pin":
        return p == v
    if geo["kind"] == "pin_prefix":
        return p.startswith(v)
    if geo["kind"] == "pin_range":
        lo, _, hi = v.partition("-")
        return lo <= p <= hi
    if geo["kind"] == "district":
        return district_of(p) in v.split("|")
    return False


