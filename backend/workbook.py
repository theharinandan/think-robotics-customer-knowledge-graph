"""One Excel workbook in, a working customer view out.

    read     every sheet: find the heading row, say what the sheet holds, match its columns to ours
    clean    dates, amounts, phones, city and product spellings; repeated rows and invoice lines
    report   what was read, tidied and refused, by row number, before anything is stored
    load     replace what is there, or add to it, then run the whole analysis

A sheet needs no fixed layout. Columns are recognised by their heading (exact, then close spelling, then words in common) and,
when the heading says nothing, by what is in them: a column full of valid GSTINs is a GSTIN column.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from typing import Any

from rapidfuzz import fuzz

from . import database as db
from . import dataset, pins
from .entity_resolution import CITY_ALIASES, name_similarity, normalize_phone
from .gstin_utils import validate_gstin
from .importer import (EMAIL_RE, SYNONYMS, ImportError_, _cell, _clean_headers, _dup_key, _natural_keys, _norm_header, fields_for,
                       normalise_row, parse_amount, parse_date)
from .pipeline import _LOCK, RESET_TABLES, forget, get_state, ingest_records, run_pipeline
from .security import iso

KINDS: dict[str, dict[str, Any]] = {
    "customers": {"source": "CRM_MASTER", "label": "Customers", "words": r"customer|crm|client|account|contact|master|part(y|ies)"},
    "orders": {"source": "ERP_GST_INVOICE", "label": "Orders and invoices", "words": r"invoice|order|sale|bill|purchase|transaction|erp|tally"},
    "support": {"source": "SUPPORT_TICKET", "label": "Support tickets", "words": r"ticket|support|complaint|service|issue|rma"},
    "enquiries": {"source": "WEB_RFQ", "label": "Enquiries", "words": r"enquir|inquir|rfq|quote|quotation|lead|website"},
    "news": {"source": "PUBLIC_EVIDENCE", "label": "Public information", "words": r"news|public|signal|tender|market|media"},
    "products": {"source": None, "label": "Products and prices", "words": r"product|price|item|catalog|stock|sku"},
}
# How strongly a column says what kind of sheet this is.
TELLS: dict[str, dict[str, float]] = {
    "customers": {"account_owner": 2, "account_status": 2, "contact_name": 1, "contact_title": 1, "vertical": 1, "website": 1, "gstin": 1, "email": .5, "phone": .5},
    "orders": {"invoice_no": 4, "amount": 1.5, "line_amount": 2, "sku": 1, "item_name": 1, "qty": 1, "payment_status": 2, "hsn": 2, "unit_price": 1},
    "support": {"ticket_no": 4, "severity": 3, "subject": 2, "status": .5, "category": .5},
    "enquiries": {"rfq_no": 4, "est_value": 2, "channel": 2, "item_name": 1, "sku": 1, "qty": .8, "status": .5},
    "news": {"title": 3, "url": 2, "kind": 2, "excerpt": 2},
    "products": {"item_name": 2, "sku": 1.5, "price": 4, "category": 1, "hsn": .5},
}
PRODUCT_FIELDS = ["sku", "item_name", "category", "price", "hsn"]
MORE: dict[str, list[str]] = {
    "price": ["price", "unit price", "list price", "rate", "mrp", "selling price", "price inr", "price rs"],
    "name": ["bill to", "bill to party", "sold to", "firm", "firm name", "institute", "institution", "school", "customer company", "cust name", "company or institute"],
    "gstin": ["gst no of customer", "customer gstin", "party gstin", "gstin no", "gstin number"],
    "event_date": ["dt", "date of invoice", "bill date", "voucher date", "enquiry date", "inquiry date", "quote date", "opened", "opened on", "raised on", "customer since", "news date", "added on"],
    "item_name": ["product required", "requirement", "item description", "goods", "material", "product or service"],
    "amount": ["invoice total", "total amount", "bill amount", "amount inr", "amount rs", "amt", "total inr", "gross amount"],
    "line_amount": ["amount per line", "line value"],
    "city": ["place", "location city", "customer city", "billing city"], "kind": ["type", "category of news"],
    "phone": ["mob", "mobile no", "phone no", "contact no", "cell"],
    "email": ["mail id", "e mail id", "email address 1"],
    "contact_name": ["buyer name", "contact person name", "name of contact"],
    "vertical": ["type of business", "business type", "customer type", "line of business"],
    "subject": ["issue description", "complaint", "problem description", "details"],
    "title": ["headline", "news headline", "news"], "url": ["news link", "web link", "source link"], "excerpt": ["summary", "details", "news summary"],
    "est_value": ["approx value", "expected order value", "budget rs"], "rfq_no": ["enquiry id", "inquiry no", "inquiry id", "lead id", "rfq number"],
    "invoice_no": ["inv no", "inv number", "bill number", "invoice id", "order no", "order id", "order number"],
    "payment_status": ["payment received", "paid status"], "qty": ["nos", "qnty", "quantity ordered", "no of units"],
}
UNIT_PRICE = MORE["price"]
VAGUE = {"name", "id", "ref", "reference", "type", "status", "value", "total", "units", "item", "title", "role", "number", "date", "created", "score", "case", "paid", "web", "url", "link", "site"}
MAX_SHEETS, MAX_UNPACKED = 20, 120 * 1024 * 1024


# ============================================================================ reading
def read_sheets(filename: str, content: bytes, max_rows: int) -> list[tuple[str, list[list[str]]]]:
    name = (filename or "").lower()
    if name.endswith((".csv", ".tsv", ".txt")):
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if "\x00" in text[:4096]:
            raise ImportError_("This file is not readable as text. Save it as .xlsx or .csv")
        try:
            dialect: Any = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [[c[:2000] for c in r] for r in csv.reader(io.StringIO(text), dialect)]
        _too_many(len(rows), max_rows)
        return [(re.sub(r"\.\w+$", "", filename), rows)]
    if name.endswith(".xls"):
        raise ImportError_("This is the old Excel format. Open it in Excel and save it as .xlsx")
    if not name.endswith(".xlsx"):
        raise ImportError_("Upload an Excel workbook (.xlsx) or a .csv file")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ImportError_("The workbook is too large once unpacked. Split it into smaller files")
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except ImportError_:
        raise
    except Exception as e:
        raise ImportError_("This file could not be opened as an Excel workbook. If it has a password, remove it first") from e
    out, total = [], 0
    for ws in wb.worksheets[:MAX_SHEETS]:
        if ws.sheet_state != "visible":
            continue
        if hasattr(ws, "reset_dimensions"):  # some exporters write a wrong sheet size
            ws.reset_dimensions()
        rows = []
        for r in ws.iter_rows(values_only=True):
            cells = [_cell(v).strip() for v in r[:200]]
            rows.append(cells if any(cells) else [])
            total += bool(rows[-1])
            _too_many(total, max_rows)
        out.append((ws.title, rows))
    wb.close()
    return out


def _too_many(n: int, most: int) -> None:
    if n > most:
        raise ImportError_(f"The file has more than {most:,} rows. Split it into smaller files")


# ============================================================================ understanding
@lru_cache(maxsize=4)
def _names(_: int = 0) -> dict[str, list[str]]:
    out = {f: [f.replace("_", " ")] + s for f, s in SYNONYMS.items()}
    for f, s in MORE.items():
        out[f] = out.get(f, []) + s
    out["unit_price"] = ["unit price"] + UNIT_PRICE
    return out


@lru_cache(maxsize=20_000)
def _fits(header: str, field: str) -> float:
    """0 to 100: how well a heading names one of our fields."""
    if not header:
        return 0
    best = 0.0
    for s in _names()[field]:
        if header == s:
            return 100
        if len(header) >= 5 and len(s) >= 5 and (r := fuzz.ratio(header, s)) >= 86:
            best = max(best, r - 5)
        a, b = set(header.split()), set(s.split())
        if len(b) == 1 and s in VAGUE:
            continue  # 'Item name' is not the company's name
        if len(b) > 1 and b <= a or len(b) == 1 and b < a and len(a) <= 3 and len(s) > 3:
            best = max(best, 60 + 10 * len(b) - 3 * len(a - b))
    return best


def match_columns(headers: list[str], fields: list[str]) -> dict[str, str]:
    """Best heading for each field, strongest matches first; every column is used once."""
    pairs = sorted(((_fits(_norm_header(h), f), -fields.index(f), f, h) for h in headers for f in fields), key=lambda p: (-p[0], -p[1]))
    out: dict[str, str] = {}
    for score, _, f, h in pairs:
        if score >= 60 and f not in out and h not in out.values():
            out[f] = h
    return out


def _by_content(rows: list[dict[str, str]], headers: list[str], mapping: dict[str, str], fields: list[str]) -> dict[str, str]:
    """Columns whose heading says nothing, recognised by what they hold."""
    tests = {"gstin": lambda v: validate_gstin(v)["valid"], "email": lambda v: bool(EMAIL_RE.match(v)), "event_date": lambda v: not v.isdigit() and parse_date(v) is not None,
             "pin": lambda v: v.isdigit() and pins.lookup(v) is not None, "phone": lambda v: normalize_phone(v) is not None}
    found = {}
    for f, ok in tests.items():
        if f not in fields or f in mapping:
            continue
        for h in headers:
            if h in mapping.values() or h in found.values():
                continue
            seen = [r[h] for r in rows[:200] if r.get(h)]
            if len(seen) >= 3 and sum(map(ok, seen)) >= 0.8 * len(seen):
                found[f] = h
                break
    return found


def _fields(kind: str) -> list[str]:
    if kind == "products":
        return PRODUCT_FIELDS
    return fields_for(KINDS[kind]["source"]) + (["unit_price"] if kind == "orders" else [])


def _heading_row(rows: list[list[str]]) -> int | None:
    """The row that names most of our fields. Titles and blank rows above it are skipped."""
    best = (0, None)
    every = list(_names())
    for i, r in enumerate(rows[:25]):
        cells = [_norm_header(c) for c in r if c and len(c) < 60]
        n = sum(1 for c in cells if any(_fits(c, f) >= 60 for f in every))
        if n >= 2 and n > best[0]:
            best = (n, i)
    return best[1]


def understand(title: str, rows: list[list[str]], kind: str | None = None, mapping: dict[str, str] | None = None) -> dict[str, Any]:
    """What one sheet holds. ``kind`` and ``mapping`` are the user's own choices, when they made any."""
    at = _heading_row(rows)
    base = {"sheet": title, "rows": 0, "headers": [], "mapping": {}, "kind": None, "data": [], "first_row": 0}
    if at is None:
        return {**base, "skipped": "Empty sheet" if not any(rows) else "No heading row found. The first row should name the columns, such as Company, Date, Amount"}
    headers = _clean_headers(rows[at])
    data = [(n, dict(zip(headers, r))) for n, r in enumerate(rows[at + 1:], at + 2) if r]
    data = [(n, r) for n, r in data if any(r.values()) and not re.match(r"(?i)(grand )?total\b", next(v for v in r.values() if v))]
    if not data:
        return {**base, "headers": headers, "skipped": "No rows under the headings"}
    plain = [r for _, r in data]
    guess: dict[str, tuple[float, dict[str, str]]] = {}
    for k in KINDS:
        m = match_columns(headers, _fields(k))
        score = sum(w for f, w in TELLS[k].items() if f in m) + (3 if re.search(KINDS[k]["words"], title.lower()) else 0)
        if k == "products":
            score = score if "price" in m and "name" not in match_columns(headers, ["name"]) else 0
        elif "name" not in m:
            score = 0
        guess[k] = (score, m)
    if kind not in KINDS:
        kind = max(guess, key=lambda k: guess[k][0])
        if guess[kind][0] < 1 and "name" in guess["customers"][1]:
            kind = "customers"  # only names and places: a plain list of companies
        elif guess[kind][0] < 1:
            return {**base, "headers": headers, "rows": len(data), "skipped": "No company name column found, so its rows cannot be tied to a customer"}
    m = {f: h for f, h in (mapping if mapping is not None else guess[kind][1]).items() if f in _fields(kind) and h in headers}
    if mapping is None:
        m |= _by_content(plain, headers, m, _fields(kind))
    return {**base, "rows": len(data), "headers": headers, "mapping": m, "kind": kind, "data": data, "first_row": at + 1}


# ============================================================================ cleaning
_CITY_NAMES: dict[str, str] = {}


def _city(raw: str) -> str:
    """'Banglore' and 'bangalore' are Bengaluru. A town we do not know stays as typed."""
    if not _CITY_NAMES:
        for c in {*CITY_ALIASES.values(), *pins.CITY_DISTRICTS, *((p["district"] or "").lower() for p in pins.directory().values())}:
            if c:
                _CITY_NAMES[c] = c.title()
        _CITY_NAMES.update({old: new.title() for old, new in CITY_ALIASES.items()})
    t = re.sub(r"\s+", " ", raw).strip().lower()
    if t in _CITY_NAMES:
        return _CITY_NAMES[t]
    if len(t) >= 5:
        near = Counter()
        for c, good in _CITY_NAMES.items():
            if c[0] == t[0] and abs(len(c) - len(t)) <= 2 and (r := fuzz.ratio(t, c)) >= 84:
                near[good] = max(near[good], r)
        top = near.most_common(2)
        if top and (len(top) == 1 or top[0][1] - top[1][1] >= 4):
            return top[0][0]
    return raw.strip()


def _same_words(a: str, b: str) -> bool:
    """Every word that differs must itself look like a typing mistake: 'PLA filament' is not 'ABS filament'."""
    x, y = a.split(), b.split()
    left, right = [w for w in x if w not in y], [w for w in y if w not in x]
    if re.sub(r"(.)\1+", r"\1", "".join(x)) == re.sub(r"(.)\1+", r"\1", "".join(y)):
        return True  # one letter typed twice, also in a short code: 'MGG996R'
    if not left or not right:
        return "".join(x) == "".join(y) or not [w for w in left + right if len(w) > 2]
    return all(max(fuzz.ratio(w, v) for v in right) >= 70 and len(w) > 3 for w in left) and all(max(fuzz.ratio(w, v) for v in left) >= 70 for w in right) or "".join(x) == "".join(y)


def _spellings(counts: Counter, least: int = 90, fixed: set[str] = frozenset()) -> dict[str, str]:
    """Each spelling -> the usual one. Different numbers are always different things: 'Orin 8GB' is not 'Orin 16GB'."""
    def key(s: str) -> str:
        return " ".join(re.findall(r"[a-z]+|\d+", s.lower()))
    chosen: list[tuple[str, str, list[str]]] = []
    out: dict[str, str] = {}
    exact: dict[str, str] = {}
    for s, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        k = key(s)
        nums = sorted(re.findall(r"\d+", k))
        hit = exact.get(k) or (None if s in fixed else next((c for c, ck, cn in chosen if cn == nums and len(k) >= 6 and max(fuzz.ratio(k, ck), fuzz.token_sort_ratio(k, ck)) >= least and _same_words(k, ck)), None))
        if hit is None:
            chosen.append((s, k, nums))
        out[s] = exact[k] = hit or s
    return out


def _spread(recs: list[dict[str, Any]], field: str, label: str) -> None:
    ways = _spellings(Counter(r[field] for r in recs if r.get(field)), 88)
    for r in recs:
        if r.get(field) and ways[r[field]] != r[field]:
            r["_transformations"].append(f"{label}: '{r[field]}' read as '{ways[r[field]]}'")
            r[field] = ways[r[field]]


def _products(sheets: list[dict[str, Any]], recs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The price list, if the workbook has one. Also gives every order line the right product code, whatever the spelling."""
    prices: dict[str, dict[str, Any]] = {}
    code_of: dict[str, str] = {}
    for s in sheets:
        if s["kind"] != "products" or s.get("skipped"):
            continue
        m = s["mapping"]
        for _, row in s["data"]:
            get = lambda f: row.get(m.get(f, ""), "")  # noqa: E731
            name = re.sub(r"\s+", " ", get("item_name") or get("sku"))[:200]
            if not name:
                continue
            sku = (get("sku") or name)[:64].upper()
            prices[sku] = {"name": name, "category": get("category"), "price": parse_amount(get("price")) or 0.0, "hsn": re.sub(r"\D", "", get("hsn"))[:8]}
            code_of[name] = sku
    lines = [(r, ln) for r in recs for ln in (r["payload"].get("lines") or []) + (r["payload"].get("items") or [])]
    seen = Counter(ln["name"] for _, ln in lines)
    for _, ln in lines:
        if ln["sku"] != ln["name"][:64].upper():
            code_of.setdefault(ln["name"], ln["sku"])
    ways = _spellings(Counter({n: seen[n] + (100_000 if n in code_of else 0) for n in {*seen, *code_of}}), fixed=set(code_of) if prices else frozenset())
    for r, ln in lines:
        own_code = ln["sku"] != ln["name"][:64].upper()
        good = ways[ln["name"]]
        if own_code and ln["sku"] in prices:
            good = prices[ln["sku"]]["name"]
        if good != ln["name"]:
            r["_transformations"].append(f"product: '{ln['name']}' read as '{good}'")
            ln["name"] = good
        if not own_code:
            ln["sku"] = code_of.get(good) or good[:64].upper()
        if not ln.get("category") and ln["sku"] in prices:
            ln["category"] = prices[ln["sku"]]["category"] or None
    return prices


def clean(sheets: list[dict[str, Any]], known: set[str] = frozenset()) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Rows -> records. Each sheet gets its ``report``; ``known`` holds what is already stored, so nothing is added twice."""
    everything: list[dict[str, Any]] = []
    for s in sheets:
        s["report"] = {"kept": 0, "lines_joined": 0, "repeated": 0, "refused": [], "notes": []}
        if s.get("skipped") or s["kind"] == "products":
            s["report"]["kept"] = 0 if s.get("skipped") else s["rows"]
            continue
        source, rep = KINDS[s["kind"]]["source"], s["report"]
        price_col = s["mapping"].get("unit_price")
        mapping = {f: h for f, h in s["mapping"].items() if f != "unit_price"}
        first: dict[str, list[dict[str, Any]]] = defaultdict(list)
        same_row: set[str] = set()
        for n, row in s["data"]:
            finger = json.dumps(row, sort_keys=True)
            if finger in same_row:
                rep["repeated"] += 1
                continue
            same_row.add(finger)
            if price_col and "line_amount" not in mapping and "qty" in mapping:
                each, qty = parse_amount(row.get(price_col, "")), parse_amount(row.get(mapping["qty"], ""))
                if each is not None and qty:
                    row = {**row, "_line": f"{each * qty:.2f}"}
                    rec, errs, warns, _ = normalise_row(source, row, {**mapping, "line_amount": "_line"} | ({} if "amount" in mapping else {"amount": "_line"}))
                    rec["_raw"].pop("_line", None)
                    if rec["payload"].get("lines"):
                        rec["payload"]["lines"][0]["unit_price"] = each
                else:
                    rec, errs, warns, _ = normalise_row(source, row, mapping)
            else:
                rec, errs, warns, _ = normalise_row(source, row, mapping)
            rec["_row"], rec["_sheet"] = n, s["sheet"]
            if errs:
                rep["refused"].append({"row": n, "why": errs[0]})
                continue
            if rec.get("city") and (good := _city(rec["city"])) != rec["city"]:
                rec["_transformations"].append(f"city: '{rec['city']}' read as '{good}'")
                rec["city"] = good
            key = _dup_key(source, rec)
            if key and key in known:
                rep["repeated"] += 1
                continue
            mate = next((x for x in first[key] if name_similarity(x["name"], rec["name"]) >= 0.6), None) if key else None
            if mate and source == "ERP_GST_INVOICE" and rec["payload"].get("lines") and mate["payload"].get("lines"):
                mate["payload"]["lines"] += rec["payload"]["lines"]
                mate["_totals"].append(rec["payload"].get("amount"))
                rep["lines_joined"] += 1
                continue
            if mate:
                rep["repeated"] += 1
                continue
            if key and first[key]:
                rep["notes"].append(f"Row {n}: {rec['payload'].get('invoice_no') or 'this number'} is also used by {first[key][0]['name']}. Both were kept")
            rec["_totals"] = [rec["payload"].get("amount")]
            rec["_warnings"] = warns
            rec["_by_line"] = "line_amount" in mapping or bool(price_col and "qty" in mapping)
            if key:
                first[key].append(rec)
            everything.append(rec)
            rep["kept"] += 1
    for r in everything:
        _total(r)
    prices = _products(sheets, everything)
    _spread(everything, "vertical", "industry")
    return everything, prices


def _total(r: dict[str, Any]) -> None:
    """What an invoice of several rows adds up to. The same total repeated on every row is one total, not many."""
    totals = r.pop("_totals")
    by_line = r.pop("_by_line")
    lines = r["payload"].get("lines") or []
    if len(lines) < 2 or r["source"] != "ERP_GST_INVOICE":
        return
    if by_line:
        r["payload"]["amount"] = round(sum(float(x["amount"]) for x in lines), 2)
    elif len(set(totals)) == 1 and totals[0]:
        for x in lines:
            x["amount"] = round(totals[0] / len(lines), 2)
        r["_transformations"].append(f"amount: the invoice total was repeated on {len(lines)} rows and is counted once")
    else:
        r["payload"]["amount"] = round(sum(t or 0 for t in totals), 2)


FRIENDLY = {"state_code": "State worked out", "event_date": "Dates written one way", "phone": "Phone numbers written one way", "city": "City names corrected", "vertical": "Industry names corrected", "industry": "Industry names corrected",
            "product": "Product names corrected", "gstin quarantined": "Wrong GST number, so it is not used", "email": "E-mail addresses tidied", "gstin": "GST numbers tidied", "pin": "PIN codes tidied", "date": "Missing dates filled"}


def _groups(texts: list[tuple[str, int]]) -> list[dict[str, Any]]:
    """The same kind of remark once, with a count and an example."""
    by: dict[str, dict[str, Any]] = {}
    for t, row in texts:
        head = t.split(":")[0].split("(")[0].strip()
        g = by.setdefault(head, {"what": FRIENDLY.get(head.lower(), head[0].upper() + head[1:].replace("_", " ")), "count": 0, "example": t, "row": row})
        g["count"] += 1
    return sorted(by.values(), key=lambda g: -g["count"])


# ============================================================================ the two steps the screen uses
def _open(filename: str, content: bytes, max_rows: int, choices: dict[str, Any] | None) -> list[dict[str, Any]]:
    choices = choices or {}
    out = []
    for title, rows in read_sheets(filename, content, max_rows):
        c = choices.get(title) or {}
        if c.get("kind") == "skip":
            out.append({"sheet": title, "rows": sum(map(bool, rows)), "headers": [], "mapping": {}, "kind": "skip", "data": [], "first_row": 0, "skipped": "You chose to leave this sheet out"})
        else:
            out.append(understand(title, rows, c.get("kind"), c.get("mapping")))
    return out


def _known(conn: db.Conn) -> set[str]:
    out = {f"{r['source']}:{r['external_id']}".lower() for r in conn.execute("SELECT source, external_id FROM raw_records WHERE external_id IS NOT NULL").fetchall()}
    for k in KINDS.values():
        if k["source"]:
            out |= _natural_keys(conn, k["source"])
    return out


def preview(conn: db.Conn, filename: str, content: bytes, max_rows: int, choices: dict[str, Any] | None = None, mode: str = "replace") -> dict[str, Any]:
    """Everything the user should see before loading. Stores nothing."""
    sheets = _open(filename, content, max_rows, choices)
    recs, prices = clean(sheets, _known(conn) if mode == "add" else frozenset())
    dates = sorted(r["event_date"] for r in recs if r.get("event_date") and r["source"] == "ERP_GST_INVOICE") or sorted(r["event_date"] for r in recs if r.get("event_date") and r["source"] != "PUBLIC_EVIDENCE")
    out = []
    for s in sheets:
        mine = [r for r in recs if r["_sheet"] == s["sheet"]]
        out.append({"sheet": s["sheet"], "kind": s["kind"], "label": KINDS[s["kind"]]["label"] if s["kind"] in KINDS else None, "rows": s["rows"], "headers": s["headers"], "mapping": s["mapping"],
                    "fields": _fields(s["kind"]) if s["kind"] in KINDS else [], "skipped": s.get("skipped"), "unused": [h for h in s["headers"] if h not in s["mapping"].values()],
                    **{k: s["report"][k] for k in ("kept", "lines_joined", "repeated", "notes")}, "refused": s["report"]["refused"][:50], "refused_total": len(s["report"]["refused"]),
                    "tidied": _groups([(t, r["_row"]) for r in mine for t in r["_transformations"]]), "warnings": _groups([(w, r["_row"]) for r in mine for w in r["_warnings"]]),
                    "sample": [d for _, d in s["data"][:4]]})
    usable = [s for s in out if not s["skipped"]]
    return {"filename": filename, "sheets": out, "kinds": [{"key": k, "label": v["label"]} for k, v in KINDS.items()], "records": len(recs),
            "companies_named": len({r["name"] for r in recs}), "products": len({ln["sku"] for r in recs for ln in (r["payload"].get("lines") or [])} | set(prices)),
            "from": dates[0] if dates else None, "to": dates[-1] if dates else None, "ok": bool(recs),
            "problem": None if recs else "Every row of this file is already loaded" if any(s["repeated"] for s in out) else "Nothing in this file could be used" + ("" if usable else ". Check that each sheet has a heading row with a company name column")}


def load(conn: db.Conn, filename: str, content: bytes, max_rows: int, mode: str, choices: dict[str, Any] | None, user_id: int | None) -> dict[str, Any]:
    """Store the workbook and run every step on it. ``replace`` removes the customer data that was there; ``add`` keeps it."""
    sheets = _open(filename, content, max_rows, choices)
    recs, prices = clean(sheets, _known(conn) if mode == "add" else frozenset())
    if not recs:
        raise ImportError_("Every row of this file is already loaded, so nothing was changed" if any(s.get("report", {}).get("repeated") for s in sheets) else "Nothing in this file could be used, so nothing was changed")
    own = [r["event_date"] for r in recs if r.get("event_date") and r["source"] != "PUBLIC_EVIDENCE"]
    last = max((d for d in own if d <= date.today().isoformat()), default=date.today().isoformat())
    for r in recs:
        if not r.get("event_date"):
            r["event_date"] = last
            r["_transformations"].append("date: none given, so the last day in the file is used")
    with _LOCK:
        try:
            if mode == "replace":
                empty(conn)
            now, sha = iso(), hashlib.sha256(content).hexdigest()
            for s in sheets:
                mine = [r for r in recs if r["_sheet"] == s["sheet"]]
                if not mine:
                    continue
                rep = s["report"]
                conn.execute("INSERT INTO import_batches(source, channel, filename, file_sha256, status, mapping, row_count, accepted, rejected, warnings, created_by, created_at, committed_at, summary) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (KINDS[s["kind"]]["source"], "file", f"{filename} · {s['sheet']}"[:255], sha, "committed", json.dumps(s["mapping"]), s["rows"], rep["kept"],
                                                                     len(rep["refused"]) + rep["repeated"], sum(bool(r["_warnings"]) for r in mine), user_id, now, now, json.dumps({"headers": s["headers"]})))
                bid = int(conn.execute("SELECT MAX(id) AS m FROM import_batches").fetchone()["m"])
                ingest_records(conn, [{k: v for k, v in r.items() if k not in ("_row", "_sheet", "_warnings")} | {"_origin": "imported"} for r in mine], origin="imported", batch_id=bid, commit=False)
            if prices:
                db.set_meta(conn, "price_list", {**(db.get_meta(conn, "price_list", None) or {}), **prices})
            db.set_meta(conn, "seeded_once", True)
            run_pipeline(conn)
        except BaseException:  # all or nothing: the data that was there is still there
            conn.rollback()
            forget()
            raise
    m = get_state(conn).metrics
    return {"filename": filename, "mode": mode, "records": m["raw_records"], "possible_pairs": m["blocking"]["naive_pairs"], "compared": m["blocking"]["candidate_pairs"], "customers": m["resolved_accounts"],
            "prospects": m["prospects"], "unresolved": m["unresolved_fragments"], "products": len(dataset.CATALOG), "industries": len(dataset.INDUSTRIES), "as_of": dataset.today().isoformat()}


def empty(conn: db.Conn) -> None:
    """Remove the customer data. People whose data was erased on request stay erased: that list is kept."""
    for t in RESET_TABLES:
        if t not in ("privacy_suppressions", "meta"):
            conn.execute(f"DELETE FROM {t}")  # noqa: S608 - fixed table names
    for key in ("price_list", "dataset", "radar"):
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    forget()
