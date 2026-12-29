"""Finals API: ask-anything lookup, the daily money list, one-screen brief, visit plan, GST quotes,
website visits, source-outage test, hard benchmark and per-person privacy requests."""
from __future__ import annotations

import json
import threading
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from .. import audit, benchmark, buying_stage, confidence, lookup, opportunities, outage, pins, privacy, prospecting, quotes, radar, senzing_engine, simulation, visit_plan, web_sessions, workflows
from .. import database as db
from ..gstin_utils import STATE_CODES
from ..hashing import hash_ip
from ..importer import ImportError_
from ..pipeline import SOURCES, get_state, ingest_records, load_decisions, run_pipeline
from ..dataset import CATALOG
from ..security import User, account_visible, client_ip, get_conn, iso, limiter, require
from .core import out, scoped_state

router = APIRouter(prefix="/api", tags=["sales"])


def _outcomes(conn: db.Conn) -> tuple[list[tuple[str, str]], set[tuple[int, str]], set[tuple[int, str]]]:
    """(won/lost history, plays hidden by the user, plays being worked on)."""
    done: list[tuple[str, str]] = []
    latest: dict[tuple[int, str], str] = {}
    for r in conn.execute("SELECT account_id, rule, status FROM signal_feedback ORDER BY id").fetchall():
        play = opportunities.play_of_rule(r["rule"])
        if r["status"] in ("won", "lost"):
            done.append((play, r["status"]))
        latest[(int(r["account_id"]), play)] = r["status"]
    done += [(r["play"], r["status"]) for r in conn.execute("SELECT play, status FROM quotes WHERE status IN ('won','lost') AND play IS NOT NULL").fetchall()]
    return done, {k for k, s in latest.items() if s in ("dismissed", "won", "lost")}, {k for k, s in latest.items() if s == "accepted"}


def _list(conn: db.Conn, user: User) -> tuple[Any, dict[str, Any]]:
    st = scoped_state(conn, user)
    done, hidden, working = _outcomes(conn)
    return st, opportunities.money_list(st, quotes.load(conn, set(st.accounts)), done, hidden, working)


# ============================================================================ ask anything
@router.get("/ask")
def ask(q: str = Query(default="", max_length=300), user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, lookup.ask(conn, scoped_state(conn, user), get_state(conn), q, today=lambda: _list(conn, user)[1]["items"]))


@router.get("/pins/{pin}")
def pin_info(pin: str, state: Optional[str] = Query(default=None, max_length=2), city: Optional[str] = Query(default=None, max_length=80), _user: User = Depends(require("accounts:view"))):
    return pins.check(pin, state, city)


# ============================================================================ today
@router.get("/today")
def today(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st, res = _list(conn, user)
    res["visits_unknown"] = {"count": sum(1 for s in get_state(conn).sessions if not s["account_id"]), "total": len(get_state(conn).sessions)}
    res["territory"] = user.territories if user.territory_scoped else None
    return out(user, res)


class PlayFeedback(BaseModel):
    account_id: int
    play: str = Field(pattern="^(" + "|".join(opportunities.PLAYS) + ")$")
    status: str = Field(pattern=r"^(accepted|dismissed|won|lost|reopened)$")
    note: Optional[str] = Field(default=None, max_length=1000)
    value: Optional[float] = Field(default=None, ge=0, le=1e12)


@router.post("/today/feedback")
def today_feedback(req: PlayFeedback, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    if req.account_id not in scoped_state(conn, user).accounts:
        raise HTTPException(404, "Account not found")
    conn.execute("INSERT INTO signal_feedback(account_id, rule, status, note, outcome_value, evidence, user_id, created_at) VALUES (?,?,?,?,?,'[]',?,?)",
                 (req.account_id, f"PLAY:{req.play}", req.status, req.note, req.value, user.id, iso()))
    audit.record(conn, f"play.{req.status}", user, entity_type="account", entity_id=req.account_id, after={"play": req.play, "value": req.value}, reason=req.note, ip=client_ip(request), commit=False)
    conn.commit()
    done, _h, _w = _outcomes(conn)
    return {"ok": True, "rate": opportunities.rates(done)[req.play]}


# ============================================================================ one-screen brief
@router.get("/snapshot/{account_id}")
def snapshot(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """Everything a salesperson needs standing at the customer's gate. One screen, each line with its proof."""
    st, money = _list(conn, user)
    acc = st.graph.account(account_id)
    if not acc:
        raise HTTPException(404, "Account not found or outside your territory")
    visits = acc["visits"]
    qs = quotes.load(conn, {account_id})
    act = next((i for i in money["items"] if i["account_id"] == account_id), None)
    brief = workflows.account_brief(st, account_id)
    assert brief
    fields = [("legal_name", "Legal name"), ("vertical", "Industry"), ("city", "City"), ("pin", "PIN"), ("phone", "Phone"), ("primary_email_domain", "E-mail domain"), ("pan", "PAN")]
    facts = []
    for key, label in fields:
        l = acc["lineage"].get(key)
        facts.append({"field": label, "value": l["golden_value"] if l else None, "level": l["level"] if l else "Unknown", "confidence": l["confidence"] if l else 0.0, "agree": l["agree"] if l else [],
                      "disagree": l["disagree"] if l else [], "last_seen": l.get("last_seen") if l else None, "competing": [c["value"] for c in l.get("competing_values", []) if str(c["value"]).lower() != str(l["golden_value"]).lower()][:3] if l else [],
                      "ev": f"EV-{st.records[l['source_record_id']]['seq']:04d}" if l and l["source_record_id"] in st.records else None})
    open_t = [t for t in acc["tickets"] if t["status"] != "Resolved"]
    risk = brief["meeting_prep"]["risk_mitigation"][0]
    return out(user, {
        "account": {k: acc[k] for k in ("account_id", "kind", "name", "vertical", "area", "city", "pin", "region", "state_name", "health", "lifetime_revenue", "last_order_date")} | {"branches": len(acc["gstin_branches"]), "records": len(acc["record_ids"])},
        "identity": acc["identity"], "pin_check": acc["pin_check"], "pin_issues": acc["pin_issues"], "unknown": acc["unknown_fields"], "stage": buying_stage.infer(acc, visits, qs), "action": act,
        "say": brief["meeting_prep"]["opening_hook"], "ask": brief["meeting_prep"]["discovery_questions"][:2], "avoid": risk, "facts": facts,
        "browsing": [{"when": v["started_at"], "days": workflows.days_ago(v["started_at"]), "device": v["device"], "items": [{**i, "name": CATALOG[i["sku"]]["name"]} for i in v["items"] if i["sku"] in CATALOG],
                      "cart_value": v["cart_value"], "confidence": v["confidence"], "reason": v["reason"], "searches": v["searches"], "browser": v["user_agent"]} for v in visits[:4]],
        "delivers_to": acc["ship_to_sites"][:4],
        "bought": [{"sku": s["sku"], "name": s["name"], "qty": s["qty"], "orders": s["orders"], "ev": s["evidence"][-1]} for s in acc["skus"][:4]], "cycles": opportunities.reorder_cycles(acc)[:3],
        "open_tickets": [{"no": t["ticket_no"], "severity": t["severity"], "subject": t["subject"], "days": workflows.days_ago(t["date"]), "ev": t["ev"]} for t in open_t[:3]],
        "waiting": [{"no": r["rfq_no"], "status": r["status"], "days": workflows.days_ago(r["date"]), "value": r["est_value"], "ev": r["ev"]} for r in acc["rfqs"] if r["status"] in ("Open", "Quoted", "Abandoned BOM")][:3],
        "contacts": [{"name": c["name"], "title": c.get("title"), "email": c["email"], "ev": c["ev"]} for c in acc["contacts"][:3]], "news": acc["public_signals"][:2],
        "quotes": [{"id": q["id"], "quote_no": q["quote_no"], "status": q["status"], "total": q["total"]} for q in qs[:3]],
    })


# ============================================================================ find new customers
MAX_LIST_BYTES = 2 * 1024 * 1024


def _check_rows(conn: db.Conn, user: User, rows: list[dict[str, str]]) -> dict[str, Any]:
    """Compare a list with everything we know. People who asked to be deleted come back without their details."""
    clean = privacy.filter_incoming(conn, rows)
    gone = {i for i, (a, b) in enumerate(zip(rows, clean), 1) if a != b}
    res = prospecting.check(get_state(conn), scoped_state(conn, user), [{k: v for k, v in r.items() if v} for r in clean], load_decisions(conn), db.get_meta(conn, "er_config", None))
    for x in res["items"]:
        x["do_not_contact"] = x["row"] in gone
    return res


@router.post("/leads/check")
def leads_check(request: Request, text: Optional[str] = Form(default=None, max_length=400_000), file: Optional[UploadFile] = File(default=None),
                user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    """Who on this list is already a customer, who is new, who to call first. Nothing is saved."""
    if not limiter.hit(f"list:{user.id}", 20):
        raise HTTPException(429, "Too many lists in a minute. Wait a little.")
    content = file.file.read(MAX_LIST_BYTES + 1) if file is not None else None
    if content is not None and len(content) > MAX_LIST_BYTES:
        raise HTTPException(413, "File is larger than 2 MB. Split the list.")
    try:
        rows = prospecting.read_list(text, file.filename if file is not None else None, content)
    except ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    res = _check_rows(conn, user, rows)
    audit.record(conn, "leads.list_checked", user, entity_type="list", after=res["summary"], ip=client_ip(request))
    return out(user, res)


@router.get("/leads/sample")
def leads_sample(_user: User = Depends(require("accounts:view"))):
    return {"text": prospecting.SAMPLE}


class SaveLeads(BaseModel):
    list_name: str = Field(min_length=2, max_length=80)
    rows: list[dict[str, str]] = Field(min_length=1, max_length=200)


@router.post("/leads/save")
def leads_save(req: SaveLeads, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    """Add new companies to New leads. The list is checked again here, so a customer can never be saved as new."""
    rows = [{k: v.strip()[:1000] for k, v in r.items() if k in prospecting.FIELDS and v.strip()} for r in req.rows]
    res = _check_rows(conn, user, rows)
    new = [x for x in res["items"] if x["status"] == "new" and not x["do_not_contact"]]
    if not new:
        raise HTTPException(400, "All of these are already in the app. Check the list again to see where.")
    saved = ingest_records(conn, prospecting.to_records(new, req.list_name.strip()), "list")
    audit.record(conn, "leads.list_saved", user, entity_type="list", after={"list": req.list_name, "records": [s["record_id"] for s in saved]}, ip=client_ip(request))
    run_pipeline(conn)
    return {"saved": len(saved), "left_out": len(req.rows) - len(saved), "outside_territory": _keep_mine(conn, user, request, saved, "leads they brought")}


def _keep_mine(conn: db.Conn, user: User, request: Request, saved: list[dict[str, Any]], why: str) -> int:
    st, ids = get_state(conn), {x["record_id"] for x in saved}
    accs = {st.account_of[r] for r in ids if r in st.account_of}
    # Whoever brought the lead keeps it, even outside their usual area. Only companies made of these rows alone, so this never opens someone else's customer.
    kept = sorted(a for a in accs if not account_visible(user, st.accounts[a]) and set(st.accounts[a]["record_ids"]) <= ids)
    if kept:
        conn.executemany("INSERT INTO account_assignments(user_id, account_id, assigned_at, assigned_by) VALUES (?,?,?,?)", [(user.id, a, iso(), user.id) for a in kept])
        audit.record(conn, "user.assignments_changed", user, entity_type="user", entity_id=user.id, after={"added": kept, "why": why}, ip=client_ip(request))
        conn.commit()
    return len(kept)


# ============================================================================ project radar
class TenderText(BaseModel):
    text: str = Field(min_length=20, max_length=radar.MAX_TEXT)


def _who(conn: db.Conn, user: User, t: dict[str, Any]) -> dict[str, Any] | None:
    """The organisation, looked up by the same engine that matches customers."""
    return _check_rows(conn, user, [radar.row(t)])["items"][0] if t["org"] else None


@router.get("/radar/sample")
def radar_sample(_user: User = Depends(require("accounts:view"))):
    return {"text": radar.SAMPLE}


@router.post("/radar/read")
def radar_read(req: TenderText, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """Read a tender: who it is, what they need, what they already have. Nothing is saved."""
    if not limiter.hit(f"radar:{user.id}", 30):
        raise HTTPException(429, "Too many tenders in a minute. Wait a little.")
    t, st = radar.read(req.text), scoped_state(conn, user)
    x = _who(conn, user, t)
    known = x if x and x["status"] in ("customer", "known") else None
    acc = st.accounts.get(known["account"]["account_id"]) if known and known["account"]["account_id"] else None
    done = radar.saved_as(st, req.text)
    who = None if not x else {"status": x["status"], "why": x["why"][:3], "account": x.get("account"), "introducer": x.get("introducer"), "vertical": (acc or x).get("vertical")}
    if who and acc:
        who |= {"revenue": acc["lifetime_revenue"], "orders": len(acc["invoices"]), "last_order": acc["last_order_date"], "contact": acc["contacts"][0]["name"] if acc["contacts"] else None,
                "open_problems": [{"subject": k["subject"], "severity": k["severity"], "evidence": k["ev"]} for k in acc["tickets"] if k["status"] != "Resolved"][:3]}
    return out(user, {"tender": {k: v for k, v in t.items() if k != "items"}, "who": who, **radar.plan(t, req.text, acc), "saved_to": st.account_of.get(done) if done else None})


@router.post("/radar/save")
def radar_save(req: TenderText, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    """Put the tender in the graph: on the customer it belongs to, or as a new prospect. The text is read again here."""
    t, full = radar.read(req.text), get_state(conn)
    if not t["org"]:
        raise HTTPException(400, "No organisation name was found. Add a line such as: Name of Organisation: ABC College")
    rid = radar.saved_as(full, req.text)
    x = _who(conn, user, t)
    if x["status"] in ("customer", "known") and not x["account"]["account_id"]:
        raise HTTPException(403, "This organisation is a customer of another team. Ask your manager to pass the tender on.")
    if not rid:
        saved = ingest_records(conn, [radar.to_record(t, req.text)], "manual")
        rid = saved[0]["record_id"]
        audit.record(conn, "radar.tender_saved", user, entity_type="record", entity_id=rid, after={"organisation": t["org"], "ref": t["ref"]}, ip=client_ip(request))
        run_pipeline(conn)
        _keep_mine(conn, user, request, saved, "a tender they brought")
    acc = scoped_state(conn, user).accounts.get(get_state(conn).account_of.get(rid, -1))
    if not acc:
        raise HTTPException(403, "This tender is already saved by another team.")
    return {"account_id": acc["account_id"], "name": acc["name"], "kind": acc["kind"]}


@router.get("/leads/where")
def leads_where(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, prospecting.where(scoped_state(conn, user)))


# ============================================================================ visit plan
@router.get("/plan")
def plan(pin: str = Query(max_length=10), km: float = Query(default=15, ge=1, le=300), stops: int = Query(default=5, ge=1, le=12), user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st, money = _list(conn, user)
    res = visit_plan.plan(money["items"], st.accounts, pins.clean(pin), km, stops)
    res["areas"] = sorted({(a["pin"], a.get("area") or a.get("city") or "") for a in st.active_accounts() if a.get("pin") and pins.lookup(a["pin"])}, key=lambda x: x[0])
    return out(user, res)


# ============================================================================ quotes
class QuoteLine(BaseModel):
    sku: str = Field(max_length=64)
    qty: int = Field(ge=1, le=100_000)
    unit_price: Optional[float] = Field(default=None, gt=0, le=1e9)
    discount: float = Field(default=0, ge=0, le=100)
    gst_rate: float = Field(default=quotes.GST_RATE)


class QuoteRequest(BaseModel):
    account_id: int
    lines: list[QuoteLine] = Field(min_length=1, max_length=40)
    delivery_state: str = Field(min_length=2, max_length=2)
    gstin: Optional[str] = Field(default=None, max_length=20)
    contact: Optional[str] = Field(default=None, max_length=120)
    play: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=2000)


def _quote_parts(conn: db.Conn, user: User, req: QuoteRequest) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[str]]:
    acc = scoped_state(conn, user).accounts.get(req.account_id)
    if not acc:
        raise HTTPException(404, "Account not found or outside your territory")
    try:
        bill, warn = quotes.bill_to(acc, req.gstin, req.delivery_state, req.contact)
        return acc, quotes.compute([l.model_dump() for l in req.lines], req.delivery_state), bill, warn
    except quotes.QuoteError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/quotes/options/{account_id}")
def quote_options(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st, money = _list(conn, user)
    acc = st.accounts.get(account_id)
    if not acc:
        raise HTTPException(404, "Account not found or outside your territory")
    act = next((i for i in money["items"] if i["account_id"] == account_id), None)
    return out(user, {"account_id": account_id, "name": acc["name"], "gstins": [{"gstin": b["gstin"], "state_code": b["state_code"], "state": b["state_name"]} for b in acc["gstin_branches"]],
                      "delivery_state": acc.get("state_code"), "contacts": [c["name"] for c in acc["contacts"]], "suggested": act["lines"] if act else [], "play": act["play"] if act else None,
                      "states": [{"code": k, "name": v} for k, v in sorted(STATE_CODES.items(), key=lambda x: x[1]) if int(k) < 90], "catalog": quotes.price_list()})


@router.post("/quotes/preview")
def quote_preview(req: QuoteRequest, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    _acc, calc, bill, warn = _quote_parts(conn, user, req)
    return {**calc, "bill_to": bill, "warnings": warn}


@router.post("/quotes")
def quote_create(req: QuoteRequest, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    acc, calc, bill, warn = _quote_parts(conn, user, req)
    q = quotes.create(conn, acc, calc, bill, user.id, req.play if req.play in opportunities.PLAYS else None, req.note)
    audit.record(conn, "quote.created", user, entity_type="quote", entity_id=q["quote_no"], after={"account_id": acc["account_id"], "total": q["total"], "max_discount": q["max_discount"]}, ip=client_ip(request), commit=False)
    conn.commit()
    return {**q, "warnings": warn}


@router.get("/quotes")
def quote_list(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    rows = quotes.load(conn, set(st.accounts))
    for r in rows:
        r["account_name"] = st.accounts[r["account_id"]]["name"]
    won, lost = [r for r in rows if r["status"] == "won"], [r for r in rows if r["status"] == "lost"]
    return out(user, {"items": rows, "summary": {"open": sum(r["total"] for r in rows if r["status"] in ("draft", "sent")), "won": sum(r["total"] for r in won), "win_rate": round(len(won) / (len(won) + len(lost)), 2) if won or lost else None,
                                                "waiting_approval": sum(1 for r in rows if r["needs_approval"] and r["status"] == "draft")}})


def _quote_or_404(conn: db.Conn, user: User, qid: int) -> dict[str, Any]:
    q = quotes.get(conn, qid)
    if not q or q["account_id"] not in scoped_state(conn, user).accounts:
        raise HTTPException(404, "Quote not found")
    return q


@router.get("/quotes/{qid}")
def quote_get(qid: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, _quote_or_404(conn, user, qid))


class QuoteMove(BaseModel):
    status: str = Field(pattern=r"^(sent|won|lost)$")
    reason: Optional[str] = Field(default=None, max_length=1000)


@router.post("/quotes/{qid}/status")
def quote_move(qid: int, req: QuoteMove, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    try:
        q = quotes.move(conn, _quote_or_404(conn, user, qid), req.status)
    except quotes.QuoteError as e:
        raise HTTPException(400, str(e)) from e
    audit.record(conn, f"quote.{req.status}", user, entity_type="quote", entity_id=q["quote_no"], after={"total": q["total"]}, reason=req.reason, ip=client_ip(request), commit=False)
    conn.commit()
    return q


@router.post("/quotes/{qid}/approve")
def quote_approve(qid: int, request: Request, user: User = Depends(require("quotes:approve")), conn: db.Conn = Depends(get_conn)):
    q = _quote_or_404(conn, user, qid)
    if not q["needs_approval"] or q["status"] != "draft":
        raise HTTPException(400, "This quote does not need approval")
    conn.execute("UPDATE quotes SET approved_by = ? WHERE id = ?", (user.id, qid))
    audit.record(conn, "quote.approved", user, entity_type="quote", entity_id=q["quote_no"], after={"max_discount": q["max_discount"]}, ip=client_ip(request), commit=False)
    conn.commit()
    return quotes.get(conn, qid)


# ============================================================================ website visits
class SessionItem(BaseModel):
    sku: str = Field(max_length=64)
    views: int = Field(default=1, ge=1, le=10_000)
    seconds: int = Field(default=0, ge=0, le=86_400)


class SessionIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    started_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    email: Optional[str] = Field(default=None, max_length=254)
    ip: Optional[str] = Field(default=None, max_length=64)
    network: Optional[str] = Field(default=None, max_length=120)
    device: Optional[str] = Field(default=None, max_length=16)
    items: list[SessionItem] = Field(default=[], max_length=50)
    cart_value: float = Field(default=0, ge=0, le=1e10)
    searches: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=20)
    user_agent: Optional[str] = Field(default=None, max_length=1000)


@router.get("/visits")
def visits(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    full = get_state(conn).sessions
    mine = full if not user.territory_scoped else scoped_state(conn, user).sessions
    rows = [{k: s.get(k) for k in ("session_id", "started_at", "ingested_at", "email", "network", "device", "items", "cart_value", "searches", "user_agent", "account_id", "account_name", "confidence", "reason", "shared_with")} for s in mine]
    return out(user, {"items": rows, "linked": sum(1 for s in full if s["account_id"]), "total": len(full)})


@router.post("/visits")
def visits_ingest(items: list[SessionIn], request: Request, user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    """Website visits from the store's analytics export. The IP address is hashed on arrival and never stored."""
    if len(items) > 500:
        raise HTTPException(400, "Send at most 500 visits at a time")
    blocked, n = privacy.suppressed(conn), 0
    for s in items:
        if conn.execute("SELECT 1 FROM web_sessions WHERE session_id = ?", (s.session_id,)).fetchone():
            continue
        email = (s.email or "").strip().lower() or None
        if email and blocked and privacy.person_in(email, blocked):
            continue  # this person asked to be forgotten: the visit is not stored at all
        conn.execute("INSERT INTO web_sessions(session_id, started_at, ingested_at, email, ip_hash, network, device, items, cart_value, searches, user_agent, origin) VALUES (?,?,?,?,?,?,?,?,?,?,?,'imported')",
                     (s.session_id, s.started_at, iso(), email, hash_ip(s.ip), s.network, s.device, json.dumps([i.model_dump() for i in s.items if i.sku in CATALOG]), s.cart_value,
                      json.dumps([q for q in map(web_sessions.clean_search, s.searches) if q], ensure_ascii=False), web_sessions.short_agent(s.user_agent)))
        n += 1
    audit.record(conn, "visits.imported", user, entity_type="web_sessions", after={"added": n, "received": len(items)}, ip=client_ip(request), commit=False)
    conn.commit()
    run_pipeline(conn)
    st = get_state(conn)
    ids = {s.session_id for s in items}
    return {"added": n, "linked": sum(1 for s in st.sessions if s["session_id"] in ids and s["account_id"])}


# ============================================================================ proof
_BENCH: dict[tuple[int, int, int], dict[str, Any]] = {}
_BENCH_LOCK = threading.Lock()


@router.get("/proof/benchmark")
def proof_benchmark(seed: int = Query(default=26, ge=0, le=999_999), records: int | None = Query(default=None, ge=200, le=3000), user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    if not limiter.hit(f"bench:{user.id}", 20):
        raise HTTPException(429, "Too many test runs in a minute. Wait a little.")
    cfg = db.get_meta(conn, "er_config", None)
    if records is None:  # as large as the engine in use allows
        records = benchmark.SENZING_SIZE if senzing_engine.engine_for(benchmark.SENZING_SIZE + 40) == "Senzing" else 1500
    key = (seed, records, senzing_engine.engine_for(records), hash(json.dumps(cfg, sort_keys=True)))
    with _BENCH_LOCK:  # one run at a time: it is CPU-heavy
        if key not in _BENCH:
            if len(_BENCH) > 12:
                _BENCH.clear()
            _BENCH[key] = benchmark.run(seed, records, cfg)
    return _BENCH[key]


class TypedRecord(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=24)
    gstin: Optional[str] = Field(default=None, max_length=20)
    city: Optional[str] = Field(default=None, max_length=80)
    pin: Optional[str] = Field(default=None, max_length=10)
    state_code: Optional[str] = Field(default=None, pattern=r"^\d{2}$")


class Simulation(BaseModel):
    extra: list[TypedRecord] = Field(default_factory=list, max_length=simulation.MAX_EXTRA)


@router.post("/simulate")
def simulate(req: Simulation, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """The merge, step by step, on an invented example plus whatever the user typed. Runs in memory and saves nothing."""
    if not limiter.hit(f"simulate:{user.id}", 60):
        raise HTTPException(429, "Too many runs in a minute. Wait a little.")
    res = simulation.run([{k: (v.strip() or None) if v else None for k, v in r.model_dump().items()} for r in req.extra], db.get_meta(conn, "er_config", None))
    m = get_state(conn).metrics
    res["all"] = {"records": m["raw_records"], "possible": m["blocking"]["naive_pairs"], "compared": m["blocking"]["candidate_pairs"], "customers": m["resolved_accounts"],
                  "prospects": m["prospects"], "unresolved": m["unresolved_fragments"], "engine": m.get("engine")}
    return res


@router.get("/proof/engine")
def proof_engine(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """Which engine matches the records, how its answer becomes a confidence number, and worked examples from the user's own customers."""
    st = scoped_state(conn, user)

    def example(title: str, pairs: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not pairs:
            return None
        p = pairs[0]
        a, b = (st.records[p[k]] for k in ("rec_a", "rec_b"))
        r = p["reasons"][0]
        return {"title": title, "a": {"ev": f"EV-{a['seq']:04d}", "name": a["name"], "source": a["source"]}, "b": {"ev": f"EV-{b['seq']:04d}", "name": b["name"], "source": b["source"]},
                "score": p["score"], "band": p["band"], "key": r.get("key"), "rule": r.get("rule"), "detail": r["detail"], "decided": p["reasons"][-1]["detail"] if p["reasons"][-1]["signal"] == "DECIDED" else None, "compared": r.get("compared", [])}
    known = [p for p in st.pairs if p["status"] == "system" and p["reasons"] and p["rec_a"] in st.records and p["rec_b"] in st.records]
    mine = [p for p in known if p["reasons"][0]["signal"].startswith("SENZING")]
    joined = sorted((p for p in mine if p["band"] == "auto" and p["reasons"][0].get("compared")), key=lambda p: (p["score"], p["rec_a"], p["rec_b"]))
    unsure = sorted((p for p in mine if p["reasons"][-1]["signal"] == "DECIDED" and p["reasons"][0].get("compared")), key=lambda p: (p["rec_a"], p["rec_b"]))
    return out(user, {
        "engine": st.metrics.get("engine"), "note": st.metrics.get("engine_note"), "records": st.metrics.get("raw_records"), "limit": senzing_engine.limit(),
        "strength": [{"clues": t, "value": v} for t, _, v in senzing_engine.STRENGTH] + [{"clues": "Any other match", "value": senzing_engine.OTHERWISE}], "disagrees": senzing_engine.DISAGREES,
        "own_joins": sum(1 for p in known if p["band"] == "auto" and p["reasons"][0]["signal"] == "ONLY_CANDIDATE"),
        "examples": [e for e in (example("The least certain join", joined), example("An unclear pair, decided automatically", unsure)) if e],
        "facts": {"reliability": confidence.RELIABILITY, "levels": {"Confirmed": confidence.CONFIRMED, "Likely": confidence.LIKELY, "Weak": confidence.WEAK}},
    })


@router.get("/proof/outage")
def proof_outage(source: str = Query(max_length=32), user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    if source not in SOURCES:
        raise HTTPException(400, f"Source must be one of {', '.join(SOURCES)}")
    return out(user, outage.simulate(scoped_state(conn, user), load_decisions(conn), db.get_meta(conn, "er_config", None), source))


# ============================================================================ privacy
class PersonRequest(BaseModel):
    identifier: str = Field(min_length=5, max_length=254)


class EraseRequest(PersonRequest):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/privacy/find")
def privacy_find(req: PersonRequest, request: Request, user: User = Depends(require("privacy:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        res = privacy.find(conn, get_state(conn), req.identifier)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit.record(conn, "privacy.person_searched", user, entity_type="person", after={"kind": res["kind"], "found": res["total"]}, ip=client_ip(request))
    return res


@router.post("/privacy/erase")
def privacy_erase(req: EraseRequest, request: Request, user: User = Depends(require("privacy:manage")), conn: db.Conn = Depends(get_conn)):
    try:
        return privacy.erase(conn, get_state(conn), req.identifier, user, req.reason, client_ip(request))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/privacy/log")
def privacy_log(user: User = Depends(require("privacy:manage")), conn: db.Conn = Depends(get_conn)):
    rows = conn.execute("SELECT ts, user_email, entity_id, after FROM audit_events WHERE action = 'privacy.person_erased' ORDER BY id DESC LIMIT 50").fetchall()
    return {"items": [{"at": r["ts"], "by": r["user_email"], "receipt": r["entity_id"], **json.loads(r["after"] or "{}")} for r in rows], "blocked": conn.execute("SELECT COUNT(*) AS n FROM privacy_suppressions").fetchone()["n"]}
