"""Deterministic multi-stage entity resolution.

Stages: normalization -> blocking -> explainable pairwise scoring with a hard PAN
negative guardrail -> human decisions -> transitive closure with bridge-edge pruning
-> PAN-conflict safety split -> ground-truth evaluation.
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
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
REVIEW_MIN = 0.55
BRIDGE_PRUNE_BELOW = 0.85

W_GSTIN = 0.98
W_PAN = 0.92
W_DOMAIN = 0.48
W_NAME = 0.38
W_PHONE = 0.25
W_GEO = 0.08

# Initial configuration. Treat as a starting point: calibrate against labelled data
# (synthetic ground truth + reviewer decisions) with /api/admin/er-config/evaluate.
DEFAULT_CONFIG: dict[str, float] = {
    "w_gstin": W_GSTIN, "w_pan": W_PAN, "w_domain": W_DOMAIN, "w_name": W_NAME, "w_phone": W_PHONE, "w_geo": W_GEO,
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


def name_similarity(a: str | None, b: str | None) -> float:
    ta, tb = normalize_name(a), normalize_name(b)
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
    return round(max(seq, tset), 4)


# ----------------------------------------------------------------------------- features
def build_features(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    feats: dict[str, dict[str, Any]] = {}
    for r in records:
        rep = validate_gstin(r.get("gstin")) if r.get("gstin") else None
        valid = bool(rep and rep["valid"])
        toks = normalize_name(r.get("name"))
        feats[r["record_id"]] = {
            "gstin": rep["gstin"] if valid else None,
            "pan": rep["pan"] if valid else None,
            "gstin_report": rep,
            "domain": corp_domain(r),
            "raw_domain": extract_domain(r.get("email"), r.get("website")),
            "phone": normalize_phone(r.get("phone")),
            "tokens": toks,
            "state": r.get("state_code"),
            "pin": r.get("pin"),
            "city": (r.get("city") or "").lower(),
        }
    # shared phones: attached to conflicting valid PANs or to a reseller / freemail contact
    phone_pans: dict[str, set[str]] = defaultdict(set)
    shared: set[str] = set()
    for rid, f in feats.items():
        if f["phone"]:
            if f["pan"]:
                phone_pans[f["phone"]].add(f["pan"])
            if f["raw_domain"] in RESELLER_DOMAINS:
                shared.add(f["phone"])
    shared |= {p for p, pans in phone_pans.items() if len(pans) > 1}
    for f in feats.values():
        f["phone_shared"] = bool(f["phone"] and f["phone"] in shared)
    return feats


def blocking_keys(f: dict[str, Any]) -> list[str]:
    keys = []
    if f["pan"]:
        keys.append("pan:" + f["pan"])
    if f["domain"]:
        keys.append("dom:" + f["domain"])
    if f["state"] and f["tokens"]:
        keys.append(f"sp:{f['state']}:{f['tokens'][0][:4]}")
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
        total += c["w_domain"]
        reasons.append({"signal": "CORPORATE_DOMAIN", "weight": c["w_domain"], "detail": fa["domain"]})
    sim = name_similarity(ra.get("name"), rb.get("name"))
    if sim >= c["name_min_similarity"]:
        w = round(c["w_name"] * sim, 4)
        total += w
        reasons.append({"signal": "NAME_SIMILARITY", "weight": w, "detail": f"{sim:.2f} token-set/sequence similarity"})
    if fa["phone"] and fa["phone"] == fb["phone"] and not fa["phone_shared"]:
        total += c["w_phone"]
        reasons.append({"signal": "DIRECT_PHONE", "weight": c["w_phone"], "detail": fa["phone"]})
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
        if f["phone_shared"]:
            notes.append(f"{r['record_id']} phone is shared across companies — ignored")
    for n in notes:
        reasons.append({"signal": "GUARD_NOTE", "weight": 0.0, "detail": n})
    return round(min(1.0, total), 4), reasons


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
            if v not in cu and len(cu) >= 2 and len(cv) >= 2:
                pruned.append({"rec_a": u, "rec_b": v, "score": data["weight"], "reason": "BRIDGE_PRUNED",
                               "detail": f"Weak bridge ({data['weight']:.2f} < {cfg['bridge_prune_below']}) linking uncorroborated sub-clusters of {len(cu)} and {len(cv)} records"})
            else:
                g.add_edge(u, v, **data)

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
