"""What is this customer building, and which parts are missing?

1. Every product is given a job (computer, laser scanner, wheels ...) from the words in its name, so any catalogue works.
2. The jobs a customer has covered are compared with the parts lists of six kinds of machine (naive Bayes: how well does each
   machine explain what they bought?). When no machine is clearly ahead the answer is "not sure".
3. The parts of that machine they never bought from us are the gap. The product offered for a gap is the one that other
   customers building the same machine buy most.

The parts lists and the probabilities below are product knowledge written by us, not learned. ``check`` measures them on the
loaded data by hiding parts a customer did buy.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Any

from .dataset import CATALOG, list_price

# job: (words shown, words that name it, words that rule it out, how many one machine takes)
JOBS: dict[str, tuple[str, str, str, int]] = {
    "computer": ("Computer", r"jetson|orin|xavier|raspberry pi \d|sima|coral|edge ai kit|nuc\b|rockchip", r"camera|case|cable|fan", 1),
    "board": ("Controller board", r"arduino|esp32|esp8266|stm32|teensy|micro:?bit|raspberry pi pico", r"shield|case|cable", 1),
    "lidar": ("Laser scanner", r"lidar|laser scanner", r"mount|cable", 1),
    "camera": ("Camera", r"camera|realsense|webcam|stereolabs|\bzed\b", r"mount|cable|case", 1),
    "imu": ("Motion sensor", r"\bimu\b|\d-axis|gyro|accelerometer", r"arm|cobot", 1),
    "drive": ("Drive motors", r"hub motor|gear(ed)? motor|dc motor|wheel motor|motor with encoder", r"stepper|servo|drone", 2),
    "wheels": ("Wheels", r"\bwheels?\b|caster|omni", r"motor", 1),
    "battery": ("Battery", r"batter(y|ies)|li-?po|li-?ion|lifepo", r"charger|holder|strap", 1),
    "frame": ("Frame", r"(drone|quad\w*|uav|f450|hexa\w*).*frame|frame.*(drone|quad|uav)", r"$^", 1),
    "flight": ("Flight controller", r"flight controller|pixhawk|ardupilot|avionics|cube orange", r"$^", 1),
    "rotor": ("Rotor motors", r"brushless.*motor|drone motor|\b22\d\d\b.*motor|bldc", r"hub|esc\b|controller", 1),
    "esc": ("Speed controllers", r"\besc\b|speed controller", r"$^", 1),
    "props": ("Propellers", r"propeller|\bprops?\b", r"$^", 1),
    "arm": ("Robot arm", r"robot(ic)? arm|cobot|6-?dof|manipulator", r"gripper", 1),
    "gripper": ("Gripper", r"gripper|end effector|suction cup", r"$^", 1),
    "stepper": ("Stepper motors", r"stepper motor|nema ?\d\d", r"driver", 3),
    "driver": ("Motor drivers", r"stepper driver|tmc\d{4}|a4988|drv88\d\d|motor driver", r"$^", 3),
    "servo": ("Servos", r"\bservos?\b", r"tester|horn", 2),
    "sensors": ("Sensor kit", r"sensor kit|sensors? pack|\d+ in 1 sensor", r"$^", 1),
}
MUST, OFTEN, RARE = 0.8, 0.3, 0.03  # how often a machine of this kind contains the part
MACHINES: dict[str, dict[str, Any]] = {
    "amr": {"name": "Warehouse robot", "a": "a warehouse robot", "must": ["computer", "lidar", "camera", "drive", "wheels", "battery"], "often": ["imu"], "fields": r"warehouse|logistic|amr|agv|mobile robot|retail|delivery"},
    "drone": {"name": "Drone", "a": "a drone", "must": ["frame", "flight", "rotor", "esc", "props", "battery"], "often": ["camera", "computer", "imu"], "fields": r"drone|uav|aero|agri|survey|sky"},
    "arm": {"name": "Pick-and-place arm", "a": "a pick-and-place arm", "must": ["arm", "gripper", "camera", "computer"], "often": ["stepper"], "fields": r"factory|automation|manufactur|mechatron|machine"},
    "motion": {"name": "Motion machine", "a": "a motion machine, such as a CNC or a dispenser", "must": ["stepper", "driver", "board"], "often": ["servo"], "fields": r"factory|automation|medical|manufactur|design"},
    "learn": {"name": "Learning robot", "a": "learning robots for a lab", "must": ["board", "sensors", "servo"], "often": ["computer", "camera", "battery"], "fields": r"educat|school|college|universit|institute|academ|lab"},
    "vision": {"name": "Smart camera", "a": "a smart camera system", "must": ["computer", "camera"], "often": ["board", "imu"], "fields": r"medical|vision|surveil|security|retail|inspect"},
}
SURE, LIKELY = 0.75, 0.5
FIELD = 3.0  # how much the customer's industry may tip the balance


@lru_cache(maxsize=4096)
def jobs_of(name: str) -> tuple[str, ...]:
    t = name.lower()
    return tuple(j for j, (_, yes, no, _n) in JOBS.items() if re.search(yes, t) and not re.search(no, t))


def _covered(acc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The jobs a customer has parts for, and the records that show it."""
    out: dict[str, dict[str, Any]] = {}
    for s in acc["skus"]:
        for j in jobs_of(s["name"]):
            c = out.setdefault(j, {"state": "bought", "qty": 0, "products": [], "evidence": []})
            c["qty"] += s["qty"]
            c["products"].append(s["name"])
            c["evidence"] += s["evidence"]
    for r in acc["rfqs"]:
        for i in r["items"]:
            for j in jobs_of(i["name"]):
                if j not in out or out[j]["state"] == "asked":
                    c = out.setdefault(j, {"state": "asked", "qty": 0, "products": [], "evidence": []})
                    c["qty"] += i["qty"]
                    c["products"].append(i["name"])
                    c["evidence"].append(r["ev"])
    return out


def guess(have: set[str], field: str | None) -> list[tuple[str, float]]:
    """Every machine with the chance that it is the one, best first."""
    logs = {}
    for k, m in MACHINES.items():
        p = math.log(FIELD if field and re.search(m["fields"], field.lower()) else 1.0)
        for j in have:
            p += math.log(MUST if j in m["must"] else OFTEN if j in m["often"] else RARE)
        logs[k] = p
    top = max(logs.values())
    w = {k: math.exp(v - top) for k, v in logs.items()}
    s = sum(w.values())
    return sorted(((k, v / s) for k, v in w.items()), key=lambda x: (-x[1], x[0]))


def decide(have: set[str], field: str | None) -> tuple[str | None, float, list[tuple[str, float]]]:
    """(machine or None when not sure, chance, all guesses). Two parts of the machine are the least we accept."""
    g = guess(have, field)
    k, p = g[0]
    known = len(have & set(MACHINES[k]["must"]))
    return (k if known >= 2 and p >= LIKELY else None), p, g


def _field(acc: dict[str, Any]) -> str | None:
    return acc["vertical"] if acc["vertical"] != "Unclassified" else None


def _all(state: Any) -> dict[int, dict[str, Any]]:
    """machine, chance and covered jobs of every customer."""
    memo = state.graph.memo
    if "machines" not in memo:
        rows = {}
        for a in state.graph.accounts():
            c = _covered(a)
            k, p, g = decide(set(c), _field(a))
            rows[a["account_id"]] = {"machine": k, "chance": p, "guesses": g, "covered": c}
        memo["machines"] = rows
    return memo["machines"]


def _offers(state: Any) -> dict[tuple[str, str], tuple[str, int]]:
    """(machine, job): the product to offer and how many builders of that machine buy it. Machine "" is everybody."""
    memo = state.graph.memo
    if "offers" not in memo:
        n: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for a in state.graph.accounts():
            k = _all(state)[a["account_id"]]["machine"]
            for s in a["skus"]:
                if s["sku"] in CATALOG:
                    for j in jobs_of(s["name"]):
                        n["", j][s["sku"]] += 1
                        if k:
                            n[k, j][s["sku"]] += 1
        for sku, c in CATALOG.items():  # sold by us but not bought yet
            for j in jobs_of(c["name"]):
                n["", j][sku] += 0
        memo["offers"] = {key: min(((sku, c) for sku, c in cnt.items()), key=lambda x: (-x[1], list_price(x[0]) or 1e12, x[0])) for key, cnt in n.items()}
    return memo["offers"]


def _machines_wanted(m: dict[str, Any], covered: dict[str, dict[str, Any]]) -> int:
    """How many machines the parts they have would make: the scarcest part decides."""
    return max(1, int(min((covered[j]["qty"] // JOBS[j][3] for j in m["must"] if j in covered), default=1)))


def for_account(state: Any, acc: dict[str, Any]) -> dict[str, Any] | None:
    """The machine a customer is building, its parts and the gap. None when they have no parts at all."""
    row = _all(state).get(acc["account_id"])
    if row is None:
        c = _covered(acc)
        k, p, g = decide(set(c), _field(acc))
        row = {"machine": k, "chance": p, "guesses": g, "covered": c}
    covered = row["covered"]
    if not covered:
        return None
    guesses = [{"key": k, "name": MACHINES[k]["name"], "chance": round(p, 2)} for k, p in row["guesses"][:3] if p >= 0.05]
    base = {"account_id": acc["account_id"], "account": acc["name"], "city": acc["city"], "industry": _field(acc), "chance": round(row["chance"], 2), "guesses": guesses}
    if not row["machine"]:
        return {**base, "machine": None, "name": None, "a": None, "level": "Not sure", "parts": [], "extra": [], "have": 0, "total": 0, "value": 0.0, "units": 1, "stage": None,
                "why": "What they bought fits more than one machine." if len(covered) > 1 else "They bought only one kind of robot part, which is too little to tell."}
    m = MACHINES[row["machine"]]
    units = _machines_wanted(m, covered)
    offers, parts = _offers(state), []
    peers = [x for i, x in _all(state).items() if x["machine"] == row["machine"] and i != acc["account_id"]]
    for j in m["must"]:
        p: dict[str, Any] = {"job": j, "label": JOBS[j][0]}
        if j in covered:
            c = covered[j]
            p |= {"state": c["state"], "products": list(dict.fromkeys(c["products"]))[:3], "qty": c["qty"], "evidence": list(dict.fromkeys(c["evidence"]))[:5]}
        else:
            sku, _ = offers.get((row["machine"], j)) or offers.get(("", j)) or (None, 0)
            buy = sum(j in x["covered"] and x["covered"][j]["state"] == "bought" for x in peers)
            p |= {"state": "missing" if sku else "unsold", "qty": units * JOBS[j][3], "evidence": [], "products": [CATALOG[sku]["name"]] if sku else [], "sku": sku,
                  "price": list_price(sku) if sku else None, "value": round(units * JOBS[j][3] * list_price(sku), 2) if sku else 0.0, "peers": buy, "of": len(peers)}
        parts.append(p)
    have = [p for p in parts if p["state"] in ("bought", "asked")]
    gap = [p for p in parts if p["state"] == "missing"]
    names = [p["label"].lower() for p in have]
    return {**base, "machine": row["machine"], "name": m["name"], "a": m["a"], "level": "Probably" if row["chance"] >= SURE else "Possibly", "parts": parts, "have": len(have), "total": len(parts), "units": units,
            "stage": "Prototype" if units <= 2 else "Small batch" if units < 10 else "Production", "value": round(sum(p["value"] for p in gap), 2),
            "extra": [{"job": j, "label": JOBS[j][0], "products": list(dict.fromkeys(c["products"]))[:2], "evidence": list(dict.fromkeys(c["evidence"]))[:3]} for j, c in covered.items() if j not in m["must"]],
            "why": f"They bought or asked for {_and(names)}. Of the six machines we know, {m['a']} explains this best."}


def survives(acc: dict[str, Any]) -> str | None:
    """The machine that can still be told from this version of a customer. Used when a source is switched off."""
    return decide(set(_covered(acc)), _field(acc))[0]


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def check(state: Any) -> dict[str, Any]:
    """How good is it on this data? Two questions, both answered without the customer's industry.

    parts     hide one part a customer bought. Is it listed as missing? Compared with picking as many jobs at random.
    industry  does the machine fit the industry written in the customer list, which the method did not see?
    """
    memo = state.graph.memo
    if "machine_check" in memo:
        return memo["machine_check"]
    sold = {j for c in CATALOG.values() for j in jobs_of(c["name"])}
    n = hit = 0
    luck = 0.0
    fit = seen = quiet = 0
    for a in state.graph.accounts():
        have = {j for s in a["skus"] for j in jobs_of(s["name"])}
        if len(have) >= 3:
            for j in sorted(have):
                left = have - {j}
                k, _, _ = decide(left, None)
                n += 1
                if k:
                    gap = set(MACHINES[k]["must"]) - left
                    hit += j in gap
                    luck += min(1.0, len(gap & sold) / max(1, len(sold - left)))
        if len(have) >= 2 and _field(a) and any(re.search(m["fields"], _field(a).lower()) for m in MACHINES.values()):
            k, _, _ = decide(have, None)
            if k:
                seen += 1
                fit += bool(re.search(MACHINES[k]["fields"], _field(a).lower()))
            else:
                quiet += 1
    memo["machine_check"] = {"cases": n, "found": round(hit / n, 3) if n else None, "random": round(luck / n, 3) if n else None, "customers": seen, "fits": round(fit / seen, 3) if seen else None, "not_sure": quiet, "enough": n >= 20}
    return memo["machine_check"]


def everyone(state: Any) -> dict[str, Any]:
    memo = state.graph.memo
    if "robots" not in memo:
        rows = [r for a in state.graph.accounts() if (r := for_account(state, a))]
        sure = sorted((r for r in rows if r["machine"]), key=lambda r: (-(r["value"] * r["chance"]), -r["have"], r["account_id"]))
        kinds = [{"key": k, "name": m["name"], "customers": sum(r["machine"] == k for r in sure), "value": round(sum(r["value"] for r in sure if r["machine"] == k), 2), "parts": [JOBS[j][0] for j in m["must"]]} for k, m in MACHINES.items()]
        memo["robots"] = {"items": sure, "unsure": [r for r in rows if not r["machine"]], "kinds": sorted(kinds, key=lambda k: -k["customers"]), "value": round(sum(r["value"] for r in sure), 2), "check": check(state)}
    return memo["robots"]
