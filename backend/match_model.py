"""The trained half of SUTRA's matching engine.

The rules in ``entity_resolution`` join records that share strong proof (a tax number, a company domain, a phone plus the name).
What is left are the unclear cases: groups of records with a similar name in the same state and little else. For those, a
gradient-boosted tree model (LightGBM-style histogram trees, trained offline by ``scripts/train_matcher.py``) looks at the clues in
``FEATURES`` together and says how likely it is that two groups are one company.

The trained trees are stored in ``match_model.json`` and evaluated here in plain Python, so the running site needs no
machine-learning library. The model never overrides a tax number or a person's decision.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Any

MIN_NAME = 0.7       # below this the names are too different to ask
JOIN = 0.90           # joined without a person
JOIN_ALONE = 0.75     # joined when no other company nearby has the name and nothing disagrees
ASK = 0.50            # between ASK and JOIN: kept apart and listed as "possibly the same company"
PATH = Path(__file__).with_name("match_model.json")

FEATURES = [
    "name_best", "name_worst", "words_in_common", "words_min", "other_business", "new_in_front", "other_town",
    "tax_ids", "domain_same", "domain_shared", "domain_differs", "handle_same", "handle_rare", "handle_differs", "email_same",
    "phone_same", "phone_shared", "phone_differs", "pin_same", "pin_near", "pin_differs", "city_same",
    "twins", "twins_with_tax_id", "first_word_companies", "size_small", "size_large", "rule_score", "named_mailbox",
]
PLAIN = {
    "name_best": "how alike the names are", "name_worst": "how alike every spelling is", "words_in_common": "words in common", "words_min": "length of the name",
    "other_business": "a different business word", "new_in_front": "\"New\" in front of the name", "other_town": "a different town in the name", "tax_ids": "how many sides have a tax number",
    "domain_same": "the same web domain", "domain_shared": "a web domain several companies use", "domain_differs": "different web domains", "handle_same": "the same e-mail user name",
    "handle_rare": "an unusual e-mail user name", "handle_differs": "different e-mail user names", "email_same": "the same e-mail", "phone_same": "the same phone",
    "phone_shared": "a phone several companies use", "phone_differs": "different phones", "pin_same": "the same PIN code", "pin_near": "PIN codes one digit apart",
    "pin_differs": "different PIN codes", "city_same": "the same city", "twins": "how many other companies have this name", "twins_with_tax_id": "how many of those have a tax number",
    "first_word_companies": "how common the first word is", "size_small": "records in the smaller group", "size_large": "records in the larger group", "rule_score": "points from the rules",
    "named_mailbox": "an e-mail address that carries the company name",
}
ANYWHERE = "*"  # a record with no place at all is compared across the country
_DESK = {"info", "sales", "accounts", "account", "purchase", "admin", "office", "contact", "orders", "order", "procurement", "support", "billing", "hr", "enquiry", "stores", "store", "accounts.payable"}


def handle(email: str | None) -> str | None:
    """'anil.k42' from anil.k42@firm.in. Desk names such as 'info' or 'sales' identify nobody."""
    h = (email or "").split("@")[0].lower()
    return h if len(h) >= 4 and h not in _DESK and "@" in (email or "") else None


def needed(v: list[float], rivals: int | None = None) -> float:
    """How sure the model must be. Less when no other company nearby has the name and no detail disagrees.

    ``rivals`` counts the groups with this name that could be another company. Loose records with nothing but the same name and
    place are not rivals: they would only keep each other from joining."""
    c = dict(zip(FEATURES, v))
    alone = (c["twins"] if rivals is None else rivals) == 0 and c["name_best"] >= 0.93 and not (c["domain_differs"] or c["phone_differs"] or c["other_business"] or c["new_in_front"] or c["handle_differs"])
    if alone and c["name_best"] >= 0.999 and c["city_same"] and c["words_min"] >= 2:
        return ASK  # the very same name in the same city, and nobody else has it
    return JOIN_ALONE if alone else JOIN


def veto(v: list[float]) -> str | None:
    """Cases that stay with a person however sure the model is."""
    c = dict(zip(FEATURES, v))
    if c["other_town"]:
        return "the names point to two towns"
    if c["new_in_front"] and not c["domain_same"]:
        return "one name is the other with \"New\" in front, as when a family divides a company"
    if c["phone_differs"] and not any(c[k] for k in ("tax_ids", "domain_same", "domain_shared", "handle_same", "email_same", "named_mailbox")):
        return "the phones differ, and no tax number, e-mail or web domain connects them"
    return None


def _one_apart(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


class Group:
    """What is known about one group of records."""
    __slots__ = ("rids", "own", "pans", "handles", "pins", "cities", "names", "shared", "states", "first")

    def __init__(self, rids: list[str], recs: dict[str, dict[str, Any]], feats: dict[str, dict[str, Any]]):
        self.rids = rids
        self.own = {k: {feats[r][k] for r in rids if feats[r][k] and not feats[r].get(f"{k}_shared")} for k in ("domain", "phone", "email")}
        self.shared = {k: {feats[r][k] for r in rids if feats[r][k] and feats[r].get(f"{k}_shared")} for k in ("domain", "phone")}
        self.pans = {feats[r]["pan"] for r in rids if feats[r]["pan"]}
        self.handles = {h for r in rids if not feats[r].get("email_shared") and (h := handle(feats[r]["email"]))}
        self.pins = {feats[r]["pin"] for r in rids if feats[r]["pin"]}
        self.cities = {feats[r]["city"] for r in rids if feats[r]["city"]}
        self.states = {feats[r]["state"] for r in rids if feats[r]["state"]}
        by: dict[str, str] = {}
        for r in rids:
            if feats[r]["folded"]:
                by.setdefault(" ".join(feats[r]["folded"]), r)
        self.names = list(by.values())[:8]
        self.first = {feats[r]["folded"][0] for r in self.names}


def features(a: Group, b: Group, recs: dict[str, dict[str, Any]], feats: dict[str, dict[str, Any]], ctx: dict[str, float]) -> list[float]:
    from .entity_resolution import different_business, different_town, divided_name, name_similarity, named_mailbox, score_pair
    sims = [(name_similarity(recs[x].get("name"), recs[y].get("name")), x, y) for x in a.names for y in b.names] or [(0.0, a.rids[0], b.rids[0])]
    best, x, y = max(sims)
    fx, fy = set(feats[x]["folded"]), set(feats[y]["folded"])

    def same(k: str) -> float:
        return float(bool(a.own[k] & b.own[k]))

    def differ(k: str) -> float:
        return float(bool(a.own[k] and b.own[k] and not a.own[k] & b.own[k]))
    hs = a.handles & b.handles
    small, large = sorted((len(a.rids), len(b.rids)))
    return [
        best, min(sims)[0], len(fx & fy) / max(1, len(fx | fy)), min(len(fx), len(fy)), float(different_business(feats[x]["folded"], feats[y]["folded"])),
        float(divided_name(recs[x].get("name"), recs[y].get("name"))), float(different_town(feats[x]["folded"], feats[y]["folded"])),
        bool(a.pans) + bool(b.pans), same("domain"), float(bool(a.shared["domain"] & b.shared["domain"])), differ("domain"),
        float(bool(hs)), float(any(any(c.isdigit() for c in h) or len(h) >= 9 for h in hs)), float(bool(a.handles and b.handles and not hs)), same("email"),
        same("phone"), float(bool(a.shared["phone"] & b.shared["phone"])), differ("phone"),
        float(bool(a.pins & b.pins)), float(not a.pins & b.pins and any(_one_apart(p, q) for p in a.pins for q in b.pins)), float(bool(a.pins and b.pins and not a.pins & b.pins)),
        float(bool(a.cities & b.cities)), ctx["twins"], ctx["twins_tax"], ctx["first_word"], small, large,
        score_pair(feats[x], feats[y], recs[x], recs[y])[0],
        float(any(named_mailbox(feats[r]["email"], recs[r].get("name")) for r in (x, y) if not feats[r].get("email_shared"))),
    ]


# ----------------------------------------------------------------------------- the trained trees
@lru_cache(maxsize=1)
def load() -> dict[str, Any] | None:
    if not PATH.exists():
        return None
    m = json.loads(PATH.read_text(encoding="utf-8"))
    return m if m.get("features") == FEATURES else None


def _raw(m: dict[str, Any], v: list[float]) -> float:
    s = m["base"]
    for t in m["trees"]:
        i = 0
        while t[i][0] >= 0:  # [feature, threshold, left, right] or [-1, value]
            f, th, lo, hi = t[i]
            i = lo if v[f] <= th else hi
        s += t[i][1]
    return s


def probability(v: list[float]) -> float:
    m = load()
    return 1 / (1 + math.exp(-_raw(m, v))) if m else 0.0


def why(v: list[float], n: int = 3) -> list[str]:
    """The clues that moved the answer most: put each back to its typical value and see how far the answer moves."""
    m = load()
    if not m:
        return []
    base = _raw(m, v)
    moves = sorted(((base - _raw(m, v[:i] + [m["typical"][i]] + v[i + 1:]), FEATURES[i]) for i in range(len(v))), reverse=True)
    return [PLAIN[f] for d, f in moves[:n] if d > 0.15]


def candidates(groups: list[list[str]], recs: dict[str, dict[str, Any]], feats: dict[str, dict[str, Any]]) -> list[tuple[int, int, list[float], str, str, int, bool]]:
    """Pairs of groups that could be one company, with the clues the model reads: (group, group, clues, record, record, rivals, only one fits)."""
    from .entity_resolution import name_similarity
    G = [Group(c, recs, feats) for c in groups]
    near: dict[tuple[str, str], set[int]] = {}
    of: list[set[tuple[str, str]]] = []
    for i, g in enumerate(G):
        of.append({k for r in g.names for k in near_keys(feats[r])})
        for k in of[i]:
            near.setdefault(k, set()).add(i)
    sims: dict[tuple[int, int], tuple[float, str, str]] = {}
    for (state, _), members in near.items():
        lost = [i for i in members if not G[i].states] if state == ANYWHERE else []
        # with a place on both sides, only the same state is compared
        for i, j in {(min(i, j), max(i, j)) for i in lost for j in members if i != j} if state == ANYWHERE else combinations(sorted(members), 2):
            if (i, j) not in sims and len(G[i].pans | G[j].pans) < 2:
                sims[i, j] = max((name_similarity(recs[x].get("name"), recs[y].get("name")), x, y) for x in G[i].names for y in G[j].names)
    twin: dict[int, set[int]] = {}
    for (i, j), (s, _, _) in sims.items():
        if s >= 0.9:
            twin.setdefault(i, set()).add(j)
            twin.setdefault(j, set()).add(i)
    out = []
    for (i, j), (s, x, y) in sorted(sims.items()):
        if s < MIN_NAME:
            continue
        t = (twin.get(i, set()) | twin.get(j, set())) - {i, j}
        nowhere = not (G[i].states and G[j].states)
        around = set().union(*(near[k] for k in of[i] | of[j] if nowhere or k[0] != ANYWHERE))
        ctx = {"twins": min(6, len(t)), "twins_tax": min(6, sum(bool(G[n].pans) for n in t)), "first_word": min(20, len(around))}
        v = features(G[i], G[j], recs, feats, ctx)
        rivals = sum(_rival(G[n], G[i], G[j]) for n in t)
        out.append((i, j, v, x, y, rivals, only_one(v, G[i], G[j], rivals)))
    return out


def _loose(g: Group) -> bool:
    """Only a name and a place: no tax number, phone, website or e-mail."""
    return not (g.pans or any(g.own.values()) or any(g.shared.values()) or g.handles)


def only_one(v: list[float], a: Group, b: Group, rivals: int) -> bool:
    """A loose record with exactly the name and PIN code of the only company it can belong to."""
    c = dict(zip(FEATURES, v))
    return rivals == 0 and c["name_worst"] >= 0.9 and c["name_best"] >= 0.97 and bool(a.pins & b.pins) and (_loose(a) or _loose(b)) and not (c["other_business"] or c["new_in_front"])


def _rival(t: Group, a: Group, b: Group) -> bool:
    """Could ``t`` be a company of its own? Yes, if it has any proof of identity or stands in another place."""
    if not _loose(t):
        return True
    return not (t.pins <= (a.pins | b.pins) and (t.pins or t.cities & (a.cities | b.cities)))


def near_keys(f: dict[str, Any]) -> list[tuple[str, str]]:
    """Where to look for the same company: the first word of the name, also with any one letter missing, so a typing mistake in the
    first letters still lands in the same place (the 'symmetric delete' method spelling checkers use)."""
    if len(f["folded"]) < 2:
        return []
    w = re.sub(r"[^a-z0-9]", "", f["folded"][0])[:7]
    where = [f["state"], ANYWHERE] if f["state"] else [ANYWHERE]
    return [(s, k) for s in where for k in dict.fromkeys([f["folded"][0][:4], *([w] + [w[:i] + w[i + 1:] for i in range(len(w))] if len(w) >= 5 else [])])]
