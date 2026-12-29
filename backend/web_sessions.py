"""Website visits: who is looking at what right now, and how sure we are that it is them.

A visit is linked to an account only on evidence that identifies a company. A shared network
(campus, incubator, mobile carrier) is reported as shared and never used as proof.
"""
from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from . import database as db
from .hashing import hash_ip
from .seed_data import CATALOG, FREEMAIL, RESELLER_DOMAINS, SEED, SYNTHETIC_REFERENCE_DATE, VERTICAL_POOL

BLOCKED = FREEMAIL | RESELLER_DOMAINS
C_CONTACT, C_DOMAIN, C_FREEMAIL_SEEN, C_NETWORK = 0.95, 0.85, 0.70, 0.55


_SYSTEMS = [("Android", "Android"), ("iPhone|iPad", "iOS"), ("Windows", "Windows"), ("Mac OS X|Macintosh", "macOS"), ("CrOS", "ChromeOS"), ("Linux", "Linux")]
_BROWSERS = [("Edge", r"Edg(?:e|A|iOS)?/(\d+)"), ("Opera", r"OPR/(\d+)"), ("Samsung Internet", r"SamsungBrowser/(\d+)"), ("Firefox", r"(?:Firefox|FxiOS)/(\d+)"),
             ("Chrome", r"(?:Chrome|CriOS)/(\d+)"), ("Safari", r"Version/(\d+)[\d.]* .*Safari")]


def short_agent(ua: str | None) -> str | None:
    """'Chrome 143 on Windows'. The full string can help to single out a device, so it is not kept."""
    if not ua:
        return None
    system = next((name for rx, name in _SYSTEMS if re.search(rx, ua)), "unknown system")
    return next((f"{name} {m.group(1)} on {system}" for name, rx in _BROWSERS if (m := re.search(rx, ua))), f"Other browser on {system}")


def clean_search(text: str) -> str:
    """People type e-mail addresses and phone numbers into search boxes by mistake. Those are not kept."""
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[e-mail]", text)
    return re.sub(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)", "[phone]", text).strip()[:120]


SEARCHES = {"Edge AI Compute": ["jetson orin price", "orin nx vs agx", "edge ai module bulk price"], "Dev Boards & Displays": ["raspberry pi 5 industrial", "esp32 s3 bulk"],
            "Robotic Arms": ["6 dof cobot payload", "robotic arm for pick and place"], "Vision & LiDAR": ["solid state lidar range", "stereo camera for amr"],
            "Drones & Motors": ["survey drone kit", "brushless motor pack of 4"], "Tools & Soldering": ["soldering station for lab"],
            "Fabrication Services": ["pcb assembly lead time", "3d printing batch price"], "Sourcing & Turnkey": ["bulk sourcing contract", "custom robotics kit for college"]}


def seed(conn: db.Conn, data: dict[str, Any]) -> int:
    """Deterministic synthetic visits. Uses its own random stream so the base dataset never changes."""
    rng = random.Random(SEED + 1)
    by_ent: dict[str, dict[str, Any]] = {}
    for r in data["records"]:
        e = by_ent.setdefault(r["entity_label"], {"vertical": None, "contacts": [], "bought": set(), "rfq": []})
        if r["source"] == "CRM_MASTER":
            e["vertical"] = e["vertical"] or r["vertical"]
            e["contacts"] += [c["email"] for c in r["payload"].get("contacts", [])]
        if r["source"] == "ERP_GST_INVOICE":
            e["bought"] |= {ln["sku"] for ln in r["payload"]["lines"]}
        if r["source"] == "WEB_RFQ" and r["email"]:
            e["rfq"].append(r["email"])
    now = datetime.combine(SYNTHETIC_REFERENCE_DATE, datetime.min.time()).replace(hour=9)
    rows: list[tuple] = []

    def add(email: str | None, ip: str, network: str, skus: list[str], hours_ago: float, cart: bool) -> None:
        items = [{"sku": s, "views": rng.randint(1, 6), "seconds": rng.randint(25, 420)} for s in skus]
        ts = (now - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        total = CATALOG[skus[0]]["price"] * rng.randint(1, 4) if cart else 0.0
        rows.append((f"WS-{len(rows) + 1:04d}", ts, ts, email, hash_ip(ip), network, rng.choice(["mobile", "desktop", "desktop"]),
                     json.dumps(items), round(total, 2)))

    ents = sorted(k for k in by_ent if k.startswith("A"))
    for i, k in enumerate(rng.sample(ents, 22)):
        e = by_ent[k]
        pool = VERTICAL_POOL[e["vertical"]]
        fresh = [s for s in pool if s not in e["bought"]] or pool
        office = f"203.0.113.{10 + i}"  # TEST-NET-3: documentation addresses, never routable
        focus = rng.sample(fresh, min(len(fresh), rng.randint(1, 2)))
        first = rng.uniform(4, 300)
        add(rng.choice(e["contacts"]), office, "Company network", focus, first, rng.random() < 0.3)
        if rng.random() < 0.6:  # same office, not signed in: linked by the network, with lower confidence
            add(None, office, "Company network", focus[:1], max(1.0, first - rng.uniform(1, 40)), False)
    # one incubator network used by three different companies, then an anonymous visit from it
    for k in ("A21", "A38", "A44"):
        add(by_ent[k]["contacts"][0], "198.51.100.7", "Shared incubator Wi-Fi", [rng.choice(VERTICAL_POOL[by_ent[k]["vertical"]])], rng.uniform(20, 200), False)
    add(None, "198.51.100.7", "Shared incubator Wi-Fi", ["COBOT-6DOF-KIT", "LIDAR-SS-2D3D"], 7.0, True)
    for i in range(4):
        add(None, f"192.0.2.{20 + i}", "Mobile carrier", rng.sample(sorted(CATALOG), 2), rng.uniform(2, 160), False)
    more = random.Random(SEED + 3)  # own stream again: the visits above stay the same
    full = []
    for r in rows:
        first = CATALOG[json.loads(r[7])[0]["sku"]]["category"]
        found = [more.choice(SEARCHES[first])] if more.random() < 0.6 else []
        agent = more.choice(["Chrome 143 on Android", "Safari 19 on iOS"] if r[6] == "mobile" else ["Chrome 143 on Windows", "Edge 143 on Windows", "Firefox 146 on Linux"])
        full.append((*r, json.dumps(found), agent))
    conn.execute("DELETE FROM web_sessions")
    conn.executemany("INSERT INTO web_sessions(session_id, started_at, ingested_at, email, ip_hash, network, device, items, cart_value, searches, user_agent, origin) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,'synthetic')", full)
    return len(rows)


def load(conn: db.Conn) -> list[dict[str, Any]]:
    return [{**dict(r), "items": json.loads(r["items"] or "[]"), "searches": json.loads(r["searches"] or "[]")} for r in
            conn.execute("SELECT * FROM web_sessions ORDER BY started_at DESC").fetchall()]


def attribute(sessions: list[dict[str, Any]], accounts: list[dict[str, Any]], records: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Adds account_id / confidence / reason to every visit. No evidence means account_id is None."""
    by_email: dict[str, set[int]] = defaultdict(set)
    by_domain: dict[str, set[int]] = defaultdict(set)
    named: dict[int, str] = {}
    for a in accounts:
        if a["kind"] == "unresolved":
            continue
        named[a["account_id"]] = a["name"]
        for c in a["contacts"]:
            by_email[c["email"].lower()].add(a["account_id"])
        for rid in a["record_ids"]:
            e = (records[rid].get("email") or "").lower()
            if e:
                by_email[e].add(a["account_id"])
        if a.get("domain") and a["domain"] not in BLOCKED:
            by_domain[a["domain"].lower()].add(a["account_id"])

    out: list[dict[str, Any]] = []
    network: dict[str, set[int]] = defaultdict(set)
    for s in sessions:
        r = {**s, "account_id": None, "confidence": 0.0, "reason": "No sign-in and no known network"}
        e = (s.get("email") or "").lower()
        if e:
            dom = e.split("@")[-1]
            hit = by_email.get(e, set())
            if len(hit) == 1:
                free = dom in BLOCKED
                r.update(account_id=next(iter(hit)), confidence=C_FREEMAIL_SEEN if free else C_CONTACT,
                         reason="Personal e-mail used on exactly one customer's records" if free else "Signed in with a known contact's work e-mail")
            elif len(hit) > 1:
                r["reason"] = f"E-mail is used by {len(hit)} different customers, so it proves nothing"
            elif dom not in BLOCKED and len(by_domain.get(dom, ())) == 1:
                r.update(account_id=next(iter(by_domain[dom])), confidence=C_DOMAIN, reason=f"New person on the company's own e-mail domain {dom}")
            else:
                r["reason"] = "E-mail does not match any customer"
        if r["account_id"] and s.get("ip_hash"):
            network[s["ip_hash"]].add(r["account_id"])
        out.append(r)
    for r in out:
        if r["account_id"] is None and not r.get("email") and r.get("ip_hash") in network:
            who = network[r["ip_hash"]]
            if len(who) == 1:
                r.update(account_id=next(iter(who)), confidence=C_NETWORK, reason="Not signed in; same network as this customer's signed-in visits")
            else:
                r["reason"] = f"Shared network used by {len(who)} different customers, so it proves nothing"
                r["shared_with"] = sorted(named[w] for w in who)
        r["account_name"] = named.get(r["account_id"]) if r["account_id"] else None
    return out
