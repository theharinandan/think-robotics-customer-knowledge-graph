"""Which customers are quietly leaving, and why?

Every customer is compared with their own rhythm: the middle number of days between their orders. How long a silence is normal is
learned from the data: all gaps between orders, each divided by that customer's rhythm at the time, show how rarely a customer who
stayed was silent for so long. Then the records are searched for a likely reason.

``check`` goes back in time: it raises the alerts with only the orders known on earlier days and looks at what happened next.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from .workflows import days_ago
from . import dataset

MIN_ORDERS = 4          # three gaps: fewer is not a rhythm
MIN_DAYS = 90           # the data must run at least this long
LATE, GONE = 1.5, 2.2   # times the usual gap
RARE_LATE, RARE_GONE = 0.15, 0.05
SHORTEST = 14           # a few days of silence are never an alarm


def _days(acc: dict[str, Any]) -> list[date]:
    return sorted({date.fromisoformat(i["date"][:10]) for i in acc["invoices"]})


def _gaps(days: list[date]) -> list[int]:
    return [(b - a).days for a, b in zip(days, days[1:])]


def _ratios(all_days: list[list[date]]) -> list[float]:
    """Each gap divided by the customer's rhythm before it."""
    out = []
    for days in all_days:
        g = _gaps(days)
        out += [g[i] / max(1, median(g[:i])) for i in range(MIN_ORDERS - 1, len(g))]
    return sorted(out)


def _rare(ratios: list[float], x: float) -> float | None:
    """The share of all gaps that were at least this long and still ended with an order."""
    return sum(r >= x for r in ratios) / len(ratios) if len(ratios) >= 20 else None


def _judge(days: list[date], now: date, ratios: list[float]) -> dict[str, Any] | None:
    if len(days) < MIN_ORDERS:
        return None
    usual = median(_gaps(days))
    since = (now - days[-1]).days
    x = since / max(1, usual)
    rare = _rare(ratios, x)
    level = None
    if since >= SHORTEST:
        if x >= GONE and (rare is None or rare <= RARE_GONE):
            level = "Leaving"
        elif x >= LATE and (rare is None or rare <= RARE_LATE):
            level = "Slowing down"
    return {"usual": round(usual), "since": since, "times": round(x, 1), "rare": None if rare is None else round(rare, 3), "level": level, "expected": (days[-1] + timedelta(days=round(usual))).isoformat()}


def _why(acc: dict[str, Any], last: date) -> list[dict[str, Any]]:
    """Likely reasons in the records, strongest first. They fit in time; that does not prove them."""
    out = []
    near = (last - timedelta(days=60)).isoformat()
    for t in acc["tickets"]:
        if t["status"] != "Resolved" and t["date"] >= near:
            out.append((3 if t["severity"] == "Critical" else 2 if t["severity"] == "High" else 1, {"kind": "Open complaint", "text": f"{t['subject']} ({t['severity'].lower()}, open for {max(0, days_ago(t['date']))} days)", "do": "Solve this first, then call.", "ev": t["ev"]}))
    for r in acc["rfqs"]:
        if r["status"] in ("Open", "Quoted", "Abandoned BOM") and r["date"] >= last.isoformat() and days_ago(r["date"]) >= 3:
            what = ", ".join(i["name"] for i in r["items"][:2]) or "a price"
            out.append((2.5, {"kind": "Unanswered enquiry", "text": f"Asked for {what} {days_ago(r['date'])} days ago and has not ordered it", "do": "Send the price today.", "ev": r["ev"]}))
    for i in acc["invoices"]:
        if i["payment_status"] == "Overdue" and i["date"] >= near:
            out.append((1.5, {"kind": "Overdue payment", "text": f"Invoice {i['invoice_no']} is overdue", "do": "Ask if something was wrong with the order.", "ev": i["ev"]}))
            break
    inv = sorted(acc["invoices"], key=lambda i: i["date"])
    if len(inv) >= 6:
        old, new = median(i["amount"] for i in inv[:-3]), median(i["amount"] for i in inv[-3:])
        if old > 0 and new < 0.5 * old:
            out.append((1.2, {"kind": "Smaller orders", "text": f"Their last 3 orders were about {1 - new / old:.0%} smaller than before", "do": "Ask who else supplies them now.", "ev": inv[-1]["ev"]}))
    return [r for _, r in sorted(out, key=lambda x: -x[0])[:3]]


def check(all_days: list[list[date]], now: date) -> dict[str, Any]:
    """Alerts raised on earlier days, with only what was known then. Did those customers really stay silent?"""
    first = min((d[0] for d in all_days if d), default=now)
    out = {"flagged": 0, "flagged_silent": 0, "other": 0, "other_silent": 0, "days": 0}
    cut = now - timedelta(days=60)
    warned: set[int] = set()
    while (cut - first).days >= MIN_DAYS:
        out["days"] += 1
        known = [[d for d in days if d <= cut] for days in all_days]
        ratios = _ratios(known)
        for n, (days, k) in enumerate(zip(all_days, known)):
            j = _judge(k, cut, ratios)
            if not j or j["since"] > 180:
                continue
            silent = not any(cut < d <= cut + timedelta(days=60) for d in days)
            if j["level"]:
                if n in warned:
                    continue  # one alert per silence is counted once
                warned.add(n)
                out["flagged"] += 1
                out["flagged_silent"] += silent
            else:
                warned.discard(n)
                out["other"] += 1
                out["other_silent"] += silent
        cut -= timedelta(days=30)
    return out | {"right": round(out["flagged_silent"] / out["flagged"], 3) if out["flagged"] else None, "normal": round(out["other_silent"] / out["other"], 3) if out["other"] else None, "enough": out["flagged"] >= 10}


def everyone(state: Any) -> dict[str, Any]:
    memo = state.graph.memo
    if "leaving" in memo:
        return memo["leaving"]
    accs = [a for a in state.graph.accounts() if a["invoices"]]
    all_days = [_days(a) for a in accs]
    now = dataset.today()
    span = (now - min((d[0] for d in all_days), default=now)).days
    rows: list[dict[str, Any]] = []
    steady = 0
    ratios = _ratios(all_days)
    if span >= MIN_DAYS:
        for a, days in zip(accs, all_days):
            j = _judge(days, now, ratios)
            if not j:
                continue
            steady += 1
            if not j["level"]:
                continue
            length = max(30, (days[-1] - days[0]).days)
            year = a["lifetime_revenue"] / length * 365 if length >= 90 else a["lifetime_revenue"]
            rows.append({**j, "account_id": a["account_id"], "account": a["name"], "city": a["city"], "region": a["region"], "industry": a["vertical"] if a["vertical"] != "Unclassified" else None, "last": days[-1].isoformat(), "orders": len(days),
                         "days": [d.isoformat() for d in days[-9:]], "year_value": round(min(year, a["lifetime_revenue"] * 2), 2), "why": _why(a, days[-1]), "phone": a["phone"], "contact": a["contacts"][0]["name"] if a["contacts"] else None,
                         "evidence": [i["ev"] for i in sorted(a["invoices"], key=lambda i: i["date"])[-3:]]})
    rows.sort(key=lambda r: (r["level"] != "Leaving", -r["year_value"], r["account_id"]))
    memo["leaving"] = {"items": rows, "watched": steady, "customers": len(accs), "span": span, "enough": span >= MIN_DAYS and steady > 0, "need_days": MIN_DAYS, "need_orders": MIN_ORDERS, "at_risk": round(sum(r["year_value"] for r in rows), 2),
                       "today": now.isoformat(), "tested": check(all_days, now) if span >= MIN_DAYS + 60 else None}
    return memo["leaving"]


def for_account(state: Any, acc: dict[str, Any]) -> dict[str, Any] | None:
    """The order rhythm of one customer, with the alarm when there is one. None when they have no rhythm yet."""
    page = everyone(state)
    row = next((r for r in page["items"] if r["account_id"] == acc["account_id"]), None)
    if row or not page["enough"]:
        return row
    days = _days(acc)
    now = dataset.today()
    if len(days) < MIN_ORDERS or (now - days[0]).days < MIN_DAYS:
        return None
    usual = median(_gaps(days))
    since = (now - days[-1]).days
    return {"account_id": acc["account_id"], "usual": round(usual), "since": since, "times": round(since / max(1, usual), 1), "rare": None, "level": None, "expected": (days[-1] + timedelta(days=round(usual))).isoformat(),
            "last": days[-1].isoformat(), "orders": len(days), "days": [d.isoformat() for d in days[-9:]], "why": []}
