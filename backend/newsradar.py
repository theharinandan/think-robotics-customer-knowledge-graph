"""Project Radar: business news in, possible new customers out.

    fetch     public news feeds of Indian business and technology sites, plus a news API when a key is set
    sort      what happened (funding, new plant, tender, grant, launch, hiring) and is it near what we sell
    name      the company the headline is about
    check     a customer already? then it is a reason to call them. Someone new? then a possible customer
    score     50 for the event and its age, 35 for how close the work is to our products, 15 for naming a product or a city we serve

Only the headline, a short summary, the link and the date are kept. Nothing about our customers is sent anywhere: requests contain
a fixed list of industry words at most. News is never treated as checked fact.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from . import database as db
from . import dataset, pins
from .connectors import ConnectorError, guard_url
from .entity_resolution import CITY_ALIASES, name_similarity, normalize_name
from .needs import _s, ago, mentioned
from .news import _date, _norm_title, classify, link_item, match_account, parse_feed
from .security import iso

log = logging.getLogger("sutra.news")
FEEDS = [("Inc42", "https://inc42.com/feed/"), ("Entrackr", "https://entrackr.com/rss"), ("YourStory", "https://yourstory.com/feed"), ("IndianWeb2", "https://indianweb2.com/feeds/posts/default"),
         ("BusinessLine Companies", "https://www.thehindubusinessline.com/companies/feeder/default.rss"), ("Analytics India Magazine", "https://analyticsindiamag.com/feed/"),
         ("Startup Story", "https://startupstorymedia.com/feed/"), ("The Tech Panda", "https://thetechpanda.com/feed/")]
QUERY = '(robotics OR drone OR "industrial automation" OR "robotics lab") AND (raises OR funding OR plant OR tender OR launches)'
EVENT = {"Tender": 50, "Expansion": 46, "Funding": 46, "Grant": 44, "Import": 40, "Launch": 34, "Accelerator": 34, "Hiring": 32}
CORE = re.compile(r"\b(robot\w*|cobots?|drones?|uavs?|unmanned|lidar|autonomous (?:vehicle|mobile|system)\w*|industrial automation|factory automation|machine vision|computer vision|3d[- ]print\w*|additive manufactur\w*|edge ai|warehouse automation|mechatronic\w*|agritech drones?|tinkering lab\w*)\b", re.I)
NEAR = re.compile(r"\b(deep-?tech|defen[cs]e-?tech|space-?tech|rocket\w*|satellite\w*|semiconductor\w*|chip(?:s|maker)?|electronics|manufactur\w*|factory|plant|precision|laser|electric vehicle\w*|evs?|batter(?:y|ies)|medical device\w*|med-?tech|surgical|hardware|iot|sensors?|embedded|engineering college|aerospace)\b", re.I)
OTHER = re.compile(r"\b(food\w*|ice cream|restaurants?|financ(?:e|ing)|bank\w*|loans?|fund(?=\s)|capital|partners invests|insur\w*|fashion|beauty|real estate|movie|cricket|ipo|stocks?|shares?|dividend|q[1-4])\b", re.I)
VERB = (r"(?:raises?|raised|secures?|secured|bags?|bagged|gets?|receives?|received|wins?|won|closes|lands|nets|launch(?:es|ed)?|unveils?|opens?|opened|inaugurates?|sets? up|to set up|to open|to invest|to build|invests?|plans?|expands?|to expand|"
        r"designs?|builds?|develops?|partners?|signs?|begins?|starts?|hires?|is hiring|to hire|targets?|acquires?|invites|floats|moves ahead)")
LEAD_IN = re.compile(r"^.*?\b(?:start-?up|firm|maker|company|platform|brand|unicorn|venture|major|giant|manufacturer|provider)\s+(?=[A-Z0-9])")
NOT_A_NAME = {"india", "indian", "government", "govt", "centre", "center", "how", "why", "what", "who", "when", "the", "a", "an", "this", "these", "here", "top", "over", "from", "new", "startup", "startups", "funding", "ministry", "cabinet", "rbi", "sebi", "union", "state",
              "karnataka", "tamil", "nadu", "maharashtra", "telangana", "kerala", "gujarat", "small", "big", "more", "students", "nikhil", "budget", "weekly", "exclusive", "breaking", "inside", "meet", "china", "us", "global", "investors", "founders", "best"}


def company(title: str) -> str | None:
    """'Exclusive: Defence-tech startup UNMANND raises $5 Mn' -> UNMANND. No clear name gives nothing, never a guess."""
    t = re.sub(r"\s+", " ", title).strip()
    t = re.sub(r"^(?:exclusive|breaking|funding alert|scoop|report)\s*[:|-]\s*", "", t, flags=re.I)
    m = re.match(rf"^(.{{2,90}}?)\s+{VERB}\b", t, re.I) or re.match(r"^(.{2,60}?)[’']s\s+(?:[₹$?]|rs)", t, re.I)
    if not m:
        return None
    n = LEAD_IN.sub("", m[1]).split(":")[-1].strip(" ,'\"‘’“”")
    n = re.sub(r"^(?:[\w-]+-(?:based|backed|incubated|led|founded|funded)\s+)+", "", n)
    n = re.sub(r"^.*?\bstart-?up\s+(?=[A-Z])", "", n, flags=re.I)
    n = re.split(r",|\s+(?:and|with|co-founded|which|that|after)\s+", n)[0].strip()
    words = n.split()
    if not 1 <= len(words) <= 5 or not re.match(r"[A-Z0-9]", words[0]) or words[0].lower().rstrip("’'s") in NOT_A_NAME or words[-1].lower() in NOT_A_NAME:
        return None
    if sum(w[0].isupper() or w[0].isdigit() or w.lower() in ("of", "the", "&") for w in words) < len(words) or len(n) < 3:
        return None
    return n


def _city(text: str) -> str | None:
    low = text.lower()
    for c in {*CITY_ALIASES, *CITY_ALIASES.values(), *pins.CITY_DISTRICTS}:
        if re.search(rf"\b{re.escape(c)}\b", low):
            return CITY_ALIASES.get(c, c).title()
    return None


def judge(item: dict[str, Any]) -> dict[str, Any]:
    """What one news item is worth to us, with the reason for every point."""
    text = f"{item['title']}. {item.get('summary') or ''}"
    kinds = [k for k in classify(item["title"]) if k in EVENT] or [k for k in classify(text) if k in EVENT]
    core, near = CORE.search(text), NEAR.search(item["title"])  # wide words such as "plant" count only in the headline
    if OTHER.search(item["title"]) and not CORE.search(item["title"]):
        core = near = None
    when = (item.get("published_at") or item.get("published") or iso())[:10]
    age = max(0, (datetime.now(timezone.utc).date() - datetime.fromisoformat(when).date()).days)
    kind = max(kinds, key=EVENT.get) if kinds else None
    named, city = mentioned(text), _city(text)
    parts = [{"name": "What happened", "max": 50, "score": round(EVENT[kind] * (1 if age <= 14 else 0.8 if age <= 45 else 0.5)) if kind else 0, "text": f"{kind}, {ago(age)}" if kind else "No buying event found"},
             {"name": "Close to what we sell", "max": 35, "score": 35 if core else 18 if near else 0, "text": f"The text says “{(core or near)[0]}”" if core or near else "Nothing about our kind of products"},
             {"name": "Names a product or a city", "max": 15, "score": min(15, 9 * bool(named) + 6 * bool(city)), "text": ", ".join([*(dataset.CATALOG[s]["name"] for s in named[:1]), *([city] if city else [])]) or "Neither is named"}]
    return {"company": company(item["title"]), "kind": kind, "city": city, "products": named, "parts": parts, "score": sum(p["score"] for p in parts), "related": bool(core or near), "days": age}


# ============================================================================ fetching
def ensure_sources(conn: db.Conn) -> None:
    have = {r["url"] for r in conn.execute("SELECT url FROM news_sources").fetchall()}
    for name, url in FEEDS:
        if url not in have:
            conn.execute("INSERT INTO news_sources(name, url, kind, enabled, created_at) VALUES (?,?,?,?,?)", (name, url, "rss", True, iso()))
    conn.commit()


def _get(url: str, **kw: Any) -> httpx.Response:
    guard_url(url)
    r = httpx.get(url, timeout=12, headers={"User-Agent": "Mozilla/5.0 (compatible; business news reader)", **kw.pop("headers", {})}, **kw)
    for _ in range(3):  # every redirect is checked too
        if r.status_code not in (301, 302, 307, 308):
            break
        to = str(httpx.URL(url).join(r.headers.get("location", "")))
        guard_url(to)
        url, r = to, httpx.get(to, timeout=12, headers={"User-Agent": "Mozilla/5.0 (compatible; business news reader)"})
    if r.status_code >= 400:
        raise ConnectorError(f"HTTP {r.status_code}")
    if len(r.content) > 5_000_000:
        raise ConnectorError("Feed larger than 5 MB")
    return r


def _feed(src: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    try:
        return src, parse_feed(_get(src["url"]).content), None
    except (ConnectorError, httpx.HTTPError) as e:
        return src, [], str(e)[:200] or type(e).__name__


def apis() -> list[dict[str, Any]]:
    """News APIs switched on by an environment variable. Keys are read here and never stored or shown."""
    out = []
    if os.environ.get("SUTRA_NEWSAPI_KEY"):
        out.append({"id": None, "name": "NewsAPI", "call": lambda: [{"title": a.get("title"), "url": a.get("url"), "summary": a.get("description"), "published": _date(a.get("publishedAt"))} for a in _get(
            "https://newsapi.org/v2/everything", params={"q": QUERY + " AND India", "language": "en", "sortBy": "publishedAt", "pageSize": 100}, headers={"X-Api-Key": os.environ["SUTRA_NEWSAPI_KEY"]}).json().get("articles", [])]})
    if os.environ.get("SUTRA_GNEWS_KEY"):
        out.append({"id": None, "name": "GNews", "call": lambda: [{"title": a.get("title"), "url": a.get("url"), "summary": a.get("description"), "published": _date(a.get("publishedAt"))} for a in _get(
            "https://gnews.io/api/v4/search", params={"q": "robotics OR drone OR automation", "country": "in", "lang": "en", "max": 50, "apikey": os.environ["SUTRA_GNEWS_KEY"]}).json().get("articles", [])]})
    return out


def _api(src: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    try:
        return src, [i for i in src["call"]() if i["title"] and str(i["url"]).startswith("http")], None
    except (ConnectorError, httpx.HTTPError, ValueError) as e:
        log.warning("%s failed: %s", src["name"], type(e).__name__)  # the message may hold the key, so it is not logged
        return src, [], f"{src['name']} did not answer ({type(e).__name__})"


def refresh(conn: db.Conn) -> dict[str, Any]:
    """Read every source once. A source that fails is reported and the others still count."""
    ensure_sources(conn)
    rows = [dict(r) for r in conn.execute("SELECT * FROM news_sources WHERE enabled = ?", (True,)).fetchall()]
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(_feed, rows)) + list(ex.map(_api, apis()))
    seen_u = {r["url_hash"] for r in conn.execute("SELECT url_hash FROM news_items").fetchall()}
    seen_t = {r["title_hash"] for r in conn.execute("SELECT title_hash FROM news_items").fetchall()}
    added, new, failed = 0, [], []
    oldest = (datetime.now(timezone.utc) - timedelta(days=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for src, items, err in got:
        n = 0
        for it in items:
            uh, th = (hashlib.sha256(x.encode()).hexdigest() for x in (it["url"], _norm_title(it["title"])))
            if uh in seen_u or th in seen_t or (it.get("published") or iso()) < oldest:
                continue
            seen_u.add(uh); seen_t.add(th)
            new.append((src["id"], it["url"][:1000], uh, th, it["title"][:500], (it.get("summary") or "")[:400], it.get("published"), iso(), json.dumps(classify(it["title"])), json.dumps({"from": src["name"]}), "unverified"))
            n += 1
        added += n
        if err:
            failed.append({"name": src["name"], "why": err})
        if src["id"]:
            conn.execute("UPDATE news_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?", (iso(), f"error: {err}"[:255] if err else f"ok: {n} new of {len(items)}", src["id"]))
    conn.executemany("INSERT INTO news_items(source_id, url, url_hash, title_hash, title, summary, published_at, fetched_at, kinds, match_detail, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)", new)
    db.set_meta(conn, "news_read_at", iso())
    conn.commit()
    return {"sources": len(got), "failed": failed, "added": added}


# ============================================================================ the page
def board(conn: db.Conn, state: Any) -> dict[str, Any]:
    ensure_sources(conn)
    rows = conn.execute("SELECT n.*, s.name AS source_name FROM news_items n LEFT JOIN news_sources s ON s.id = n.source_id WHERE n.status <> 'dismissed' ORDER BY COALESCE(n.published_at, n.fetched_at) DESC LIMIT 600").fetchall()
    known = [a for a in state.accounts.values() if a["kind"] == "account" and a["invoices"]]
    listed = [a for a in state.accounts.values() if not (a["kind"] == "account" and a["invoices"])]
    fresh, ours, other = [], [], 0
    for r in rows:
        j = judge(dict(r))
        x = {"id": r["id"], "title": r["title"], "summary": re.sub(r"\s+", " ", r["summary"] or "")[:220], "url": r["url"], "source": r["source_name"] or json.loads(r["match_detail"] or "{}").get("from"), "date": (r["published_at"] or r["fetched_at"])[:10], "saved": bool(r["record_id"]), **j}
        x["products"] = [dataset.CATALOG[s]["name"] for s in j["products"]]
        hit, sure, _ = match_account(r["title"], known)
        if hit and sure >= 0.95 or (j["company"] and (hit := next((a for a in known if name_similarity(a["name"], j["company"]) >= 0.93 and len(normalize_name(j["company"])) > 1), None))):
            ours.append({**x, "account": {"account_id": hit["account_id"], "name": hit["name"]}})
        elif j["company"] and j["kind"] and j["related"]:
            twin = next((a for a in listed if name_similarity(a["name"], j["company"]) >= 0.93), None)
            fresh.append({**x, "account": {"account_id": twin["account_id"], "name": twin["name"]} if twin else None})
        else:
            other += 1
    seen: set[str] = set()  # the same event reported by several sites is shown once
    best = []
    for x in sorted(fresh, key=lambda x: (-x["score"], x["days"], x["id"])):
        k = " ".join(normalize_name(x["company"]))
        if k in seen:
            continue
        seen.add(k)
        x["also_in"] = sorted({y["source"] for y in fresh if " ".join(normalize_name(y["company"])) == k and y["source"] != x["source"]})
        best.append(x)
    at = db.get_meta(conn, "news_read_at")
    old = not at or at < (datetime.now(timezone.utc) - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"new": best[:60], "ours": ours[:30], "read": len(rows), "not_related": other, "read_at": at, "stale": old or not rows, "apis": [a["name"] for a in apis()],
            "sources": [{"name": r["name"], "status": r["last_status"], "at": r["last_fetched_at"]} for r in conn.execute("SELECT * FROM news_sources WHERE enabled = ? ORDER BY id", (True,)).fetchall()]}


def keep(conn: db.Conn, item_id: int) -> dict[str, Any]:
    """Put the company in Lead discovery, with the news as its evidence. The name comes from the stored headline, not from the browser."""
    it = conn.execute("SELECT * FROM news_items WHERE id = ?", (item_id,)).fetchone()
    if not it:
        raise LookupError("News item not found")
    j = judge(dict(it))
    if not j["company"]:
        raise ValueError("No company name was found in this headline")
    if j["kind"]:
        conn.execute("UPDATE news_items SET kinds = ? WHERE id = ?", (json.dumps([j["kind"]]), item_id))
    return link_item(conn, item_id, None, company_name=j["company"], city=j["city"])
