"""File import pipeline: CSV / XLSX upload -> column mapping -> validation & normalisation ->
preview -> commit -> (optional) rollback.

Nothing assumes a particular CRM/ERP export layout: columns are mapped to SUTRA's canonical
fields, with suggestions from a synonym table and from the last mapping used for the same
header set. Every committed record keeps its untouched source row and the list of
normalisation steps applied to it (``raw_values`` / ``transformations``).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime
from typing import Any

from . import database as db
from . import pins
from .entity_resolution import normalize_phone
from .gstin_utils import STATE_CODES, validate_gstin
from .pipeline import SOURCES, ingest_records
from .security import iso

# ============================================================================ canonical fields
COMMON_FIELDS = ["external_id", "name", "gstin", "email", "phone", "city", "area", "state", "state_code", "pin",
                 "contact_name", "contact_title", "vertical", "website", "event_date"]
PAYLOAD_FIELDS: dict[str, list[str]] = {
    "CRM_MASTER": ["account_owner", "account_status"],
    "ERP_GST_INVOICE": ["invoice_no", "amount", "payment_status", "branch", "sku", "item_name", "category", "qty", "line_amount", "hsn",
                        "ship_city", "ship_area", "ship_pin"],
    "SUPPORT_TICKET": ["ticket_no", "severity", "status", "category", "subject"],
    "WEB_RFQ": ["rfq_no", "status", "est_value", "channel", "sku", "item_name", "qty"],
    "PUBLIC_EVIDENCE": ["kind", "title", "excerpt", "url", "confidence"],
}
REQUIRED: dict[str, list[str]] = {
    "CRM_MASTER": ["name"],
    "ERP_GST_INVOICE": ["name", "event_date"],
    "SUPPORT_TICKET": ["name"],
    "WEB_RFQ": ["name"],
    "PUBLIC_EVIDENCE": ["name", "title"],
}

SYNONYMS: dict[str, list[str]] = {
    "external_id": ["id", "record id", "customer id", "account id", "crm id", "ref", "reference", "external id"],
    "name": ["company", "company name", "account", "account name", "customer", "customer name", "party", "party name",
             "organisation", "organization", "buyer", "legal name", "business name", "client"],
    "gstin": ["gstin", "gst", "gst no", "gst number", "gstin/uin", "gstin uin", "gst registration", "gst id"],
    "email": ["email", "e-mail", "email id", "email address", "mail", "contact email"],
    "phone": ["phone", "mobile", "phone number", "mobile number", "contact number", "tel", "telephone", "whatsapp"],
    "city": ["city", "town", "district"],
    "area": ["area", "locality", "address", "address line", "street", "address 1", "billing address"],
    "state": ["state", "state name", "province", "place of supply"],
    "state_code": ["state code", "gst state code"],
    "pin": ["pin", "pincode", "pin code", "postal code", "zip", "zip code"],
    "contact_name": ["contact", "contact name", "contact person", "person", "full name", "requester", "raised by"],
    "contact_title": ["designation", "title", "job title", "role", "position"],
    "vertical": ["industry", "vertical", "segment", "sector"],
    "website": ["website", "web", "url", "domain", "site"],
    "event_date": ["date", "invoice date", "created", "created at", "created date", "order date", "ticket date",
                   "rfq date", "published", "published at", "event date"],
    "invoice_no": ["invoice", "invoice no", "invoice number", "bill no", "voucher no", "voucher number"],
    "amount": ["amount", "total", "invoice amount", "invoice value", "grand total", "net amount", "value", "taxable value"],
    "payment_status": ["payment status", "paid", "payment"],
    "branch": ["branch", "location", "plant"],
    "sku": ["sku", "item code", "product code", "part number", "part no"],
    "item_name": ["item", "item name", "product", "product name", "description", "particulars"],
    "category": ["category", "product category", "issue category", "type"],
    "qty": ["qty", "quantity", "units"],
    "line_amount": ["line amount", "line total", "item amount"],
    "hsn": ["hsn", "hsn code", "hsn sac", "hsn sac code", "sac", "sac code", "harmonized code"],
    "ship_city": ["ship to city", "shipping city", "delivery city", "consignee city"],
    "ship_area": ["ship to", "ship to address", "shipping address", "delivery address", "consignee address"],
    "ship_pin": ["ship to pin", "ship to pincode", "ship pin", "shipping pin", "shipping pincode", "shipping zip", "delivery pin", "delivery pincode", "consignee pin"],
    "ticket_no": ["ticket", "ticket no", "ticket id", "ticket number", "case", "case id"],
    "severity": ["severity", "priority"],
    "status": ["status", "state of ticket", "ticket status", "rfq status", "stage"],
    "subject": ["subject", "summary", "issue", "problem"],
    "rfq_no": ["rfq", "rfq no", "rfq id", "quote no", "quotation no", "enquiry no"],
    "est_value": ["estimated value", "est value", "quote value", "budget", "expected value"],
    "channel": ["channel", "lead source", "source channel"],
    "kind": ["kind", "event type", "signal type", "news type"],
    "title": ["title", "headline"],
    "excerpt": ["excerpt", "summary text", "snippet", "body"],
    "url": ["url", "link", "source url", "article url"],
    "confidence": ["confidence", "score"],
    "account_owner": ["owner", "account owner", "sales owner"],
    "account_status": ["account status", "customer status", "lifecycle stage"],
}

STATE_BY_NAME = {v.lower(): k for k, v in STATE_CODES.items()}
STATE_BY_NAME.update({"karnataka": "29", "maharashtra": "27", "telangana": "36", "tamil nadu": "33", "tamilnadu": "33",
                      "delhi": "07", "new delhi": "07", "haryana": "06", "uttar pradesh": "09", "andhra pradesh": "37",
                      "gujarat": "24", "kerala": "32", "west bengal": "19"})
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%Y/%m/%d",
                "%m/%d/%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%d %B %Y", "%d-%B-%Y", "%d %b %y", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M")
SEVERITIES = {"critical": "Critical", "p1": "Critical", "urgent": "Critical", "high": "High", "p2": "High",
              "medium": "Medium", "normal": "Medium", "p3": "Medium", "low": "Low", "p4": "Low"}
TICKET_STATUS = {"open": "Open", "new": "Open", "in progress": "In Progress", "pending": "In Progress", "on hold": "In Progress",
                 "escalated": "Escalated", "resolved": "Resolved", "closed": "Resolved", "done": "Resolved"}
MAX_CELL = 2000


class ImportError_(ValueError):
    pass


# ============================================================================ parsing
def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (h or "").lower()).strip()


def parse_file(filename: str, content: bytes, max_rows: int) -> tuple[list[str], list[dict[str, str]]]:
    name = (filename or "").lower()
    if name.endswith((".xlsm", ".xlsb", ".xls")):
        raise ImportError_("Only .csv and .xlsx files are accepted (macro-enabled and legacy Excel files are refused)")
    if name.endswith(".xlsx"):
        if not content.startswith(b"PK\x03\x04"):
            raise ImportError_("File is not a valid .xlsx workbook")
        return _parse_xlsx(content, max_rows)
    if name.endswith((".csv", ".txt", ".tsv")):
        if b"\x00" in content[:4096]:
            raise ImportError_("File looks binary, not CSV text")
        return _parse_csv(content, max_rows)
    raise ImportError_("Unsupported file type: upload .csv or .xlsx")


def _parse_csv(content: bytes, max_rows: int) -> tuple[list[str], list[dict[str, str]]]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover
        raise ImportError_("Could not decode file: save it as UTF-8 CSV")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(_take(reader, max_rows + 1))
    if not rows:
        raise ImportError_("File is empty")
    headers = _clean_headers(rows[0])
    body = [dict(zip(headers, (c[:MAX_CELL] for c in r))) for r in rows[1:] if any((c or "").strip() for c in r)]
    if len(rows) > max_rows:
        raise ImportError_(f"File has more than {max_rows} rows; split it into smaller files")
    return headers, body


def _parse_xlsx(content: bytes, max_rows: int) -> tuple[list[str], list[dict[str, str]]]:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        raise ImportError_(f"Could not read workbook: {type(e).__name__}") from e
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    try:
        head = next(it)
    except StopIteration:
        raise ImportError_("Workbook is empty") from None
    headers = _clean_headers(["" if h is None else str(h) for h in head])
    body = []
    for i, r in enumerate(it):
        if i >= max_rows:
            raise ImportError_(f"Workbook has more than {max_rows} rows; split it into smaller files")
        vals = [_cell(v) for v in r]
        if any(v.strip() for v in vals):
            body.append(dict(zip(headers, vals)))
    wb.close()
    return headers, body


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)[:MAX_CELL]


def _take(it, n):
    for i, x in enumerate(it):
        if i >= n:
            break
        yield x


def _clean_headers(raw: list[str]) -> list[str]:
    out, seen = [], {}
    for i, h in enumerate(raw):
        h = (h or "").strip()[:120] or f"column_{i + 1}"
        if h in seen:
            seen[h] += 1
            h = f"{h}_{seen[h]}"
        else:
            seen[h] = 1
        out.append(h)
    return out


def header_signature(source: str, headers: list[str]) -> str:
    return hashlib.sha256((source + "|" + "|".join(sorted(_norm_header(h) for h in headers))).encode()).hexdigest()[:16]


def fields_for(source: str) -> list[str]:
    return COMMON_FIELDS + PAYLOAD_FIELDS.get(source, [])


def suggest_mapping(source: str, headers: list[str], saved: dict[str, str] | None = None) -> dict[str, str]:
    """Map each canonical field to a source column (or omit it)."""
    allowed = fields_for(source)
    if saved:
        return {f: c for f, c in saved.items() if f in allowed and c in headers}
    mapping: dict[str, str] = {}
    norm = {h: _norm_header(h) for h in headers}
    for field in allowed:
        cands = [field.replace("_", " ")] + SYNONYMS.get(field, [])
        for h, n in norm.items():
            if h in mapping.values():
                continue
            if n in cands:
                mapping[field] = h
                break
    return mapping


# ============================================================================ normalisation
def parse_date(v: str) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v[:24] if "%B" in fmt else v[:19], fmt).date().isoformat()
        except ValueError:
            continue
    try:  # Excel serial dates
        n = float(v)
        if 20000 < n < 80000:
            return date.fromordinal(date(1899, 12, 30).toordinal() + int(n)).isoformat()
    except ValueError:
        pass
    return None


def parse_amount(v: str) -> float | None:
    s = re.sub(r"(?i)(rs\.?|inr|₹|,|\s)", "", (v or "").strip())
    if not s:
        return None
    mult = 1.0
    m = re.fullmatch(r"([\d.]+)(cr|crore|l|lakh|lac|k)?", s.lower())
    if m:
        s, unit = m.group(1), m.group(2) or ""
        mult = 1e7 if unit.startswith("cr") else 1e5 if unit in ("l", "lakh", "lac") else 1e3 if unit == "k" else 1.0
    try:
        val = float(s) * mult
    except ValueError:
        return None
    return round(val, 2) if val >= 0 else None


def normalise_row(source: str, row: dict[str, str], mapping: dict[str, str]) -> tuple[dict[str, Any], list[str], list[str], list[str]]:
    """Return (record, errors, warnings, transformations)."""
    get = lambda f: (row.get(mapping[f]) or "").strip() if f in mapping else ""  # noqa: E731
    errors: list[str] = []
    warnings: list[str] = []
    steps: list[str] = []
    rec: dict[str, Any] = {"source": source}
    payload: dict[str, Any] = {}

    for f in ("name", "city", "area", "contact_name", "contact_title", "vertical"):
        v = re.sub(r"\s+", " ", get(f))
        if v != get(f):
            steps.append(f"{f}: collapsed whitespace")
        if v:
            rec[f] = v[:255]
    ext = get("external_id")
    if ext:
        rec["_external_id"] = ext[:255]

    g = get("gstin").upper().replace(" ", "").replace("-", "")
    if g:
        if g != get("gstin"):
            steps.append("gstin: upper-cased, removed spaces/dashes")
        rep = validate_gstin(g)
        rec["gstin"] = g[:20]
        if not rep["valid"]:
            warnings.append("GSTIN quarantined (not used as identity): " + "; ".join(rep["errors"]))
    email = get("email").lower()
    if email:
        if EMAIL_RE.match(email):
            rec["email"] = email[:254]
            if email != get("email"):
                steps.append("email: lower-cased")
        else:
            warnings.append(f"Invalid e-mail ignored: {email[:60]}")
    ph = get("phone")
    if ph:
        n = normalize_phone(ph)
        if n:
            rec["phone"] = n
            if n != ph:
                steps.append(f"phone: normalised to E.164 ({n})")
        else:
            warnings.append(f"Phone not recognised: {ph[:30]}")
    pin = re.sub(r"\D", "", get("pin"))
    if pin:
        if len(pin) == 6 and pin[0] != "0":
            rec["pin"] = pin
        else:
            warnings.append(f"PIN must be 6 digits: {get('pin')[:12]}")
    sc = get("state_code")
    if sc:
        sc = sc.zfill(2) if sc.isdigit() else ""
        if sc in STATE_CODES:
            rec["state_code"] = sc
        else:
            warnings.append(f"Unknown GST state code: {get('state_code')[:10]}")
    elif get("state"):
        code = STATE_BY_NAME.get(get("state").lower())
        if code:
            rec["state_code"] = code
            steps.append(f"state_code: derived {code} from state name '{get('state')}'")
        else:
            warnings.append(f"State not recognised: {get('state')[:40]}")
    if "state_code" not in rec and rec.get("gstin") and validate_gstin(rec["gstin"])["valid"]:
        rec["state_code"] = rec["gstin"][:2]
        steps.append("state_code: derived from GSTIN")
    web = get("website").lower()
    if web:
        rec["website"] = re.sub(r"^https?://", "", web).split("/")[0][:255]
    d = get("event_date")
    if d:
        pd = parse_date(d)
        if pd:
            rec["event_date"] = pd
            if pd != d:
                steps.append(f"event_date: parsed '{d}' as {pd}")
        else:
            errors.append(f"Unrecognised date: {d[:30]}")

    # ---- source-specific payload
    if source == "ERP_GST_INVOICE":
        payload["invoice_no"] = get("invoice_no") or None
        amt = parse_amount(get("amount")) if get("amount") else None
        if get("amount") and amt is None:
            errors.append(f"Amount is not a number: {get('amount')[:30]}")
        line_amt = parse_amount(get("line_amount")) if get("line_amount") else None
        qty_raw = get("qty")
        try:
            qty = int(float(qty_raw)) if qty_raw else 1
        except ValueError:
            qty, _ = 1, warnings.append(f"Quantity not a number: {qty_raw[:20]}")
        if get("sku") or get("item_name"):
            payload["lines"] = [{"sku": (get("sku") or get("item_name"))[:64].upper(), "name": (get("item_name") or get("sku"))[:200],
                                 "qty": qty, "amount": line_amt if line_amt is not None else (amt or 0.0),
                                 "category": get("category") or None}]
            hsn = re.sub(r"\D", "", get("hsn"))
            if hsn:
                payload["lines"][0]["hsn"] = hsn[:8]
                if len(hsn) not in (4, 6, 8):
                    warnings.append(f"HSN/SAC code should have 4, 6 or 8 digits: {get('hsn')[:20]}")
        if get("ship_pin") or get("ship_city") or get("ship_area"):
            payload["ship_to"] = {"city": get("ship_city") or None, "area": get("ship_area")[:200] or None, "pin": pins.clean(get("ship_pin"))}
            if get("ship_pin") and not payload["ship_to"]["pin"]:
                warnings.append(f"Delivery PIN not understood: {get('ship_pin')[:20]}")
        if amt is not None:
            payload["amount"] = amt
        elif not payload.get("lines"):
            errors.append("Invoice needs an amount or line items")
        payload["payment_status"] = get("payment_status").title() or "Unknown"
        if get("branch"):
            payload["branch"] = get("branch")
        if not payload["invoice_no"]:
            warnings.append("No invoice number: duplicates cannot be detected")
    elif source == "SUPPORT_TICKET":
        payload["ticket_no"] = get("ticket_no") or None
        sev = get("severity").lower()
        payload["severity"] = SEVERITIES.get(sev, sev.title() or "Medium")
        if sev and sev not in SEVERITIES:
            warnings.append(f"Unknown severity '{get('severity')}', kept as-is")
        st = get("status").lower()
        payload["status"] = TICKET_STATUS.get(st, st.title() or "Open")
        payload["category"] = get("category") or None
        payload["subject"] = get("subject")[:300] or None
    elif source == "WEB_RFQ":
        payload["rfq_no"] = get("rfq_no") or None
        payload["status"] = get("status").title() or "Open"
        ev = parse_amount(get("est_value")) if get("est_value") else None
        payload["est_value"] = ev or 0.0
        payload["channel"] = get("channel") or None
        if get("sku") or get("item_name"):
            try:
                q = int(float(get("qty") or 1))
            except ValueError:
                q = 1
            payload["items"] = [{"sku": (get("sku") or get("item_name"))[:64].upper(), "name": (get("item_name") or get("sku"))[:200], "qty": q}]
        else:
            payload["items"] = []
    elif source == "PUBLIC_EVIDENCE":
        payload["kind"] = get("kind").title() or "News"
        payload["title"] = get("title")[:300]
        payload["excerpt"] = get("excerpt")[:1000]
        payload["url"] = get("url")[:1000] or None
        try:
            payload["confidence"] = max(0.0, min(1.0, float(get("confidence")))) if get("confidence") else 0.5
        except ValueError:
            payload["confidence"] = 0.5
        payload["verification"] = "unverified"
        if not payload["url"]:
            warnings.append("No source URL: the claim cannot be traced to its publisher")
    elif source == "CRM_MASTER":
        if get("account_owner"):
            payload["account_owner"] = get("account_owner")
        if get("account_status"):
            payload["account_status"] = get("account_status")
        if rec.get("contact_name") and rec.get("email"):
            payload["contacts"] = [{"name": rec["contact_name"], "title": rec.get("contact_title") or "—", "email": rec["email"]}]

    for f in REQUIRED.get(source, []):
        if f == "title":
            if not payload.get("title"):
                errors.append("Missing required field: title")
        elif not rec.get(f):
            errors.append(f"Missing required field: {f}")
    rec["payload"] = payload
    rec["_raw"] = {k: v for k, v in row.items() if v}
    rec["_transformations"] = steps
    return rec, errors, warnings, steps


def _dup_key(source: str, rec: dict[str, Any]) -> str | None:
    p = rec.get("payload", {})
    natural = {"ERP_GST_INVOICE": p.get("invoice_no"), "SUPPORT_TICKET": p.get("ticket_no"), "WEB_RFQ": p.get("rfq_no"),
               "PUBLIC_EVIDENCE": p.get("url")}.get(source)
    key = rec.get("_external_id") or natural
    return f"{source}:{key}".lower() if key else None


# ============================================================================ batch lifecycle
def create_batch(conn: db.Conn, source: str, filename: str, content: bytes, user_id: int | None, max_rows: int) -> dict[str, Any]:
    if source not in SOURCES:
        raise ImportError_(f"Source must be one of {', '.join(SOURCES)}")
    headers, rows = parse_file(filename, content, max_rows)
    if not rows:
        raise ImportError_("No data rows found under the header row")
    sha = hashlib.sha256(content).hexdigest()
    prior = conn.execute("SELECT id, status, created_at FROM import_batches WHERE file_sha256 = ? AND source = ? AND status = 'committed'",
                         (sha, source)).fetchone()
    templates = db.get_meta(conn, "mapping_templates", {})
    sig = header_signature(source, headers)
    mapping = suggest_mapping(source, headers, templates.get(sig))
    conn.execute("INSERT INTO import_batches(source, channel, filename, file_sha256, status, mapping, row_count, created_by, created_at, summary) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?)", (source, "file", (filename or "upload")[:255], sha, "uploaded", json.dumps(mapping),
                                                 len(rows), user_id, iso(), json.dumps({"headers": headers, "signature": sig})))
    bid = int(conn.execute("SELECT MAX(id) AS m FROM import_batches").fetchone()["m"])
    from .privacy import filter_text
    conn.executemany("INSERT INTO import_rows(batch_id, row_no, raw, normalized, status) VALUES (?,?,?,?,?)",
                     [(bid, i + 2, json.dumps(r, ensure_ascii=False), "{}", "pending")
                      for i, r in enumerate(json.loads(filter_text(conn, json.dumps(rows, ensure_ascii=False))))])
    conn.commit()
    return {"batch_id": bid, "headers": headers, "rows": len(rows), "suggested_mapping": mapping, "fields": fields_for(source),
            "required": REQUIRED.get(source, []), "sample": rows[:5],
            "already_imported": dict(prior) if prior else None}


def validate_batch(conn: db.Conn, batch_id: int, mapping: dict[str, str]) -> dict[str, Any]:
    b = _batch(conn, batch_id)
    if b["status"] not in ("uploaded", "validated"):
        raise ImportError_(f"Batch is {b['status']}; only uploaded batches can be validated")
    summary = json.loads(b["summary"] or "{}")
    headers = summary.get("headers", [])
    allowed = set(fields_for(b["source"]))
    bad = [f for f, c in mapping.items() if f not in allowed or c not in headers]
    if bad:
        raise ImportError_(f"Invalid mapping for: {', '.join(bad)}")
    existing = {f"{r['source']}:{r['external_id']}".lower() for r in conn.execute(
        "SELECT source, external_id FROM raw_records WHERE source = ? AND external_id IS NOT NULL", (b["source"],)).fetchall()}
    existing |= _natural_keys(conn, b["source"])
    rows = conn.execute("SELECT id, row_no, raw FROM import_rows WHERE batch_id = ? ORDER BY row_no", (batch_id,)).fetchall()
    seen: dict[str, int] = {}
    counts = {"ok": 0, "warning": 0, "error": 0, "duplicate": 0}
    gstins: dict[str, int] = {}
    updates = []
    merged_lines: dict[str, int] = {}
    for r in rows:
        rec, errs, warns, _ = normalise_row(b["source"], json.loads(r["raw"]), mapping)
        key = _dup_key(b["source"], rec)
        status = "error" if errs else "warning" if warns else "ok"
        if not errs and key:
            if key in existing:
                status, warns = "duplicate", warns + ["Already in SUTRA (same source ID): skipped"]
            elif key in seen:
                if b["source"] == "ERP_GST_INVOICE" and rec["payload"].get("lines"):
                    status, warns = "merged", warns + [f"Additional line of the invoice on row {seen[key]}"]
                    merged_lines[key] = merged_lines.get(key, 0) + 1
                else:
                    status, warns = "duplicate", warns + [f"Duplicate of row {seen[key]} in this file: skipped"]
            else:
                seen[key] = r["row_no"]
        if rec.get("gstin"):
            gstins[rec["gstin"]] = gstins.get(rec["gstin"], 0) + 1
        counts[status if status in counts else "ok"] += 1
        updates.append({"id": r["id"], "normalized": json.dumps(rec, ensure_ascii=False, default=str),
                        "errors": json.dumps(errs), "warnings": json.dumps(warns), "status": status})
    conn.executemany("UPDATE import_rows SET normalized = :normalized, errors = :errors, warnings = :warnings, status = :status "
                     "WHERE id = :id", updates)
    summary.update({"counts": counts, "repeated_gstins": {g: n for g, n in gstins.items() if n > 1},
                    "invoice_lines_merged": sum(merged_lines.values())})
    conn.execute("UPDATE import_batches SET status = 'validated', mapping = ?, accepted = ?, rejected = ?, warnings = ?, summary = ? "
                 "WHERE id = ?", (json.dumps(mapping), counts["ok"] + counts["warning"], counts["error"] + counts["duplicate"],
                                  counts["warning"], json.dumps(summary), batch_id))
    templates = db.get_meta(conn, "mapping_templates", {})
    if summary.get("signature"):
        templates[summary["signature"]] = mapping
        db.set_meta(conn, "mapping_templates", templates)
    conn.commit()
    return {"batch": batch_summary(conn, batch_id), "preview": rows_page(conn, batch_id, None, 1, 50)["rows"]}


def _natural_keys(conn: db.Conn, source: str) -> set[str]:
    field = {"ERP_GST_INVOICE": "invoice_no", "SUPPORT_TICKET": "ticket_no", "WEB_RFQ": "rfq_no", "PUBLIC_EVIDENCE": "url"}.get(source)
    if not field:
        return set()
    out = set()
    for r in conn.execute("SELECT payload FROM raw_records WHERE source = ?", (source,)).fetchall():
        v = json.loads(r["payload"] or "{}").get(field)
        if v:
            out.add(f"{source}:{v}".lower())
    return out


def commit_batch(conn: db.Conn, batch_id: int, include_warnings: bool = True) -> dict[str, Any]:
    b = _batch(conn, batch_id)
    if b["status"] != "validated":
        raise ImportError_("Validate the batch before committing it")
    statuses = ("ok", "warning", "merged") if include_warnings else ("ok", "merged")
    rows = conn.execute("SELECT id, row_no, normalized, status FROM import_rows WHERE batch_id = ? ORDER BY row_no",
                        (batch_id,)).fetchall()
    items: list[dict[str, Any]] = []
    row_ids: list[list[int]] = []
    by_key: dict[str, int] = {}
    for r in rows:
        if r["status"] not in statuses:
            continue
        rec = json.loads(r["normalized"])
        key = _dup_key(b["source"], rec)
        if r["status"] == "merged" and key in by_key:  # fold invoice lines into the first row of the invoice
            tgt = items[by_key[key]]
            tgt["payload"].setdefault("lines", []).extend(rec["payload"].get("lines", []))
            if "amount" not in rec["payload"] or tgt["payload"].get("_summed"):
                tgt["payload"]["amount"] = round(sum(float(l.get("amount") or 0) for l in tgt["payload"]["lines"]), 2)
                tgt["payload"]["_summed"] = True
            row_ids[by_key[key]].append(r["id"])
            continue
        if key:
            by_key[key] = len(items)
        rec["_origin"] = "imported"
        items.append(rec)
        row_ids.append([r["id"]])
    for it in items:
        it["payload"].pop("_summed", None)
    inserted = ingest_records(conn, items, origin="imported", batch_id=batch_id) if items else []
    for ins, ids in zip(inserted, row_ids):
        for rid in ids:
            conn.execute("UPDATE import_rows SET record_id = ? WHERE id = ?", (ins["record_id"], rid))
    conn.execute("UPDATE import_batches SET status = 'committed', committed_at = ?, accepted = ? WHERE id = ?",
                 (iso(), len(inserted), batch_id))
    conn.commit()
    return {"inserted": inserted, "count": len(inserted)}


def rollback_batch(conn: db.Conn, batch_id: int, user_id: int | None) -> dict[str, Any]:
    b = _batch(conn, batch_id)
    if b["status"] != "committed":
        raise ImportError_("Only committed batches can be rolled back")
    rids = [r["record_id"] for r in conn.execute("SELECT record_id FROM raw_records WHERE batch_id = ?", (batch_id,)).fetchall()]
    conn.execute("DELETE FROM record_cluster WHERE record_id IN (SELECT record_id FROM raw_records WHERE batch_id = ?)", (batch_id,))
    conn.execute("DELETE FROM raw_records WHERE batch_id = ?", (batch_id,))
    conn.execute("UPDATE import_batches SET status = 'rolled_back', rolled_back_at = ?, rolled_back_by = ? WHERE id = ?",
                 (iso(), user_id, batch_id))
    conn.commit()
    return {"removed_records": rids}


def _batch(conn: db.Conn, batch_id: int):
    b = conn.execute("SELECT * FROM import_batches WHERE id = ?", (batch_id,)).fetchone()
    if not b:
        raise LookupError("Import batch not found")
    return b


def batch_summary(conn: db.Conn, batch_id: int) -> dict[str, Any]:
    b = dict(_batch(conn, batch_id))
    b["mapping"] = json.loads(b["mapping"] or "{}")
    b["summary"] = json.loads(b["summary"] or "{}")
    return b


def rows_page(conn: db.Conn, batch_id: int, status: str | None, page: int, page_size: int) -> dict[str, Any]:
    where, params = "batch_id = :b", {"b": batch_id}
    if status:
        where += " AND status = :s"
        params["s"] = status
    total = conn.execute(f"SELECT COUNT(*) AS n FROM import_rows WHERE {where}", params).fetchone()["n"]  # noqa: S608
    rows = conn.execute(f"SELECT * FROM import_rows WHERE {where} ORDER BY row_no LIMIT :lim OFFSET :off",  # noqa: S608
                        {**params, "lim": page_size, "off": (page - 1) * page_size}).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("raw", "normalized", "errors", "warnings"):
            d[k] = json.loads(d[k] or "null")
        if isinstance(d["normalized"], dict):
            d["normalized"].pop("_raw", None)
        out.append(d)
    return {"rows": out, "total": total, "page": page, "page_size": page_size}
