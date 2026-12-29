"""A hard, labelled test set, generated fresh from any seed, and an honest report on it.

The set is built to break name matching: transliterated spellings, abbreviations, typing mistakes, GSTINs
with one wrong character, personal e-mails, one agent's phone on many companies, two unrelated companies
with the same name in the same city, group companies that share a domain, and companies that changed name.
The generator never looks at the resolver, and the labels are only used after the resolver has finished.
"""
from __future__ import annotations

import random
import time
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any

import networkx as nx

from . import confidence
from .entity_resolution import evaluate, normalize_name, normalize_phone, resolve
from .gstin_utils import make_gstin, validate_gstin

PLACES = [("Bengaluru", "29", ["560100", "560058", "560066", "560103"]), ("Pune", "27", ["411026", "411018", "411057"]), ("Hyderabad", "36", ["500081", "500037"]),
          ("Chennai", "33", ["600032"]), ("Gurugram", "06", ["122016"]), ("Noida", "09", ["201301"]), ("New Delhi", "07", ["110020"])]
CITY_SPELLINGS = {"Bengaluru": ["Bangalore", "BENGALURU"], "Gurugram": ["Gurgaon"], "New Delhi": ["Delhi", "NEW DELHI"]}
FIRST = ["Shree Lakshmi", "Shri Ganesh", "Sri Venkateshwara", "Jai Bhavani", "Om Sai", "Vishwakarma", "Annapurna", "Krishna", "Bharat", "Chaudhary", "Deccan", "Kaveri", "Narmada", "Sahyadri",
         "Vindhya", "Aravali", "Nilgiri", "Konark", "Ashoka", "Chanakya", "Aryabhatta", "Bhaskara", "Varahamihira", "Dhruva", "Agastya", "Rudra", "Trishul", "Garuda", "Pushpak", "Vajra", "Surya",
         "Chandra", "Mangal", "Akash", "Prithvi", "Tejas", "Dhanush", "Pinaka", "Nakshatra", "Swastik", "Mahalaxmi", "Balaji", "Shakthi", "Jyothi", "Sathya", "Vidhya", "Lotus", "Peacock", "Zenith", "Orbit"]
SECOND = ["Robotics", "Automation", "Engineering", "Electronics", "Drones", "Instruments", "Mechatronics", "Industries", "Embedded", "Aerospace", "Controls", "Precision Engineering", "Motion Controls", "Agri Robotics"]
SWAPS = [("Lakshmi", "Laxmi"), ("Shree", "Sri"), ("Shri", "Shree"), ("Venkateshwara", "Venkateswara"), ("Vishwakarma", "Viswakarma"), ("Chaudhary", "Chaudhari"), ("Shakthi", "Shakti"), ("Jyothi", "Jyoti"),
         ("Sathya", "Satya"), ("Vidhya", "Vidya"), ("Krishna", "Krisna"), ("Bhavani", "Bhawani"), ("Mahalaxmi", "Mahalakshmi"), ("Kaveri", "Cauvery"), ("Aravali", "Aravalli"), ("Pushpak", "Pushpac")]
SHORT = [("Engineering", "Engg."), ("Electronics", "Elecs"), ("Industries", "Inds."), ("Automation", "Automtn"), ("Robotics", "Robtcs"), ("Instruments", "Instrumnts")]
CASES = {
    "plain": "Ordinary company, messy records", "branches": "One company, several state GSTINs", "no_tax_id": "No GSTIN on any record", "renamed": "Changed its name, kept its PAN",
    "same_name": "Two unrelated companies with the same name, same city", "group": "Group companies sharing one e-mail domain", "agent": "One agent's phone and e-mail on many companies",
}
SOURCES = ["CRM_MASTER", "ERP_GST_INVOICE", "ERP_GST_INVOICE", "WEB_RFQ", "WEB_RFQ", "SUPPORT_TICKET", "PUBLIC_EVIDENCE"]


def _typo(rng: random.Random, s: str) -> str:
    if len(s) < 5:
        return s
    i = rng.randrange(1, len(s) - 2)
    return rng.choice([s[:i] + s[i + 1:], s[:i] + s[i + 1] + s[i] + s[i + 2:], s[:i] + s[i] + s[i:]])


def _name(rng: random.Random, name: str) -> str:
    n = name
    if rng.random() < 0.35:
        for a, b in SWAPS:
            if a in n:
                n = n.replace(a, b)
                break
    if rng.random() < 0.30:
        for a, b in SHORT:
            if a in n:
                n = n.replace(a, b)
                break
    if rng.random() < 0.15:
        n = _typo(rng, n)
    if rng.random() < 0.10:
        n = " ".join(n.split()[:-1]) or n
    n += rng.choice(["", "", " Pvt Ltd", " Private Limited", " Pvt. Ltd.", " LLP", " (P) Ltd"])
    return n.upper() if rng.random() < 0.2 else n


def generate(seed: int, records_target: int = 1500) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
    rng = random.Random(seed)
    recs: list[dict[str, Any]] = []
    labels: dict[str, str] = {}
    case_of: dict[str, str] = {}
    used: set[str] = set()

    def pan() -> str:
        while True:
            p = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(3)) + rng.choice("CCCFP") + rng.choice("ABCDGKMNPRSTV") + f"{rng.randint(1000, 9999)}" + rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")
            if p not in used:
                used.add(p)
                return p

    def phone() -> str:
        return "+91" + rng.choice("6789") + "".join(rng.choice("0123456789") for _ in range(9))

    def company(case: str, name: str, place: tuple[str, str, list[str]], domain: str | None, *, tax: bool = True, states: list[tuple[str, str, list[str]]] = (), old_name: str | None = None, agent: tuple[str, str] | None = None) -> None:
        eid = f"E{len(case_of) + 1:04d}"
        case_of[eid] = case
        p, own = pan(), phone()
        homes = [place, *states]
        pin = {h[1]: rng.choice(h[2]) for h in homes}
        person = f"{rng.choice(['anil', 'sunita', 'ravi', 'meena', 'imran', 'joseph', 'gurpreet', 'fatima'])}{rng.randint(1, 9999)}"
        for _ in range(rng.randint(3, 8)):
            src = rng.choice(SOURCES)
            h = rng.choice(homes) if src == "ERP_GST_INVOICE" else place
            g = make_gstin(h[1], p, "1") if tax and rng.random() < (0.92 if src == "ERP_GST_INVOICE" else 0.12) else None
            if g and rng.random() < 0.08:
                i = rng.randrange(2, 14)
                bad = g[:i] + rng.choice("0123456789" if g[i].isdigit() else "ABCDEFGHJKLMNPQRSTUVWXYZ") + g[i + 1:]
                g = bad if not validate_gstin(bad)["valid"] else g
            r = rng.random()
            email = f"{person}@{domain}" if domain and r < 0.55 else f"{person}@gmail.com" if r < 0.75 else None
            ph = own if rng.random() < 0.6 else None
            if agent and src == "WEB_RFQ":
                ph, email = agent
            q = pin[h[1]]
            if rng.random() < 0.07:
                i = rng.randrange(6)
                q = q[:i] + rng.choice("0123456789") + q[i + 1:]
            nm = old_name if old_name and rng.random() < 0.45 else name
            rid = f"B{len(recs) + 1:05d}"
            recs.append({"record_id": rid, "source": src, "name": _name(rng, nm), "gstin": g, "email": email, "phone": ph, "city": rng.choice([h[0], h[0], *CITY_SPELLINGS.get(h[0], [])]),
                         "state_code": h[1], "pin": q, "website": domain if domain and src == "PUBLIC_EVIDENCE" else None})
            labels[rid] = eid

    n = 0
    agents = [(phone(), f"orders@{x}.example") for x in ("quickship", "partsbazaar", "techagent")]
    while len(recs) < records_target:
        n += 1
        name, place = f"{rng.choice(FIRST)} {rng.choice(SECOND)}", rng.choice(PLACES)
        dom = f"{normalize_name(name)[0]}{n}.in"
        case = rng.choices(list(CASES), [40, 12, 12, 6, 12, 8, 10])[0]
        if case == "branches":
            company(case, name, place, dom, states=rng.sample([p for p in PLACES if p != place], rng.randint(1, 2)))
        elif case == "no_tax_id":
            company(case, name, place, dom if rng.random() < 0.6 else None, tax=False)
        elif case == "renamed":
            company(case, name, place, dom, old_name=f"{rng.choice(FIRST)} {rng.choice(SECOND)}")
        elif case == "same_name":
            company(case, name, place, dom)
            company(case, name, place, f"{normalize_name(name)[0]}{n}b.in" if rng.random() < 0.7 else None)
        elif case == "group":
            for w in rng.sample(SECOND, 2):
                company(case, f"{name.rsplit(' ', 1)[0]} {w}", place, dom)
        elif case == "agent":
            company(case, name, place, dom, agent=rng.choice(agents))
        else:
            company(case, name, place, dom)
    rng.shuffle(recs)
    return recs, labels, case_of


# --------------------------------------------------------------------------- simple methods to beat
def _groups(recs: list[dict[str, Any]], pairs: Any) -> list[list[str]]:
    g = nx.Graph()
    g.add_nodes_from(r["record_id"] for r in recs)
    g.add_edges_from(pairs)
    return [sorted(c) for c in nx.connected_components(g)]


def _by_key(recs: list[dict[str, Any]], keys: Any) -> list[tuple[str, str]]:
    b: dict[Any, list[str]] = defaultdict(list)
    for r in recs:
        for k in keys(r):
            if k:
                b[k].append(r["record_id"])
    return [(v[0], x) for v in b.values() for x in v[1:]]


def baselines(recs: list[dict[str, Any]]) -> dict[str, list[list[str]]]:
    # similar name in the same state: compare each distinct spelling once
    by_state: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in recs:
        by_state[r["state_code"]][" ".join(normalize_name(r["name"]))].append(r["record_id"])
    fuzzy: list[tuple[str, str]] = []
    for spellings in by_state.values():
        fuzzy += [(v[0], x) for v in spellings.values() for x in v[1:]]
        for a, b in combinations(sorted(spellings), 2):
            m = SequenceMatcher(None, a, b)
            if m.real_quick_ratio() >= 0.85 and m.quick_ratio() >= 0.85 and m.ratio() >= 0.85:
                fuzzy.append((spellings[a][0], spellings[b][0]))
    return {
        "Same name (ignoring Pvt Ltd)": _groups(recs, _by_key(recs, lambda r: [" ".join(normalize_name(r["name"]))])),
        "Same e-mail or phone": _groups(recs, _by_key(recs, lambda r: [r["email"], normalize_phone(r["phone"])])),
        "Similar name in the same state": _groups(recs, fuzzy),
    }


SENZING_SIZE = 440  # stays under the 500 records of Senzing's free licence


def _score(clusters: list[list[str]], labels: dict[str, str]) -> dict[str, Any]:
    m = evaluate(clusters, labels)  # type: ignore[arg-type]
    return {"match_rate": m["pairwise_recall"], "false_merge_rate": round(1 - m["pairwise_precision"], 4), "f1": m["pairwise_f1"], "mixed_accounts": m["over_merged_clusters"], "accounts": len(clusters)}


def run(seed: int = 26, records: int = 1500, er_config: dict[str, float] | None = None, sweep: bool = True) -> dict[str, Any]:
    recs, labels, case_of = generate(seed, records)
    by_id = {r["record_id"]: r for r in recs}
    t0 = time.perf_counter()
    res = resolve(recs, (), er_config)
    took = time.perf_counter() - t0
    clusters = res["clusters"]
    where = {rid: i for i, c in enumerate(clusters) for rid in c}
    pair = {(p["rec_a"], p["rec_b"]): p for p in res["pairs"]}
    edges: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in res["pairs"]:
        if where[p["rec_a"]] == where[p["rec_b"]] and p["band"] == "auto":
            edges[where[p["rec_a"]]].append(p)
    ident = {i: confidence.identity(c, edges[i], any(res["features"][r]["pan"] for r in c)) for i, c in enumerate(clusters)}

    # does the confidence label mean anything? compare it with how often the account is really pure
    bins: dict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(clusters):
        if len(c) > 1:
            bins[ident[i]["level"]].append(int(len({labels[r] for r in c}) == 1))
    calibration = [{"level": k, "accounts": len(bins[k]), "correct": round(sum(bins[k]) / len(bins[k]), 4)} for k in ("Confirmed", "Likely", "Weak") if bins[k]]

    def brief(rid: str) -> dict[str, Any]:
        r = by_id[rid]
        return {k: r[k] for k in ("record_id", "source", "name", "gstin", "email", "phone", "city", "pin")}

    by_entity: dict[str, set[int]] = defaultdict(set)
    for rid, e in labels.items():
        by_entity[e].add(where[rid])
    wrong, missed = [], []
    for i, c in enumerate(clusters):
        ents = Counter(labels[r] for r in c)
        if len(ents) > 1:
            weak = ident[i]["weakest"]
            main = ents.most_common(1)[0][0]
            other = next(r for r in c if labels[r] != main)
            link = max((p for p in edges[i] if labels[p["rec_a"]] != labels[p["rec_b"]]), key=lambda p: p["score"], default=None)
            a, b = (link["rec_a"], link["rec_b"]) if link else (next(r for r in c if labels[r] == main), other)
            wrong.append({"kind": "wrong merge", "case": case_of[labels[other]], "a": brief(a), "b": brief(b), "score": link["score"] if link else (weak or {}).get("score"), "records": len(c),
                          "reasons": [x for x in (link or {}).get("reasons", []) if x["weight"]], "flagged": ident[i]["confidence"] < confidence.CONFIRMED, "flag": f"Shown as {ident[i]['level']} ({ident[i]['confidence']:.0%})"})
    review_links: dict[frozenset[int], dict[str, Any]] = {}
    for p in res["pairs"]:
        a, b = where[p["rec_a"]], where[p["rec_b"]]
        if a != b and p["band"] in ("apart", "conflict"):
            k = frozenset((a, b))
            if k not in review_links or p["score"] > review_links[k]["score"]:
                review_links[k] = p
    for e, homes in by_entity.items():
        if len(homes) < 2:
            continue
        big = max(homes, key=lambda i: sum(labels[r] == e for r in clusters[i]))
        for h in homes - {big}:
            q = review_links.get(frozenset((big, h)))
            a, b = (q["rec_a"], q["rec_b"]) if q else (next(r for r in clusters[big] if labels[r] == e), next(r for r in clusters[h] if labels[r] == e))
            p = q or pair.get((a, b) if a < b else (b, a))
            lone = len(clusters[h]) == 1 and ident[h]["confidence"] < confidence.LIKELY
            missed.append({"kind": "missed match", "case": case_of[e], "a": brief(a), "b": brief(b), "score": p["score"] if p else None, "records": len(clusters[h]), "reasons": [x for x in p["reasons"] if x["weight"]] if p else [],
                           "flagged": bool(q) or lone, "flag": "Kept apart, shown as a possible link" if q else f"Left alone and shown as {ident[h]['level']}" if lone else "Not flagged"})

    cases = []
    for k, text in CASES.items():
        ents = [e for e, c in case_of.items() if c == k]
        if not ents:
            continue
        whole = sum(1 for e in ents if len(by_entity[e]) == 1)
        pure = sum(1 for e in ents if all(len({labels[r] for r in clusters[i]}) == 1 for i in by_entity[e]))
        cases.append({"case": k, "about": text, "companies": len(ents), "whole": round(whole / len(ents), 4), "clean": round(pure / len(ents), 4)})
    curve = []
    if sweep and res["engine"] != "Senzing":  # Senzing has no threshold to move
        for th in (0.60, 0.66, 0.72, 0.78, 0.84, 0.90):
            cl = resolve(recs, (), {**(er_config or {}), "auto_merge": th})["clusters"] if th != res["config"]["auto_merge"] else clusters
            curve.append({"threshold": th, **_score(cl, labels)})
    errors = sorted(wrong, key=lambda x: x["flagged"]) + sorted(missed, key=lambda x: (x["flagged"], -(x["score"] or 0)))
    return {"engine": res["engine"], "seed": seed, "records": len(recs), "companies": len(case_of), "seconds": round(took, 2), "compared": res["blocking"]["candidate_pairs"], "possible": res["blocking"]["naive_pairs"],
            "ours": _score(clusters, labels), "baselines": [{"name": k, **_score(v, labels)} for k, v in baselines(recs).items()], "cases": cases, "curve": curve, "calibration": calibration, "threshold": res["config"]["auto_merge"],
            "errors": {"wrong_merges": len(wrong), "missed": len(missed), "flagged": sum(x["flagged"] for x in errors), "total": len(errors), "items": errors[:60]},
            "review_queue": len(review_links)}
