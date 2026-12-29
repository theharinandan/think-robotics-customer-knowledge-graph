"""What the website's screens read: upload, merge, company overview, next needs, new customers and the news radar."""
from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import audit, buying_stage, dataset, leads, leaving, merge, needs, newsradar, outage, pins, robots, workbook
from .. import database as db
from ..importer import ImportError_
from ..pipeline import get_state, load_decisions, run_pipeline
from ..security import User, client_ip, get_conn, limiter, require
from ..config import get_settings
from .core import out, scoped_state

router = APIRouter(prefix="/api", tags=["site"])
SAMPLES = Path(__file__).resolve().parents[2] / "samples"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ============================================================================ data
@router.get("/data/info")
def data_info(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = get_state(conn)
    n: dict[str, int] = defaultdict(int)
    for r in st.records.values():
        n[r["source"]] += 1
    dates = sorted(r["event_date"] for r in st.records.values() if r.get("event_date") and r["source"] == "ERP_GST_INVOICE")
    last = conn.execute("SELECT filename, created_at FROM import_batches WHERE status = 'committed' ORDER BY id DESC LIMIT 1").fetchone()
    file = (last["filename"] or "").split(" · ")[0] if last else None
    return {"records": len(st.records), "sources": [{"key": k, "label": merge.SOURCE[k], "records": n[k]} for k in merge.SOURCE if n[k]], "from": dates[0] if dates else None, "to": dates[-1] if dates else None,
            "as_of": dataset.today().isoformat(), "sample": dataset.is_sample(), "file": file, "loaded_at": last["created_at"] if last else None, "products": len(dataset.CATALOG), "max_mb": get_settings().max_upload_mb, "can_replace": user.can("data:replace")}


@router.get("/data/file/{which}")
def data_file(which: str, _user: User = Depends(require("accounts:view"))):
    name = {"template": "SUTRA_template.xlsx", "sample": "SUTRA_sample_month.xlsx", "year": "SUTRA_sample_year.xlsx"}.get(which)
    if not name or not (SAMPLES / name).is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(SAMPLES / name, media_type=XLSX, filename=name)


def _content(file: UploadFile, user: User) -> tuple[str, bytes]:
    if not limiter.hit(f"workbook:{user.id}", 20):
        raise HTTPException(429, "Too many files in a minute. Wait a little.")
    most = get_settings().max_upload_mb
    content = file.file.read(most * 1024 * 1024 + 1)
    if len(content) > most * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {most} MB. Split it and load the parts one after another.")
    if not content:
        raise HTTPException(400, "The file is empty")
    return Path(file.filename or "data.xlsx").name[:200], content


def _choices(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        c = json.loads(text)
        ok = isinstance(c, dict) and all(isinstance(v, dict) and (v.get("kind") is None or v["kind"] == "skip" or v["kind"] in workbook.KINDS)
                                         and (v.get("mapping") is None or isinstance(v["mapping"], dict) and all(isinstance(a, str) and isinstance(b, str) for a, b in v["mapping"].items())) for v in c.values())
    except ValueError:
        ok = False
    if not ok:
        raise HTTPException(400, "The sheet choices could not be read")
    return c


@router.post("/data/read")
def data_read(file: UploadFile = File(...), mode: str = Form("replace", pattern="^(replace|add)$"), choices: Optional[str] = Form(default=None, max_length=100_000),
              user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    """What we understood from the file. Nothing is stored."""
    name, content = _content(file, user)
    try:
        return workbook.preview(conn, name, content, get_settings().max_import_rows, _choices(choices), mode)
    except ImportError_ as e:
        raise HTTPException(400, str(e)) from e


@router.post("/data/load")
def data_load(request: Request, file: UploadFile = File(...), mode: str = Form(..., pattern="^(replace|add)$"), choices: Optional[str] = Form(default=None, max_length=100_000),
              user: User = Depends(require("records:import")), conn: db.Conn = Depends(get_conn)):
    if mode == "replace" and not user.can("data:replace"):
        raise HTTPException(403, "Your role can add data but not replace what is there. Ask a sales manager.")
    name, content = _content(file, user)
    before = len(get_state(conn).records)
    try:
        res = workbook.load(conn, name, content, get_settings().max_import_rows, mode, _choices(choices), user.id)
    except ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    audit.record(conn, "data.replaced" if mode == "replace" else "data.added", user, entity_type="dataset", before={"records": before}, after={k: res[k] for k in ("filename", "records", "customers")}, ip=client_ip(request))
    return res


# ============================================================================ overview and companies
def _months(st: Any) -> list[dict[str, Any]]:
    by: dict[str, float] = defaultdict(float)
    for a in st.accounts.values():
        for i in a["invoices"]:
            by[i["date"][:7]] += i["amount"]
    if len(by) <= 2:  # one month of data is shown by week
        weeks: dict[str, float] = defaultdict(float)
        for a in st.accounts.values():
            for i in a["invoices"]:
                weeks[f"{i['date'][:8]}{(int(i['date'][8:]) - 1) // 7 * 7 + 1:02d}"] += i["amount"]
        return [{"from": k, "by": "week", "amount": round(v, 2)} for k, v in sorted(weeks.items())]
    return [{"from": k + "-01", "by": "month", "amount": round(v, 2)} for k, v in sorted(by.items())][-12:]


def _card(a: dict[str, Any]) -> dict[str, Any]:
    return {"account_id": a["account_id"], "name": a["name"], "industry": a["vertical"] if a["vertical"] != "Unclassified" else None, "city": a["city"], "pin": a["pin"], "revenue": a["lifetime_revenue"], "orders": len(a["invoices"]), "last_order": a["last_order_date"],
            "records": len(a["record_ids"]), "sources": len(a["source_counts"]), "open_problems": sum(t["status"] != "Resolved" for t in a["tickets"]), "open_enquiries": sum(r["status"] in ("Open", "Quoted", "Abandoned BOM") for r in a["rfqs"]),
            "customer": bool(a["invoices"]), "gstin": a["gstin_branches"][0]["gstin"] if a["gstin_branches"] else None}


def _groups(st: Any) -> list[dict[str, Any]]:
    """Every record as one letter for its source, grouped by the company it belongs to: the picture on the overview."""
    letter = {"ERP_GST_INVOICE": "i", "CRM_MASTER": "c", "SUPPORT_TICKET": "s", "WEB_RFQ": "w", "PUBLIC_EVIDENCE": "p"}
    top = sorted(st.accounts.values(), key=lambda a: (-len(a["record_ids"]), a["account_id"]))
    out_ = []
    for n, a in enumerate(top[:260]):
        recs = [st.records[r] for r in a["record_ids"]]
        names = list(dict.fromkeys(r["name"] for r in recs if r.get("name"))) if n < 12 else []
        out_.append({"name": a["name"], "of": "".join(letter[r["source"]] for r in recs)[:30], "names": names[:5]})
    return out_


@router.get("/home")
def home(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    n, l, r, g = needs.everyone(st), leads.find(st), robots.everyone(st), leaving.everyone(st)
    cust = [a for a in st.accounts.values() if a["invoices"]]
    return out(user, {"groups": _groups(st), "robots": {"customers": len(r["items"]), "value": r["value"], "top": min(r["items"], key=lambda x: (-(x["value"] > 0), -(x["total"] >= 6 and x["have"] >= 4), -(x["have"] >= 3)), default=None)},
                      "leaving": {"customers": len(g["items"]), "at_risk": g["at_risk"], "enough": g["enough"], "top": g["items"][:3]}, "customers": len(cust), "sales": round(sum(a["lifetime_revenue"] for a in cust), 2), "records": len(st.records), "companies": len(st.accounts), "needs": n["items"][:6], "needs_total": len(n["items"]), "needs_value": n["value"], "leads": l["items"][:5], "leads_total": len(l["items"]),
                      "call_now": l["levels"].get("Call now", 0), "trend": _months(st), "problems": sorted(({"account_id": a["account_id"], "account": a["name"], **{k: t[k] for k in ("subject", "severity", "ev", "date")}} for a in st.accounts.values() for t in a["tickets"] if t["status"] != "Resolved" and t["severity"] in ("Critical", "High")),
                                                                                                    key=lambda t: (t["severity"] != "Critical", t["date"]))[:5]})


@router.get("/companies")
def companies(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    rows = sorted((_card(a) for a in st.accounts.values()), key=lambda c: (-c["revenue"], c["name"]))
    return out(user, {"items": rows[:5000], "total": len(rows), "industries": sorted({r["industry"] for r in rows if r["industry"]}), "cities": sorted({r["city"] for r in rows if r["city"]})})


@router.get("/companies/{account_id}/next")
def company_next(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    a = st.accounts.get(account_id)
    if not a:
        raise HTTPException(404, "Company not found")
    stage = buying_stage.infer(a, st.visits(account_id))
    lead = next((l for l in leads.find(st)["items"] if l["account_id"] == account_id), None)
    return out(user, {"needs": needs.for_account(st, a, 5) if a["invoices"] or a["rfqs"] else [], "lead": lead, "stage": stage, "card": _card(a), "robot": robots.for_account(st, a), "rhythm": leaving.for_account(st, a)})


# ============================================================================ merge
@router.get("/merge")
def merge_page(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, {**merge.summary(scoped_state(conn, user)), "can_decide": user.can("merges:approve")})


@router.get("/merge/{account_id}")
def merge_story(account_id: int, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    res = merge.story(scoped_state(conn, user), account_id)
    if not res:
        raise HTTPException(404, "Company not found")
    return out(user, res)


class Typed(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    city: str = Field(default="", max_length=80)
    pin: str = Field(default="", max_length=10)
    phone: str = Field(default="", max_length=30)
    email: str = Field(default="", max_length=200)
    gstin: str = Field(default="", max_length=20)


class Two(BaseModel):
    a: Typed
    b: Typed


@router.post("/merge/compare")
def merge_compare(req: Two, _user: User = Depends(require("accounts:view"))):
    return merge.compare(req.a.model_dump(), req.b.model_dump())


# ============================================================================ next needs, new customers
@router.get("/needs")
def needs_page(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, needs.everyone(scoped_state(conn, user)))


@router.get("/newcustomers")
def new_customers(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, leads.find(scoped_state(conn, user)))


# ============================================================================ what they build, who is leaving
@router.get("/robots")
def robots_page(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, robots.everyone(scoped_state(conn, user)))


@router.get("/leaving")
def leaving_page(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, leaving.everyone(scoped_state(conn, user)))


# ============================================================================ source switch and map
@router.get("/sources")
def sources(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """Every source with its own newest date, and how many facts rest on it alone."""
    st = scoped_state(conn, user)
    seen: dict[str, list[str]] = defaultdict(list)
    for r in st.records.values():
        seen[r["source"]].append(r.get("event_date") or "")
    alone: dict[str, int] = defaultdict(int)
    split = known = 0
    for a in st.accounts.values():
        for f in a["lineage"].values():
            known += 1
            split += bool(f.get("disagree"))
            if f.get("single_source"):
                alone[f["winning_source"]] += 1
    rows = [{"key": k, "label": merge.SOURCE[k], "records": len(v), "last_seen": max(v) or None, "only_source_of": alone[k]} for k, v in seen.items()]
    order = list(merge.SOURCE)
    return out(user, {"items": sorted(rows, key=lambda r: order.index(r["key"])), "facts": known, "one_source": sum(alone.values()), "disagree": split, "today": dataset.today().isoformat()})


@router.get("/sources/off")
def source_off(source: str = Query(max_length=32), focus: Optional[int] = None, user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    """The whole site as it would be without one source. Nothing is changed."""
    if source not in outage.SOURCES:
        raise HTTPException(400, "Unknown source")
    st = scoped_state(conn, user)
    key = ("off", source, focus)
    if key not in st.graph.memo:
        st.graph.memo[key] = outage.simulate(st, load_decisions(conn), db.get_meta(conn, "er_config", None), source, focus)
    return out(user, st.graph.memo[key])


@lru_cache(maxsize=1)
def _dots() -> list[list[float]]:
    """India drawn with its own PIN codes: one dot for every quarter degree that has one."""
    cells: dict[tuple[int, int], int] = defaultdict(int)
    for d in pins.directory().values():
        if d["lat"] and 6 < d["lat"] < 37.5 and 68 < d["lon"] < 97.6:
            cells[round(d["lat"] / DOT), round(d["lon"] / DOT)] += 1
    return [[round(a * DOT, 2), round(b * DOT, 2)] for a, b in sorted(cells)]


DOT = 0.42


@router.get("/map")
def india(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    st = scoped_state(conn, user)
    by: dict[str, dict[str, Any]] = {}
    for a in st.accounts.values():
        d = pins.lookup(a["pin"])
        if not a["city"] or not d or not d["lat"]:
            continue
        c = by.setdefault(a["city"], {"city": a["city"], "lat": [], "lon": [], "customers": 0, "leads": 0, "sales": 0.0, "accounts": []})
        c["lat"].append(d["lat"]); c["lon"].append(d["lon"])
        c["customers" if a["invoices"] else "leads"] += 1
        c["sales"] += a["lifetime_revenue"]
        c["accounts"].append(a["account_id"])
    rows = [{**c, "lat": round(sum(c["lat"]) / len(c["lat"]), 3), "lon": round(sum(c["lon"]) / len(c["lon"]), 3), "sales": round(c["sales"], 2)} for c in by.values()]
    return out(user, {"dots": _dots(), "cities": sorted(rows, key=lambda c: (-c["sales"], c["city"])), "unplaced": len(st.accounts) - sum(len(c["accounts"]) for c in rows)})


# ============================================================================ news radar
@router.get("/newsradar")
def news_board(user: User = Depends(require("accounts:view")), conn: db.Conn = Depends(get_conn)):
    return out(user, newsradar.board(conn, scoped_state(conn, user)))


@router.post("/newsradar/refresh")
def news_refresh(request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    if not limiter.hit("newsradar", 6):
        raise HTTPException(429, "The news was just read. Try again in a minute.")
    res = newsradar.refresh(conn)
    audit.record(conn, "news.refreshed", user, entity_type="news", after={"added": res["added"], "failed": len(res["failed"])}, ip=client_ip(request))
    return res


@router.post("/newsradar/{item_id}/save")
def news_save(item_id: int, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    try:
        res = newsradar.keep(conn, item_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not res.get("already_linked"):
        run_pipeline(conn)
        audit.record(conn, "news.saved_as_lead", user, entity_type="news_item", entity_id=item_id, after={"record_id": res["record_id"]}, ip=client_ip(request))
    st = get_state(conn)
    a = st.accounts.get(st.account_of.get(res["record_id"], -1))
    return {"account_id": a["account_id"] if a else None, "name": a["name"] if a else None}


@router.post("/newsradar/{item_id}/hide")
def news_hide(item_id: int, request: Request, user: User = Depends(require("signals:act")), conn: db.Conn = Depends(get_conn)):
    conn.execute("UPDATE news_items SET status = 'dismissed' WHERE id = ? AND record_id IS NULL", (item_id,))
    conn.commit()
    audit.record(conn, "news.dismissed", user, entity_type="news_item", entity_id=item_id, ip=client_ip(request))
    return {"ok": True}
