"""What the loaded data itself tells us: its products and prices, its industries and the date it runs to.

Nothing about the company's products is fixed in the code. ``describe`` reads it from the records after every change,
``apply`` makes it current for this process, and it is stored with the data so every process sees the same.
"""
from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import date
from statistics import median
from typing import Any, Callable, Iterable

from . import seed_data

CATALOG: dict[str, dict[str, Any]] = {}  # changed in place, so every module that imported it sees the current one
INDUSTRIES: list[str] = []
_now: dict[str, Any] = {}
_watchers: list[Callable[[], None]] = []


def today() -> date:
    """The day every "days ago" is counted from: the last day in the data, never later than the real today."""
    return _now["as_of"]


def is_sample() -> bool:
    return _now["sample"]


def list_price(sku: str) -> float:
    return CATALOG[sku].get("list") or CATALOG[sku]["price"]


def on_change(fn: Callable[[], None]) -> None:
    """``fn`` runs now and again whenever the catalogue changes."""
    _watchers.append(fn)
    fn()


def _sample_catalog() -> dict[str, dict[str, Any]]:
    return {k: {**v, **({"list": seed_data.LIST_PRICES[k]} if k in seed_data.LIST_PRICES else {})} for k, v in seed_data.CATALOG.items()}


def _as_of(records: list[dict[str, Any]], sample: bool) -> date:
    if os.environ.get("SUTRA_AS_OF_DATE"):
        return date.fromisoformat(os.environ["SUTRA_AS_OF_DATE"])
    if sample:
        return seed_data.SYNTHETIC_REFERENCE_DATE
    now = date.today().isoformat()
    # public news may be newer than the last order; the company's own records set the date
    own = [r["event_date"][:10] for r in records if r["event_date"] and r["source"] != "PUBLIC_EVIDENCE" and r["event_date"][:10] <= now]
    return date.fromisoformat(max(own)) if own else date.today()


def describe(records: list[dict[str, Any]], price_list: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The catalogue, industries and date of these records. ``price_list`` (a Products sheet) wins over prices seen on invoices."""
    sample = any(r.get("origin") == "synthetic" and not r["ingested"] for r in records) or not records
    cat = _sample_catalog() if sample else {}
    names: dict[str, Counter] = defaultdict(Counter)
    kinds: dict[str, Counter] = defaultdict(Counter)
    prices: dict[str, list[float]] = defaultdict(list)
    hsn: dict[str, str] = {}
    for r in records:
        if r["source"] not in ("ERP_GST_INVOICE", "WEB_RFQ"):
            continue
        for ln in (r["payload"].get("lines") or []) + (r["payload"].get("items") or []):
            sku = ln.get("sku")
            if not sku or sku in cat:
                continue
            names[sku][ln.get("name") or sku] += 1
            if ln.get("category"):
                kinds[sku][ln["category"]] += 1
            qty = float(ln.get("qty") or 0)
            if ln.get("unit_price"):
                prices[sku].append(float(ln["unit_price"]))
            elif qty > 0 and ln.get("amount"):
                prices[sku].append(float(ln["amount"]) / qty)
            if ln.get("hsn"):
                hsn[sku] = str(ln["hsn"])
    for sku in names:
        cat[sku] = {"name": names[sku].most_common(1)[0][0], "price": round(median(prices[sku]), 2) if prices[sku] else 0.0,
                    "category": kinds[sku].most_common(1)[0][0] if kinds[sku] else "Other", **({"hsn": hsn[sku]} if sku in hsn else {})}
    for sku, p in (price_list or {}).items():
        base = cat.get(sku) or {"name": sku, "price": 0.0, "category": "Other"}
        cat[sku] = {**base, **{k: v for k, v in p.items() if v}}
    return {"sample": sample, "as_of": _as_of(records, sample).isoformat(), "catalog": cat,
            "industries": sorted({r["vertical"] for r in records if r.get("vertical")})}


def apply(d: dict[str, Any]) -> bool:
    """Make this description current. True when "days ago" or the products changed, so stored profiles must be rebuilt."""
    changed = _now.get("raw") != d
    moved = not _now or _now["raw"]["as_of"] != d["as_of"]
    recat = not _now or {k: v["category"] for k, v in _now["raw"]["catalog"].items() if k in d["catalog"]} != {k: v["category"] for k, v in d["catalog"].items() if k in _now["raw"]["catalog"]}
    if changed:
        _now.update(raw=d, as_of=date.fromisoformat(d["as_of"]), sample=d["sample"])
        CATALOG.clear()
        CATALOG.update(d["catalog"])
        INDUSTRIES[:] = d["industries"]
        for fn in _watchers:
            fn()
    return moved or recat


def words_of(texts: Iterable[str]) -> Counter:
    """How many of these product names use each word."""
    import re
    return Counter(w for t in texts for w in set(re.findall(r"[a-z][a-z0-9]{2,}", t.lower())))


apply(describe([]))
