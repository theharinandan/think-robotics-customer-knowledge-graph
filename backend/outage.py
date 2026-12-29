"""What happens when a source system goes dark? Rebuilds the graph in memory without it and compares.

Nothing is written. A fact that only that system knew becomes *unknown*, not silently kept.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from . import confidence, robots
from .entity_resolution import evaluate, resolve
from .pipeline import SOURCES, State, build_account

FACTS = ["legal_name", "pan", "primary_email_domain", "phone", "city", "area", "pin", "state_code", "vertical", "website"]


def _levels(accs: list[dict[str, Any]]) -> dict[str, int]:
    c: Counter[str] = Counter()
    for a in accs:
        for f in FACTS:
            c[a["lineage"][f]["level"] if f in a["lineage"] else "Unknown"] += 1
    return {k: c[k] for k in ("Confirmed", "Likely", "Weak", "Unknown")}


def simulate(state: State, decisions: list[dict[str, Any]], er_config: dict[str, float] | None, source: str, focus: int | None = None) -> dict[str, Any]:
    if source not in SOURCES:
        raise ValueError(f"Source must be one of {', '.join(SOURCES)}")
    before = state.active_accounts()
    left = [r for r in state.records.values() if r["source"] != source]
    res = resolve(left, decisions, er_config)
    recs = {r["record_id"]: r for r in left}
    where = {rid: i for i, c in enumerate(res["clusters"]) for rid in c}
    edges: dict[int, list[dict[str, Any]]] = {}
    for p in res["pairs"]:
        if where[p["rec_a"]] == where[p["rec_b"]] and (p["band"] == "auto" or p["status"] == "approved"):
            edges.setdefault(where[p["rec_a"]], []).append(p)
    machines = 0
    built = {i: build_account(i, "account", c[0], [recs[r] for r in c], res["features"], False) for i, c in enumerate(res["clusters"])}
    after, changed, gone = [], [], []
    for a in before:
        homes = Counter(where[r] for r in a["record_ids"] if r in where)
        if not homes:
            gone.append({"account_id": a["account_id"], "name": a["name"]})
            continue
        i = homes.most_common(1)[0][0]
        b = built[i]
        ident = confidence.identity(b["record_ids"], edges.get(i, []), bool(b["pan"]))
        after.append(b)
        machines += robots.survives(b) is not None
        diffs = []
        for f in FACTS:
            x, y = a["lineage"].get(f), b["lineage"].get(f)
            if not x or x.get("winning_source") == "MANUAL_CORRECTION":
                continue
            if not y:
                diffs.append({"field": x["label"], "before": x["confidence"], "after": 0.0, "before_level": x["level"], "after_level": "Unknown", "value": x["golden_value"], "after_value": None})
            elif abs(x["confidence"] - y["confidence"]) >= 0.01 or str(x["golden_value"]) != str(y["golden_value"]):
                diffs.append({"field": x["label"], "before": x["confidence"], "after": y["confidence"], "before_level": x["level"], "after_level": y["level"], "value": x["golden_value"], "after_value": y["golden_value"]})
        drop = sum(d["before"] - d["after"] for d in diffs)
        changed.append({"account_id": a["account_id"], "name": a["name"], "drop": round(drop, 2), "pieces": len(homes), "identity_before": a["identity"]["confidence"], "identity_after": ident["confidence"],
                        "revenue_before": a["lifetime_revenue"], "revenue_after": b["lifetime_revenue"], "facts": sorted(diffs, key=lambda d: d["after"] - d["before"])})
    changed.sort(key=lambda c: (c["account_id"] != focus, -c["drop"]))
    m = evaluate(res["clusters"], {r["record_id"]: r["entity_label"] for r in left if not r["ingested"]})
    nfacts = len(FACTS) * len(before)
    lv_after = _levels(after)
    lv_after["Unknown"] += len(FACTS) * len(gone)
    return {"source": source, "records_lost": len(state.records) - len(left), "accounts": len(before), "facts": nfacts, "before": _levels(before), "after": lv_after,
            "split": sum(1 for c in changed if c["pieces"] > 1), "gone": gone, "changed": changed[:20], "wrong_merges": m["over_merged_clusters"], "machines_before": sum(robots.survives(a) is not None for a in before), "machines_after": machines,
            "revenue_hidden": round(sum(a["lifetime_revenue"] for a in before) - sum(a["lifetime_revenue"] for a in after), 2)}
