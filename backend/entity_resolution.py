"""Deterministic multi-stage entity resolution.

Stages: normalization -> blocking -> explainable pairwise scoring with a hard PAN
negative guardrail -> human decisions -> transitive closure with bridge-edge pruning
-> PAN-conflict safety split -> ground-truth evaluation.
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations
from typing import Any, Iterable

import networkx as nx

from .gstin_utils import validate_gstin
from .seed_data import FREEMAIL, RESELLER_DOMAINS

try:  # optional accelerator, never required
    from rapidfuzz import fuzz as _rf_fuzz  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    _rf_fuzz = None

AUTO_MERGE = 0.72
SAME_NAME = 0.93
NAME_PLACE_REVIEW = 0.58
ONLY_CANDIDATE = 0.74  # just above the merge line, so such a link never makes an account look 'Confirmed'
REVIEW_MIN = 0.55
BRIDGE_PRUNE_BELOW = 0.85

W_GSTIN = 0.98
W_PAN = 0.92
W_DOMAIN = 0.48
W_NAME = 0.38
W_EMAIL = 0.42
W_PHONE = 0.36
W_SHARED_DOMAIN = 0.18
W_OTHER_BUSINESS = 0.18
SHARED_NAMES = 3  # an e-mail, phone or domain seen under this many unrelated names belongs to an agent, not a company
W_GEO = 0.08

# Initial configuration. Treat as a starting point: calibrate against labelled data
# (synthetic ground truth + reviewer decisions) with /api/admin/er-config/evaluate.
DEFAULT_CONFIG: dict[str, float] = {
    "w_gstin": W_GSTIN, "w_pan": W_PAN, "w_domain": W_DOMAIN, "w_name": W_NAME, "w_email": W_EMAIL, "w_phone": W_PHONE, "w_geo": W_GEO,
    "w_shared_domain": W_SHARED_DOMAIN, "w_other_business": W_OTHER_BUSINESS,
    "auto_merge": AUTO_MERGE, "review_min": REVIEW_MIN, "bridge_prune_below": BRIDGE_PRUNE_BELOW, "name_min_similarity": 0.5,
}
CONFIG_BOUNDS: dict[str, tuple[float, float]] = {k: (0.0, 1.0) for k in DEFAULT_CONFIG}


def effective_config(overrides: dict[str, float] | None = None) -> dict[str, float]:
    cfg = dict(DEFAULT_CONFIG)
    for k, v in (overrides or {}).items():
        if k in cfg:
            lo, hi = CONFIG_BOUNDS[k]
            cfg[k] = max(lo, min(hi, float(v)))
    if cfg["review_min"] > cfg["auto_merge"]:
        cfg["review_min"] = cfg["auto_merge"]
    return cfg

LEGAL_STOP = {"pvt", "private", "ltd", "limited", "llp", "inc", "india", "technologies", "systems",
              "the", "co", "company", "and", "of"}
BLOCKED_DOMAINS = FREEMAIL | RESELLER_DOMAINS


# ----------------------------------------------------------------------------- normalization
def normalize_name(name: str | None) -> list[str]:
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return [t for t in s.split() if t and t not in LEGAL_STOP]


# Common short forms on Indian invoices and enquiry forms.
ABBREVIATIONS = {
    "engg": "engineering", "engr": "engineering", "engrs": "engineers", "mfg": "manufacturing", "mfrs": "manufacturers",
    "ind": "industries", "inds": "industries", "indl": "industrial", "intl": "international", "univ": "university",
    "inst": "institute", "instt": "institute", "clg": "college", "coll": "college", "soln": "solutions", "solns": "solutions",
    "svcs": "services", "srvs": "services", "elec": "electronics", "elecs": "electronics", "elex": "electronics",
    "autom": "automation", "automtn": "automation", "robo": "robotics", "robtcs": "robotics", "govt": "government",
    "bros": "brothers", "dept": "department", "natl": "national", "res": "research", "tech": "", "techs": "",
    "technology": "", "sys": "", "system": "", "p": "", "l": "", "pvtltd": "", "m": "", "s": "",
}
# Spellings that differ only because an Indian-language name was written in English by ear.
_SOUNDS = [("chh", "c"), ("ch", "c"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("gh", "g"), ("kh", "k"), ("jh", "j"),
           ("ph", "f"), ("ck", "k"), ("x", "ks"), ("q", "k"), ("w", "v"), ("z", "j"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("y", "i")]
FOLD_DISCOUNT = 0.96  # sounding the same is slightly weaker evidence than being spelled the same


@lru_cache(maxsize=65536)
def _fold_token(t: str) -> str:
    for a, b in _SOUNDS:
        t = t.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", t)


def fold_name(name: str | None) -> list[str]:
    """Name tokens with abbreviations expanded and transliteration variants folded together:
    'Shree Laxmi Engg.' and 'Sri Lakshmi Engineering' give the same tokens."""
    return [_fold_token(x) for x in (ABBREVIATIONS.get(t, t) for t in normalize_name(name)) if x]


def normalize_phone(phone: str | None) -> str | None:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return None
    return "+91" + digits[-10:]


def extract_domain(email: str | None, website: str | None = None) -> str | None:
    if email and "@" in email:
        return email.split("@", 1)[1].strip().lower()
    if website:
        w = re.sub(r"^https?://", "", website.strip().lower())
        w = w.split("/", 1)[0]
        return w[4:] if w.startswith("www.") else w
    return None


def corp_domain(rec: dict[str, Any]) -> str | None:
    d = extract_domain(rec.get("email"), rec.get("website"))
    if not d or d in BLOCKED_DOMAINS:
        return None
    return d


def _ratio(a: str, b: str) -> float:
    if _rf_fuzz is not None:
        return _rf_fuzz.ratio(a, b) / 100.0
    return SequenceMatcher(None, a, b).ratio()


def _token_similarity(ta: list[str], tb: list[str]) -> float:
    if not ta or not tb:
        return 0.0
    seq = _ratio(" ".join(ta), " ".join(tb))
    sa, sb = set(ta), set(tb)
    inter = " ".join(sorted(sa & sb))
    da = " ".join(sorted(sa - sb))
    db = " ".join(sorted(sb - sa))
    t1 = (inter + " " + da).strip()
    t2 = (inter + " " + db).strip()
    tset = max(_ratio(inter, t1) if inter else 0.0, _ratio(inter, t2) if inter else 0.0, _ratio(t1, t2))
    return max(seq, tset)


@lru_cache(maxsize=200_000)
def name_similarity(a: str | None, b: str | None) -> float:
    """Best of the literal comparison and the (slightly discounted) folded comparison."""
    plain = _token_similarity(normalize_name(a), normalize_name(b))
    if plain >= FOLD_DISCOUNT:
        return round(plain, 4)
    return round(max(plain, FOLD_DISCOUNT * _token_similarity(fold_name(a), fold_name(b))), 4)


# ----------------------------------------------------------------------------- features
CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai", "madras": "chennai", "calcutta": "kolkata",
                "delhi": "new delhi", "poona": "pune", "secunderabad": "hyderabad", "mysore": "mysuru", "baroda": "vadodara"}


def _place(r: dict[str, Any]) -> tuple[str | None, str]:
    """PIN and city used for comparison only. An impossible PIN is replaced by its one clear repair."""
    from . import pins
    city = (r.get("city") or "").strip().lower()
    city = CITY_ALIASES.get(city, city)
    pin = pins.clean(r.get("pin")) or None
    if pin and not pins.lookup(pin):
        fix = pins.repair(pin, r.get("state_code"), city)
        pin = fix[0]["pin"] if fix and fix[0]["confidence"] >= 0.8 else None
    return pin, city


def build_features(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    feats: dict[str, dict[str, Any]] = {}
    for r in records:
        rep = validate_gstin(r.get("gstin")) if r.get("gstin") else None
        valid = bool(rep and rep["valid"])
        toks = normalize_name(r.get("name"))
        pin, city = _place(r)
        feats[r["record_id"]] = {
            "gstin": rep["gstin"] if valid else None,
            "pan": rep["pan"] if valid else None,
            "gstin_report": rep,
            "domain": corp_domain(r),
            "email": (r.get("email") or "").strip().lower() or None,
            "raw_domain": extract_domain(r.get("email"), r.get("website")),
            "phone": normalize_phone(r.get("phone")),
            "tokens": toks,
            "folded": fold_name(r.get("name")),
            "state": r.get("state_code"),
            "pin": pin,
            "city": city,
        }
    _mark_shared(records, feats)
    return feats


def _unrelated_names(names: Iterable[str | None], stop_at: int) -> int:
    """How many clearly different company names are in the list (counts up to ``stop_at``)."""
    kinds: list[str] = []
    for n in sorted({n for n in names if n}):
        if all(name_similarity(n, k) < 0.75 for k in kinds):
            kinds.append(n)
            if len(kinds) >= stop_at:
                break
    return len(kinds)


def _mark_shared(records: list[dict[str, Any]], feats: dict[str, dict[str, Any]]) -> None:
    """Contact details used by several companies (an agent, a campus, an incubator, a parent group) identify none
    of them. Two signs: different valid PANs, or three or more unrelated company names."""
    names = {r["record_id"]: r.get("name") for r in records}
    for key in ("phone", "email", "domain"):
        users: dict[str, list[str]] = defaultdict(list)
        for rid, f in feats.items():
            if f[key]:
                users[f[key]].append(rid)
        shared = set()
        for value, rids in users.items():
            if len({feats[x]["pan"] for x in rids if feats[x]["pan"]}) > 1 or (key == "phone" and any(feats[x]["raw_domain"] in RESELLER_DOMAINS for x in rids)) \
                    or (len(rids) >= SHARED_NAMES and _unrelated_names((names[x] for x in rids), SHARED_NAMES) >= SHARED_NAMES):
                shared.add(value)
        for f in feats.values():
            f[f"{key}_shared"] = bool(f[key] and f[key] in shared)


def different_business(a: list[str], b: list[str]) -> bool:
    """'Rudra Industries' and 'Rudra Mechatronics': the same family name, but the word that tells sister companies apart differs."""
    if len(a) < 2 or len(b) < 2 or a[0] != b[0]:
        return False
    ra, rb = [t for t in a if t not in b], [t for t in b if t not in a]
    return bool(ra and rb) and max(_ratio(x, y) for x in ra for y in rb) < 0.6


@lru_cache(maxsize=1)
def _place_words() -> frozenset[str]:
    from . import pins
    return frozenset(_fold_token(w) for w in [*CITY_ALIASES, *CITY_ALIASES.values(), *pins.CITY_DISTRICTS, *((p["district"] or "").lower() for p in pins.directory().values())] if w.isalpha())


def different_town(a: list[str], b: list[str]) -> bool:
    """'Delhi Public School Kolhapur' and 'Delhi Public School Solapur': the names differ only in the town, so they are two places."""
    ra, rb = [t for t in a if t not in b], [t for t in b if t not in a]
    return len(ra) == len(rb) == 1 and {ra[0], rb[0]} <= _place_words()


def blocking_keys(f: dict[str, Any]) -> list[str]:
    keys = []
    if f["pan"]:
        keys.append("pan:" + f["pan"])
    if f["domain"]:
        keys.append("dom:" + f["domain"])
    if f["email"] and not f["email_shared"]:
        keys.append("em:" + f["email"])
    if f["state"] and f["tokens"]:
        keys.append(f"sp:{f['state']}:{f['tokens'][0][:4]}")
    if f["state"] and f["folded"]:
        keys.append(f"sf:{f['state']}:{f['folded'][0][:4]}")
    if f["phone"] and not f["phone_shared"]:
        keys.append("ph:" + f["phone"])
    return keys


def candidate_pairs(feats: dict[str, dict[str, Any]]) -> tuple[set[tuple[str, str]], dict[str, int]]:
    blocks: dict[str, list[str]] = defaultdict(list)
    for rid in sorted(feats):
        for k in blocking_keys(feats[rid]):
            blocks[k].append(rid)
    pairs: set[tuple[str, str]] = set()
    for members in blocks.values():
        for a, b in combinations(members, 2):
            pairs.add((a, b) if a < b else (b, a))
    stats = {"blocks": len(blocks), "candidate_pairs": len(pairs),
             "naive_pairs": len(feats) * (len(feats) - 1) // 2}
    return pairs, stats


def score_pair(fa: dict[str, Any], fb: dict[str, Any], ra: dict[str, Any], rb: dict[str, Any],
               cfg: dict[str, float] | None = None) -> tuple[float, list[dict[str, Any]]]:
    c = cfg or DEFAULT_CONFIG
    reasons: list[dict[str, Any]] = []
    if fa["pan"] and fb["pan"] and fa["pan"] != fb["pan"]:
        other, _ = score_pair({**fa, "pan": None, "gstin": None}, {**fb, "pan": None, "gstin": None}, ra, rb, c)
        return 0.0, [{"signal": "CONFLICTING_VALID_PAN", "weight": 0.0,
                      "detail": f"Both GSTINs valid but PANs differ ({fa['pan']} vs {fb['pan']}) — hard negative guardrail",
                      "other_evidence": other}]
    total = 0.0
    if fa["gstin"] and fa["gstin"] == fb["gstin"]:
        total += c["w_gstin"]
        reasons.append({"signal": "EXACT_VALID_GSTIN", "weight": c["w_gstin"], "detail": fa["gstin"]})
    elif fa["pan"] and fa["pan"] == fb["pan"]:
        total += c["w_pan"]
        reasons.append({"signal": "SAME_PAN_MULTI_STATE", "weight": c["w_pan"],
                        "detail": f"PAN {fa['pan']} across GSTIN states {fa['gstin'][:2]} / {fb['gstin'][:2]}"})
    if fa["domain"] and fa["domain"] == fb["domain"]:
        w = c["w_shared_domain"] if fa["domain_shared"] else c["w_domain"]
        total += w
        reasons.append({"signal": "SHARED_DOMAIN" if fa["domain_shared"] else "CORPORATE_DOMAIN", "weight": w, "detail": fa["domain"]})
    if fa["email"] and fa["email"] == fb["email"] and not fa["email_shared"] and not fa["domain"]:
        total += c["w_email"]
        reasons.append({"signal": "SAME_PERSONAL_EMAIL", "weight": c["w_email"], "detail": f"{fa['email']} (free address, but only ever used by one company)"})
    sim = name_similarity(ra.get("name"), rb.get("name"))
    if sim >= c["name_min_similarity"]:
        w = round(c["w_name"] * sim, 4)
        total += w
        reasons.append({"signal": "NAME_SIMILARITY", "weight": w, "detail": f"{sim:.2f} token-set/sequence similarity"})
    if fa["phone"] and fa["phone"] == fb["phone"] and not fa["phone_shared"]:
        total += c["w_phone"]
        reasons.append({"signal": "DIRECT_PHONE", "weight": c["w_phone"], "detail": fa["phone"]})
    if total > 0 and not (fa["pan"] and fa["pan"] == fb["pan"]) and different_business(fa["folded"], fb["folded"]):
        total -= c["w_other_business"]
        reasons.append({"signal": "DIFFERENT_BUSINESS_WORD", "weight": -c["w_other_business"], "detail": "Same family name but a different business word: could be sister companies"})
    if total > 0 and fa["pin"] and fa["pin"] == fb["pin"] and fa["city"] == fb["city"]:
        total += c["w_geo"]
        reasons.append({"signal": "CITY_PIN_PROXIMITY", "weight": c["w_geo"], "detail": f"{ra.get('city')} {fa['pin']} (corroborating only)"})
    notes = []
    for f, r in ((fa, ra), (fb, rb)):
        rep = f["gstin_report"]
        if rep and not rep["valid"]:
            notes.append(f"{r['record_id']} GSTIN quarantined: {'; '.join(rep['errors'])}")
        if f["raw_domain"] in BLOCKED_DOMAINS:
            notes.append(f"{r['record_id']} domain {f['raw_domain']} blacklisted (freemail/reseller)")
        if f["domain_shared"]:
            notes.append(f"{r['record_id']} domain {f['domain']} is used by several companies: counted as weak evidence only")
        if f["email_shared"]:
            notes.append(f"{r['record_id']} e-mail is used by several companies — ignored")
        if f["phone_shared"]:
            notes.append(f"{r['record_id']} phone is shared across companies — ignored")
    for n in notes:
        reasons.append({"signal": "GUARD_NOTE", "weight": 0.0, "detail": n})
    return round(max(0.0, min(1.0, total)), 4), reasons


def band_of(score: float, cfg: dict[str, float] | None = None) -> str:
    c = cfg or DEFAULT_CONFIG
    if score >= c["auto_merge"]:
        return "auto"
    if score >= c["review_min"]:
        return "review"
    return "none"


# ----------------------------------------------------------------------------- resolution
def resolve(records: list[dict[str, Any]], decisions: Iterable[dict[str, Any]] = (),
            config: dict[str, float] | None = None) -> dict[str, Any]:
    cfg = effective_config(config)
    recs = {r["record_id"]: r for r in records}
    feats = build_features(records)
    cands, stats = candidate_pairs(feats)

    approved: set[tuple[str, str]] = set()
    rejected: set[tuple[str, str]] = set()
    split_from: dict[str, set[str]] = defaultdict(set)
    for d in decisions:
        a, b = d.get("rec_a"), d.get("rec_b")
        if d["action"] in ("approve", "reject") and a and b:
            key = (a, b) if a < b else (b, a)
            if key[0] not in recs or key[1] not in recs:
                continue
            if d["action"] == "approve":
                approved.add(key)
                rejected.discard(key)
            else:
                rejected.add(key)
                approved.discard(key)
        elif d["action"] == "split" and a in recs:
            for m in (d.get("mates") or []):
                if m in recs:
                    key = (a, m) if a < m else (m, a)
                    split_from[a].add(m)
                    approved.discard(key)
    split_pairs = {((a, m) if a < m else (m, a)) for a, ms in split_from.items() for m in ms}

    pair_rows: list[dict[str, Any]] = []
    for a, b in sorted(cands | approved):
        s, reasons = score_pair(feats[a], feats[b], recs[a], recs[b], cfg)
        status = "system"
        if (a, b) in approved:
            status = "approved"
        elif (a, b) in rejected:
            status = "rejected"
        elif (a, b) in split_pairs:
            status = "split"
        band = band_of(s, cfg)
        if reasons and reasons[0]["signal"] == "CONFLICTING_VALID_PAN" and reasons[0].get("other_evidence", 0) >= cfg["review_min"]:
            band = "conflict"  # strong non-tax evidence vs different legal entities: a person must look
        if band == "none" and status == "system":
            continue
        pair_rows.append({"rec_a": a, "rec_b": b, "score": s, "band": band, "reasons": reasons, "status": status})

    g = nx.Graph()
    g.add_nodes_from(recs)
    for p in pair_rows:
        if p["status"] in ("rejected", "split"):
            continue
        if p["band"] == "conflict":
            continue  # never merged automatically, even if approved: PAN guardrail
        if p["status"] == "approved" or p["band"] == "auto":
            g.add_edge(p["rec_a"], p["rec_b"], weight=1.0 if p["status"] == "approved" else p["score"],
                       manual=p["status"] == "approved")

    pruned: list[dict[str, Any]] = []
    # bridge-edge pruning
    for comp in [c for c in nx.connected_components(g) if len(c) >= 4]:
        sub = g.subgraph(comp).copy()
        bridges = sorted(nx.bridges(sub), key=lambda e: sub.edges[e]["weight"])
        for u, v in bridges:
            if not g.has_edge(u, v):
                continue
            data = g.edges[u, v]
            if data["manual"] or data["weight"] >= cfg["bridge_prune_below"]:
                continue
            g.remove_edge(u, v)
            cu, cv = nx.node_connected_component(g, u), nx.node_connected_component(g, v)
            same_name = v not in cu and max(name_similarity(recs[x].get("name"), recs[y].get("name")) for x in sorted(cu)[:12] for y in sorted(cv)[:12]) >= 0.93
            if v not in cu and not same_name and len(cu) >= 2 and len(cv) >= 2:
                pruned.append({"rec_a": u, "rec_b": v, "score": data["weight"], "reason": "BRIDGE_PRUNED",
                               "detail": f"Weak bridge ({data['weight']:.2f} < {cfg['bridge_prune_below']}) linking uncorroborated sub-clusters of {len(cu)} and {len(cv)} records"})
            else:
                g.add_edge(u, v, **data)

    attached = _join_by_name_and_place(g, recs, feats, {(p["rec_a"], p["rec_b"]): p for p in pair_rows}, rejected | split_pairs)
    pair_rows.extend(attached)

    # PAN conflict safety net: never allow two valid PANs inside one cluster
    changed = True
    while changed:
        changed = False
        for comp in list(nx.connected_components(g)):
            pans: dict[str, list[str]] = defaultdict(list)
            for n in comp:
                if feats[n]["pan"]:
                    pans[feats[n]["pan"]].append(n)
            if len(pans) <= 1:
                continue
            groups = sorted(pans.values(), key=len)
            src, dst = groups[0][0], groups[-1][0]
            path = nx.shortest_path(g, src, dst)
            edges = list(zip(path, path[1:]))
            u, v = min(edges, key=lambda e: (g.edges[e]["manual"], g.edges[e]["weight"]))
            w = g.edges[u, v]["weight"]
            g.remove_edge(u, v)
            pruned.append({"rec_a": u, "rec_b": v, "score": w, "reason": "PAN_CONFLICT_SPLIT",
                           "detail": "Transitive path connected two different valid PANs — weakest link removed"})
            changed = True
            break

    clusters = sorted((sorted(c) for c in nx.connected_components(g)), key=lambda c: c[0])
    invalid = []
    for rid in sorted(feats):
        rep = feats[rid]["gstin_report"]
        if rep and not rep["valid"]:
            invalid.append({"record_id": rid, "source": recs[rid]["source"], "name": recs[rid].get("name"),
                            "gstin": rep["gstin"], "errors": rep["errors"]})
    return {"clusters": clusters, "pairs": pair_rows, "pruned": pruned, "features": feats,
            "blocking": stats, "invalid_gstins": invalid, "config": cfg}


def _join_by_name_and_place(g: nx.Graph, recs: dict[str, dict[str, Any]], feats: dict[str, dict[str, Any]],
                            pairs: dict[tuple[str, str], dict[str, Any]], blocked: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Second pass, over whole clusters. Fragments in one state that carry the same company name are joined only when
    nothing about them disagrees: at most one PAN, one company domain, one direct phone and one personal e-mail between
    them. Any disagreement sends the best pair to a person instead. Joined links score ``ONLY_CANDIDATE``, so the
    account shows as 'Likely', never 'Confirmed'."""
    comps = [sorted(c) for c in nx.connected_components(g)]
    blocks: dict[tuple[str, str], set[int]] = defaultdict(set)
    names: list[list[str]] = []
    ids: list[dict[str, set[str]]] = []
    for i, comp in enumerate(comps):
        # one record per distinct spelling is enough to compare names
        rep: dict[str, str] = {}
        for rid in comp:
            f = feats[rid]
            if len(f["folded"]) >= 2:
                rep.setdefault(" ".join(f["folded"]), rid)
                if f["state"]:
                    blocks[(f["state"], f["folded"][0][:4])].add(i)
        names.append(list(rep.values()))
        ids.append({k: {feats[r][k] for r in comp if feats[r][k] and not feats[r].get(f"{k}_shared")} for k in ("pan", "domain", "phone", "email")})
        ids[-1]["email"] = {e for e in ids[-1]["email"] if e.split("@")[-1] in BLOCKED_DOMAINS}

    near = nx.Graph()
    for members in blocks.values():
        for i, j in combinations(sorted(members), 2):
            if near.has_edge(i, j):
                continue
            sim, x, y = max(((name_similarity(recs[x].get("name"), recs[y].get("name")), x, y) for x in names[i] for y in names[j]), default=(0.0, "", ""))
            if sim >= SAME_NAME and not different_business(feats[x]["folded"], feats[y]["folded"]) and not different_town(feats[x]["folded"], feats[y]["folded"]):
                near.add_edge(i, j, sim=sim, a=x, b=y)

    out: list[dict[str, Any]] = []

    def link(i: int, j: int, score: float, band: str, signal: str, why: str) -> None:
        d = near.edges[i, j]
        key = (d["a"], d["b"]) if d["a"] < d["b"] else (d["b"], d["a"])
        old = pairs.get(key)
        if key in blocked or (old and old["band"] in ("review", "conflict", "auto")):
            return
        row = {"rec_a": key[0], "rec_b": key[1], "score": score, "band": band, "status": "system",
               "reasons": [{"signal": signal, "weight": score, "detail": f"Same name ({d['sim']:.2f}) in the same state. {why}"}]}
        if band == "auto":
            g.add_edge(*key, weight=score, manual=False)
        pairs[key] = row
        out.append(row)

    for group in nx.connected_components(near):
        sub = near.subgraph(group)
        clash = [k for k in ("pan", "domain", "phone", "email") if len(set().union(*(ids[i][k] for i in group))) > 1]
        hub = max(sorted(group), key=lambda i: (len(ids[i]["pan"]), len(comps[i])))
        if not clash:
            for i, j in nx.bfs_edges(sub, hub):
                link(i, j, ONLY_CANDIDATE, "auto", "ONLY_CANDIDATE", "Nothing on the records disagrees and no other company in the state has this name.")
            continue
        for i in sorted(group):  # each fragment gets one question for a person, against its best match
            options = [j for j in sub.neighbors(i) if not (ids[i]["pan"] and ids[j]["pan"] and ids[i]["pan"] != ids[j]["pan"]) and (len(comps[j]), -j) > (len(comps[i]), -i)]
            if options:
                j = max(options, key=lambda j: (sub.edges[i, j]["sim"], len(comps[j])))
                link(i, j, NAME_PLACE_REVIEW, "review", "SAME_NAME_UNCLEAR", f"But more than one {' / '.join(clash)} is in play, so a person should decide.")
    return out


# ----------------------------------------------------------------------------- evaluation
def evaluate(clusters: list[list[str]], labels: dict[str, str | None],
             gt_pairs: list[tuple[str, str, str, str]] | None = None) -> dict[str, Any]:
    labeled = {r: l for r, l in labels.items() if l}
    cluster_of: dict[str, int] = {}
    for i, c in enumerate(clusters):
        for r in c:
            cluster_of[r] = i
    true_groups: dict[str, list[str]] = defaultdict(list)
    for r, l in labeled.items():
        true_groups[l].append(r)
    true_pairs = sum(len(v) * (len(v) - 1) // 2 for v in true_groups.values())
    pred_pairs = 0
    tp = 0
    over_merged = 0
    purity_hits = 0
    total = 0
    for c in clusters:
        lab = [labeled[r] for r in c if r in labeled]
        if not lab:
            continue
        total += len(lab)
        n = len(lab)
        pred_pairs += n * (n - 1) // 2
        counts: dict[str, int] = defaultdict(int)
        for l in lab:
            counts[l] += 1
        tp += sum(v * (v - 1) // 2 for v in counts.values())
        purity_hits += max(counts.values())
        if len(counts) > 1:
            over_merged += 1
    precision = tp / pred_pairs if pred_pairs else 1.0
    recall = tp / true_pairs if true_pairs else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    under_merged = sum(1 for l, rs in true_groups.items() if len({cluster_of[r] for r in rs}) > 1)
    trap = {"checked": 0, "violations": 0, "by_case": {}}
    if gt_pairs:
        for a, b, label, case in gt_pairs:
            if a not in cluster_of or b not in cluster_of:
                continue
            same = cluster_of[a] == cluster_of[b]
            bucket = trap["by_case"].setdefault(case, {"pairs": 0, "satisfied": 0})
            bucket["pairs"] += 1
            ok = same if label == "match" else not same
            bucket["satisfied"] += int(ok)
            if label == "nonmatch":
                trap["checked"] += 1
                trap["violations"] += int(not ok)
    return {
        "pairwise_precision": round(precision, 4), "pairwise_recall": round(recall, 4), "pairwise_f1": round(f1, 4),
        "cluster_purity": round(purity_hits / total, 4) if total else 1.0,
        "over_merged_clusters": over_merged, "under_merged_entities": under_merged,
        "true_pairs": true_pairs, "predicted_pairs": pred_pairs, "true_positive_pairs": tp,
        "labeled_records": total, "negative_trap_checks": trap,
    }
