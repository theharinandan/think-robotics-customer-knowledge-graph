"""How the records of one company were joined, read back from the engine's own result. Nothing here is staged."""
from __future__ import annotations

from collections import Counter
from typing import Any

from . import match_model
from .entity_resolution import AUTO_MERGE, W_DOMAIN, W_EMAIL, W_GEO, W_GSTIN, W_NAME, W_OTHER_BUSINESS, W_PAN, W_PHONE, W_SHARED_DOMAIN, Resolver, build_features, normalize_name
from .simulation import CLUE, _clean

SOURCE = {"CRM_MASTER": "Customer list", "WEB_RFQ": "Website enquiry", "SUPPORT_TICKET": "Support ticket", "PUBLIC_EVIDENCE": "Public information", "ERP_GST_INVOICE": "Invoice"}
WEIGHTS = [
    {"clue": "Same GSTIN", "points": W_GSTIN, "why": "One GST registration belongs to one company in one state"},
    {"clue": "Same PAN inside the GSTIN", "points": W_PAN, "why": "Branches in different states share the company's PAN"},
    {"clue": "Same company e-mail domain", "points": W_DOMAIN, "why": "Strong, but not enough alone"},
    {"clue": "Same personal e-mail", "points": W_EMAIL, "why": "Used only while one company alone uses the address"},
    {"clue": "Similar name", "points": W_NAME, "why": "Up to this many points, in proportion to how alike the names are"},
    {"clue": "Same phone number", "points": W_PHONE, "why": "Ignored when several companies share the number"},
    {"clue": "Domain used by several companies", "points": W_SHARED_DOMAIN, "why": "A web agency or a group, so it says little"},
    {"clue": "Same city and PIN code", "points": W_GEO, "why": "Only supports other clues"},
    {"clue": "Different line of business in the name", "points": -W_OTHER_BUSINESS, "why": "Sister companies often share a family name"},
]
HOW = {"tax": "Tax number", "points": "Points", "model": "Trained model", "only": "Only match", "person": "Confirmed by a person"}


def _how(p: dict[str, Any]) -> str:
    if p["status"] == "approved":
        return "person"
    s = {r["signal"] for r in p["reasons"]}
    return "tax" if s & {"EXACT_VALID_GSTIN", "SAME_PAN_MULTI_STATE"} else "only" if "ONLY_ONE" in s else "model" if "MODEL" in s else "points"


def _pair(p: dict[str, Any]) -> dict[str, Any]:
    clues = [{"label": CLUE[r["signal"]], "points": r["weight"], "detail": r["detail"].replace("token-set/sequence similarity", "alike")} for r in p["reasons"] if r["signal"] in CLUE]
    model = next((r for r in p["reasons"] if r["signal"] == "MODEL"), None)
    said = next((r["detail"] for r in reversed(p["reasons"]) if r["signal"] == "DECIDED"), None)
    if p["band"] == "conflict":
        said = "Kept apart: the PANs differ, so by law they are two companies"
    notes = [r["detail"] for r in p["reasons"] if r["signal"] == "GUARD_NOTE"]
    return {"a": p["rec_a"], "b": p["rec_b"], "how": _how(p), "points": round(max(0.0, min(1.0, sum(c["points"] for c in clues))), 3), "clues": clues,
            "model": {"sure": model["weight"], "looked_at": model["detail"].split("It looked most at ")[1].split(", ") if "It looked most at " in model["detail"] else []} if model else None, "said": said, "notes": notes[:3]}


def _record(st: Any, rid: str, feats: dict[str, Any] | None = None) -> dict[str, Any]:
    r = st.records[rid]
    return {"id": rid, "ev": f"EV-{r['seq']:04d}", "source": SOURCE[r["source"]], "date": r.get("event_date"), **{k: r.get(k) for k in ("name", "gstin", "email", "phone", "city", "pin")}, "clean": _clean(r, feats[rid]) if feats else []}


def _joined(p: dict[str, Any]) -> bool:
    return p["status"] == "approved" or p["band"] == "auto"


def summary(st: Any) -> dict[str, Any]:
    """The whole data set: how many records became how many companies, and what decided."""
    memo = st.graph.memo
    if "merge" in memo:
        return memo["merge"]
    m = st.metrics
    groups = [a for a in st.accounts.values() if len(a["record_ids"]) > 1]
    inside: dict[int, list[dict[str, Any]]] = {}
    for p in st.pairs:
        a = st.account_of.get(p["rec_a"])
        if a is not None and a == st.account_of.get(p["rec_b"]) and _joined(p):
            inside.setdefault(a, []).append(p)
    rows, by = [], Counter()
    for a in groups:
        names = {" ".join(normalize_name(st.records[r].get("name"))) for r in a["record_ids"]}
        shown = list(dict.fromkeys(st.records[r]["name"] for r in a["record_ids"] if st.records[r].get("name")))
        steps = _tree(a["record_ids"], inside.get(a["account_id"], []))
        used = Counter(s["how"] for s in steps if s["how"])
        by.update(used)
        rows.append({"account_id": a["account_id"], "name": a["name"], "city": a["city"], "records": len(a["record_ids"]), "spellings": len(names), "names": sorted(shown, key=lambda n: n == a["name"])[:4], "sources": len(a["source_counts"]),
                     "used": sorted(used, key=lambda k: list(HOW).index(k))})
    # the most telling examples first: many spellings, many systems, more than one way of deciding
    rows.sort(key=lambda r: (-min(r["spellings"], 4) - r["sources"] - 2 * len(r["used"]), r["records"] > 14, -r["records"], r["account_id"]))
    doubt, seen = [], set()
    for p in st.pairs:
        a, b = st.account_of.get(p["rec_a"]), st.account_of.get(p["rec_b"])
        if p["band"] != "apart" or p["status"] != "system" or a == b or a not in st.accounts or b not in st.accounts or frozenset((a, b)) in seen:
            continue
        x = _pair(p)
        if (x["model"]["sure"] if x["model"] else p["score"]) < match_model.ASK:
            continue
        seen.add(frozenset((a, b)))
        doubt.append({**x, "a": _record(st, p["rec_a"]), "b": _record(st, p["rec_b"]), "account_a": {"account_id": a, "name": st.accounts[a]["name"]}, "account_b": {"account_id": b, "name": st.accounts[b]["name"]}})
    doubt.sort(key=lambda x: -(x["model"]["sure"] if x["model"] else x["points"]))
    model = match_model.load() or {}
    memo["merge"] = {
        "funnel": {"records": m["raw_records"], "possible": m["blocking"]["naive_pairs"], "compared": m["blocking"]["candidate_pairs"], "companies": len(st.accounts), "merged": len(groups)},
        "decided": {HOW[k]: by[k] for k in HOW if by[k]}, "conflicts": sum(p["band"] == "conflict" for p in st.pairs), "bad_gstins": len(st.invalid_gstins), "companies": rows[:200], "unsure": doubt[:50],
        "weights": WEIGHTS, "line": AUTO_MERGE, "model": {"join": match_model.JOIN, "alone": match_model.JOIN_ALONE, "ask": match_model.ASK, "clues": len(match_model.FEATURES), "trees": len(model.get("trees", [])),
                                                      "trained_on": model.get("trained_on"), "tested": model.get("tested")}}
    return memo["merge"]


def _tree(ids: list[str], pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The strongest chain of links that brings every record in, in the order they join."""
    rank = {"tax": 0, "person": 1, "points": 2, "only": 3, "model": 4}
    links = sorted(pairs, key=lambda p: (rank[_how(p)], -p["score"], p["rec_a"], p["rec_b"]))
    start = links[0]["rec_a"] if links else ids[0]
    have, steps = {start}, [{"record": start, "to": None, "how": None, "pair": None}]
    while len(have) < len(ids):
        nxt = next((p for p in links if (p["rec_a"] in have) != (p["rec_b"] in have)), None)
        if not nxt:
            left = next(r for r in ids if r not in have)
            have.add(left)
            steps.append({"record": left, "to": None, "how": None, "pair": None})
            continue
        new, old = (nxt["rec_b"], nxt["rec_a"]) if nxt["rec_a"] in have else (nxt["rec_a"], nxt["rec_b"])
        have.add(new)
        steps.append({"record": new, "to": old, "how": _how(nxt), "pair": nxt})
    return steps


def story(st: Any, account_id: int, most: int = 40) -> dict[str, Any] | None:
    a = st.accounts.get(account_id)
    if not a:
        return None
    ids = list(a["record_ids"])
    mine = set(ids)
    pairs = [p for p in st.pairs if p["rec_a"] in mine and p["rec_b"] in mine and _joined(p)]
    steps = _tree(ids, pairs)
    feats = build_features([st.records[r] for r in ids])
    # one step per different-looking record: ten invoices with the same details are one step
    shown, same = [], {}
    for s in steps:
        r = st.records[s["record"]]
        k = (r["source"], r.get("name"), r.get("gstin"), r.get("email"), r.get("phone"), r.get("city"), r.get("pin"))
        if k in same and s["to"]:
            same[k]["more"] += 1
            continue
        x = {"record": _record(st, s["record"], feats), "to": _record(st, s["to"])["ev"] if s["to"] else None, "to_name": st.records[s["to"]]["name"] if s["to"] else None, "how": HOW.get(s["how"]) if s["how"] else None, "link": _pair(s["pair"]) if s["pair"] else None, "more": 0}
        same[k] = x
        shown.append(x)
    apart, told = [], set()
    for p in st.pairs:
        if (p["rec_a"] in mine) == (p["rec_b"] in mine) or p["band"] not in ("apart", "conflict") and p["status"] not in ("rejected", "split"):
            continue
        other = p["rec_b"] if p["rec_a"] in mine else p["rec_a"]
        aid = st.account_of.get(other)
        if aid in told or aid not in st.accounts:
            continue
        told.add(aid)
        apart.append({**_pair(p), "record": _record(st, other), "account": {"account_id": aid, "name": st.accounts[aid]["name"]}})
    return {"account_id": account_id, "name": a["name"], "legal_name": a["legal_name"], "pan": a["pan"], "city": a["city"], "records": len(ids), "steps": shown[:most], "hidden": max(0, len(shown) - most), "apart": apart[:5],
            "result": [{"label": f["label"], "value": (a.get("state_name") or f["golden_value"]) if f["field"] == "state_code" else f["golden_value"], "from": SOURCE.get(f["winning_source"], f["winning_source"]), "level": f.get("level"), "others": len(f["competing_values"])} for f in a["lineage"].values() if f.get("golden_value")]}


def compare(a: dict[str, str], b: dict[str, str]) -> dict[str, Any]:
    """Two typed records through the same engine, in memory only."""
    recs = [{**{k: (r.get(k) or None) for k in ("name", "gstin", "email", "phone", "website", "city", "area", "pin", "state_code")}, "source": "WEB_RFQ", "record_id": f"R{i}", "seq": i} for i, r in enumerate((a, b), 1)]
    e = Resolver()
    e.update(recs)
    res = e.result()
    same = len(res["clusters"]) == 1
    p = next(iter(sorted(res["pairs"], key=lambda p: p["band"] == "none")), None)
    if not p:
        from .entity_resolution import score_pair
        score, reasons = score_pair(e.feats["R1"], e.feats["R2"], recs[0], recs[1])
        p = {"rec_a": "R1", "rec_b": "R2", "score": score, "band": "conflict" if any(r["signal"] == "CONFLICTING_VALID_PAN" for r in reasons) else "apart", "status": "system", "reasons": reasons}
    x = _pair(p)
    if not x["said"]:
        x["said"] = "Joined: the clues reach the joining line" if same else "Kept apart: the names and details do not point to one company"
    return {"same": same, "link": x, "clean": [_clean(r, e.feats[r["record_id"]]) for r in recs]}
