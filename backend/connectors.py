"""Connector framework: pull records from source-system APIs into SUTRA.

Reusable pieces: credential lookup from the environment (never stored), auth schemes,
pagination (page / offset / cursor / Link header / GraphQL pageInfo), client-side rate limiting,
retries with exponential back-off honouring ``Retry-After``, incremental sync watermarks,
SSRF guarding, field mapping into SUTRA's canonical record, and a sync-run history.

Providers:
  * ``generic_rest``  any JSON REST API, fully described by configuration.
  * ``shopify``       Shopify Admin GraphQL API: orders -> purchases, customers -> CRM.
  * ``zoho_desk``     Zoho Desk REST API v1: tickets -> support.

The Shopify and Zoho Desk adapters follow those vendors' public documentation. They have only been
tested against recorded/mocked responses: nobody has confirmed that Think Robotics' own
store or help desk is reachable with them. Turn them on only with credentials issued by the owner.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

import httpx

from . import database as db
from .pipeline import SOURCES
from .security import iso

PROVIDERS = {
    "generic_rest": "Generic JSON REST API",
    "shopify": "Shopify Admin GraphQL API (orders, customers)",
    "zoho_desk": "Zoho Desk API v1 (tickets)",
}
CANONICAL = ["external_id", "name", "gstin", "email", "phone", "city", "area", "state_code", "pin", "contact_name",
             "contact_title", "vertical", "website", "event_date"]
SHOPIFY_DEFAULT_VERSION = "2026-10"


class ConnectorError(RuntimeError):
    pass


# ============================================================================ helpers
def dig(obj: Any, path: str | None) -> Any:
    """Read ``a.b.0.c`` from nested JSON. Empty path returns the object itself."""
    if not path:
        return obj
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def secret_for(secret_env: str | None) -> str | None:
    return os.environ.get(secret_env) if secret_env else None


def guard_url(url: str) -> None:
    """Refuse non-HTTPS and private/loopback targets (SSRF) unless explicitly allowed for development."""
    p = urllib.parse.urlparse(url)
    allow_http = os.environ.get("SUTRA_ALLOW_INSECURE_CONNECTORS", "").lower() in ("1", "true", "yes")
    if p.scheme != "https" and not (allow_http and p.scheme == "http"):
        raise ConnectorError("Connector URLs must use https://")
    if not p.hostname:
        raise ConnectorError("Connector URL has no host")
    if allow_http:
        return
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise ConnectorError(f"Cannot resolve host {p.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ConnectorError("Connector URL resolves to a private or local address; refused")


@dataclass
class HttpPolicy:
    timeout: float = 20.0
    retries: int = 4
    backoff: float = 1.0
    min_interval: float = 0.0  # seconds between requests (rate limit)


class Http:
    """httpx client with retries, back-off and simple rate limiting. ``transport`` lets tests inject mocks."""

    def __init__(self, policy: HttpPolicy, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        self.policy = policy
        self.client = httpx.Client(timeout=policy.timeout, transport=transport, follow_redirects=False,
                                   headers={"User-Agent": "SUTRA-Connector/2.0", "Accept": "application/json"})
        self.sleep = sleep
        self._last = 0.0
        self.requests = 0

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.policy.retries + 1):
            wait = self.policy.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            try:
                resp = self.client.request(method, url, **kw)
            except httpx.TransportError as e:
                last_exc = e
                self.sleep(self.policy.backoff * 2 ** attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == self.policy.retries:
                    return resp
                ra = resp.headers.get("Retry-After")
                delay = float(ra) if ra and ra.replace(".", "", 1).isdigit() else self.policy.backoff * 2 ** attempt
                self.sleep(min(delay, 60.0))
                continue
            return resp
        raise ConnectorError(f"Request failed after retries: {type(last_exc).__name__ if last_exc else 'error'}")

    def close(self) -> None:
        self.client.close()


def _check(resp: httpx.Response) -> Any:
    if resp.status_code in (401, 403):
        raise ConnectorError(f"Authentication failed (HTTP {resp.status_code}): check the credential in the configured env var")
    if resp.status_code >= 400:
        raise ConnectorError(f"HTTP {resp.status_code} from source API")
    try:
        return resp.json()
    except ValueError as e:
        raise ConnectorError("Source API did not return JSON") from e


# ============================================================================ generic REST
def _auth(cfg: dict[str, Any], secret: str | None) -> tuple[dict[str, str], dict[str, str], tuple[str, str] | None]:
    a = cfg.get("auth") or {"type": "none"}
    t = a.get("type", "none")
    headers: dict[str, str] = {}
    params: dict[str, str] = {}
    basic = None
    if t != "none" and not secret:
        raise ConnectorError("This connector needs a credential: set the environment variable named in its settings")
    if t == "bearer":
        headers["Authorization"] = f"Bearer {secret}"
    elif t == "api_key_header":
        headers[a.get("header", "X-API-Key")] = secret or ""
    elif t == "api_key_query":
        params[a.get("param", "api_key")] = secret or ""
    elif t == "basic":
        user, _, pw = (secret or "").partition(":")
        basic = (user, pw)
    elif t == "zoho":
        headers["Authorization"] = f"Zoho-oauthtoken {secret}"
    elif t == "shopify":
        headers["X-Shopify-Access-Token"] = secret or ""
    return headers, params, basic


def iter_generic(cfg: dict[str, Any], secret: str | None, http: Http, cursor: str | None) -> Iterator[tuple[list[dict[str, Any]], str | None]]:
    """Yield (records, newest_watermark) per page."""
    base = cfg["base_url"].rstrip("/") + "/" + cfg.get("path", "").lstrip("/")
    guard_url(base)
    headers, params, basic = _auth(cfg, secret)
    headers.update(cfg.get("headers") or {})
    params.update({k: str(v) for k, v in (cfg.get("params") or {}).items()})
    inc = cfg.get("incremental") or {}
    if cursor and inc.get("param"):
        params[inc["param"]] = cursor
    pg = cfg.get("pagination") or {"type": "none"}
    ptype = pg.get("type", "none")
    size = int(pg.get("page_size", 100))
    max_pages = int(pg.get("max_pages", 1000))
    page = int(pg.get("start", 1 if ptype == "page" else 0))
    next_cursor: str | None = None
    url: str | None = base
    for _ in range(max_pages):
        q = dict(params)
        if ptype == "page":
            q[pg.get("page_param", "page")] = str(page)
            q[pg.get("size_param", "per_page")] = str(size)
        elif ptype == "offset":
            q[pg.get("offset_param", "offset")] = str(page)
            q[pg.get("size_param", "limit")] = str(size)
        elif ptype == "cursor" and next_cursor:
            q[pg.get("cursor_param", "cursor")] = next_cursor
        if ptype == "link_header" and url != base:
            q = {}
        resp = http.request(cfg.get("method", "GET"), url, headers=headers, params=q, auth=basic)
        data = _check(resp)
        rows = dig(data, cfg.get("records_path"))
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            raise ConnectorError("records_path does not point to a JSON list")
        wm = None
        if inc.get("record_field"):
            vals = [str(dig(r, inc["record_field"])) for r in rows if dig(r, inc["record_field"])]
            wm = max(vals) if vals else None
        yield rows, wm
        if not rows or ptype == "none":
            return
        if ptype == "page":
            page += 1
            if len(rows) < size:
                return
        elif ptype == "offset":
            page += len(rows)
            if len(rows) < size:
                return
        elif ptype == "cursor":
            next_cursor = dig(data, pg.get("cursor_path", "next_cursor"))
            if not next_cursor:
                return
        elif ptype == "link_header":
            nxt = resp.links.get("next", {}).get("url")
            if not nxt:
                return
            guard_url(nxt)
            url = nxt


def map_generic(cfg: dict[str, Any], source: str, row: dict[str, Any]) -> dict[str, Any]:
    fm: dict[str, str] = cfg.get("field_map") or {}
    rec: dict[str, Any] = {"source": source, "payload": {}}
    for field, path in fm.items():
        v = dig(row, path)
        if v is None or v == "":
            continue
        if field in CANONICAL:
            if field == "external_id":
                rec["_external_id"] = str(v)[:255]
            else:
                rec[field] = str(v)[:500]
        elif field.startswith("payload."):
            rec["payload"][field.split(".", 1)[1]] = v
    if rec.get("event_date"):
        rec["event_date"] = str(rec["event_date"])[:10]
    rec["_raw"] = row
    rec["_transformations"] = [f"mapped {len(fm)} fields from {cfg.get('base_url', '')}{cfg.get('path', '')}"]
    return rec


# ============================================================================ Shopify (GraphQL Admin API)
SHOPIFY_ORDERS = """query($first:Int!,$after:String,$query:String){orders(first:$first,after:$after,query:$query,sortKey:UPDATED_AT){
edges{node{id name createdAt updatedAt email phone displayFinancialStatus
totalPriceSet{shopMoney{amount currencyCode}}
customer{id displayName email phone}
billingAddress{company name city province provinceCode zip phone address1}
shippingAddress{city provinceCode zip address1}
lineItems(first:50){edges{node{sku name quantity originalTotalSet{shopMoney{amount}}}}}}}
pageInfo{hasNextPage endCursor}}}"""

SHOPIFY_CUSTOMERS = """query($first:Int!,$after:String,$query:String){customers(first:$first,after:$after,query:$query,sortKey:UPDATED_AT){
edges{node{id displayName email phone updatedAt createdAt
defaultAddress{company city province provinceCode zip phone address1}}}
pageInfo{hasNextPage endCursor}}}"""

IN_PROVINCE_TO_GST = {"KA": "29", "MH": "27", "TS": "36", "TG": "36", "TN": "33", "DL": "07", "HR": "06", "UP": "09",
                      "AP": "37", "GJ": "24", "KL": "32", "WB": "19", "RJ": "08", "MP": "23", "PB": "03", "OR": "21", "OD": "21"}


def iter_shopify(cfg: dict[str, Any], secret: str | None, http: Http, cursor: str | None):
    shop = (cfg.get("shop") or "").strip().lower()
    if not shop or not shop.replace("-", "").replace(".", "").isalnum():
        raise ConnectorError("Set config.shop to the store's myshopify subdomain, e.g. 'example-store'")
    host = shop if shop.endswith(".myshopify.com") else f"{shop}.myshopify.com"
    url = f"https://{host}/admin/api/{cfg.get('api_version', SHOPIFY_DEFAULT_VERSION)}/graphql.json"
    guard_url(url)
    if not secret:
        raise ConnectorError("Shopify needs an Admin API access token in the configured env var")
    resource = cfg.get("resource", "orders")
    query = SHOPIFY_ORDERS if resource == "orders" else SHOPIFY_CUSTOMERS
    after = None
    filt = f"updated_at:>'{cursor}'" if cursor else None
    for _ in range(int(cfg.get("max_pages", 200))):
        resp = http.request("POST", url, headers={"X-Shopify-Access-Token": secret, "Content-Type": "application/json"},
                            json={"query": query, "variables": {"first": int(cfg.get("page_size", 50)), "after": after, "query": filt}})
        data = _check(resp)
        if data.get("errors"):
            raise ConnectorError("Shopify GraphQL error: " + str(data["errors"])[:300])
        conn_ = dig(data, f"data.{resource}") or {}
        nodes = [e["node"] for e in conn_.get("edges", [])]
        wm = max((n.get("updatedAt") or "" for n in nodes), default=None) or None
        yield nodes, wm
        info = conn_.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return
        after = info.get("endCursor")


def map_shopify(cfg: dict[str, Any], source: str, n: dict[str, Any]) -> dict[str, Any]:
    if cfg.get("resource", "orders") == "orders":
        addr = n.get("billingAddress") or {}
        cust = n.get("customer") or {}
        lines = [{"sku": (e["node"].get("sku") or e["node"].get("name") or "ITEM")[:64].upper(), "name": e["node"].get("name"),
                  "qty": int(e["node"].get("quantity") or 1),
                  "amount": float(dig(e["node"], "originalTotalSet.shopMoney.amount") or 0)}
                 for e in dig(n, "lineItems.edges") or []]
        rec = {"source": "ERP_GST_INVOICE", "_external_id": n.get("id"), "name": addr.get("company") or cust.get("displayName"),
               "email": n.get("email") or cust.get("email"), "phone": n.get("phone") or addr.get("phone") or cust.get("phone"),
               "city": addr.get("city"), "area": addr.get("address1"), "pin": addr.get("zip"),
               "state_code": IN_PROVINCE_TO_GST.get((addr.get("provinceCode") or "").upper()),
               "contact_name": addr.get("name") or cust.get("displayName"), "event_date": (n.get("createdAt") or "")[:10] or None,
               "payload": {"invoice_no": n.get("name"), "document_type": "web_order", "lines": lines,
                           "amount": float(dig(n, "totalPriceSet.shopMoney.amount") or 0),
                           "currency": dig(n, "totalPriceSet.shopMoney.currencyCode"),
                           "payment_status": (n.get("displayFinancialStatus") or "").title() or "Unknown"}}
        ship = n.get("shippingAddress") or {}
        if ship:
            rec["payload"]["ship_to"] = {"city": ship.get("city"), "area": ship.get("address1"), "pin": ship.get("zip"),
                                         "state_code": IN_PROVINCE_TO_GST.get((ship.get("provinceCode") or "").upper())}
    else:
        addr = n.get("defaultAddress") or {}
        rec = {"source": "CRM_MASTER", "_external_id": n.get("id"), "name": addr.get("company") or n.get("displayName"),
               "email": n.get("email"), "phone": n.get("phone") or addr.get("phone"), "city": addr.get("city"),
               "area": addr.get("address1"), "pin": addr.get("zip"),
               "state_code": IN_PROVINCE_TO_GST.get((addr.get("provinceCode") or "").upper()),
               "contact_name": n.get("displayName"), "event_date": (n.get("createdAt") or "")[:10] or None,
               "payload": {"origin_system": "shopify"}}
        if rec.get("email") and rec.get("contact_name"):
            rec["payload"]["contacts"] = [{"name": rec["contact_name"], "title": "—", "email": rec["email"]}]
    rec["_raw"] = n
    rec["_transformations"] = ["mapped from Shopify Admin GraphQL"]
    return rec


# ============================================================================ Zoho Desk
def iter_zoho_desk(cfg: dict[str, Any], secret: str | None, http: Http, cursor: str | None):
    dc = cfg.get("domain", "desk.zoho.in")
    if dc not in ("desk.zoho.in", "desk.zoho.com", "desk.zoho.eu", "desk.zoho.com.au", "desk.zoho.jp"):
        raise ConnectorError("config.domain must be a Zoho Desk data-centre host such as desk.zoho.in")
    org = str(cfg.get("org_id") or "")
    if not org.isdigit():
        raise ConnectorError("Set config.org_id to the numeric Zoho Desk organisation id")
    if not secret:
        raise ConnectorError("Zoho Desk needs an OAuth access token in the configured env var")
    url = f"https://{dc}/api/v1/tickets"
    guard_url(url)
    frm, limit = 0, min(100, int(cfg.get("page_size", 100)))
    for _ in range(int(cfg.get("max_pages", 200))):
        resp = http.request("GET", url, headers={"Authorization": f"Zoho-oauthtoken {secret}", "orgId": org},
                            params={"from": frm, "limit": limit, "sortBy": "modifiedTime", "include": "contacts"})
        if resp.status_code == 204:
            return
        data = _check(resp)
        rows = data.get("data") or []
        if cursor:
            rows = [r for r in rows if (r.get("modifiedTime") or "") > cursor]
        wm = max((r.get("modifiedTime") or "" for r in rows), default=None) or None
        yield rows, wm
        if len(data.get("data") or []) < limit:
            return
        frm += limit


def map_zoho_desk(cfg: dict[str, Any], source: str, t: dict[str, Any]) -> dict[str, Any]:
    c = t.get("contact") or {}
    acct = c.get("account") or {}
    name = acct.get("accountName") or t.get("accountName") or " ".join(filter(None, [c.get("firstName"), c.get("lastName")]))
    return {"source": "SUPPORT_TICKET", "_external_id": str(t.get("id")), "name": name or None,
            "email": t.get("email") or c.get("email"), "phone": t.get("phone") or c.get("phone"),
            "contact_name": " ".join(filter(None, [c.get("firstName"), c.get("lastName")])) or None,
            "event_date": (t.get("createdTime") or "")[:10] or None,
            "payload": {"ticket_no": t.get("ticketNumber"), "subject": t.get("subject"), "status": t.get("status") or "Open",
                        "severity": {"high": "High", "urgent": "Critical", "medium": "Medium", "low": "Low"}.get(
                            str(t.get("priority") or "").lower(), "Medium"), "category": t.get("category")},
            "_raw": t, "_transformations": ["mapped from Zoho Desk API v1"]}


ITERATORS = {"generic_rest": iter_generic, "shopify": iter_shopify, "zoho_desk": iter_zoho_desk}
MAPPERS = {"generic_rest": map_generic, "shopify": map_shopify, "zoho_desk": map_zoho_desk}


# ============================================================================ persistence
def validate_config(provider: str, source: str, cfg: dict[str, Any]) -> None:
    if provider not in PROVIDERS:
        raise ConnectorError(f"Unknown provider {provider}")
    if source not in SOURCES:
        raise ConnectorError(f"Source must be one of {', '.join(SOURCES)}")
    if provider == "generic_rest":
        if not str(cfg.get("base_url", "")).startswith(("https://", "http://")):
            raise ConnectorError("config.base_url is required (https://...)")
        if not cfg.get("field_map", {}).get("name"):
            raise ConnectorError("config.field_map.name is required: which JSON field holds the company name?")
    sensitive = ("auth", "token", "key", "secret", "password", "cookie")
    for k in list((cfg.get("headers") or {})) + list((cfg.get("params") or {})):
        if any(s in k.lower() for s in sensitive):
            raise ConnectorError(f"'{k}' looks like a credential. Put credentials in an environment variable "
                                 "(secret_env) and choose an auth type, never in the connector config")


def get_connector(conn: db.Conn, cid: int) -> dict[str, Any]:
    r = conn.execute("SELECT * FROM connectors WHERE id = ?", (cid,)).fetchone()
    if not r:
        raise LookupError("Connector not found")
    d = dict(r)
    d["config"] = json.loads(d["config"] or "{}")
    d["credential_present"] = bool(secret_for(d.get("secret_env")))
    return d


def run(conn: db.Conn, cid: int, kind: str = "sync", user_id: int | None = None,
        transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Test (fetch one page, ingest nothing) or sync (ingest everything new since the watermark)."""
    from .pipeline import ingest_records, run_pipeline
    c = get_connector(conn, cid)
    started = iso()
    conn.execute("INSERT INTO sync_runs(connector_id, kind, started_at, status, cursor_before, user_id) VALUES (?,?,?,?,?,?)",
                 (cid, kind, started, "running", c.get("cursor"), user_id))
    run_id = int(conn.execute("SELECT MAX(id) AS m FROM sync_runs WHERE connector_id = ?", (cid,)).fetchone()["m"])
    conn.commit()
    cfg = c["config"]
    http = Http(HttpPolicy(timeout=float(cfg.get("timeout", 20)), retries=int(cfg.get("retries", 4)),
                           min_interval=1.0 / float(cfg.get("rate_limit_per_sec", 2))), transport=transport, sleep=sleep)
    fetched = pages = skipped = 0
    errors: list[str] = []
    sample: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    newest = c.get("cursor")
    status = "success"
    try:
        it = ITERATORS[c["provider"]](cfg, secret_for(c.get("secret_env")), http, c.get("cursor"))
        known = {r["external_id"] for r in conn.execute(
            "SELECT external_id FROM raw_records WHERE source = ? AND external_id IS NOT NULL", (c["source"],)).fetchall()}
        for rows, wm in it:
            pages += 1
            fetched += len(rows)
            for row in rows:
                try:
                    rec = MAPPERS[c["provider"]](cfg, c["source"], row)
                except Exception as e:  # one bad row should not stop the sync
                    errors.append(f"Row mapping failed: {type(e).__name__}")
                    skipped += 1
                    continue
                if not rec.get("name"):
                    skipped += 1
                    continue
                if rec.get("_external_id") and rec["_external_id"] in known:
                    skipped += 1
                    continue
                rec["_origin"] = "connector"
                items.append(rec)
                if len(sample) < 5:
                    sample.append({k: v for k, v in rec.items() if k != "_raw"})
            if wm and (not newest or wm > newest):
                newest = wm
            if kind == "test":
                break
    except ConnectorError as e:
        status, errors = "failed", errors + [str(e)]
    except Exception as e:  # pragma: no cover - unexpected; recorded, never leaked raw
        status, errors = "failed", errors + [f"Unexpected error: {type(e).__name__}"]
    finally:
        http.close()
    ingested = 0
    batch_id = None
    if kind == "sync" and status == "success" and items:
        conn.execute("INSERT INTO import_batches(source, channel, filename, status, mapping, row_count, accepted, created_by, created_at, "
                     "committed_at, summary) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (c["source"], "connector", c["name"][:255], "committed", json.dumps(cfg.get("field_map") or {}), fetched,
                      len(items), user_id, started, iso(), json.dumps({"connector_id": cid, "run_id": run_id})))
        batch_id = int(conn.execute("SELECT MAX(id) AS m FROM import_batches").fetchone()["m"])
        ingested = len(ingest_records(conn, items, origin="connector", batch_id=batch_id))
        run_pipeline(conn)
    if status == "success" and errors:
        status = "partial"
    conn.execute("UPDATE sync_runs SET finished_at = ?, status = ?, fetched = ?, ingested = ?, skipped = ?, pages = ?, errors = ?, "
                 "cursor_after = ?, batch_id = ? WHERE id = ?",
                 (iso(), status, fetched, ingested, skipped, pages, json.dumps(errors[:50]),
                  newest if kind == "sync" else c.get("cursor"), batch_id, run_id))
    if kind == "sync":
        conn.execute("UPDATE connectors SET last_sync_at = ?, last_status = ?, cursor = ? WHERE id = ?",
                     (iso(), status, newest if status in ("success", "partial") else c.get("cursor"), cid))
    else:
        conn.execute("UPDATE connectors SET last_status = ? WHERE id = ?", (f"test:{status}", cid))
    conn.commit()
    return {"run_id": run_id, "status": status, "fetched": fetched, "ingested": ingested, "skipped": skipped, "pages": pages,
            "requests": http.requests, "errors": errors[:20], "sample": sample, "cursor": newest}


def due_connectors(conn: db.Conn) -> list[int]:
    now = datetime.now(timezone.utc)
    out = []
    for r in conn.execute("SELECT id, schedule_minutes, last_sync_at FROM connectors WHERE enabled = ? AND schedule_minutes > 0",
                          (True,)).fetchall():
        last = r["last_sync_at"]
        if not last or (now - datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() \
                >= 60 * int(r["schedule_minutes"]):
            out.append(int(r["id"]))
    return out
