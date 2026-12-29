"""Public news intelligence from RSS / Atom feeds the operator chooses.

* Only feeds an administrator adds are fetched; SUTRA ships with none, so nothing is
  presented as news that did not come from a configured publisher.
* Every item keeps its source URL and publication date and is stored as ``unverified``.
* Items are classified by transparent keyword rules (Funding, Grant, Accelerator, Hiring,
  Launch, Expansion) and matched to known accounts by distinctive name tokens.
* Duplicates are dropped by URL and by normalised headline (syndicated copies).
* Only high-confidence matches are linked automatically; the rest wait for a person.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from defusedxml import ElementTree as ET

from . import database as db
from .connectors import ConnectorError, Http, HttpPolicy, guard_url
from .entity_resolution import LEGAL_STOP, normalize_name
from .security import iso

KIND_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("Funding", re.compile(r"\b(raises?|raised|funding|series [a-e]|seed round|pre-series|investment of|crore round|backed by)\b", re.I)),
    ("Grant", re.compile(r"\b(grant|birac|meity|dst|idex|startup india seed|government scheme|sanctioned|awarded)\b", re.I)),
    ("Accelerator", re.compile(r"\b(accelerator|incubat\w*|cohort|selected for|bootcamp)\b", re.I)),
    ("Hiring", re.compile(r"\b(hiring|hires?|recruit\w*|job openings|headcount)\b", re.I)),
    ("Tender", re.compile(r"\b(tenders?|l1 bidder|bid (won|awarded)|request for proposal)\b", re.I)),
    ("Import", re.compile(r"\b(imports?|importing|bill of entry|customs shipment)\b", re.I)),
    ("Launch", re.compile(r"\b(launch(es|ed)?|unveil\w*|introduc\w*|rolls out)\b", re.I)),
    ("Expansion", re.compile(r"\b(expan\w*|new (facility|plant|factory|office|campus)|manufacturing unit|inaugurat\w*|sets up)\b", re.I)),
]
RELEVANCE = re.compile(r"\b(robot\w*|drone\w*|uav|lidar|jetson|nvidia|ai|artificial intelligence|machine vision|automation|"
                       r"embedded|iot|pcb|3d print\w*|autonomous|computer vision|edge ai|ros2?)\b", re.I)
GENERIC = LEGAL_STOP | {"robotics", "technologies", "tech", "solutions", "labs", "ai", "automation", "india", "innovations",
                        "industries", "engineering", "aerospace", "systems", "dynamics", "works", "group"}
AUTO_LINK = 0.95  # only a verbatim multi-token distinctive name match links without a reviewer


def classify(text: str) -> list[str]:
    return [k for k, rx in KIND_RULES if rx.search(text)]


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (t or "").lower()).strip()


def parse_feed(xml_bytes: bytes) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(xml_bytes)
    except Exception as e:
        raise ConnectorError(f"Feed is not valid XML: {type(e).__name__}") from e
    items = []
    tag = lambda el: el.tag.split("}", 1)[-1]  # noqa: E731
    for el in root.iter():
        if tag(el) not in ("item", "entry"):
            continue
        d: dict[str, Any] = {}
        for c in el:
            t = tag(c)
            if t == "title":
                d["title"] = (c.text or "").strip()
            elif t == "link":
                d["url"] = (c.get("href") or c.text or "").strip()
            elif t in ("description", "summary", "content") and "summary" not in d:
                d["summary"] = re.sub(r"<[^>]+>", " ", c.text or "").strip()[:2000]
            elif t in ("pubDate", "published", "updated", "date") and "published" not in d:
                d["published"] = _date(c.text)
            elif t == "guid":
                d["guid"] = (c.text or "").strip()
        if d.get("title") and d.get("url", "").startswith(("http://", "https://")):
            items.append(d)
    return items


def _date(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def match_account(text: str, accounts: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, float, str]:
    """Match by the account's distinctive name tokens appearing as a phrase in the headline/summary."""
    hay = " " + " ".join(normalize_name(text)) + " "
    best, best_score, why = None, 0.0, ""
    for a in accounts:
        toks = [t for t in normalize_name(a["name"]) if t not in GENERIC and len(t) > 2]
        if not toks:
            continue
        phrase = " " + " ".join(toks) + " "
        if phrase in hay:
            score = 0.95 if len(toks) >= 2 else 0.8
            reason = f"Distinctive name '{' '.join(toks)}' appears verbatim"
        else:
            hits = [t for t in toks if f" {t} " in hay]
            if len(toks) >= 2 and len(hits) >= 2:
                score, reason = 0.65, f"Name tokens {hits} appear separately"
            else:
                continue
        if score > best_score:
            best, best_score, why = a, score, reason
    return best, best_score, why


def fetch_source(conn: db.Conn, source_id: int, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    from .pipeline import get_state
    src = conn.execute("SELECT * FROM news_sources WHERE id = ?", (source_id,)).fetchone()
    if not src:
        raise LookupError("News source not found")
    http = Http(HttpPolicy(timeout=15, retries=2), transport=transport)
    try:
        guard_url(src["url"])
        resp = http.request("GET", src["url"], headers={"Accept": "application/rss+xml, application/atom+xml, application/xml"})
        if resp.status_code >= 400:
            raise ConnectorError(f"HTTP {resp.status_code}")
        if len(resp.content) > 5_000_000:
            raise ConnectorError("Feed larger than 5 MB")
        items = parse_feed(resp.content)
    except ConnectorError as e:
        conn.execute("UPDATE news_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?", (iso(), f"error: {e}"[:255], source_id))
        conn.commit()
        return {"status": "failed", "error": str(e)}
    finally:
        http.close()
    st = get_state(conn)
    accounts = [a for a in st.accounts.values() if a["kind"] in ("account", "prospect")]
    added = dup = linked = 0
    for it in items:
        uh = hashlib.sha256(it["url"].encode()).hexdigest()
        th = hashlib.sha256(_norm_title(it["title"]).encode()).hexdigest()
        if conn.execute("SELECT 1 FROM news_items WHERE url_hash = ? OR title_hash = ?", (uh, th)).fetchone():
            dup += 1
            continue
        text = f"{it['title']} {it.get('summary', '')}"
        kinds = classify(text)
        acc, score, why = match_account(text, accounts)
        relevant = bool(RELEVANCE.search(text))
        conn.execute("INSERT INTO news_items(source_id, url, url_hash, title_hash, title, summary, published_at, fetched_at, kinds, "
                     "matched_account_id, match_score, match_detail, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (source_id, it["url"][:1000], uh, th, it["title"][:500], it.get("summary"), it.get("published"), iso(),
                      json.dumps(kinds), acc["account_id"] if acc else None, score or None,
                      json.dumps({"reason": why, "relevant_keywords": relevant}), "unverified"))
        added += 1
        if acc and score >= AUTO_LINK and kinds:
            nid = int(conn.execute("SELECT id FROM news_items WHERE url_hash = ?", (uh,)).fetchone()["id"])
            link_item(conn, nid, acc["account_id"], auto=True)
            linked += 1
    conn.execute("UPDATE news_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?",
                 (iso(), f"ok: {added} new, {dup} duplicate, {linked} linked", source_id))
    conn.commit()
    if linked:
        from .jobs import request_pipeline
        request_pipeline()
    return {"status": "ok", "fetched": len(items), "added": added, "duplicates": dup, "auto_linked": linked}


def link_item(conn: db.Conn, item_id: int, account_id: int | None, auto: bool = False,
              company_name: str | None = None, city: str | None = None) -> dict[str, Any]:
    """Attach a news item to an account (or create a prospect) as a PUBLIC_EVIDENCE record.
    The record says plainly that it is an unverified third-party report."""
    from .pipeline import get_state, ingest_records
    it = conn.execute("SELECT * FROM news_items WHERE id = ?", (item_id,)).fetchone()
    if not it:
        raise LookupError("News item not found")
    if it["record_id"]:
        return {"record_id": it["record_id"], "already_linked": True}
    st = get_state(conn)
    if account_id is not None:
        acc = st.accounts.get(account_id)
        if not acc:
            raise LookupError("Account not found")
        anchor = st.records[acc["anchor"]]
        base = {"name": acc.get("legal_name") or acc["name"], "gstin": None, "email": None,
                "website": acc.get("website") or (acc.get("domain") if acc.get("domain") and "." in str(acc.get("domain")) else None),
                "city": acc.get("city"), "pin": acc.get("pin"), "state_code": acc.get("state_code"), "vertical": acc.get("vertical")}
        if not base["website"] and anchor.get("email") and "@" in anchor["email"]:
            base["website"] = anchor["email"].split("@", 1)[1]
    elif company_name:
        base = {"name": company_name.strip()[:255], "city": city}
    else:
        raise ValueError("Choose an account or give a company name")
    kinds = json.loads(it["kinds"] or "[]")
    rec = {**base, "source": "PUBLIC_EVIDENCE", "event_date": (it["published_at"] or it["fetched_at"])[:10],
           "_external_id": it["url"][:255],
           "payload": {"kind": kinds[0] if kinds else "News", "title": it["title"], "excerpt": (it["summary"] or "")[:600],
                       "url": it["url"], "confidence": float(it["match_score"] or 0.6) if account_id else 0.5,
                       "verification": "unverified", "news_item_id": item_id, "all_kinds": kinds,
                       "linked_by": "auto (name match)" if auto else "reviewer"},
           "_raw": {"title": it["title"], "url": it["url"], "published_at": it["published_at"]},
           "_transformations": [f"news item {item_id} linked {'automatically' if auto else 'by reviewer'}"]}
    ins = ingest_records(conn, [rec], origin="news")[0]
    if account_id is not None:
        # Explicit, auditable link to the account's anchor record (not left to fuzzy matching).
        a, b = sorted((ins["record_id"], acc["anchor"]))
        conn.execute("INSERT INTO review_decisions(action, rec_a, rec_b, note, created_at, reason) VALUES (?,?,?,?,?,?)",
                     ("approve", a, b, f"News item {item_id} linked {'automatically (verbatim name match)' if auto else 'by reviewer'}",
                      iso(), "news-link"))
    conn.execute("UPDATE news_items SET status = 'linked', record_id = ?, matched_account_id = COALESCE(?, matched_account_id) WHERE id = ?",
                 (ins["record_id"], account_id, item_id))
    conn.commit()
    return {"record_id": ins["record_id"], "ev": ins["ev"]}
