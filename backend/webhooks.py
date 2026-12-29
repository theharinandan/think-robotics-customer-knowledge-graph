"""Inbound webhooks: signature verification, idempotency, event log, failure handling, replay.

Signature schemes
-----------------
``hmac_sha256`` (SUTRA native, Stripe-style)::

    X-Sutra-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>

  The timestamp must be within 5 minutes (replay protection).

``shopify``: ``X-Shopify-Hmac-Sha256`` = base64 HMAC-SHA256(secret, raw body); event id from
``X-Shopify-Webhook-Id`` and type from ``X-Shopify-Topic``.

``none``: accepted only outside production, for local testing.

Envelope (SUTRA native)::

    {"id": "evt_123", "type": "order.created", "data": { canonical fields..., "payload": {...} }}

Event types: customer.created, customer.updated, order.created, invoice.created, ticket.created,
ticket.updated, rfq.created.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from . import database as db
from .config import get_settings
from .connectors import map_generic, map_shopify, secret_for
from .security import iso

EVENT_SOURCE = {
    "customer.created": "CRM_MASTER", "customer.updated": "CRM_MASTER",
    "order.created": "ERP_GST_INVOICE", "invoice.created": "ERP_GST_INVOICE",
    "ticket.created": "SUPPORT_TICKET", "ticket.updated": "SUPPORT_TICKET",
    "rfq.created": "WEB_RFQ",
    # Shopify topics
    "orders/create": "ERP_GST_INVOICE", "orders/paid": "ERP_GST_INVOICE",
    "customers/create": "CRM_MASTER", "customers/update": "CRM_MASTER",
}
TOLERANCE_S = 300
MAX_BODY = 1_000_000


class WebhookRejected(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def source_secret(src: dict[str, Any]) -> str | None:
    return secret_for(src.get("secret_env")) or src.get("secret")


def sign(secret: str, body: bytes, ts: int | None = None) -> str:
    """Helper for senders and tests."""
    ts = ts or int(time.time())
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(src: dict[str, Any], headers: dict[str, str], body: bytes) -> bool:
    scheme = src["signature_scheme"]
    if scheme == "none":
        return not get_settings().is_production
    secret = source_secret(src)
    if not secret:
        return False
    if scheme == "shopify":
        sent = headers.get("x-shopify-hmac-sha256", "")
        calc = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        return hmac.compare_digest(sent, calc)
    raw = headers.get(src["signature_header"].lower(), "")
    parts = dict(p.split("=", 1) for p in raw.split(",") if "=" in p)
    try:
        ts = int(parts.get("t", "0"))
    except ValueError:
        return False
    if abs(time.time() - ts) > TOLERANCE_S:
        return False
    calc = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts.get("v1", ""), calc)


def get_source(conn: db.Conn, slug: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM webhook_sources WHERE slug = ?", (slug[:64],)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["field_map"] = json.loads(d["field_map"] or "{}")
    return d


def receive(conn: db.Conn, slug: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    src = get_source(conn, slug)
    if not src or not src["enabled"]:
        raise WebhookRejected(404, "Unknown webhook endpoint")
    if len(body) > MAX_BODY:
        raise WebhookRejected(413, "Payload too large")
    h = {k.lower(): v for k, v in headers.items()}
    sig_ok = verify(src, h, body)
    try:
        doc = json.loads(body or b"{}")
    except ValueError:
        doc = None
    if src["signature_scheme"] == "shopify":
        event_id = h.get("x-shopify-webhook-id") or hashlib.sha256(body).hexdigest()
        event_type = h.get("x-shopify-topic", "unknown")
    else:
        event_id = str((doc or {}).get("id") or h.get("idempotency-key") or hashlib.sha256(body).hexdigest())
        event_type = str((doc or {}).get("type") or "unknown")
    event_id, event_type = event_id[:128], event_type[:64]
    if sig_ok:
        dup = conn.execute("SELECT id, status FROM webhook_events WHERE source_id = ? AND event_id = ?", (src["id"], event_id)).fetchone()
        if dup:
            return {"status": "duplicate", "event": dup["id"], "original_status": dup["status"]}
    status = "received" if sig_ok and doc is not None else "rejected"
    err = None if sig_ok else f"Signature verification failed (claimed event id {event_id})"
    if sig_ok and doc is None:
        err = "Body is not valid JSON"
    if not sig_ok:
        # Unsigned/forged events are logged under a random key so they can never "use up" a real event id.
        event_id = "rejected:" + secrets.token_hex(12)
    conn.execute("INSERT INTO webhook_events(source_id, event_id, event_type, received_at, signature_valid, status, attempts, payload, "
                 "error, payload_sha256) VALUES (?,?,?,?,?,?,0,?,?,?)",
                 (src["id"], event_id, event_type, iso(), sig_ok, status,
                  body.decode("utf-8", "replace") if sig_ok else "{}", err, hashlib.sha256(body).hexdigest()))
    eid = int(conn.execute("SELECT id FROM webhook_events WHERE source_id = ? AND event_id = ?", (src["id"], event_id)).fetchone()["id"])
    conn.commit()
    if not sig_ok:
        raise WebhookRejected(401, "Invalid signature")
    if doc is None:
        raise WebhookRejected(400, "Body is not valid JSON")
    return process(conn, eid)


def process(conn: db.Conn, event_pk: int) -> dict[str, Any]:
    """Turn a stored event into raw records. Safe to call again (replay)."""
    from .pipeline import ingest_records
    ev = conn.execute("SELECT e.*, s.signature_scheme, s.field_map FROM webhook_events e JOIN webhook_sources s ON s.id = e.source_id "
                      "WHERE e.id = ?", (event_pk,)).fetchone()
    if not ev:
        raise LookupError("Event not found")
    if not ev["signature_valid"]:
        raise WebhookRejected(400, "Unsigned events cannot be processed")
    conn.execute("UPDATE webhook_events SET attempts = attempts + 1 WHERE id = ?", (event_pk,))
    try:
        doc = json.loads(ev["payload"])
        source = EVENT_SOURCE.get(ev["event_type"])
        if not source:
            raise ValueError(f"Unsupported event type '{ev['event_type']}'")
        if ev["signature_scheme"] == "shopify":
            node = _shopify_rest_to_graphql(ev["event_type"], doc)
            rec = map_shopify({"resource": "orders" if source == "ERP_GST_INVOICE" else "customers"}, source, node)
        else:
            data = doc.get("data") or {}
            fm = json.loads(ev["field_map"] or "{}")
            rec = map_generic({"field_map": fm}, source, data) if fm else _canonical(source, data)
        rec["_origin"] = "webhook"
        rec.setdefault("_external_id", ev["event_id"])
        if ev["event_type"] == "ticket.updated":
            record_ids = _apply_ticket_update(conn, rec, ev["event_id"])
        else:
            if not rec.get("name"):
                raise ValueError("Event has no company name (data.name)")
            record_ids = [r["record_id"] for r in ingest_records(conn, [rec], origin="webhook")]
        conn.execute("UPDATE webhook_events SET status = 'processed', processed_at = ?, error = NULL, record_ids = ? WHERE id = ?",
                     (iso(), json.dumps(record_ids), event_pk))
        conn.commit()
        from .jobs import request_pipeline
        request_pipeline()
        return {"status": "processed", "event": event_pk, "record_ids": record_ids}
    except Exception as e:
        conn.execute("UPDATE webhook_events SET status = 'failed', error = ? WHERE id = ?", (f"{type(e).__name__}: {e}"[:500], event_pk))
        conn.commit()
        return {"status": "failed", "event": event_pk, "error": str(e)[:300]}


def _canonical(source: str, data: dict[str, Any]) -> dict[str, Any]:
    allowed = ("name", "gstin", "email", "phone", "city", "area", "state_code", "pin", "contact_name", "contact_title",
               "vertical", "website", "event_date")
    rec = {"source": source, "payload": data.get("payload") if isinstance(data.get("payload"), dict) else {}}
    for k in allowed:
        if data.get(k) not in (None, ""):
            rec[k] = str(data[k])[:500]
    if data.get("external_id"):
        rec["_external_id"] = str(data["external_id"])[:255]
    rec["_raw"] = data
    rec["_transformations"] = ["accepted canonical webhook fields"]
    return rec


def _apply_ticket_update(conn: db.Conn, rec: dict[str, Any], event_id: str) -> list[str]:
    """Status changes update the existing ticket (by ticket_no or external id) and keep the change history."""
    p = rec.get("payload") or {}
    tno, ext = p.get("ticket_no"), rec.get("_external_id")
    rows = conn.execute("SELECT record_id, payload, transformations, external_id FROM raw_records WHERE source = 'SUPPORT_TICKET'").fetchall()
    target = next((r for r in rows if (tno and json.loads(r["payload"] or "{}").get("ticket_no") == tno)
                   or (ext and r["external_id"] == ext)), None)
    if not target:
        raise ValueError(f"ticket.updated for unknown ticket {tno or ext}")
    payload = json.loads(target["payload"] or "{}")
    steps = json.loads(target["transformations"] or "[]")
    changed = {k: v for k, v in p.items() if k in ("status", "severity", "subject", "category") and v and payload.get(k) != v}
    for k, v in changed.items():
        steps.append(f"{iso()} {k}: '{payload.get(k)}' -> '{v}' (webhook {event_id})")
        payload[k] = v
    conn.execute("UPDATE raw_records SET payload = ?, transformations = ? WHERE record_id = ?",
                 (json.dumps(payload, ensure_ascii=False), json.dumps(steps), target["record_id"]))
    return [target["record_id"]]


def _shopify_rest_to_graphql(topic: str, d: dict[str, Any]) -> dict[str, Any]:
    """Shopify webhooks deliver REST-shaped JSON; reshape to what map_shopify expects."""
    if topic.startswith("orders"):
        addr = d.get("billing_address") or {}
        cust = d.get("customer") or {}
        ship = d.get("shipping_address") or {}
        return {"id": str(d.get("admin_graphql_api_id") or d.get("id")), "name": d.get("name"), "createdAt": d.get("created_at"),
                "updatedAt": d.get("updated_at"), "email": d.get("email"), "phone": d.get("phone"),
                "displayFinancialStatus": d.get("financial_status"),
                "totalPriceSet": {"shopMoney": {"amount": d.get("total_price"), "currencyCode": d.get("currency")}},
                "customer": {"displayName": " ".join(filter(None, [cust.get("first_name"), cust.get("last_name")])),
                             "email": cust.get("email"), "phone": cust.get("phone")},
                "billingAddress": {"company": addr.get("company"), "name": addr.get("name"), "city": addr.get("city"),
                                   "provinceCode": addr.get("province_code"), "zip": addr.get("zip"), "phone": addr.get("phone"),
                                   "address1": addr.get("address1")},
                "shippingAddress": {"city": ship.get("city"), "provinceCode": ship.get("province_code"), "zip": ship.get("zip"), "address1": ship.get("address1")} if ship else None,
                "lineItems": {"edges": [{"node": {"sku": li.get("sku"), "name": li.get("name"), "quantity": li.get("quantity"),
                                                  "originalTotalSet": {"shopMoney": {"amount": float(li.get("price") or 0) * int(li.get("quantity") or 1)}}}}
                                        for li in d.get("line_items") or []]}}
    addr = d.get("default_address") or {}
    return {"id": str(d.get("admin_graphql_api_id") or d.get("id")), "displayName": " ".join(filter(None, [d.get("first_name"), d.get("last_name")])),
            "email": d.get("email"), "phone": d.get("phone"), "createdAt": d.get("created_at"),
            "defaultAddress": {"company": addr.get("company"), "city": addr.get("city"), "provinceCode": addr.get("province_code"),
                               "zip": addr.get("zip"), "phone": addr.get("phone"), "address1": addr.get("address1")}}
