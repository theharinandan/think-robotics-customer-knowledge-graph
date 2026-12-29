"""End-to-end pipeline: raw records -> resolution -> golden accounts -> SQLite + FTS5 -> cached state."""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from . import confidence, dataset, pins, senzing_engine, web_sessions
from . import database as db
from .entity_resolution import Resolver, evaluate
from .gstin_utils import validate_gstin
from .knowledge import KnowledgeGraph, visits_by_account
from .dataset import CATALOG, today
from .seed_data import HUBS, seed_database
from .survivorship import build_golden

_LOCK = threading.RLock()
PIN_REGION = {h["pin"]: h["region"] for h in HUBS.values()}
CITY_REGION = {"bengaluru": "Bengaluru", "pune": "Pune", "hyderabad": "Hyderabad", "chennai": "Chennai",
               "gurugram": "NCR", "noida": "NCR", "new delhi": "NCR", "delhi": "NCR"}


def quarter_of(d: str) -> str:
    dt = date.fromisoformat(d[:10])
    return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"


def all_quarters() -> list[str]:
    return [f"{y}-Q{q}" for y in (today().year - 1, today().year) for q in (1, 2, 3, 4)]


def load_records(conn: db.Conn) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM raw_records ORDER BY seq").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d["payload"] or "{}")
        out.append(d)
    return out


def load_decisions(conn: db.Conn) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM review_decisions WHERE revoked_at IS NULL ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        note = d.get("note")
        d["mates"] = json.loads(note) if d["action"] == "split" and note else []
        out.append(d)
    return out


def _health(acc: dict[str, Any]) -> tuple[int, list[str]]:
    score = 62
    why: list[str] = []
    last = acc.get("last_order_date")
    if last:
        age = (today() - date.fromisoformat(last)).days
        if age <= 90:
            score += 15; why.append("+15 ordered within 90 days")
        elif age <= 180:
            score += 8; why.append("+8 ordered within 180 days")
        else:
            score -= 6; why.append("-6 no order in 6 months")
    rev = acc["lifetime_revenue"]
    if rev >= 2_000_000:
        score += 10; why.append("+10 lifetime spend above ₹20L")
    elif rev >= 500_000:
        score += 5; why.append("+5 lifetime spend above ₹5L")
    if len(acc["gstin_branches"]) > 1:
        score += 5; why.append("+5 multi-state footprint")
    if acc["public_signals"]:
        score += 5; why.append("+5 public momentum")
    if acc["open_critical"]:
        score -= 25 * acc["open_critical"]; why.append(f"-{25 * acc['open_critical']} unresolved Critical ticket(s)")
    if acc["open_high"]:
        score -= 12 * acc["open_high"]; why.append(f"-{12 * acc['open_high']} unresolved High ticket(s)")
    overdue = sum(1 for i in acc["invoices"] if i["payment_status"] == "Overdue")
    if overdue:
        score -= min(16, 8 * overdue); why.append(f"-{min(16, 8 * overdue)} overdue invoice(s)")
    return max(0, min(100, score)), why


def build_account(account_id: int, kind: str, anchor: str, members: list[dict[str, Any]],
                  features: dict[str, dict[str, Any]], promoted: bool) -> dict[str, Any]:
    g = build_golden(members, features)
    invoices, tickets, rfqs, public, contacts = [], [], [], [], {}
    quarterly: dict[str, float] = defaultdict(float)
    cats: dict[str, float] = defaultdict(float)
    skus: dict[str, dict[str, Any]] = {}
    src_counts: dict[str, int] = defaultdict(int)
    for r in members:
        src_counts[r["source"]] += 1
        p = r["payload"]
        ev = f"EV-{r['seq']:04d}"
        if r["source"] == "ERP_GST_INVOICE":
            invoices.append({"ev": ev, "record_id": r["record_id"], "invoice_no": p.get("invoice_no"), "date": r["event_date"],
                             "amount": float(p.get("amount", 0)), "payment_status": p.get("payment_status", "Paid"),
                             "gstin": r.get("gstin"), "branch": p.get("branch"), "lines": p.get("lines", []),
                             "bill_to": p.get("bill_to") or {k: r.get(k) for k in ("city", "area", "state_code", "pin")}, "ship_to": p.get("ship_to")})
            quarterly[quarter_of(r["event_date"])] += float(p.get("amount", 0))
            for ln in p.get("lines", []):
                cats[ln.get("category") or CATALOG.get(ln["sku"], {}).get("category", "Other")] += float(ln["amount"])
                s = skus.setdefault(ln["sku"], {"sku": ln["sku"], "name": ln["name"], "qty": 0, "amount": 0.0, "orders": 0, "evidence": []})
                s["qty"] += int(ln["qty"]); s["amount"] += float(ln["amount"]); s["orders"] += 1; s["evidence"].append(ev)
        elif r["source"] == "SUPPORT_TICKET":
            tickets.append({"ev": ev, "record_id": r["record_id"], "ticket_no": p.get("ticket_no"), "date": r["event_date"],
                            "severity": p.get("severity"), "status": p.get("status"), "category": p.get("category"),
                            "subject": p.get("subject"), "contact": r.get("contact_name")})
        elif r["source"] == "WEB_RFQ":
            rfqs.append({"ev": ev, "record_id": r["record_id"], "rfq_no": p.get("rfq_no"), "date": r["event_date"],
                         "status": p.get("status"), "items": p.get("items", []), "est_value": float(p.get("est_value", 0)),
                         "channel": p.get("channel"), "email": r.get("email")})
        elif r["source"] == "PUBLIC_EVIDENCE":
            public.append({"ev": ev, "record_id": r["record_id"], "kind": p.get("kind"), "date": r["event_date"],
                           "title": p.get("title"), "excerpt": p.get("excerpt"), "url": p.get("url"),
                           "confidence": p.get("confidence")})
        if r["source"] == "CRM_MASTER":
            for c in p.get("contacts", []):
                contacts.setdefault(c["email"], {**c, "source": "CRM_MASTER", "record_id": r["record_id"], "ev": ev})
        if r.get("contact_name") and r.get("email") and features[r["record_id"]]["domain"]:
            contacts.setdefault(r["email"], {"name": r["contact_name"], "title": r.get("contact_title") or "—",
                                             "email": r["email"], "source": r["source"], "record_id": r["record_id"], "ev": ev})
    invoices.sort(key=lambda x: x["date"])
    tickets.sort(key=lambda x: x["date"], reverse=True)
    public.sort(key=lambda x: x["date"], reverse=True)
    sites: dict[str, dict[str, Any]] = {}
    for i in reversed(invoices):  # newest first, so the evidence is the latest delivery
        to = i["ship_to"] or {}
        if pins.clean(to.get("pin")):
            s = sites.setdefault(pins.clean(to["pin"]), {"pin": pins.clean(to["pin"]), "city": to.get("city"), "area": to.get("area"), "orders": 0, "last": i["date"], "ev": i["ev"]})
            s["orders"] += 1
    region = PIN_REGION.get(g.get("pin") or "") or CITY_REGION.get((g.get("city") or "").lower()) or g.get("city") or g.get("state_name") or "Other"
    acc = {
        "account_id": account_id, "kind": kind, "anchor": anchor, "promoted": promoted,
        "name": g["display_name"], "legal_name": g.get("legal_name"), "pan": g.get("pan"), "entity_type": g.get("entity_type"),
        "vertical": g.get("vertical") or "Unclassified", "city": g.get("city"), "area": g.get("area"),
        "state_code": g.get("state_code"), "state_name": g.get("state_name"), "pin": g.get("pin"), "region": region,
        "domain": g.get("primary_email_domain") or g.get("website"), "phone": g.get("phone"), "website": g.get("website"),
        "gstin_branches": g["gstin_branches"], "lineage": g["lineage"], "unknown_fields": g["unknown_fields"],
        "record_ids": [r["record_id"] for r in members], "source_counts": dict(src_counts),
        "invoices": invoices, "tickets": tickets, "rfqs": rfqs, "public_signals": public,
        "contacts": list(contacts.values()), "ship_to_sites": list(sites.values()),
        "lifetime_revenue": round(sum(i["amount"] for i in invoices), 2),
        "quarterly_spend": [{"quarter": q, "amount": round(quarterly.get(q, 0.0), 2)} for q in all_quarters()],
        "categories": sorted(({"category": k, "amount": round(v, 2)} for k, v in cats.items()), key=lambda x: -x["amount"]),
        "skus": sorted(skus.values(), key=lambda x: -x["amount"]),
        "last_order_date": invoices[-1]["date"] if invoices else None,
        "open_critical": sum(1 for t in tickets if t["status"] != "Resolved" and t["severity"] == "Critical"),
        "open_high": sum(1 for t in tickets if t["status"] != "Resolved" and t["severity"] == "High"),
        "open_rfq_value": round(sum(r["est_value"] for r in rfqs if r["status"] in ("Open", "Quoted")), 2),
    }
    acc["health"], acc["health_factors"] = _health(acc)
    return acc


# Golden-record fields a reviewer may correct, mapped to the lineage key they supersede.
EDITABLE_FIELDS = {
    "name": "display_name", "legal_name": "legal_name", "vertical": "vertical", "city": "city", "area": "area",
    "pin": "pin", "state_code": "state_code", "phone": "phone", "website": "website", "domain": "primary_email_domain",
}


def load_overrides(conn: db.Conn) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in conn.execute("SELECT o.*, u.email AS user_email FROM field_overrides o LEFT JOIN users u ON u.id = o.user_id "
                          "WHERE o.revoked_at IS NULL ORDER BY o.id").fetchall():
        out[r["anchor"]].append(dict(r))
    return out


def apply_overrides(acc: dict[str, Any], overrides: list[dict[str, Any]]) -> None:
    """Manual corrections win over survivorship, but the machine-selected value is kept as history."""
    from .gstin_utils import state_name
    for o in overrides:
        f = o["field"]
        if f not in EDITABLE_FIELDS:
            continue
        lkey = EDITABLE_FIELDS[f]
        prev = acc.get(f)
        prior = acc["lineage"].get(lkey)
        acc[f] = o["value"]
        if f == "state_code":
            acc["state_name"] = state_name(o["value"]) if o["value"] else None
        acc["lineage"][lkey] = {
            "field": lkey, "label": (prior or {}).get("label") or f.replace("_", " ").title(), "golden_value": o["value"],
            "level": "Confirmed", "agree": ["MANUAL_CORRECTION"], "disagree": [], "single_source": False, "unknown": 0.0,
            "winning_source": "MANUAL_CORRECTION", "source_record_id": f"OVR-{o['id']}", "updated_at": o["created_at"],
            "trust_rank": 6, "rule": f"Reviewer correction by {o.get('user_email') or 'user'}: {o['reason']}",
            "confidence": 1.0, "conflict": prev not in (None, o["value"]), "override_id": o["id"],
            "previous_value": prev, "previous_source": (prior or {}).get("winning_source"),
            "competing_values": ([{"value": prior["golden_value"], "source": prior["winning_source"],
                                   "record_id": prior["source_record_id"], "updated_at": prior.get("updated_at"),
                                   "trust_rank": prior.get("trust_rank", 0)}] + prior.get("competing_values", [])) if prior else [],
        }


@dataclass
class _Memory:
    """What the last run in this process worked out. Reused only while the database still holds that same run."""
    url: str
    run_id: str
    config: dict[str, float] | None
    resolver: Resolver
    records: dict[str, dict[str, Any]]
    accounts: dict[int, dict[str, Any]]
    pairs: dict[tuple[str, str], dict[str, Any]]
    overrides: dict[str, list[dict[str, Any]]]
    promoted: set[str]


_MEMORY: _Memory | None = None
PROFILE_FORMAT = 8  # raise this when build_account stores something new, so existing databases are rebuilt once at start


def forget() -> None:
    """Make the next run a full one."""
    global _MEMORY
    _MEMORY = None


def _why_full(conn: db.Conn, url: str, records: dict[str, dict[str, Any]], config: dict[str, float] | None) -> str | None:
    """None when only the new records and decisions need work. Anything else is rebuilt from scratch, which is always right."""
    m = _MEMORY
    if m is None or m.url != url:
        return "first run since the app started"
    if db.get_meta(conn, "run_id") != m.run_id:
        return "another process updated the data"
    if m.config != config:
        return "matching settings changed"
    if m.resolver.engine != senzing_engine.engine_for(len(records)):
        return "a different matching engine is in use"
    if any(records.get(rid) != old for rid, old in m.records.items()):
        return "stored records were changed or deleted"
    return None


def run_pipeline(conn: db.Conn, full: bool = False) -> dict[str, Any]:
    """Match, build and store. New records and decisions touch only the customers they can affect; see ``Resolver``."""
    global _MEMORY
    from .config import get_settings
    with _LOCK:
        t0 = time.perf_counter()
        db.pipeline_lock(conn)
        url = get_settings().database_url
        records = load_records(conn)
        recs = {r["record_id"]: r for r in records}
        config = db.get_meta(conn, "er_config", None)
        described = dataset.describe(records, db.get_meta(conn, "price_list", None))
        moved = dataset.apply(described)
        reason = "asked for" if full else _why_full(conn, url, recs, config) or ("the data now runs to another day, or its products changed" if moved else None)
        old = _MEMORY if reason is None else None
        _MEMORY = None  # if anything below fails, the next run starts clean
        new = [r for r in records if not old or r["record_id"] not in old.records]
        if old:
            resolver = old.resolver
            try:
                area = resolver.update(new, load_decisions(conn))
            except senzing_engine.EngineDown:
                old, reason, new = None, "the matching engine was restarted", records
        if not old:
            resolver, area = senzing_engine.run(records, load_decisions(conn), config, "live")
        res = resolver.result()
        promoted = {r["anchor"] for r in conn.execute("SELECT anchor FROM promotions").fetchall()}
        overrides = dict(load_overrides(conn))
        keys = {r["anchor"]: r["account_id"] for r in conn.execute("SELECT anchor, account_id FROM account_keys").fetchall()}

        # customers whose records, corrections or status changed
        stale: set[int] = set()
        if old:
            touched = (promoted ^ old.promoted) | {a for a in {*overrides, *old.overrides} if overrides.get(a) != old.overrides.get(a)}
            stale = {aid for aid, a in old.accounts.items() if a["anchor"] in touched or not area.isdisjoint(a["record_ids"])}
            settled = {a["record_ids"][0] for aid, a in old.accounts.items() if aid not in stale}
            work = [c for c in res["clusters"] if c[0] not in settled]
        else:
            work = res["clusters"]

        clusters = []
        trust_order = {"CRM_MASTER": 0, "ERP_GST_INVOICE": 1, "SUPPORT_TICKET": 2, "WEB_RFQ": 3, "PUBLIC_EVIDENCE": 4}
        for c in work:
            members = [recs[r] for r in c]
            base = [m for m in members if not m["ingested"]] or members
            anchor = min(base, key=lambda m: (trust_order[m["source"]], m["seq"]))["record_id"]
            sources = {m["source"] for m in members}
            if sources & {"CRM_MASTER", "ERP_GST_INVOICE"}:
                kind = "account"
            elif sources == {"PUBLIC_EVIDENCE"}:
                kind = "account" if anchor in promoted else "prospect"
            else:
                kind = "unresolved"
            clusters.append({"anchor": anchor, "members": members, "kind": kind})

        provisional = []
        for cl in clusters:
            acc = build_account(0, cl["kind"], cl["anchor"], cl["members"], res["features"], cl["anchor"] in promoted)
            provisional.append((cl, acc))
        if not keys:
            order = sorted(provisional, key=lambda x: ({"account": 0, "prospect": 1, "unresolved": 2}[x[0]["kind"]],
                                                         -x[1]["lifetime_revenue"], x[1]["name"]))
        else:
            order = sorted(provisional, key=lambda x: x[0]["anchor"])
        edges_of: dict[int, list[dict[str, Any]]] = defaultdict(list)
        cluster_no = {m["record_id"]: i for i, c in enumerate(clusters) for m in c["members"]}
        for p in res["pairs"]:
            n = cluster_no.get(p["rec_a"])
            if n is not None and n == cluster_no.get(p["rec_b"]) and (p["band"] == "auto" or p["status"] == "approved"):
                edges_of[n].append(p)
        next_id = max(keys.values(), default=0) + 1
        anchors = {c["anchor"] for c in clusters}
        if keys:  # when a customer comes apart, the part with most of its records keeps the number, so links to it still work
            before = {r["record_id"]: int(r["account_id"]) for r in conn.execute("SELECT record_id, account_id FROM record_cluster").fetchall()}
            had = {c["anchor"]: Counter(before[m["record_id"]] for m in c["members"] if m["record_id"] in before) for c in clusters}
            for a in sorted(x for x in anchors if x in keys):
                n = keys[a]
                most = max((x for x in anchors if x not in keys), key=lambda x: (had[x][n], x), default=None)
                if most and had[most][n] > had[a][n]:
                    for anchor, aid in ((a, next_id), (most, n)):
                        keys[anchor] = aid
                        db.upsert(conn, "account_keys", {"anchor": anchor}, {"account_id": aid})
                    next_id += 1
        built: list[dict[str, Any]] = []
        for cl, acc in order:
            aid = keys.get(cl["anchor"])
            if aid is None:
                aid = next_id
                next_id += 1
                keys[cl["anchor"]] = aid
                db.upsert(conn, "account_keys", {"anchor": cl["anchor"]}, {"account_id": aid})
            # When two customers become one, keep the older number, so links to it still work.
            aid = min([aid, *(keys[m["record_id"]] for m in cl["members"] if m["record_id"] in keys and m["record_id"] not in anchors)])
            acc["account_id"] = aid
            apply_overrides(acc, overrides.get(cl["anchor"], []))
            acc["identity"] = confidence.identity(acc["record_ids"], edges_of.get(cluster_no[cl["anchor"]], []), bool(acc["pan"]))
            acc["pin_check"] = pins.check(acc["pin"], acc["state_code"], acc["city"])
            acc["pin_issues"] = [{"ev": f"EV-{r['seq']:04d}", **{k: v for k, v in chk.items() if k in ("pin", "status", "note")},
                                  "suggestion": next(({"pin": x["pin"], "why": x["why"], "confidence": x["confidence"]} for x in chk["suggestions"][:1]), None)}
                                 for r in cl["members"] if r.get("pin") for chk in [pins.check(r["pin"], r.get("state_code"), r.get("city"), {acc["pin"]: 2} if acc["pin"] else None)]
                                 if chk["status"] in ("unlisted", "conflict")]
            built.append(json.loads(json.dumps(acc, ensure_ascii=False)))  # exactly what a later read of the database gives
        by_id = {aid: a for aid, a in (old.accounts if old else {}).items() if aid not in stale} | {a["account_id"]: a for a in built}
        accounts = [by_id[k] for k in sorted(by_id)]

        labels = {r["record_id"]: r["entity_label"] for r in records if not r["ingested"]}
        gt = [(r["rec_a"], r["rec_b"], r["label"], r["case_type"])
              for r in conn.execute("SELECT rec_a, rec_b, label, case_type FROM ground_truth_pairs").fetchall()]
        metrics = evaluate(res["clusters"], labels, gt)
        pending = [p for p in res["pairs"] if p["band"] == "review" and p["status"] == "system"]
        account_of = {rid: a["account_id"] for a in accounts for rid in a["record_ids"]}
        pending = [p for p in pending if account_of[p["rec_a"]] != account_of[p["rec_b"]]]
        metrics.update({
            "auto_merged_pairs": sum(1 for p in res["pairs"] if p["band"] == "auto" and p["status"] == "system"),
            "pending_review_pairs": len(pending),  # always 0: every unclear pair is decided
            "self_decided_joined": sum(1 for p in res["pairs"] if p["band"] == "auto" and p["reasons"][-1]["signal"] == "DECIDED"),
            "self_decided_apart": len({frozenset((account_of[p["rec_a"]], account_of[p["rec_b"]])) for p in res["pairs"] if p["band"] == "apart"}),
            "manual_approved_pairs": sum(1 for p in res["pairs"] if p["status"] == "approved"),
            "manual_rejected_pairs": sum(1 for p in res["pairs"] if p["status"] == "rejected"),
            "flagged_invalid_gstins": len(res["invalid_gstins"]),
            "bridge_edges_pruned": sum(1 for p in res["pruned"] if p["reason"] == "BRIDGE_PRUNED"),
            "pan_conflict_splits": sum(1 for p in res["pruned"] if p["reason"] == "PAN_CONFLICT_SPLIT"),
            "raw_records": len(records), "clusters": len(res["clusters"]),
            "resolved_accounts": sum(1 for a in accounts if a["kind"] == "account"),
            "prospects": sum(1 for a in accounts if a["kind"] == "prospect"),
            "unresolved_fragments": sum(1 for a in accounts if a["kind"] == "unresolved"),
            "blocking": res["blocking"],
            "thresholds": {k: res["config"][k] for k in ("auto_merge", "review_min", "bridge_prune_below")},
            "er_config": res["config"],
            "engine": res["engine"], "engine_note": senzing_engine.why_not(len(records)),
            "conflict_pairs": sum(1 for p in res["pairs"] if p["band"] == "conflict" and p["status"] == "system"),
            "valid_gstins": sum(1 for f in res["features"].values() if f["gstin"]),
        })
        trust = 100 * (0.4 * metrics["pairwise_precision"] + 0.3 * metrics["pairwise_recall"] + 0.3 * metrics["cluster_purity"])
        trust -= 10 * metrics["over_merged_clusters"]
        metrics["resolution_trust_score"] = round(max(0.0, trust), 1)

        pair_rows = {(p["rec_a"], p["rec_b"]): p for p in res["pairs"]}
        if old:
            drop = [k for k, p in old.pairs.items() if pair_rows.get(k) != p]
            conn.executemany("DELETE FROM pair_scores WHERE rec_a = ? AND rec_b = ?", drop)
            pairs_out = [p for k, p in pair_rows.items() if old.pairs.get(k) != p]
            checks_out = [r["record_id"] for r in new]
            gone = [(aid,) for aid in stale | {a["account_id"] for a in built}]
            conn.executemany("DELETE FROM accounts WHERE account_id = ?", gone)
            conn.executemany("DELETE FROM accounts_fts WHERE account_id = ?", gone)
            conn.executemany("DELETE FROM record_cluster WHERE record_id = ?", [(rid,) for a in built for rid in a["record_ids"]])
        else:
            pairs_out, checks_out = res["pairs"], list(recs)
            for t in ("pair_scores", "gstin_checks", "accounts", "record_cluster", "accounts_fts"):
                conn.execute(f"DELETE FROM {t}")  # noqa: S608 - fixed table names
        conn.executemany("INSERT INTO pair_scores(rec_a, rec_b, score, band, reasons, status) VALUES (?,?,?,?,?,?)",
                         [(p["rec_a"], p["rec_b"], p["score"], p["band"], json.dumps(p["reasons"]), p["status"]) for p in pairs_out])
        reports = {rid: res["features"][rid]["gstin_report"] for rid in checks_out if res["features"][rid]["gstin_report"]}
        conn.executemany("INSERT INTO gstin_checks(record_id, gstin, valid, report) VALUES (?,?,?,?)",
                         [(rid, g["gstin"], int(g["valid"]), json.dumps(g)) for rid, g in reports.items()])
        conn.executemany("INSERT INTO accounts(account_id, kind, name, region, state_code, lifetime_revenue, data) VALUES (?,?,?,?,?,?,?)",
                         [(a["account_id"], a["kind"], a["name"], a["region"], a.get("state_code"), a["lifetime_revenue"],
                           json.dumps(a, ensure_ascii=False)) for a in built])
        conn.executemany("INSERT INTO record_cluster(record_id, account_id) VALUES (?,?)",
                         [(rid, a["account_id"]) for a in built for rid in a["record_ids"]])
        conn.executemany(
            "INSERT INTO accounts_fts(account_id, name, location, vertical, products, signals, body) VALUES (?,?,?,?,?,?,?)",
            [(a["account_id"], f"{a['name']} {a.get('legal_name') or ''}",
              " ".join(filter(None, [a.get("city"), a.get("area"), a.get("state_name"), a.get("pin"), a.get("region")]
                              + [f"{b['state_name']} {b.get('city') or ''}" for b in a["gstin_branches"]])),
              a["vertical"],
              " ".join(f"{s['sku']} {s['name']}" for s in a["skus"]) + " " + " ".join(c["category"] for c in a["categories"])
              + " " + " ".join(f"{i['sku']} {i['name']}" for r in a["rfqs"] for i in r["items"]),
              " ".join(f"{p['kind']} {p['title']}" for p in a["public_signals"]) + " " + " ".join(t["subject"] or "" for t in a["tickets"]),
              " ".join([a.get("pan") or "", a.get("domain") or ""] + [b["gstin"] for b in a["gstin_branches"]]
                       + [c["name"] for c in a["contacts"]]))
             for a in built])
        db.set_meta(conn, "metrics", metrics)
        db.set_meta(conn, "dataset", described)
        db.set_meta(conn, "pruned", res["pruned"])
        db.set_meta(conn, "invalid_gstins", res["invalid_gstins"])
        db.set_meta(conn, "last_run", datetime.now().isoformat(timespec="seconds"))
        version = int(db.get_meta(conn, "version", 0)) + 1
        run_id = uuid.uuid4().hex
        db.set_meta(conn, "version", version)
        db.set_meta(conn, "run_id", run_id)
        db.set_meta(conn, "profile_format", PROFILE_FORMAT)
        before = _CACHE.get(version - 1) if old else None
        state = _next_state(conn, version, before, recs, by_id, account_of, metrics, res, stale, built) if before else None
        db.set_meta(conn, "last_update", {
            "mode": "incremental" if old else "full", "reason": reason, "new_records": len(new) if old else 0,
            "records_regrouped": len(area), "records_total": len(records), "customers_rebuilt": len(built), "customers_total": len(accounts),
            "ms": round((time.perf_counter() - t0) * 1000), "at": datetime.now().isoformat(timespec="seconds")})
        conn.commit()
        _CACHE.clear()
        if state:
            _CACHE[version] = state
        _MEMORY = _Memory(url, run_id, config, resolver, recs, by_id, pair_rows, overrides, promoted)
        return metrics


def _next_state(conn: db.Conn, version: int, before: "State", recs: dict[str, dict[str, Any]], by_id: dict[int, dict[str, Any]], account_of: dict[str, int],
                metrics: dict[str, Any], res: dict[str, Any], stale: set[int], built: list[dict[str, Any]]) -> "State":
    """The next view of the data, with only the affected customers replaced in the graph."""
    accounts = {k: by_id[k] for k in sorted(by_id)}
    st = State(version, recs, accounts, account_of, json.loads(json.dumps(metrics)), sorted(res["pairs"], key=lambda p: -p["score"]),
               list(res["pruned"]), list(res["invalid_gstins"]))
    st.ev_index = {f"EV-{r['seq']:04d}": rid for rid, r in recs.items()}
    st.sessions = web_sessions.attribute(web_sessions.load(conn), list(accounts.values()), recs)
    was, now = visits_by_account(before.sessions), visits_by_account(st.sessions)
    ids = {a["account_id"] for a in built} | {aid for aid in {*was, *now} if was.get(aid) != now.get(aid) and aid in accounts}
    st._graph = before.graph.patched(stale, [accounts[i] for i in sorted(ids)], now)
    return st


# ----------------------------------------------------------------------------- cached state
@dataclass
class State:
    version: int
    records: dict[str, dict[str, Any]]
    accounts: dict[int, dict[str, Any]]
    account_of: dict[str, int]
    metrics: dict[str, Any]
    pairs: list[dict[str, Any]]
    pruned: list[dict[str, Any]]
    invalid_gstins: list[dict[str, Any]]
    ev_index: dict[str, str] = field(default_factory=dict)
    sessions: list[dict[str, Any]] = field(default_factory=list)  # website visits, already attributed (or honestly not)
    _graph: KnowledgeGraph | None = field(default=None, repr=False)
    _scoped: dict[frozenset[int], "State"] = field(default_factory=dict, repr=False)

    @property
    def graph(self) -> KnowledgeGraph:
        """The one connected model behind briefs, territory queries, lead discovery and next-need signals."""
        if self._graph is None:
            self._graph = KnowledgeGraph.build(self.accounts.values(), self.sessions)
        return self._graph

    def visits(self, account_id: int) -> list[dict[str, Any]]:
        return [s for s in self.sessions if s["account_id"] == account_id]

    def active_accounts(self) -> list[dict[str, Any]]:
        return [a for a in self.accounts.values() if a["kind"] == "account"]

    def scoped(self, visible) -> "State":
        """A view of this state restricted to the accounts ``visible(acc)`` allows (territory RBAC)."""
        accs = {aid: a for aid, a in self.accounts.items() if visible(a)}
        if len(accs) == len(self.accounts):
            return self
        key = frozenset(accs)
        if key in self._scoped:
            return self._scoped[key]
        rec_ids = {r for a in accs.values() for r in a["record_ids"]}
        st = State(self.version, {k: v for k, v in self.records.items() if k in rec_ids}, accs,
                   {k: v for k, v in self.account_of.items() if v in accs}, self.metrics,
                   [p for p in self.pairs if p["rec_a"] in rec_ids and p["rec_b"] in rec_ids], [],
                   [i for i in self.invalid_gstins if i["record_id"] in rec_ids])
        st.ev_index = {k: v for k, v in self.ev_index.items() if v in rec_ids}
        st.sessions = [s for s in self.sessions if s["account_id"] in accs]
        self._scoped[key] = st
        return st


_CACHE: dict[int, State] = {}


def get_state(conn: db.Conn) -> State:
    with _LOCK:
        version = int(db.get_meta(conn, "version", 0))
        if version in _CACHE:
            return _CACHE[version]
        if (d := db.get_meta(conn, "dataset", None)):
            dataset.apply(d)
        records = {r["record_id"]: r for r in load_records(conn)}
        accounts = {int(r["account_id"]): json.loads(r["data"]) for r in conn.execute("SELECT account_id, data FROM accounts")}
        account_of = {r["record_id"]: int(r["account_id"]) for r in conn.execute("SELECT record_id, account_id FROM record_cluster")}
        pairs = [{"rec_a": r["rec_a"], "rec_b": r["rec_b"], "score": r["score"], "band": r["band"],
                  "reasons": json.loads(r["reasons"]), "status": r["status"]}
                 for r in conn.execute("SELECT * FROM pair_scores ORDER BY score DESC")]
        st = State(version, records, accounts, account_of, db.get_meta(conn, "metrics", {}),
                   pairs, db.get_meta(conn, "pruned", []), db.get_meta(conn, "invalid_gstins", []))
        st.ev_index = {f"EV-{r['seq']:04d}": rid for rid, r in records.items()}
        st.sessions = web_sessions.attribute(web_sessions.load(conn), list(accounts.values()), records)
        _CACHE.clear()
        _CACHE[version] = st
        return st


RESET_TABLES = (
    "record_cluster", "import_rows", "sync_runs", "webhook_events", "news_items", "raw_records", "import_batches",
    "ground_truth_pairs", "gstin_checks", "pair_scores", "review_decisions", "account_assignments", "field_overrides",
    "signal_feedback", "account_keys", "accounts", "promotions", "meta", "accounts_fts", "web_sessions", "quotes",
    "privacy_suppressions",
)
SOURCES = ("CRM_MASTER", "ERP_GST_INVOICE", "SUPPORT_TICKET", "WEB_RFQ", "PUBLIC_EVIDENCE")


def bootstrap(conn: db.Conn, force: bool = False, seed: bool | None = None) -> dict[str, Any]:
    """Apply migrations; seed the synthetic demo dataset into an empty DB (demo mode) or on reset."""
    from .config import get_settings
    with _LOCK:
        db.init_schema(conn)
        seed = get_settings().demo_mode if seed is None else seed
        has = conn.execute("SELECT COUNT(*) AS n FROM raw_records").fetchone()["n"]
        if force:
            for t in RESET_TABLES:
                conn.execute(f"DELETE FROM {t}")  # noqa: S608 - fixed table names
            conn.commit()
            _CACHE.clear()
            forget()
        if force or (not has and seed and not db.get_meta(conn, "seeded_once", False)):
            seed_database(conn)
            db.set_meta(conn, "seeded_once", True)
            conn.commit()
            return run_pipeline(conn)
        if db.get_meta(conn, "version") is None or db.get_meta(conn, "profile_format") != PROFILE_FORMAT or db.get_meta(conn, "metrics", {}).get("engine") != senzing_engine.engine_for(has):
            return run_pipeline(conn, full=True)  # new, or written by an older SUTRA: profiles are derived, so rebuild them. Also when the engine changed
        return db.get_meta(conn, "metrics", {})


def ingest_records(conn: db.Conn, items: list[dict[str, Any]], origin: str = "manual",
                   batch_id: int | None = None, commit: bool = True) -> list[dict[str, Any]]:
    """Append raw records. Each item may carry ``_external_id``, ``_raw`` (untouched source row)
    and ``_transformations`` (normalisation log) for lineage. Nothing is ever overwritten."""
    from .privacy import filter_incoming
    with _LOCK:
        items = filter_incoming(conn, items)
        seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM raw_records").fetchone()["m"])
        now = datetime.now().isoformat(timespec="seconds")
        out: list[dict[str, Any]] = []
        rows: list[tuple] = []
        for it in items:
            seq += 1
            rid = f"SRC-{seq:04d}"
            src = (it.get("source") or "WEB_RFQ").upper()
            if src not in SOURCES:
                src = "WEB_RFQ"
            payload = it.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    payload = {"note": payload}
            if src == "ERP_GST_INVOICE" and "amount" not in payload and payload.get("lines"):
                payload["amount"] = sum(float(l.get("amount", 0)) for l in payload["lines"])
            gstin = (it.get("gstin") or "").strip().upper().replace(" ", "") or None
            rows.append((rid, seq, src, None, it.get("name"), gstin, it.get("email"), it.get("phone"), it.get("city"), it.get("area"),
                         it.get("state_code") or (gstin[:2] if gstin else None), it.get("pin"), it.get("contact_name"),
                         it.get("contact_title"), it.get("vertical"), it.get("website"),
                         it.get("event_date") or today().isoformat(), json.dumps(payload, ensure_ascii=False),
                         it.get("_origin") or origin, it.get("_external_id"), batch_id, now,
                         json.dumps(it.get("_raw"), ensure_ascii=False, default=str) if it.get("_raw") is not None else None,
                         json.dumps(it.get("_transformations") or [], ensure_ascii=False)))
            out.append({"record_id": rid, "ev": f"EV-{seq:04d}", "source": src, "name": it.get("name"),
                        "gstin_check": validate_gstin(gstin) if gstin else None})
        conn.executemany(
            """INSERT INTO raw_records(record_id, seq, source, entity_label, name, gstin, email, phone, city, area, state_code,
                   pin, contact_name, contact_title, vertical, website, event_date, payload, ingested, origin, external_id,
                   batch_id, ingested_at, raw_values, transformations)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?)""", rows)
        if commit:
            conn.commit()
        return out
