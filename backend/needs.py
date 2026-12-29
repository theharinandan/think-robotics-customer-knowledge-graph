"""What each customer is likely to need next, and why.

Five kinds of reason, each with the records behind it:

    ASKED      they asked for a price and have not ordered it
    REORDER    they, or most buyers of this item, buy it again after a regular number of days
    ALSO_BUY   customers who bought the same things also bought this ("bought this, also bought that")
    NEWS       public news about them that usually means buying
    ENGINEER   a known technical follow-on, for products where our engineers wrote a rule

ALSO_BUY is learned from the orders in the loaded data. Five ways of ranking are tried on orders we already know: one product is
hidden from a customer, the method has to guess it back, and the way that guesses best on *this* data is the one used.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date
from statistics import median
from typing import Any, Iterable

from .dataset import CATALOG, list_price
from .workflows import PRODUCT_TERMS, account_signals, days_ago

MIN_BOTH, MIN_LIFT, MIN_SHARE = 3, 1.2, 0.2  # fewer than three customers is an anecdote
METHODS = {
    "together": "Bought together: products that the same customers buy (item-to-item cosine similarity)",
    "similar": "Similar customers: what customers with the most products in common bought (nearest neighbours)",
    "blend": "Bought together, plus what is popular in the customer's industry",
    "industry": "Most popular in the customer's industry",
    "popular": "Most popular overall",
}
LABEL = {"ASKED": "Asked for a price", "REORDER": "Time to reorder", "ALSO_BUY": "Customers like them also buy", "NEWS": "In the news", "ENGINEER": "Technical follow-on"}


class Baskets:
    """Who bought what."""

    def __init__(self, customers: Iterable[tuple[int, str, set[str]]]):
        self.has: dict[int, set[str]] = {}
        self.kind: dict[int, str] = {}
        self.count: Counter = Counter()
        self.both: dict[str, Counter] = defaultdict(Counter)
        self.in_kind: dict[str, Counter] = defaultdict(Counter)
        self.kinds: Counter = Counter()
        for who, kind, items in customers:
            if items:
                self.add(who, kind, items)

    def add(self, who: int, kind: str, items: set[str]) -> None:
        self.has[who], self.kind[who] = items, kind
        self._count(kind, items, 1)

    def _count(self, kind: str, items: set[str], n: int) -> None:
        self.kinds[kind] += n
        for a in items:
            self.count[a] += n
            self.in_kind[kind][a] += n
            for b in items:
                if a != b:
                    self.both[a][b] += n

    def rank(self, method: str, who: int | None, kind: str, owned: set[str]) -> list[tuple[str, float]]:
        n = max(1, len(self.has))
        left = [b for b in self.count if b not in owned and self.count[b] > 0]
        pop = {b: self.count[b] / n for b in left}
        size = self.kinds[kind]
        ind = {b: (self.in_kind[kind][b] + 3 * pop[b]) / (size + 3) for b in left}  # a small industry leans on everybody
        if method == "popular":
            s = pop
        elif method == "industry":
            s = ind
        elif method == "similar":
            s = dict.fromkeys(left, 0.0)
            near = sorted(((len(owned & h) / len(owned | h), w) for w, h in self.has.items() if w != who and owned & h), reverse=True)[:25]
            for sim, w in near:
                for b in self.has[w] - owned:
                    if b in s:
                        s[b] += sim
        else:
            s = {}
            for b in left:
                t = 0.0
                for a in owned:
                    c = self.both[a][b]
                    if c > 0:
                        t += c / math.sqrt(self.count[a] * self.count[b]) * c / (c + 2)  # few shared customers count for less
                s[b] = t / max(1, len(owned))
            if method == "blend":
                top, best = max(s.values(), default=0) or 1, max(ind.values(), default=0) or 1
                s = {b: 0.7 * s[b] / top + 0.3 * ind[b] / best for b in left}
        return sorted(((b, v) for b, v in s.items() if v > 0), key=lambda x: (-x[1], -self.count[x[0]], x[0]))

    def test(self, most: int = 500) -> dict[str, Any]:
        """Hide one product from one customer, guess it back from the rest. How often is it in the first three?"""
        cases = [(w, b) for w in sorted(self.has) if len(self.has[w]) >= 2 for b in sorted(self.has[w])]
        if len(cases) > most:
            step = len(cases) / most
            cases = [cases[int(i * step)] for i in range(most)]
        hits: dict[str, list[float]] = {m: [0, 0] for m in METHODS}
        for w, b in cases:
            items, kind = self.has[w], self.kind[w]
            self._count(kind, items, -1)  # the customer being tested teaches nothing
            for m in METHODS:
                order = [x for x, _ in self.rank(m, w, kind, items - {b})]
                if b in order[:3]:
                    hits[m][0] += 1
                if b in order:
                    hits[m][1] += 1 / (order.index(b) + 1)
            self._count(kind, items, 1)
        n = len(cases)
        rows = [{"method": m, "name": METHODS[m], "hit3": round(h[0] / n, 3) if n else None, "mrr": round(h[1] / n, 3) if n else None} for m, h in hits.items()]
        best = max(rows, key=lambda r: (r["hit3"], r["mrr"]))["method"] if n >= 20 else "blend"
        chance = min(1.0, 3 / max(1, len(self.count) - 1))
        return {"cases": n, "customers": len({w for w, _ in cases}), "products": len(self.count), "used": best, "methods": sorted(rows, key=lambda r: -(r["hit3"] or 0)), "random": round(chance, 3),
                "enough": n >= 20}


def _model(state: Any) -> tuple[Baskets, dict[str, Any]]:
    memo = state.graph.memo
    if "needs" not in memo:
        b = Baskets((a["account_id"], a["vertical"], {s["sku"] for s in a["skus"] if s["sku"] in CATALOG}) for a in state.graph.accounts())
        memo["needs"] = b, b.test()
    return memo["needs"]


def _orders(acc: dict[str, Any]) -> dict[str, list[tuple[str, int, str]]]:
    by: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for i in acc["invoices"]:
        for ln in i["lines"]:
            if ln["sku"] in CATALOG:
                by[ln["sku"]].append((i["date"], int(ln["qty"]), i["ev"]))
    return by


def _gaps(rows: list[tuple[str, int, str]]) -> list[int]:
    days = sorted({r[0] for r in rows})
    return [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:])]


def _usual_gaps(state: Any) -> dict[str, tuple[int, int]]:
    """For each product: the usual days between orders, over every customer who bought it again. (days, customers)"""
    memo = state.graph.memo
    if "gaps" not in memo:
        seen: dict[str, list[float]] = defaultdict(list)
        for a in state.graph.accounts():
            for sku, rows in _orders(a).items():
                g = [x for x in _gaps(rows) if x >= 5]
                if g:
                    seen[sku].append(median(g))
        memo["gaps"] = {k: (round(median(v)), len(v)) for k, v in seen.items() if len(v) >= MIN_BOTH}
    return memo["gaps"]


def _need(kind: str, sku: str, sure: float, qty: int, why: str, evidence: list[str], how: str, **more: Any) -> dict[str, Any]:
    qty = max(1, int(qty))
    return {"kind": kind, "label": LABEL[kind], "sku": sku, "name": CATALOG[sku]["name"], "category": CATALOG[sku]["category"], "qty": qty, "value": round(qty * list_price(sku), 2), "sure": round(sure),
            "reasons": [{"kind": kind, "label": LABEL[kind], "text": why, "how": how, "evidence": list(dict.fromkeys(evidence))[:6]}], **more}


def _s(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def ago(days: int) -> str:
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def for_account(state: Any, acc: dict[str, Any], top: int = 4) -> list[dict[str, Any]]:
    """The most likely next needs of one customer, strongest first."""
    out: list[dict[str, Any]] = []
    orders = _orders(acc)
    for r in acc["rfqs"]:
        age = days_ago(r["date"])
        if r["status"] not in ("Open", "Quoted", "Abandoned BOM") or age > 120:
            continue
        for i in r["items"]:
            if i["sku"] in CATALOG and not any(d >= r["date"] for d, _, _ in orders.get(i["sku"], [])):
                out.append(_need("ASKED", i["sku"], 92 if age <= 7 else 85 if age <= 30 else 65, i["qty"], f"Asked for a price {ago(age)} ({r['rfq_no'] or 'enquiry'}). No order for it since.", [r["ev"]],
                                 "An enquiry with no later order for the same product. Newer enquiries count more."))
    usual = _usual_gaps(state)
    for sku, rows in orders.items():
        gaps, since = [g for g in _gaps(rows) if g >= 5], days_ago(max(r[0] for r in rows))
        days = sorted({r[0] for r in rows})
        qty = int(median(r[1] for r in rows))
        if gaps:
            gap = round(median(gaps))
            steady = max(gaps) - min(gaps) <= max(3, 0.35 * gap)
            if 0.7 * gap <= since <= 3 * gap:
                late = since - gap
                sure = min(90, 44 + 14 * min(3, len(gaps)) + (6 if steady and len(gaps) > 1 else 0) - (10 if late > gap else 0))
                out.append(_need("REORDER", sku, sure, qty, f"Ordered on {_s(len(days), 'day')}, about every {gap} days. The last order was {ago(since)}, so the next is " + (f"{_s(late, 'day')} late." if late > 0 else "due today." if late == 0 else f"due in {_s(-late, 'day')}."),
                                 [r[2] for r in rows], "The middle value of the days between this customer's own orders of the product.", due_in=gap - since))
        elif sku in usual and usual[sku][0] <= since <= 3 * usual[sku][0]:
            gap, n = usual[sku]
            out.append(_need("REORDER", sku, min(60, 38 + 2 * n), qty, f"Bought once, {ago(since)}. The {n} customers who bought it again did so after about {gap} days.", [r[2] for r in rows],
                             "This customer has no pattern yet, so the usual gap of other buyers of the product is used.", due_in=gap - since))
    out += _also_buy(state, acc)
    out += _news(state, acc)
    for s in account_signals(acc, state.graph):
        if s["rule"] in ("PROTOTYPE_TO_PRODUCTION", "PERCEPTION_STACK", "DRONE_FLEET_SCALING", "LAB_TURNKEY_EXPANSION"):
            sku = s["recommended"][0]["sku"]
            out.append(_need("ENGINEER", sku, 60 * s["confidence"], 1, s["rationale"], s["trigger_evidence"], "A rule written with product knowledge, not learned from the data."))

    best: dict[str, dict[str, Any]] = {}
    for n in sorted(out, key=lambda n: -n["sure"]):  # two different reasons for one product strengthen each other
        have = best.get(n["sku"])
        if have is None:
            best[n["sku"]] = n
        elif all(r["kind"] != n["kind"] for r in have["reasons"]):
            have["reasons"] += n["reasons"]
            have["sure"] = min(95, have["sure"] + 6)
    crit = next((t for t in acc["tickets"] if t["severity"] == "Critical" and t["status"] != "Resolved"), None)
    ranked = sorted(best.values(), key=lambda n: (-n["sure"], -n["value"], n["sku"]))[:top]
    for n in ranked:
        n["first_fix"] = {"text": crit["subject"], "ev": crit["ev"]} if crit else None
    return ranked


def _also_buy(state: Any, acc: dict[str, Any], top: int = 3) -> list[dict[str, Any]]:
    b, tested = _model(state)
    owned = {s["sku"] for s in acc["skus"] if s["sku"] in CATALOG}
    if not owned:
        return []
    total, out = len(b.has), []
    for sku, _ in b.rank(tested["used"], acc["account_id"], acc["vertical"], owned)[:8]:
        links = []
        for a in owned:
            c, n = b.both[a][sku], b.count[a] - 1  # without this customer
            if c >= MIN_BOTH and n > 0:
                share, usual = c / n, b.count[sku] / total
                if share >= MIN_SHARE and share / usual >= MIN_LIFT:
                    links.append(((c / (n + 2)), c, n, usual, a))
        if not links:
            c, n = b.in_kind[acc["vertical"]][sku], b.kinds[acc["vertical"]] - 1
            usual = b.count[sku] / total
            if tested["used"] != "industry" or c < MIN_BOTH or c / n < 0.4 or c / n / usual < MIN_LIFT:
                continue
            who = sorted((x for x in state.graph.accounts(only=state.graph.buyers([sku]) & state.graph.industry(acc["vertical"]))), key=lambda x: (-x["lifetime_revenue"], x["account_id"]))
            bought = [next(s for s in x["skus"] if s["sku"] == sku) for x in who]
            out.append(_need("ALSO_BUY", sku, min(75, 25 + 60 * c / (n + 2)), median(s["qty"] / s["orders"] for s in bought) if bought else 1,
                             f"{c} of the {n} other {acc['vertical']} customers buy this ({c / n:.0%}). Among all customers it is {usual:.0%}.", acc["skus"][0]["evidence"][:1] + [s["evidence"][0] for s in bought[:3]], METHODS["industry"] + ".",
                             peers=[{"account_id": x["account_id"], "name": x["name"]} for x in who[:3]]))
            if len(out) == top:
                break
            continue
        safe, c, n, usual, a = max(links)
        who = [x for x in state.graph.accounts(only=state.graph.buyers([a]) & state.graph.buyers([sku])) if x["account_id"] != acc["account_id"]]
        who.sort(key=lambda x: (x["vertical"] != acc["vertical"], -x["lifetime_revenue"], x["account_id"]))
        bought = [next(s for s in x["skus"] if s["sku"] == sku) for x in who]
        mine = next(s for s in acc["skus"] if s["sku"] == a)
        out.append(_need("ALSO_BUY", sku, min(80, 25 + 70 * safe), median(s["qty"] / s["orders"] for s in bought) if bought else 1,
                         f"{c} of the {n} other customers who bought {CATALOG[a]['name']} also bought this ({c / n:.0%}). Among all customers it is {usual:.0%}, so it is {c / n / usual:.1f} times more likely.",
                         mine["evidence"][:1] + [s["evidence"][0] for s in bought[:3]], METHODS[tested["used"]] + ".",
                         because={"sku": a, "name": CATALOG[a]["name"], "both": c, "of": n, "share": round(c / n, 3), "usual": round(usual, 3), "lift": round(c / n / usual, 2)}, peers=[{"account_id": x["account_id"], "name": x["name"]} for x in who[:3]]))
        if len(out) == top:
            break
    return out


BUYING_NEWS = {"Tender": 72, "Expansion": 58, "Funding": 58, "Grant": 60, "Launch": 48, "Hiring": 46, "Import": 60}


# Words from product names that say nothing on their own: "Meine Electric" does not want an electric gripper.
WIDE = {"electric", "electronic", "electronics", "development", "assembly", "service", "services", "battery", "batteries", "industrial", "module", "modules", "board", "boards", "wheel", "finger", "frame",
        "station", "desktop", "metal", "gear", "round", "vision", "display", "design", "power", "supply", "precision", "smart", "digital", "collaborative", "tool", "tools", "sourcing", "turnkey", "nvidia", "vibration",
        "depth", "propeller", "controller", "wireless", "high", "quality", "speed", "pack", "cable", "sensor", "sensors", "fabrication", "perception", "printer", "printing", "filament", "camera", "cameras", "motor", "motors"}


def mentioned(text: str) -> list[str]:
    """Products of ours that a text names, longest name first."""
    import re
    t, out = text.lower(), []
    for term, _, skus in PRODUCT_TERMS:
        if len(skus) <= 2 and len(term) > 3 and term not in WIDE and re.search(r"(?<![\w-])" + re.escape(term) + r"s?(?![\w])", t):
            out += [s for s in skus[:1] if s not in out]
    return out[:3]


def _news(state: Any, acc: dict[str, Any]) -> list[dict[str, Any]]:
    b, _ = _model(state)
    owned = {s["sku"] for s in acc["skus"]}
    for p in acc["public_signals"]:
        age = days_ago(p["date"])
        if p["kind"] not in BUYING_NEWS or age > 120:
            continue
        named = mentioned(f"{p['title']} {p['excerpt'] or ''}")
        usual = [s for s, _ in b.rank("industry", acc["account_id"], acc["vertical"], owned)[:1]]
        if not (named or usual):
            continue
        sku, sure = (named or usual)[0], BUYING_NEWS[p["kind"]] - (0 if named else 14) - (0 if age <= 30 else 8 if age <= 60 else 16)
        return [_need("NEWS", sku, sure, 1, f"\"{p['title']}\", {_s(max(0, age), 'day')} ago. " + ("The text names this product." if named else f"It names no product, so this is what {acc['vertical']} customers buy most that they do not have."), [p["ev"]],
                      "The kind of news and its age set the strength. News is not checked by us, so open the link before calling.", url=p.get("url"))]
    return []


def everyone(state: Any) -> dict[str, Any]:
    """The next needs of every customer, with the measured quality of the learned part."""
    memo = state.graph.memo
    if "all_needs" not in memo:
        rows = []
        for a in state.graph.accounts():
            for n in for_account(state, a, 3):
                rows.append({**n, "account_id": a["account_id"], "account": a["name"], "industry": a["vertical"], "city": a["city"], "region": a["region"], "contact": a["contacts"][0]["name"] if a["contacts"] else None})
        rows.sort(key=lambda n: (n["first_fix"] is not None, -n["sure"], -n["value"], n["account_id"]))
        memo["all_needs"] = {"items": rows, "tested": _model(state)[1], "pairs": pairs(state)[:12], "kinds": dict(Counter(n["kind"] for n in rows)), "customers": len({n["account_id"] for n in rows}), "value": round(sum(n["value"] for n in rows), 2)}
    return memo["all_needs"]


def pairs(state: Any) -> list[dict[str, Any]]:
    """The strongest "bought this, also bought that" links in the data."""
    b, _ = _model(state)
    total, out = len(b.has), []
    for x in b.count:
        for y, c in b.both[x].items():
            if c >= max(MIN_BOTH, 4):
                share, usual = c / b.count[x], b.count[y] / total
                if share / usual >= 1.3 and (b.count[x], x) <= (b.count[y], y):
                    out.append({"a": CATALOG[x]["name"], "b": CATALOG[y]["name"], "both": c, "of": b.count[x], "share": round(share, 3), "usual": round(usual, 3), "lift": round(share / usual, 2)})
    return sorted(out, key=lambda p: -p["both"] * math.log(p["lift"]))
