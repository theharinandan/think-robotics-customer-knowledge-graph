"""Customer intelligence API: dashboard, search, the four sales workflows, knowledge graph,
evidence/provenance, resolution governance and golden-record corrections.

Every endpoint is authenticated. Sales representatives only see accounts in their territories
or explicitly assigned to them (``scoped_state``); other roles see everything their permissions allow.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .. import audit, dataset
from .. import database as db
from .. import graph_engine, opportunities, workflows
from ..config import get_settings
from ..gstin_utils import HONESTY_BADGE, validate_gstin
from ..pipeline import EDITABLE_FIELDS, State, get_state, run_pipeline
from ..security import User, account_visible, client_ip, get_conn, iso, mask_pii, require

router = APIRouter(prefix="/api", tags=["intelligence"])


# ============================================================================ helpers
def scoped_state(conn: db.Conn, user: User) -> State:
    st = get_state(conn)
    return st.scoped(lambda a: account_visible(user, a)) if user.territory_scoped else st


def out(user: User, payload: Any) -> Any:
    return mask_pii(payload) if user.masks_pii else payload


def _feedback(conn: db.Conn) -> dict[tuple[int, str], dict[str, Any]]:
    """Latest feedback per (account, rule)."""
    latest: dict[tuple[int, str], dict[str, Any]] = {}
    for r in conn.execute("SELECT f.*, u.email AS user_email FROM signal_feedback f LEFT JOIN users u ON u.id = f.user_id "
                          "ORDER BY f.id").fetchall():
        latest[(int(r["account_id"]), r["rule"])] = dict(r)
    return latest


def _decorate_signals(conn: db.Conn, sigs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    fb = _feedback(conn)
    for s in sigs:
        f = fb.get((s["account_id"], s["rule"]))
        s["feedback"] = ({"status": f["status"], "note": f["note"], "at": f["created_at"], "by": f["user_email"],
                          "outcome_value": f["outcome_value"]} if f else None)
        s["inference"] = "Rule-based inference from the cited evidence. Not a guaranteed prediction."
    return sigs


# ============================================================================ models
class TerritoryRequest(BaseModel):
    query: str = Field(default="", max_length=500)
    facets: Optional[list[dict[str, Any]]] = Field(default=None, max_length=40)


class PairRequest(BaseModel):
    rec_a: str = Field(max_length=16)
    rec_b: str = Field(max_length=16)
    note: Optional[str] = Field(default=None, max_length=1000)


class SplitRequest(BaseModel):
    record_id: str = Field(max_length=16)
    note: Optional[str] = Field(default=None, max_length=1000)


class MergeAccountsRequest(BaseModel):
    account_a: int
    account_b: int
    reason: str = Field(min_length=3, max_length=1000)


class RevokeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class GstinRequest(BaseModel):
    gstin: str = Field(max_length=32)


class OverrideRequest(BaseModel):
    field: str
    value: Optional[str] = Field(default=None, max_length=500)
    reason: str = Field(min_length=3, max_length=1000)


class FeedbackRequest(BaseModel):
    account_id: int
    rule: str = Field(max_length=64)
    status: str = Field(pattern=r"^(accepted|dismissed|won|lost|reopened)$")
    note: Optional[str] = Field(default=None, max_length=1000)
    outcome_value: Optional[float] = Field(default=None, ge=0, le=1e12)


# ============================================================================ core
@router.get("/health")
def health(conn: db.Conn = Depends(get_conn)):
    """Unauthenticated liveness probe: no customer data."""
    conn.execute("SELECT 1")
    return {"status": "ok", "time": datetime.now().isoformat(timespec="seconds"), "badge": HONESTY_BADGE}


@router.get("/status")
def status(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    origins = {r["origin"]: r["n"] for r in conn.execute(
        "SELECT origin, COUNT(*) AS n FROM raw_records GROUP BY origin").fetchall()}
    return {"status": "ok", "version": st.version, "raw_records": len(st.records), "accounts": len(st.active_accounts()),
            "over_merged_clusters": st.metrics.get("over_merged_clusters"), "badge": HONESTY_BADGE,
            "data_origins": origins, "synthetic_only": set(origins) <= {"synthetic"}, "demo": get_settings().demo_mode, "as_of": dataset.today().isoformat(),
            "last_update": db.get_meta(conn, "last_update"), "database": conn.dialect, "time": datetime.now().isoformat(timespec="seconds")}


@router.get("/dashboard")
def dashboard(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    res = workflows.dashboard(conn, st)
    _decorate_signals(conn, res["priority_signals"])
    res["ingestion"] = {
        "batches": [dict(r) for r in conn.execute(
            "SELECT id, source, channel, filename, status, accepted, rejected, created_at FROM import_batches "
            "ORDER BY id DESC LIMIT 6").fetchall()],
        "webhook_failures": conn.execute("SELECT COUNT(*) AS n FROM webhook_events WHERE status = 'failed'").fetchone()["n"],
        "origins": {r["origin"]: r["n"] for r in conn.execute(
            "SELECT origin, COUNT(*) AS n FROM raw_records GROUP BY origin").fetchall()},
    }
    res["data_quality"] = {
        "invalid_gstins": len(st.invalid_gstins), "self_decided": st.metrics.get("self_decided_joined", 0) + st.metrics.get("self_decided_apart", 0),
        "unresolved_fragments": st.metrics.get("unresolved_fragments", 0),
        "conflicting_fields": sum(1 for a in st.active_accounts() for v in a["lineage"].values() if v.get("conflict")),
    }
    return out(user, res)


@router.get("/accounts")
def accounts(kind: Optional[str] = None, q: Optional[str] = Query(default=None, max_length=200),
             region: Optional[str] = None, sort: str = "revenue", page: int = Query(1, ge=1),
             page_size: int = Query(100, ge=1, le=500), user: User = Depends(require("accounts:view")),
             conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    ids = set(db.fts_search(conn, q, limit=2000)) if q else None
    rows = []
    for a in st.accounts.values():
        if kind and a["kind"] != kind:
            continue
        if region and a["region"] != region:
            continue
        if ids is not None and a["account_id"] not in ids:
            continue
        rows.append({k: a[k] for k in ("account_id", "kind", "name", "vertical", "region", "city", "area", "pin", "lifetime_revenue",
                                       "health", "open_critical", "open_high", "last_order_date", "state_code")}
                    | {"branches": len(a["gstin_branches"])})
    key = {"revenue": lambda r: -r["lifetime_revenue"], "name": lambda r: r["name"].lower(),
           "health": lambda r: r["health"], "id": lambda r: r["account_id"]}.get(sort, lambda r: -r["lifetime_revenue"])
    rows.sort(key=key)
    total = len(rows)
    start = (page - 1) * page_size
    return {"accounts": rows[start:start + page_size], "total": total, "page": page, "page_size": page_size}


@router.get("/search")
def search(q: str = Query(default="", max_length=200), user: User = Depends(require("accounts:view")),
           conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    ql = q.strip()
    hits: list[dict[str, Any]] = []
    up = ql.upper()
    if up.startswith(("EV-", "SRC-")):
        rid = st.ev_index.get(up) if up.startswith("EV-") else (up if up in st.records else None)
        if rid:
            hits.append({"type": "evidence", "id": up, "label": f"{up} · {st.records[rid]['source']}", "account_id": st.account_of.get(rid)})
    if len(up) == 15:
        for a in st.accounts.values():
            if any(b["gstin"] == up for b in a["gstin_branches"]):
                hits.append({"type": "account", "id": a["account_id"], "label": a["name"], "sub": f"GSTIN {up}", "kind": a["kind"]})
    ids = db.fts_search(conn, ql, limit=40) if ql else []
    for aid in ids:
        a = st.accounts.get(aid)
        if a and a["kind"] != "unresolved":
            hits.append({"type": "account", "id": aid, "label": a["name"], "sub": f"{a['vertical']} · {a['region']}", "kind": a["kind"]})
    return {"query": q, "fts_query": db.sanitize_fts_query(ql), "hits": hits[:12]}


# ============================================================================ workflow 1: account briefs
def _brief_or_404(st: State, account_id: int, enhance: bool = False) -> dict[str, Any]:
    res = workflows.account_brief(st, account_id, enhance)
    if not res:
        raise HTTPException(404, f"Account {account_id} not found or outside your territory")
    return res


@router.get("/briefs/{account_id}")
def brief(account_id: int, enhance: bool = False, user: User = Depends(require("accounts:view")),
          conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    res = _brief_or_404(st, account_id, enhance)
    _decorate_signals(conn, res["signals"])
    acc = st.accounts[account_id]
    res["data_origin"] = sorted({st.records[r].get("origin") or "synthetic" for r in acc["record_ids"]})
    res["overrides"] = [dict(r) for r in conn.execute(
        "SELECT o.id, o.field, o.value, o.previous_value, o.reason, o.created_at, o.revoked_at, u.email AS user_email "
        "FROM field_overrides o LEFT JOIN users u ON u.id = o.user_id WHERE o.anchor = ? ORDER BY o.id DESC",
        (acc["anchor"],)).fetchall()]
    res["assigned_to"] = [dict(r) for r in conn.execute(
        "SELECT u.id, u.name, u.email FROM account_assignments a JOIN users u ON u.id = a.user_id WHERE a.account_id = ?",
        (account_id,)).fetchall()]
    res["monthly_spend"] = _monthly(acc)
    res["yearly_spend"] = _yearly(acc)
    return out(user, res)


def _monthly(acc: dict[str, Any]) -> list[dict[str, Any]]:
    m: dict[str, float] = {}
    for i in acc["invoices"]:
        k = (i["date"] or "")[:7]
        m[k] = m.get(k, 0.0) + i["amount"]
    return [{"month": k, "amount": round(v, 2)} for k, v in sorted(m.items()) if k]


def _yearly(acc: dict[str, Any]) -> list[dict[str, Any]]:
    y: dict[str, float] = {}
    for i in acc["invoices"]:
        k = (i["date"] or "")[:4]
        y[k] = y.get(k, 0.0) + i["amount"]
    return [{"year": k, "amount": round(v, 2)} for k, v in sorted(y.items()) if k]


@router.get("/briefs/{account_id}/bundle")
def brief_bundle(account_id: int, request: Request, user: User = Depends(require("accounts:view", "data:export")),
                 conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    res = _brief_or_404(st, account_id)
    ev = {}
    for e in res["evidence_ids"]:
        rid = st.ev_index.get(e) or (e if e in st.records else None)
        if rid:
            ev[e] = st.records[rid]
    bundle = {"generated_at": datetime.now().isoformat(timespec="seconds"), "generated_by": user.email, "badge": HONESTY_BADGE,
              "account": res["account"], "gstin_branches": res["gstin_branches"], "meeting_prep": res["meeting_prep"],
              "signals": res["signals"], "lineage": res["lineage"], "evidence": ev}
    audit.record(conn, "export.brief_bundle", user, entity_type="account", entity_id=account_id, ip=client_ip(request))
    return JSONResponse(out(user, bundle), headers={"Content-Disposition": f'attachment; filename="account-{account_id}-evidence.json"'})


# ---------------------------------------------------------------------------- golden record corrections
@router.post("/accounts/{account_id}/overrides")
def add_override(account_id: int, req: OverrideRequest, request: Request, user: User = Depends(require("accounts:edit")),
                 conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    acc = st.accounts.get(account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    if req.field not in EDITABLE_FIELDS:
        raise HTTPException(400, f"Field must be one of {sorted(EDITABLE_FIELDS)}")
    value = (req.value or "").strip() or None
    if req.field == "state_code" and value and not (len(value) == 2 and value.isdigit()):
        raise HTTPException(400, "State code must be the 2-digit GST state code")
    if req.field == "pin" and value and not (len(value) == 6 and value.isdigit()):
        raise HTTPException(400, "PIN must be 6 digits")
    prev = acc.get(req.field)
    prior = acc["lineage"].get(EDITABLE_FIELDS[req.field]) or {}
    conn.execute("UPDATE field_overrides SET revoked_at = ? WHERE anchor = ? AND field = ? AND revoked_at IS NULL",
                 (iso(), acc["anchor"], req.field))
    conn.execute("INSERT INTO field_overrides(anchor, field, value, previous_value, previous_source, reason, user_id, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (acc["anchor"], req.field, value, None if prev is None else str(prev),
                                              prior.get("winning_source"), req.reason, user.id, iso()))
    audit.record(conn, "golden.field_corrected", user, entity_type="account", entity_id=account_id,
                 before={req.field: prev, "source": prior.get("winning_source"), "record": prior.get("source_record_id")},
                 after={req.field: value}, reason=req.reason, related=acc["record_ids"][:20], ip=client_ip(request), commit=False)
    conn.commit()
    run_pipeline(conn)
    return {"ok": True, "account_id": account_id, "field": req.field, "value": value, "previous_value": prev}


@router.delete("/accounts/{account_id}/overrides/{override_id}")
def revoke_override(account_id: int, override_id: int, req: RevokeRequest, request: Request,
                    user: User = Depends(require("accounts:edit")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    acc = st.accounts.get(account_id)
    row = conn.execute("SELECT * FROM field_overrides WHERE id = ?", (override_id,)).fetchone()
    if not acc or not row or row["anchor"] != acc["anchor"] or row["revoked_at"]:
        raise HTTPException(404, "Active correction not found")
    conn.execute("UPDATE field_overrides SET revoked_at = ? WHERE id = ?", (iso(), override_id))
    audit.record(conn, "golden.correction_revoked", user, entity_type="account", entity_id=account_id,
                 before=dict(row), reason=req.reason, ip=client_ip(request), commit=False)
    conn.commit()
    run_pipeline(conn)
    return {"ok": True}


# ============================================================================ workflow 2: territory
@router.get("/territory/summary")
def territory_summary(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return workflows.territory_summary(conn, scoped_state(conn, user))


@router.post("/territory/query")
def territory_query(req: TerritoryRequest, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, workflows.territory_query(conn, scoped_state(conn, user), req.query, req.facets))


@router.post("/territory/export")
def territory_export(req: TerritoryRequest, request: Request, user: User = Depends(require("accounts:view", "data:export")),
                     conn: db.Conn = Depends(get_conn)):
    res = workflows.territory_query(conn, scoped_state(conn, user), req.query, req.facets)
    buf = io.StringIO()
    cols = ["account_id", "name", "region", "city", "area", "pin", "state_code", "vertical", "revenue", "last_order",
            "health", "open_tickets", "signals", "branches", "top_categories", "open_pipeline", "evidence"]
    w = csv.writer(buf)
    w.writerow(cols)
    for r in res["rows"]:
        w.writerow([_csv_safe(";".join(r[c]) if isinstance(r[c], list) else r[c]) for c in cols])
    audit.record(conn, "export.territory_csv", user, entity_type="territory_query", entity_id=None,
                 after={"query": req.query, "rows": len(res["rows"])}, ip=client_ip(request))
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="sutra-territory.csv"'})


def _csv_safe(v: Any) -> Any:
    """Neutralise spreadsheet formula injection in exported cells."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


@router.get("/territory/parse")
def territory_parse(q: str = Query(default="", max_length=500), user: User = Depends(require("accounts:view"))):
    facets, text = workflows.parse_territory_query(q)
    return {"facets": facets, "text": text, "fts_query": db.sanitize_fts_query(text)}


# ============================================================================ workflow 3: leads
@router.get("/leads/discover")
def leads(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    res = workflows.discover_leads(scoped_state(conn, user))
    for l in res["prospects"]:
        l["fact_status"] = "From news or a list, not checked by us. The score is our estimate."
        l["message"] = opportunities.lead_message(l)
    for l in res["whitespace"]:
        l["fact_status"] = "What they bought comes from invoices. That they may need this is our estimate."
        l["message"] = opportunities.lead_message(l)
    return out(user, res)


@router.post("/leads/{lead_id}/promote")
def promote(lead_id: str, request: Request, user: User = Depends(require("accounts:edit")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    lead = workflows.find_lead(st, lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if not lead["promotable"]:
        raise HTTPException(400, "Only new companies can be added as customers")
    acc = st.accounts[lead["account_id"]]
    db.upsert(conn, "promotions", {"anchor": acc["anchor"]}, {"promoted_at": iso(), "user_id": user.id})
    audit.record(conn, "lead.promoted", user, entity_type="account", entity_id=lead["account_id"],
                 after={"lead_id": lead_id, "score": lead["score"]}, ip=client_ip(request), commit=False)
    conn.commit()
    metrics = run_pipeline(conn)
    st2 = get_state(conn)
    return {"promoted": True, "account_id": lead["account_id"], "name": st2.accounts[lead["account_id"]]["name"],
            "kind": st2.accounts[lead["account_id"]]["kind"], "metrics": metrics}


@router.get("/leads/{lead_id}/outreach")
def outreach(lead_id: str, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    res = workflows.outreach_brief(scoped_state(conn, user), lead_id)
    if not res:
        raise HTTPException(404, "Lead not found")
    return res


# ============================================================================ workflow 4: next-need signals
@router.get("/signals/next-need")
def signals(include_dismissed: bool = False, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    res = workflows.next_need_signals(scoped_state(conn, user))
    _decorate_signals(conn, res["signals"])
    if not include_dismissed:
        res["signals"] = [s for s in res["signals"] if not (s["feedback"] and s["feedback"]["status"] in ("dismissed", "lost"))]
    fb = conn.execute("SELECT status, COUNT(*) AS n, COALESCE(SUM(outcome_value), 0) AS v FROM signal_feedback GROUP BY status").fetchall()
    res["outcomes"] = {r["status"]: {"count": r["n"], "value": round(float(r["v"]), 2)} for r in fb}
    return out(user, res)


@router.post("/signals/feedback")
def signal_feedback(req: FeedbackRequest, request: Request, user: User = Depends(require("signals:act")),
                    conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    acc = st.accounts.get(req.account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    sig = next((s for s in workflows.account_signals(acc, st.graph) if s["rule"] == req.rule), None)
    if not sig and req.status in ("accepted", "dismissed"):
        raise HTTPException(404, "No such signal is currently active for this account")
    evidence = (sig or {}).get("trigger_evidence", [])
    conn.execute("INSERT INTO signal_feedback(account_id, rule, status, note, outcome_value, evidence, user_id, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (req.account_id, req.rule, req.status, req.note, req.outcome_value,
                                              json.dumps(evidence), user.id, iso()))
    audit.record(conn, f"signal.{req.status}", user, entity_type="account", entity_id=req.account_id,
                 after={"rule": req.rule, "outcome_value": req.outcome_value}, reason=req.note, related=evidence,
                 ip=client_ip(request), commit=False)
    conn.commit()
    return {"ok": True}


# ============================================================================ graph
@router.get("/graph/overview")
def graph_overview(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, graph_engine.overview(scoped_state(conn, user)))


@router.get("/graph/ego/{account_id}")
def graph_ego(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    res = graph_engine.ego_graph(scoped_state(conn, user), account_id)
    if not res:
        raise HTTPException(404, "Account not in graph")
    return out(user, res)


@router.get("/graph/customer/{account_id}")
def graph_customer(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """One customer as a few branches: the phone-sized view of the graph."""
    res = graph_engine.customer_map(scoped_state(conn, user), account_id)
    if not res:
        raise HTTPException(404, "Account not in graph")
    return out(user, res)


@router.get("/graph/territory")
def graph_territory(region: Optional[str] = Query(default=None, max_length=64), user: User = Depends(require("accounts:view")),
                    conn: db.Conn = Depends(get_conn)):
    return out(user, graph_engine.territory_graph(scoped_state(conn, user), region))


# ============================================================================ evidence & provenance
def _record_title(r: dict[str, Any]) -> str:
    p = r["payload"]
    return {
        "ERP_GST_INVOICE": f"Invoice {p.get('invoice_no')} · {workflows.inr(p.get('amount', 0) or 0)}",
        "SUPPORT_TICKET": f"{p.get('ticket_no')} · {p.get('severity')} · {p.get('subject')}",
        "WEB_RFQ": f"{p.get('rfq_no')} · {p.get('status')}",
        "PUBLIC_EVIDENCE": f"{p.get('kind')}: {p.get('title')}",
        "CRM_MASTER": f"CRM account record · {r.get('name')}",
    }.get(r["source"], r["record_id"])


ORIGIN_LABEL = {
    "synthetic": "Synthetic demo data (not a real business fact)",
    "imported": "Imported from an uploaded file",
    "webhook": "Received by webhook from a source system",
    "connector": "Pulled by an API connector",
    "news": "Public news item: unverified third-party report",
    "manual": "Entered manually / sandbox",
}


@router.get("/evidence/{evidence_id}")
def evidence(evidence_id: str, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    eid = evidence_id.upper()[:16]
    rid = st.ev_index.get(eid) if eid.startswith("EV-") else (eid if eid in st.records else None)
    if not rid:
        raise HTTPException(404, f"Evidence {evidence_id} not found")
    r = st.records[rid]
    aid = st.account_of.get(rid)
    acc = st.accounts.get(aid) if aid else None
    links = [dict(p) for p in st.pairs if rid in (p["rec_a"], p["rec_b"])][:8]
    for p in links:
        other = p["rec_b"] if p["rec_a"] == rid else p["rec_a"]
        p.update({"other": other, "other_source": st.records[other]["source"], "other_name": st.records[other].get("name")})
    won = [v for v in (acc["lineage"].values() if acc else []) if v["source_record_id"] == rid]
    gst = validate_gstin(r["gstin"]) if r.get("gstin") else None
    origin = r.get("origin") or "synthetic"
    quality = []
    if gst and not gst["valid"]:
        quality.append({"level": "error", "text": "GSTIN quarantined: " + "; ".join(gst["errors"])})
    if not r.get("name"):
        quality.append({"level": "warning", "text": "Missing company name"})
    if acc and acc["kind"] == "unresolved":
        quality.append({"level": "warning", "text": "Not linked to a CRM/ERP account yet"})
    batch = None
    if r.get("batch_id"):
        b = conn.execute("SELECT id, source, channel, filename, status, created_at FROM import_batches WHERE id = ?",
                         (r["batch_id"],)).fetchone()
        batch = dict(b) if b else None
    raw_values = json.loads(r["raw_values"]) if r.get("raw_values") else None
    transformations = json.loads(r["transformations"]) if r.get("transformations") else []
    normalized = {k: r.get(k) for k in ("name", "gstin", "email", "phone", "city", "area", "state_code", "pin", "website",
                                        "contact_name", "contact_title", "vertical", "event_date")}
    res = {"id": eid, "record_id": rid, "ev": f"EV-{r['seq']:04d}", "source": r["source"], "title": _record_title(r),
           "record": {k: v for k, v in r.items() if k not in ("raw_values", "transformations")},
           "account": {"account_id": acc["account_id"], "name": acc["name"], "kind": acc["kind"]} if acc else None,
           "gstin_check": gst, "resolution_links": links, "survivorship_wins": won, "badge": HONESTY_BADGE,
           "origin": origin, "origin_label": ORIGIN_LABEL.get(origin, origin), "external_id": r.get("external_id"),
           "ingested_at": r.get("ingested_at"), "batch": batch, "raw_values": raw_values, "normalized": normalized,
           "transformations": transformations, "data_quality": quality or [{"level": "ok", "text": "No quality issues detected"}]}
    return out(user, res)


# ============================================================================ resolution governance
def _metrics_payload(st: State) -> dict[str, Any]:
    return {**st.metrics, "pruned_edges": st.pruned}


@router.get("/resolution/metrics")
def resolution_metrics(user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    m = _metrics_payload(get_state(conn))
    m["evaluation_note"] = ("Precision/recall are measured only on records with ground-truth labels "
                            f"({m.get('labeled_records', 0)} labelled records, all synthetic). They are not a claim about "
                            "accuracy on real customer data; label real reviewer decisions to measure that.")
    return m


def _rec_summary(st: State, rid: str) -> dict[str, Any]:
    r = st.records[rid]
    aid = st.account_of.get(rid)
    return {"record_id": rid, "ev": f"EV-{r['seq']:04d}", "source": r["source"], "name": r.get("name"), "gstin": r.get("gstin"),
            "email": r.get("email"), "phone": r.get("phone"), "city": r.get("city"), "pin": r.get("pin"),
            "origin": r.get("origin"), "account_id": aid,
            "account_name": st.accounts[aid]["name"] if aid in st.accounts else None,
            "account_kind": st.accounts[aid]["kind"] if aid in st.accounts else None}


@router.get("/resolution/queue")
def resolution_queue(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                     user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    items, seen = [], set()
    for p in st.pairs:  # unclear pairs SUTRA decided itself, one per pair of companies
        if p["status"] != "system" or not p["reasons"] or p["reasons"][-1]["signal"] != "DECIDED":
            continue
        where = frozenset((st.account_of.get(p["rec_a"]), st.account_of.get(p["rec_b"])))
        if p["band"] == "apart" and where in seen:
            continue
        seen.add(where)
        items.append({**p, "a": _rec_summary(st, p["rec_a"]), "b": _rec_summary(st, p["rec_b"])})
    decided = [p for p in st.pairs if p["status"] in ("approved", "rejected", "split")]
    conflicts = [{**p, "a": _rec_summary(st, p["rec_a"]), "b": _rec_summary(st, p["rec_b"])}
                 for p in st.pairs if p["band"] == "conflict" and p["status"] == "system"]
    rows = conn.execute("SELECT d.*, u.email AS user_email, r.email AS revoked_by_email FROM review_decisions d "
                        "LEFT JOIN users u ON u.id = d.user_id LEFT JOIN users r ON r.id = d.revoked_by "
                        "ORDER BY d.id DESC LIMIT 100").fetchall()
    start = (page - 1) * page_size
    return out(user, {"automatic": items[start:start + page_size], "automatic_total": len(items), "page": page,
                      "decided": decided, "conflicts": conflicts, "history": [dict(r) for r in rows]})


@router.get("/resolution/invalid-gstins")
def invalid_gstins(user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    return {"items": [{**i, "account_id": st.account_of.get(i["record_id"]),
                       "account_name": st.accounts.get(st.account_of.get(i["record_id"]), {}).get("name")} for i in st.invalid_gstins]}


@router.get("/resolution/duplicate-gstins")
def duplicate_gstins(user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    """The same valid GSTIN seen in several records, and whether they all resolved to one account."""
    st = get_state(conn)
    seen: dict[str, list[str]] = {}
    for rid, r in st.records.items():
        g = (r.get("gstin") or "").upper()
        if g and validate_gstin(g)["valid"]:
            seen.setdefault(g, []).append(rid)
    items = []
    for g, rids in sorted(seen.items()):
        if len(rids) < 2:
            continue
        accs = sorted({st.account_of.get(r) for r in rids if st.account_of.get(r)})
        items.append({"gstin": g, "records": len(rids), "accounts": accs, "split_across_accounts": len(accs) > 1,
                      "record_ids": rids[:20]})
    items.sort(key=lambda x: (not x["split_across_accounts"], -x["records"]))
    return {"items": items, "split": sum(1 for i in items if i["split_across_accounts"])}


@router.get("/resolution/cluster/{account_id}")
def cluster(account_id: int, user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    acc = st.accounts.get(account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    members = set(acc["record_ids"])
    edges = [p for p in st.pairs if p["rec_a"] in members and p["rec_b"] in members]
    pans = {b["pan"] for b in acc["gstin_branches"]}
    consistency = {"distinct_pans": len(pans), "pan_conflict": len(pans) > 1,
                   "weakest_edge": min((e["score"] for e in edges if e["status"] != "approved"), default=None),
                   "members": len(members)}
    return out(user, {"account_id": account_id, "name": acc["name"], "members": [_rec_summary(st, r) for r in acc["record_ids"]],
                      "edges": edges, "lineage": acc["lineage"], "gstin_branches": acc["gstin_branches"], "consistency": consistency})


@router.get("/resolution/lineage/{account_id}")
def lineage(account_id: int, user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    acc = st.accounts.get(account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    return {"account_id": account_id, "name": acc["name"], "lineage": acc["lineage"]}


def _decide(conn: db.Conn, user: User, request: Request, action: str, a: Optional[str], b: Optional[str],
            note: Optional[str], extra: Optional[str] = None) -> dict[str, Any]:
    st = get_state(conn)
    for r in (a, b):
        if r and r not in st.records:
            raise HTTPException(404, f"Record {r} not found")
    pair = next((p for p in st.pairs if a and b and {p["rec_a"], p["rec_b"]} == {a, b}), None)
    if action == "approve" and pair and pair["band"] == "conflict":
        raise HTTPException(409, "These records carry different valid PANs (different legal entities) and cannot be merged. "
                                 "Reject to confirm they are separate, or link them as related companies in the CRM.")
    before = {r: st.account_of.get(r) for r in (a, b) if r}
    conn.execute("INSERT INTO review_decisions(action, rec_a, rec_b, note, created_at, user_id, reason, score_at_decision, "
                 "reasons_at_decision) VALUES (?,?,?,?,?,?,?,?,?)",
                 (action, a, b, extra if action == "split" else note, iso(), user.id, note,
                  pair["score"] if pair else None, json.dumps(pair["reasons"]) if pair else None))
    conn.commit()
    run_pipeline(conn)
    st2 = get_state(conn)
    after = {r: st2.account_of.get(r) for r in (a, b) if r}
    audit.record(conn, f"resolution.{action}", user, entity_type="record_pair", entity_id=f"{a}|{b}" if b else a,
                 before={"accounts": before, "score": pair["score"] if pair else None}, after={"accounts": after},
                 reason=note, related=[x for x in (a, b) if x] + (json.loads(extra) if extra else [])[:20], ip=client_ip(request))
    return {"ok": True, "action": action, "metrics": _metrics_payload(st2), "accounts": after}


@router.post("/resolution/approve")
def approve(req: PairRequest, request: Request, user: User = Depends(require("merges:approve")), conn: db.Conn = Depends(get_conn)):
    return _decide(conn, user, request, "approve", *sorted((req.rec_a, req.rec_b)), req.note)


@router.post("/resolution/reject")
def reject(req: PairRequest, request: Request, user: User = Depends(require("merges:approve")), conn: db.Conn = Depends(get_conn)):
    return _decide(conn, user, request, "reject", *sorted((req.rec_a, req.rec_b)), req.note)


@router.post("/resolution/split")
def split(req: SplitRequest, request: Request, user: User = Depends(require("merges:approve")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    if req.record_id not in st.records:
        raise HTTPException(404, "Record not found")
    aid = st.account_of.get(req.record_id)
    mates = [r for r in st.accounts[aid]["record_ids"] if r != req.record_id] if aid else []
    if not mates:
        raise HTTPException(400, "Record is already a singleton cluster")
    return _decide(conn, user, request, "split", req.record_id, None, req.note, json.dumps(mates))


@router.post("/resolution/merge-accounts")
def merge_accounts(req: MergeAccountsRequest, request: Request, user: User = Depends(require("merges:approve")),
                   conn: db.Conn = Depends(get_conn)):
    """Manual merge of two resolved accounts (links their anchor records). Blocked if PANs conflict."""
    st = get_state(conn)
    a, b = st.accounts.get(req.account_a), st.accounts.get(req.account_b)
    if not a or not b or a["account_id"] == b["account_id"]:
        raise HTTPException(400, "Choose two different existing accounts")
    if a.get("pan") and b.get("pan") and a["pan"] != b["pan"]:
        raise HTTPException(409, f"Refused: different valid PANs ({a['pan']} vs {b['pan']}) are different legal entities")
    ra, rb = sorted((a["anchor"], b["anchor"]))
    return _decide(conn, user, request, "approve", ra, rb, f"Manual account merge: {req.reason}")


@router.post("/resolution/decisions/{decision_id}/revoke")
def revoke_decision(decision_id: int, req: RevokeRequest, request: Request, user: User = Depends(require("merges:approve")),
                    conn: db.Conn = Depends(get_conn)):
    """Reverse a merge / reject / split. The decision row is kept (marked revoked) for history."""
    row = conn.execute("SELECT * FROM review_decisions WHERE id = ?", (decision_id,)).fetchone()
    if not row or row["revoked_at"]:
        raise HTTPException(404, "Active decision not found")
    st = get_state(conn)
    before = {r: st.account_of.get(r) for r in (row["rec_a"], row["rec_b"]) if r}
    conn.execute("UPDATE review_decisions SET revoked_at = ?, revoked_by = ?, revoke_reason = ? WHERE id = ?",
                 (iso(), user.id, req.reason, decision_id))
    conn.commit()
    run_pipeline(conn)
    st2 = get_state(conn)
    after = {r: st2.account_of.get(r) for r in (row["rec_a"], row["rec_b"]) if r}
    audit.record(conn, "resolution.revoked", user, entity_type="review_decision", entity_id=decision_id,
                 before={"decision": dict(row), "accounts": before}, after={"accounts": after}, reason=req.reason,
                 related=[r for r in (row["rec_a"], row["rec_b"]) if r], ip=client_ip(request))
    return {"ok": True, "metrics": _metrics_payload(st2)}


@router.get("/resolution/training-data")
def training_data(request: Request, user: User = Depends(require("merges:approve", "data:export")),
                  conn: db.Conn = Depends(get_conn)):
    """Reviewer decisions with the evidence shown at decision time: labelled data for weight calibration."""
    rows = conn.execute("SELECT id, action, rec_a, rec_b, score_at_decision, reasons_at_decision, created_at, revoked_at "
                        "FROM review_decisions WHERE action IN ('approve','reject') ORDER BY id").fetchall()
    items = [{**dict(r), "label": "match" if r["action"] == "approve" else "nonmatch",
              "reasons_at_decision": json.loads(r["reasons_at_decision"]) if r["reasons_at_decision"] else None}
             for r in rows if not r["revoked_at"]]
    audit.record(conn, "export.training_data", user, entity_type="review_decision", after={"rows": len(items)},
                 ip=client_ip(request))
    return {"items": items, "count": len(items)}


# ============================================================================ entity-resolution calibration
class ErConfigRequest(BaseModel):
    config: dict[str, float] = Field(max_length=20)
    reason: Optional[str] = Field(default=None, max_length=1000)


def _evaluate_config(conn: db.Conn, cfg: dict[str, float] | None) -> dict[str, Any]:
    from ..entity_resolution import evaluate, resolve
    from ..pipeline import load_records
    records = load_records(conn)
    res = resolve(records, (), cfg)  # machine-only: reviewer decisions are the yardstick, not an input
    labels = {r["record_id"]: r["entity_label"] for r in records if r["entity_label"]}
    gt = [(r["rec_a"], r["rec_b"], r["label"], r["case_type"]) for r in conn.execute("SELECT * FROM ground_truth_pairs").fetchall()]
    synthetic = evaluate(res["clusters"], labels, gt) if labels else None
    cluster_of = {rid: i for i, c in enumerate(res["clusters"]) for rid in c}
    rows = conn.execute("SELECT action, rec_a, rec_b FROM review_decisions WHERE revoked_at IS NULL AND action IN ('approve','reject') "
                        "AND rec_a IS NOT NULL AND rec_b IS NOT NULL").fetchall()
    tp = fp = fn = tn = 0
    for r in rows:
        if r["rec_a"] not in cluster_of or r["rec_b"] not in cluster_of:
            continue
        same = cluster_of[r["rec_a"]] == cluster_of[r["rec_b"]]
        if r["action"] == "approve":
            tp += same; fn += not same
        else:
            fp += same; tn += not same
    reviewed = {"decisions": tp + fp + fn + tn, "agree_match": tp, "missed_match": fn, "false_merge": fp, "agree_separate": tn,
                "precision": round(tp / (tp + fp), 4) if tp + fp else None, "recall": round(tp / (tp + fn), 4) if tp + fn else None}
    return {"config": res["config"], "synthetic_ground_truth": synthetic, "reviewer_decisions": reviewed,
            "auto_pairs": sum(1 for p in res["pairs"] if p["band"] == "auto"),
            "review_pairs": sum(1 for p in res["pairs"] if p["band"] == "apart"),
            "note": "Synthetic ground truth measures the demo dataset only. Reviewer decisions are the real-world yardstick; "
                    "collect at least a few hundred before trusting a change."}


@router.get("/admin/er-config")
def get_er_config(user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    from ..entity_resolution import CONFIG_BOUNDS, DEFAULT_CONFIG, effective_config
    return {"engine": (db.get_meta(conn, "metrics", {}) or {}).get("engine"), "active": effective_config(db.get_meta(conn, "er_config", None)), "defaults": DEFAULT_CONFIG, "bounds": CONFIG_BOUNDS}


@router.post("/admin/er-config/evaluate")
def evaluate_er_config(req: ErConfigRequest, user: User = Depends(require("merges:approve")), conn: db.Conn = Depends(get_conn)):
    from ..entity_resolution import effective_config
    current = _evaluate_config(conn, effective_config(db.get_meta(conn, "er_config", None)))
    proposed = _evaluate_config(conn, effective_config({**(db.get_meta(conn, "er_config", None) or {}), **req.config}))
    return {"current": current, "proposed": proposed}


@router.put("/admin/er-config")
def put_er_config(req: ErConfigRequest, request: Request, user: User = Depends(require("system:admin")), conn: db.Conn = Depends(get_conn)):
    from ..entity_resolution import effective_config
    before = effective_config(db.get_meta(conn, "er_config", None))
    after = effective_config({**(db.get_meta(conn, "er_config", None) or {}), **req.config})
    db.set_meta(conn, "er_config", after)
    audit.record(conn, "er.config_changed", user, entity_type="system", entity_id="er_config", before=before, after=after,
                 reason=req.reason, ip=client_ip(request), commit=False)
    conn.commit()
    return {"active": after, "metrics": run_pipeline(conn)}
