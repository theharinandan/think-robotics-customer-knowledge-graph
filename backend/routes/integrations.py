"""Data ingestion and administration API: file imports, sandbox ingestion, connectors, webhooks,
news sources, GSTIN verification, audit log, retention and demo reset."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import audit, connectors, gst_verify, importer, news, retention, webhooks, workflows
from .. import database as db
from ..config import get_settings
from ..pipeline import SOURCES, bootstrap, get_state, ingest_records, run_pipeline
from ..security import User, client_ip, get_conn, iso, require
from ..seed_data import demo_presets
from .core import _csv_safe

router = APIRouter(prefix="/api", tags=["ingestion & admin"])
public = APIRouter(prefix="/api", tags=["webhooks"])


# ============================================================================ sandbox ingestion (kept from v1)
class IngestRequest(BaseModel):
    records: Optional[list[dict[str, Any]]] = Field(default=None, max_length=200)
    csv: Optional[str] = Field(default=None, max_length=500_000)
    preset: Optional[str] = Field(default=None, max_length=64)
    source: Optional[str] = Field(default=None, description="Default source for CSV rows")


@router.get("/ingest/presets")
def presets(user: User = Depends(require("accounts:view"))):
    return {"presets": demo_presets()}


def _parse_csv(text: str, default_source: Optional[str]) -> list[dict[str, Any]]:
    import csv
    import io
    out = []
    for row in csv.DictReader(io.StringIO(text.strip())):
        rec: dict[str, Any] = {}
        payload: dict[str, Any] = {}
        for k, v in row.items():
            if k is None:
                continue
            k = k.strip()
            v = (v or "").strip()
            if not v:
                continue
            if k == "payload":
                try:
                    payload.update(json.loads(v))
                except json.JSONDecodeError:
                    payload["note"] = v
            elif k.startswith("payload."):
                key = k.split(".", 1)[1]
                try:
                    payload[key] = float(v) if key in ("amount", "est_value", "confidence") else v
                except ValueError:
                    payload[key] = v
            else:
                rec[k] = v
        rec.setdefault("source", default_source or "WEB_RFQ")
        rec["payload"] = payload
        out.append(rec)
    return out


_ALLOWED_KEYS = {"source", "name", "gstin", "email", "phone", "city", "area", "state_code", "pin", "contact_name", "contact_title",
                 "vertical", "website", "event_date", "payload"}


@router.post("/ingest")
def ingest(req: IngestRequest, request: Request, user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    """Live Ingestion Sandbox: small JSON/CSV batches and the demo presets, resolved immediately."""
    items: list[dict[str, Any]] = []
    channel = "sandbox"
    if req.preset:
        p = next((x for x in demo_presets() if x["id"] == req.preset), None)
        if not p:
            raise HTTPException(404, "Unknown preset")
        items, channel = p["records"], "preset"
    elif req.records:
        items = [{k: v for k, v in r.items() if k in _ALLOWED_KEYS} for r in req.records]
    elif req.csv:
        items = [{k: v for k, v in r.items() if k in _ALLOWED_KEYS} for r in _parse_csv(req.csv, req.source)]
    if not items:
        raise HTTPException(400, "Provide records, csv or preset")
    if len(items) > 200:
        raise HTTPException(400, "Max 200 records per ingest")
    before = get_state(conn)
    before_metrics = dict(before.metrics)
    before_sigs = {(s["account_id"], s["rule"]) for s in workflows.next_need_signals(before)["signals"]}
    before_branches = {a["account_id"]: {b["gstin"] for b in a["gstin_branches"]} for a in before.accounts.values()}
    conn.execute("INSERT INTO import_batches(source, channel, filename, status, row_count, accepted, created_by, created_at, committed_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", ((items[0].get("source") or "WEB_RFQ").upper()[:32], channel,
                                                req.preset or "sandbox", "committed", len(items), len(items), user.id, iso(), iso()))
    bid = int(conn.execute("SELECT MAX(id) AS m FROM import_batches").fetchone()["m"])
    inserted = ingest_records(conn, items, origin="manual", batch_id=bid)
    run_pipeline(conn)
    st = get_state(conn)
    results, affected = [], set()
    for ins in inserted:
        rid = ins["record_id"]
        aid = st.account_of.get(rid)
        acc = st.accounts.get(aid)
        affected.add(aid)
        mates = [m for m in acc["record_ids"] if m != rid and not st.records[m]["ingested"]] if acc else []
        links = sorted([p for p in st.pairs if rid in (p["rec_a"], p["rec_b"])], key=lambda p: -p["score"])[:4]
        g = (ins["gstin_check"] or {}).get("gstin")
        new_branch = bool(acc and ins["gstin_check"] and ins["gstin_check"]["valid"] and g not in before_branches.get(aid, set())
                          and len(before_branches.get(aid, set())) > 0)
        results.append({**ins, "account_id": aid, "account_name": acc["name"] if acc else None, "account_kind": acc["kind"] if acc else None,
                        "merged_into_existing": bool(mates), "existing_records_in_cluster": len(mates), "new_gstin_branch": new_branch,
                        "links": links})
    after_sigs = workflows.next_need_signals(st)["signals"]
    fired = [s for s in after_sigs if s["account_id"] in affected and (s["account_id"], s["rule"]) not in before_sigs]
    audit.record(conn, "ingest.sandbox", user, entity_type="import_batch", entity_id=bid,
                 after={"records": [i["record_id"] for i in inserted], "preset": req.preset}, ip=client_ip(request))
    return {"ingested": results, "metrics_before": before_metrics, "metrics_after": st.metrics, "signals_fired": fired,
            "affected_accounts": sorted(a for a in affected if a), "batch_id": bid, "update": db.get_meta(conn, "last_update")}


# ============================================================================ file imports
class MappingRequest(BaseModel):
    mapping: dict[str, str] = Field(max_length=60)


class CommitRequest(BaseModel):
    include_warnings: bool = True


class ReasonRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


@router.get("/imports/fields")
def import_fields(user: User = Depends(require("records:import"))):
    return {"sources": SOURCES, "fields": {s: importer.fields_for(s) for s in SOURCES}, "required": importer.REQUIRED}


@router.post("/imports")
async def upload(request: Request, source: str = Form(...), file: UploadFile = File(...),
                 user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    s = get_settings()
    limit = s.max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, f"File is larger than {s.max_upload_mb} MB")
    name = re.sub(r"[^\w.\- ]", "_", (file.filename or "upload"))[:200]
    try:
        res = importer.create_batch(conn, source.upper(), name, content, user.id, s.max_import_rows)
    except importer.ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    audit.record(conn, "import.uploaded", user, entity_type="import_batch", entity_id=res["batch_id"],
                 after={"filename": name, "source": source.upper(), "rows": res["rows"]}, ip=client_ip(request))
    return res


@router.get("/imports")
def list_imports(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), status: Optional[str] = None,
                 user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    where, params = "", {}
    if status:
        where, params = " WHERE b.status = :s", {"s": status}
    total = conn.execute(f"SELECT COUNT(*) AS n FROM import_batches b{where}", params).fetchone()["n"]  # noqa: S608
    rows = conn.execute(f"SELECT b.*, u.email AS user_email FROM import_batches b LEFT JOIN users u ON u.id = b.created_by{where} "  # noqa: S608
                        "ORDER BY b.id DESC LIMIT :lim OFFSET :off", {**params, "lim": page_size, "off": (page - 1) * page_size}).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["summary"] = json.loads(d["summary"] or "{}")
        d["mapping"] = json.loads(d["mapping"] or "{}")
        items.append(d)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/imports/{batch_id}")
def get_import(batch_id: int, user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    try:
        return {"batch": importer.batch_summary(conn, batch_id), "fields": None}
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/imports/{batch_id}/rows")
def import_rows(batch_id: int, status: Optional[str] = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    return importer.rows_page(conn, batch_id, status, page, page_size)


@router.post("/imports/{batch_id}/validate")
def validate_import(batch_id: int, req: MappingRequest, request: Request, user: User = Depends(require("records:import")),
                    conn: db.Conn = Depends(get_conn)):
    try:
        res = importer.validate_batch(conn, batch_id, req.mapping)
    except importer.ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    audit.record(conn, "import.validated", user, entity_type="import_batch", entity_id=batch_id,
                 after={"mapping": req.mapping, "counts": res["batch"]["summary"].get("counts")}, ip=client_ip(request))
    return res


@router.post("/imports/{batch_id}/commit")
def commit_import(batch_id: int, req: CommitRequest, request: Request, user: User = Depends(require("records:import")),
                  conn: db.Conn = Depends(get_conn)):
    try:
        res = importer.commit_batch(conn, batch_id, req.include_warnings)
    except importer.ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    before = get_state(conn).metrics
    metrics = run_pipeline(conn)
    st = get_state(conn)
    merged = sum(1 for i in res["inserted"] if len(st.accounts.get(st.account_of.get(i["record_id"]), {}).get("record_ids", [])) > 1)
    audit.record(conn, "import.committed", user, entity_type="import_batch", entity_id=batch_id,
                 after={"records": res["count"]}, related=[i["record_id"] for i in res["inserted"]][:200], ip=client_ip(request))
    return {"committed": res["count"], "linked_to_existing": merged, "metrics_before": before, "metrics_after": metrics,
            "records": res["inserted"][:100]}


@router.post("/imports/{batch_id}/rollback")
def rollback_import(batch_id: int, req: ReasonRequest, request: Request, user: User = Depends(require("records:import")),
                    conn: db.Conn = Depends(get_conn)):
    try:
        res = importer.rollback_batch(conn, batch_id, user.id)
    except importer.ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    metrics = run_pipeline(conn)
    audit.record(conn, "import.rolled_back", user, entity_type="import_batch", entity_id=batch_id, reason=req.reason,
                 after={"removed": len(res["removed_records"])}, related=res["removed_records"][:200], ip=client_ip(request))
    return {"rolled_back": True, "removed_records": len(res["removed_records"]), "metrics": metrics}


@router.get("/imports/{batch_id}/errors.csv")
def import_errors_csv(batch_id: int, user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    import csv
    import io
    rows = conn.execute("SELECT row_no, status, errors, warnings, raw FROM import_rows WHERE batch_id = ? AND status IN "
                        "('error','warning','duplicate') ORDER BY row_no", (batch_id,)).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["row", "status", "errors", "warnings", "raw"])
    for r in rows:
        w.writerow([r["row_no"], r["status"], _csv_safe("; ".join(json.loads(r["errors"] or "[]"))),
                    _csv_safe("; ".join(json.loads(r["warnings"] or "[]"))), _csv_safe(r["raw"])])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="import-{batch_id}-issues.csv"'})


# ============================================================================ connectors
class ConnectorBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    provider: str
    source: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret_env: Optional[str] = Field(default=None, max_length=128, pattern=r"^[A-Z][A-Z0-9_]{1,127}$")
    enabled: bool = False
    schedule_minutes: Optional[int] = Field(default=None, ge=5, le=10080)


def _connector_out(c: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in c.items()}


@router.get("/connectors")
def list_connectors(user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    items = [connectors.get_connector(conn, int(r["id"])) for r in conn.execute("SELECT id FROM connectors ORDER BY id").fetchall()]
    return {"items": items, "providers": connectors.PROVIDERS, "sources": SOURCES,
            "note": "Credentials are read from environment variables on the server and are never stored or shown."}


@router.post("/connectors")
def create_connector(req: ConnectorBody, request: Request, user: User = Depends(require("connectors:manage")),
                     conn: db.Conn = Depends(get_conn)):
    try:
        connectors.validate_config(req.provider, req.source, req.config)
    except connectors.ConnectorError as e:
        raise HTTPException(400, str(e)) from e
    if conn.execute("SELECT 1 FROM connectors WHERE name = ?", (req.name,)).fetchone():
        raise HTTPException(409, "A connector with that name exists")
    conn.execute("INSERT INTO connectors(name, provider, source, config, secret_env, enabled, schedule_minutes, created_at, created_by) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (req.name, req.provider, req.source, json.dumps(req.config), req.secret_env,
                                                req.enabled, req.schedule_minutes, iso(), user.id))
    cid = int(conn.execute("SELECT id FROM connectors WHERE name = ?", (req.name,)).fetchone()["id"])
    audit.record(conn, "connector.created", user, entity_type="connector", entity_id=cid,
                 after={**req.model_dump(), "secret_env": req.secret_env}, ip=client_ip(request))
    return connectors.get_connector(conn, cid)


@router.put("/connectors/{cid}")
def update_connector(cid: int, req: ConnectorBody, request: Request, user: User = Depends(require("connectors:manage")),
                     conn: db.Conn = Depends(get_conn)):
    try:
        before = connectors.get_connector(conn, cid)
        connectors.validate_config(req.provider, req.source, req.config)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except connectors.ConnectorError as e:
        raise HTTPException(400, str(e)) from e
    conn.execute("UPDATE connectors SET name = ?, provider = ?, source = ?, config = ?, secret_env = ?, enabled = ?, schedule_minutes = ? "
                 "WHERE id = ?", (req.name, req.provider, req.source, json.dumps(req.config), req.secret_env, req.enabled,
                                  req.schedule_minutes, cid))
    audit.record(conn, "connector.updated", user, entity_type="connector", entity_id=cid, before=before, after=req.model_dump(),
                 ip=client_ip(request))
    return connectors.get_connector(conn, cid)


@router.delete("/connectors/{cid}")
def delete_connector(cid: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        before = connectors.get_connector(conn, cid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    conn.execute("DELETE FROM sync_runs WHERE connector_id = ?", (cid,))
    conn.execute("DELETE FROM connectors WHERE id = ?", (cid,))
    audit.record(conn, "connector.deleted", user, entity_type="connector", entity_id=cid, before=before, ip=client_ip(request))
    return {"ok": True}


@router.post("/connectors/{cid}/test")
def test_connector(cid: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        res = connectors.run(conn, cid, "test", user.id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    audit.record(conn, "connector.tested", user, entity_type="connector", entity_id=cid, after={"status": res["status"]},
                 ip=client_ip(request))
    return res


@router.post("/connectors/{cid}/sync")
def sync_connector(cid: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        res = connectors.run(conn, cid, "sync", user.id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    audit.record(conn, "connector.synced", user, entity_type="connector", entity_id=cid,
                 after={k: res[k] for k in ("status", "fetched", "ingested", "skipped")}, ip=client_ip(request))
    return res


@router.get("/connectors/{cid}/runs")
def connector_runs(cid: int, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM sync_runs WHERE connector_id = ? ORDER BY id DESC LIMIT 50", (cid,)).fetchall()
    return {"items": [{**dict(r), "errors": json.loads(r["errors"] or "[]")} for r in rows]}


# ============================================================================ webhooks
class WebhookSourceBody(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]{1,62}$")
    name: str = Field(min_length=2, max_length=120)
    signature_scheme: str = Field(default="hmac_sha256", pattern=r"^(hmac_sha256|shopify|none)$")
    secret_env: Optional[str] = Field(default=None, max_length=128, pattern=r"^[A-Z][A-Z0-9_]{1,127}$")
    field_map: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


def _mask(s: Optional[str]) -> Optional[str]:
    return (s[:10] + "…" + s[-4:]) if s else None


def _ws_out(r) -> dict[str, Any]:
    d = dict(r)
    d["secret"] = _mask(d.get("secret"))
    d["field_map"] = json.loads(d["field_map"] or "{}")
    d["url"] = f"{get_settings().public_base_url}/api/webhooks/{d['slug']}"
    return d


@router.get("/webhook-sources")
def list_webhook_sources(user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM webhook_sources ORDER BY id").fetchall()
    stats = {(r["source_id"], r["status"]): r["n"] for r in conn.execute(
        "SELECT source_id, status, COUNT(*) AS n FROM webhook_events GROUP BY source_id, status").fetchall()}
    items = []
    for r in rows:
        d = _ws_out(r)
        d["stats"] = {s: stats.get((r["id"], s), 0) for s in ("processed", "failed", "rejected", "received")}
        items.append(d)
    return {"items": items, "event_types": sorted(webhooks.EVENT_SOURCE)}


@router.post("/webhook-sources")
def create_webhook_source(req: WebhookSourceBody, request: Request, user: User = Depends(require("connectors:manage")),
                          conn: db.Conn = Depends(get_conn)):
    if req.signature_scheme == "none" and get_settings().is_production:
        raise HTTPException(400, "Unsigned webhooks are not allowed in production")
    if conn.execute("SELECT 1 FROM webhook_sources WHERE slug = ?", (req.slug,)).fetchone():
        raise HTTPException(409, "Slug already in use")
    secret = None if req.secret_env or req.signature_scheme == "none" else webhooks.new_secret()
    conn.execute("INSERT INTO webhook_sources(slug, name, signature_scheme, signature_header, secret_env, secret, enabled, field_map, "
                 "created_at) VALUES (?,?,?,?,?,?,?,?,?)", (req.slug, req.name, req.signature_scheme, "X-Sutra-Signature",
                                                            req.secret_env, secret, req.enabled, json.dumps(req.field_map), iso()))
    r = conn.execute("SELECT * FROM webhook_sources WHERE slug = ?", (req.slug,)).fetchone()
    audit.record(conn, "webhook_source.created", user, entity_type="webhook_source", entity_id=r["id"],
                 after={"slug": req.slug, "scheme": req.signature_scheme}, ip=client_ip(request))
    return {**_ws_out(r), "signing_secret": secret,
            "secret_notice": "Copy this signing secret now. It is shown only once." if secret else None}


@router.delete("/webhook-sources/{sid}")
def delete_webhook_source(sid: int, request: Request, user: User = Depends(require("connectors:manage")),
                          conn: db.Conn = Depends(get_conn)):
    conn.execute("UPDATE webhook_sources SET enabled = ? WHERE id = ?", (False, sid))
    audit.record(conn, "webhook_source.disabled", user, entity_type="webhook_source", entity_id=sid, ip=client_ip(request))
    return {"ok": True}


@router.get("/webhook-events")
def list_webhook_events(status: Optional[str] = None, source_id: Optional[int] = None, page: int = Query(1, ge=1),
                        page_size: int = Query(50, ge=1, le=200), user: User = Depends(require("connectors:manage")),
                        conn: db.Conn = Depends(get_conn)):
    where, params = [], {}
    if status:
        where.append("e.status = :st"); params["st"] = status
    if source_id:
        where.append("e.source_id = :sid"); params["sid"] = source_id
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS n FROM webhook_events e{clause}", params).fetchone()["n"]  # noqa: S608
    rows = conn.execute(f"SELECT e.id, e.event_id, e.event_type, e.received_at, e.processed_at, e.signature_valid, e.status, "  # noqa: S608
                        f"e.attempts, e.error, e.record_ids, s.slug FROM webhook_events e JOIN webhook_sources s ON s.id = e.source_id"
                        f"{clause} ORDER BY e.id DESC LIMIT :lim OFFSET :off",
                        {**params, "lim": page_size, "off": (page - 1) * page_size}).fetchall()
    return {"items": [{**dict(r), "record_ids": json.loads(r["record_ids"] or "[]")} for r in rows], "total": total, "page": page}


@router.post("/webhook-events/{event_pk}/replay")
def replay_webhook(event_pk: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    ev = conn.execute("SELECT status, record_ids FROM webhook_events WHERE id = ?", (event_pk,)).fetchone()
    if not ev:
        raise HTTPException(404, "Event not found")
    if ev["status"] == "processed":
        raise HTTPException(409, "Event already processed; replaying would duplicate its records")
    try:
        res = webhooks.process(conn, event_pk)
    except webhooks.WebhookRejected as e:
        raise HTTPException(e.status, str(e)) from e
    audit.record(conn, "webhook.replayed", user, entity_type="webhook_event", entity_id=event_pk, after=res, ip=client_ip(request))
    return res


@public.post("/webhooks/{slug}", status_code=202)
async def receive_webhook(slug: str, request: Request, conn: db.Conn = Depends(get_conn)):
    """Signed inbound events from source systems. No session cookie: authenticity comes from the signature."""
    from ..security import limiter
    if not limiter.hit(f"webhook:{slug}", 600):
        raise HTTPException(429, "Rate limit exceeded")
    body = await request.body()
    try:
        return webhooks.receive(conn, slug, dict(request.headers), body)
    except webhooks.WebhookRejected as e:
        raise HTTPException(e.status, str(e)) from e


# ============================================================================ news
class NewsSourceBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    url: str = Field(max_length=500, pattern=r"^https?://")
    enabled: bool = True


class NewsLinkBody(BaseModel):
    account_id: Optional[int] = None
    company_name: Optional[str] = Field(default=None, max_length=255)


@router.get("/news/sources")
def list_news_sources(user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    return {"items": [dict(r) for r in conn.execute("SELECT * FROM news_sources ORDER BY id").fetchall()]}


@router.post("/news/sources")
def add_news_source(req: NewsSourceBody, request: Request, user: User = Depends(require("connectors:manage")),
                    conn: db.Conn = Depends(get_conn)):
    if conn.execute("SELECT 1 FROM news_sources WHERE url = ?", (req.url,)).fetchone():
        raise HTTPException(409, "Feed already added")
    conn.execute("INSERT INTO news_sources(name, url, kind, enabled, created_at) VALUES (?,?,?,?,?)",
                 (req.name, req.url, "rss", req.enabled, iso()))
    r = conn.execute("SELECT * FROM news_sources WHERE url = ?", (req.url,)).fetchone()
    audit.record(conn, "news_source.added", user, entity_type="news_source", entity_id=r["id"], after=req.model_dump(),
                 ip=client_ip(request))
    return dict(r)


@router.delete("/news/sources/{sid}")
def delete_news_source(sid: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    conn.execute("UPDATE news_sources SET enabled = ? WHERE id = ?", (False, sid))
    audit.record(conn, "news_source.disabled", user, entity_type="news_source", entity_id=sid, ip=client_ip(request))
    return {"ok": True}


@router.post("/news/sources/{sid}/fetch")
def fetch_news(sid: int, request: Request, user: User = Depends(require("connectors:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        res = news.fetch_source(conn, sid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    audit.record(conn, "news.fetched", user, entity_type="news_source", entity_id=sid, after=res, ip=client_ip(request))
    return res


@router.get("/news/items")
def news_items(status: Optional[str] = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
               user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    where, params = "", {}
    if status:
        where, params = " WHERE n.status = :s", {"s": status}
    total = conn.execute(f"SELECT COUNT(*) AS c FROM news_items n{where}", params).fetchone()["c"]  # noqa: S608
    rows = conn.execute(f"SELECT n.*, s.name AS source_name FROM news_items n LEFT JOIN news_sources s ON s.id = n.source_id{where} "  # noqa: S608
                        "ORDER BY COALESCE(n.published_at, n.fetched_at) DESC LIMIT :lim OFFSET :off",
                        {**params, "lim": page_size, "off": (page - 1) * page_size}).fetchall()
    st = get_state(conn)
    items = []
    for r in rows:
        d = dict(r)
        d["kinds"] = json.loads(d["kinds"] or "[]")
        d["match_detail"] = json.loads(d["match_detail"] or "{}")
        d["matched_account_name"] = st.accounts.get(d["matched_account_id"], {}).get("name") if d["matched_account_id"] else None
        items.append(d)
    return {"items": items, "total": total, "page": page,
            "notice": "News items are third-party reports. SUTRA has not verified them."}


@router.post("/news/items/{item_id}/link")
def link_news(item_id: int, req: NewsLinkBody, request: Request, user: User = Depends(require("accounts:edit")),
              conn: db.Conn = Depends(get_conn)):
    try:
        res = news.link_item(conn, item_id, req.account_id, company_name=req.company_name)
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    run_pipeline(conn)
    audit.record(conn, "news.linked", user, entity_type="news_item", entity_id=item_id,
                 after={**res, "account_id": req.account_id, "company_name": req.company_name}, ip=client_ip(request))
    return res


@router.post("/news/items/{item_id}/dismiss")
def dismiss_news(item_id: int, request: Request, user: User = Depends(require("accounts:edit")), conn: db.Conn = Depends(get_conn)):
    conn.execute("UPDATE news_items SET status = 'dismissed' WHERE id = ? AND status = 'unverified'", (item_id,))
    audit.record(conn, "news.dismissed", user, entity_type="news_item", entity_id=item_id, ip=client_ip(request))
    return {"ok": True}


# ============================================================================ GSTIN
class GstinRequest(BaseModel):
    gstin: str = Field(max_length=32)
    live: bool = True


@router.post("/gstin/validate")
def gstin_validate(req: GstinRequest, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    from ..gstin_utils import validate_gstin
    rep = validate_gstin(req.gstin)
    rep["verification"] = gst_verify.verify(conn, req.gstin, user, live=req.live)
    return rep


@router.get("/gstin/history")
def gstin_history(gstin: Optional[str] = Query(default=None, max_length=20), user: User = Depends(require("audit:view")),
                  conn: db.Conn = Depends(get_conn)):
    return {"items": gst_verify.history(conn, gstin), "provider_configured": gst_verify.provider_configured()}


# ============================================================================ audit, retention, settings, reset
@router.get("/audit")
def audit_log(action: Optional[str] = None, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
              user_email: Optional[str] = None, q: Optional[str] = Query(default=None, max_length=100),
              since: Optional[str] = None, until: Optional[str] = None, page: int = Query(1, ge=1),
              page_size: int = Query(50, ge=1, le=200), user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    return audit.query(conn, action=action, entity_type=entity_type, entity_id=entity_id, user_email=user_email, q=q,
                       since=since, until=until, page=page, page_size=page_size)


@router.get("/audit/verify")
def audit_verify(user: User = Depends(require("audit:view")), conn: db.Conn = Depends(get_conn)):
    return audit.verify_chain(conn)


@router.post("/admin/retention/purge")
def retention_purge(request: Request, user: User = Depends(require("system:admin")), conn: db.Conn = Depends(get_conn)):
    return retention.purge(conn, user)


@router.post("/admin/accounts/{account_id}/erase")
def erase_account(account_id: int, req: ReasonRequest, request: Request, user: User = Depends(require("system:admin")),
                  conn: db.Conn = Depends(get_conn)):
    try:
        return retention.erase_account(conn, account_id, user, req.reason, client_ip(request))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/admin/settings")
def system_settings(user: User = Depends(require("system:admin")), conn: db.Conn = Depends(get_conn)):
    s = get_settings()
    return {
        "environment": s.env, "database": conn.dialect, "demo_mode": s.demo_mode, "session_hours": s.session_hours,
        "cookie_secure": s.cookie_secure, "cors_origins": s.cors_origins, "rate_limit_per_minute": s.rate_limit_per_minute,
        "max_upload_mb": s.max_upload_mb, "max_import_rows": s.max_import_rows,
        "retention": {"raw_days": s.retention_days_raw, "webhook_days": s.retention_days_webhooks, "session_days": s.retention_days_sessions,
                      "last_run": db.get_meta(conn, "last_retention_run")},
        "pii_masked_roles": s.mask_pii_for_roles, "gst_provider_configured": gst_verify.provider_configured(),
        "smtp_configured": bool(s.smtp_url), "background_jobs": s.background_jobs,
        "entity_resolution": get_state(conn).metrics.get("thresholds"),
        "note": "Settings come from environment variables (see .env.example); change them there and restart.",
    }


@router.post("/admin/reset")
def reset(request: Request, user: User = Depends(require("system:admin")), conn: db.Conn = Depends(get_conn)):
    if not get_settings().demo_mode:
        raise HTTPException(403, "Demo reset is disabled outside demo mode (it would delete real customer data)")
    metrics = bootstrap(conn, force=True, seed=True)
    audit.record(conn, "demo.reset", user, entity_type="system", ip=client_ip(request))
    return {"reset": True, "metrics": metrics}
