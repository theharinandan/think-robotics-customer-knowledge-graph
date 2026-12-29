"""Finding companies that have never ordered but look ready to.

Who counts: any company in the graph with no invoice. They come from website enquiries, the customer list and public information,
and have already been matched, so an existing customer under another spelling never appears here as "new".

How they are ranked, out of 100:
    35  a reason to buy now       the strongest recent reason: an enquiry, a tender, funding, a new facility
    35  looks like our customers  TF-IDF text similarity to every existing customer; the best matches are named
    10  more than one source      seen in two or more independent sources
    10  customers in the same city
    10  a phone or e-mail to reach them
The similarity is learned from the data; the point limits are set by us and shown on every lead.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

from .dataset import CATALOG, list_price
from .needs import _s, ago, mentioned
from .opportunities import message
from .workflows import days_ago

REASONS = {"Enquiry": 35, "Tender": 32, "Funding": 28, "Grant": 28, "Expansion": 28, "Import": 26, "Hiring": 21, "Launch": 20, "News": 14, "List": 6}
MAXIMA = {"reason": 35, "alike": 35, "sources": 10, "nearby": 10, "reach": 10}
_SKIP = set("the and for with from this that will its has have new are said company private limited pvt ltd llp india indian of to in on at by or an as is it raises crore rs two next year one".split())
SOURCE = {"CRM_MASTER": "Customer list", "WEB_RFQ": "Website enquiry", "SUPPORT_TICKET": "Support ticket", "PUBLIC_EVIDENCE": "Public information", "ERP_GST_INVOICE": "Invoice"}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9]{2,}", text.lower()) if w not in _SKIP]


def _doc(a: dict[str, Any], bought: bool = True) -> Counter:
    """What we know about a company, as weighted words. The first word of the name is left out: it is only a name."""
    d: Counter = Counter()
    for w in _words(" ".join(re.split(r"\s+", a["name"])[1:])):
        d[w] += 2
    if a["vertical"] != "Unclassified":
        d["industry:" + a["vertical"]] += 3
        for w in _words(a["vertical"]):
            d[w] += 1
    for p in a["public_signals"]:
        for w in set(_words(f"{p['title']} {p['excerpt'] or ''}")):
            d[w] += 1
    for r in a["rfqs"]:
        for i in r["items"]:
            for w in _words(i["name"]):
                d[w] += 1
    if bought:
        for s in a["skus"]:
            for w in _words(s["name"]):
                d[w] += 1
    return d


class Alike:
    """Which existing customers a company looks like."""

    def __init__(self, customers: list[dict[str, Any]]):
        self.who = customers
        docs = [_doc(a) for a in customers]
        df = Counter(w for d in docs for w in d)
        self.n = len(docs)
        self.idf = {w: math.log((1 + self.n) / (1 + c)) + 1 for w, c in df.items()}
        self.vecs = [self._vec(d) for d in docs]
        self.at: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for i, v in enumerate(self.vecs):
            for w, x in v.items():
                self.at[w].append((i, x))

    def _vec(self, d: Counter) -> dict[str, float]:
        v = {w: (1 + math.log(c)) * self.idf[w] for w, c in d.items() if w in self.idf}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        return {w: x / size for w, x in v.items()}

    def nearest(self, d: Counter, k: int = 5, skip: int | None = None) -> list[tuple[float, int]]:
        v, s = self._vec(d), defaultdict(float)
        for w, x in v.items():
            for i, y in self.at[w]:
                if i != skip:
                    s[i] += x * y
        return sorted(((round(x, 4), i) for i, x in s.items()), key=lambda t: (-t[0], t[1]))[:k]

    def products(self, near: list[tuple[float, int]], top: int = 3) -> list[str]:
        c: Counter = Counter()
        for s, i in near:
            for p in self.who[i]["skus"]:
                if p["sku"] in CATALOG:
                    c[p["sku"]] += s
        return [k for k, _ in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:top]]

    def test(self) -> dict[str, Any]:
        """Pretend each customer is unknown: from its name, industry and enquiries alone, does the method guess what it bought?"""
        popular = Counter(s["sku"] for a in self.who for s in a["skus"])
        hit = base = n = 0
        for i, a in enumerate(self.who[:400]):
            mine = {s["sku"] for s in a["skus"]}
            if not mine:
                continue
            n += 1
            hit += bool(mine & set(self.products(self.nearest(_doc(a, bought=False), 5, skip=i))))
            base += bool(mine & {s for s, _ in (popular - Counter(mine)).most_common(3)})
        return {"customers": n, "hit": round(hit / n, 3) if n else None, "popular": round(base / n, 3) if n else None}


def find(state: Any) -> dict[str, Any]:
    memo = state.graph.memo
    if "leads" in memo:
        return memo["leads"]
    customers = [a for a in state.graph.accounts() if a["invoices"]]
    alike = Alike(customers)
    rank = {a["account_id"]: i / max(1, len(customers)) for i, a in enumerate(sorted(customers, key=lambda a: a["lifetime_revenue"]))}
    in_city = Counter((a["city"] or "").lower() for a in customers)
    out, held = [], 0
    for kind in ("prospect", "unresolved", "account"):
        for a in state.graph.accounts(kind):
            if a["invoices"]:
                continue
            reasons = [{"kind": "Enquiry", "date": r["date"], "title": "Asked for " + (", ".join(i["name"] for i in r["items"]) or "a quotation"), "ev": r["ev"], "url": None} for r in a["rfqs"]]
            reasons += [{"kind": p["kind"] if p["kind"] in REASONS else "News", "date": p["date"], "title": p["title"], "ev": p["ev"], "url": p.get("url")} for p in a["public_signals"]]
            if not reasons:
                held += 1  # a name in a list and nothing else: no reason to call yet
                continue
            fresh = lambda r: 1.0 if days_ago(r["date"]) <= 30 else 0.75 if days_ago(r["date"]) <= 60 else 0.5 if days_ago(r["date"]) <= 120 else 0.25  # noqa: E731
            reasons.sort(key=lambda r: (-REASONS[r["kind"]] * fresh(r), r["ev"]))
            top = reasons[0]
            near = alike.nearest(_doc(a))
            match = sum(s for s, _ in near) / len(near) if near else 0.0
            worth = sum(s * (0.6 + 0.4 * rank[alike.who[i]["account_id"]]) for s, i in near) / (sum(s for s, _ in near) or 1)
            asked = list(dict.fromkeys(i["sku"] for r in a["rfqs"] for i in r["items"] if i["sku"] in CATALOG))
            named = [s for r in reasons for s in mentioned(r["title"])]
            offer = list(dict.fromkeys(asked + named + alike.products(near)))[:3]
            srcs = [s for s in a["source_counts"]]
            city = in_city[(a["city"] or "").lower()] if a["city"] else 0
            who = a["contacts"][0] if a["contacts"] else None
            mail = who["email"] if who else next((r["email"] for r in a["rfqs"] if r.get("email")), None)
            parts = [
                {"key": "reason", "name": "Reason to buy now", "score": REASONS[top["kind"]] * fresh(top), "text": f"{top['title']} ({ago(days_ago(top['date']))})"},
                {"key": "alike", "name": "Looks like our customers", "score": 35 * min(1.0, match / 0.55) * worth, "text": "Closest to " + ", ".join(alike.who[i]["name"] for _, i in near[:2]) if near else "Unlike any customer we have"},
                {"key": "sources", "name": "More than one source", "score": 10 if len(srcs) > 1 else 0, "text": "Seen in: " + ", ".join(SOURCE[s].lower() for s in srcs)},
                {"key": "nearby", "name": "Customers in the same city", "score": min(10, 2 * city), "text": f"{_s(city, 'customer')} in {a['city']}" if a["city"] else "City not known"},
                {"key": "reach", "name": "Can be reached", "score": 5 * bool(a["phone"]) + 5 * bool(mail), "text": " and ".join(w for w, ok in (("phone", a["phone"]), ("e-mail", mail)) if ok).capitalize() or "No phone or e-mail yet"},
            ]
            for p in parts:
                p["score"], p["max"] = round(p["score"], 1), MAXIMA[p["key"]]
            score = round(sum(p["score"] for p in parts))
            head = " and ".join(CATALOG[s]["name"] for s in (asked or offer)[:2]) or "robotics hardware"
            play = "LEAD_ASKED" if asked else "NEW_LEAD" if top["kind"] not in ("Enquiry", "List") else "LEAD_LIST"
            out.append({"account_id": a["account_id"], "name": a["name"], "industry": a["vertical"] if a["vertical"] != "Unclassified" else None, "city": a["city"], "pin": a["pin"], "score": score,
                        "level": "Call now" if score >= 65 else "Worth a call" if score >= 45 else "Keep watching", "parts": parts, "reasons": reasons[:5], "sources": [SOURCE[s] for s in srcs],
                        "alike": [{"account_id": alike.who[i]["account_id"], "name": alike.who[i]["name"], "similarity": round(s, 2), "industry": alike.who[i]["vertical"], "bought": [CATALOG[p["sku"]]["name"] for p in alike.who[i]["skus"][:3] if p["sku"] in CATALOG]} for s, i in near[:3]],
                        "offer": [{"sku": s, "name": CATALOG[s]["name"], "price": list_price(s), "from": "asked" if s in asked else "named in the news" if s in named else "bought by similar customers"} for s in offer],
                        "contact": {"name": who["name"] if who else None, "email": mail, "phone": a["phone"]}, "evidence": list(dict.fromkeys(r["ev"] for r in reasons))[:6],
                        "message": message(play, {}, {"headline": top["title"] if play == "NEW_LEAD" else head}, who["name"] if who else None)})
    out.sort(key=lambda l: (-l["score"], l["account_id"]))
    memo["leads"] = {"items": out, "held": held, "tested": alike.test(), "customers": len(customers), "maxima": MAXIMA, "levels": dict(Counter(l["level"] for l in out))}
    return memo["leads"]
