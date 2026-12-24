"""Who to meet near a PIN, in a sensible order. Distances are straight lines between PIN areas, not road distance."""
from __future__ import annotations

from typing import Any

from . import pins


def plan(items: list[dict[str, Any]], accounts: dict[int, dict[str, Any]], origin: str, within_km: float, stops: int) -> dict[str, Any]:
    """``items`` is the ranked money list. Picks the most valuable stops in range, then orders them nearest-next."""
    here = pins.lookup(origin)
    if not here:
        return {"origin": None, "pin_check": pins.check(origin), "stops": [], "others": [], "straight_km": 0}
    by_acc = {i["account_id"]: i for i in items}
    near, bad = [], []
    for a in accounts.values():
        if a["kind"] == "unresolved":
            continue
        d = pins.km(origin, a.get("pin"))
        if d is None:
            if a.get("pin_check", {}).get("status") in ("unlisted", "conflict"):
                bad.append({"account_id": a["account_id"], "name": a["name"], "pin": a.get("pin"), "note": a["pin_check"].get("note")})
            continue
        if d <= within_km:
            i = by_acc.get(a["account_id"])
            near.append({"account_id": a["account_id"], "kind": a["kind"], "name": a["name"], "area": a.get("area"), "city": a.get("city"), "pin": a["pin"], "km": d,
                         "expected": i["expected"] if i else 0.0, "play": i["play"] if i else None, "play_name": i["play_name"] if i else None,
                         "headline": i["headline"] if i else "No action due. A courtesy visit only", "why": i["why"] if i else [], "contact": i["contact"] if i else None})
    near.sort(key=lambda s: (-s["expected"], s["km"]))
    chosen, rest = near[:stops], near[stops:]
    route, cur, total = [], origin, 0.0
    while chosen:
        nxt = min(chosen, key=lambda s: (pins.km(cur, s["pin"]) or 0.0, -s["expected"]))
        chosen.remove(nxt)
        leg = pins.km(cur, nxt["pin"]) or 0.0
        total += leg
        route.append({**nxt, "leg_km": leg, "order": len(route) + 1})
        cur = nxt["pin"]
    return {"origin": here, "within_km": within_km, "stops": route, "others": rest, "straight_km": round(total, 1), "bad_pins": bad,
            "expected_total": round(sum(s["expected"] for s in route), 2)}
