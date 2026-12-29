"""The website: a workbook in, every screen out. Also the news radar, next needs and new customers."""
from __future__ import annotations

import io
from contextlib import contextmanager
from pathlib import Path

import openpyxl
import pytest

from backend import database as db
from backend import leads, merge, needs, newsradar, workbook
from backend.pipeline import get_state

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "SUTRA_sample_month.xlsx"


@contextmanager
def opened():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def book(**sheets) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title.replace("_", " "))
        for r in rows:
            ws.append(r)
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def send(c, step, content, mode="replace", name="data.xlsx", **data):
    return c.post(f"/api/data/{step}", files={"file": (name, content)}, data={"mode": mode, **data})


@pytest.fixture(scope="module")
def loaded(client):
    r = send(client, "load", SAMPLE.read_bytes())
    assert r.status_code == 200, r.text
    yield client
    client.post("/api/admin/reset")


def test_reading_a_file_stores_nothing(client):
    before = client.get("/api/data/info").json()["records"]
    r = send(client, "read", SAMPLE.read_bytes()).json()
    assert r["ok"] and r["records"] > 500 and len(r["sheets"]) == 6 and all(not s["skipped"] for s in r["sheets"])
    assert client.get("/api/data/info").json()["records"] == before


def test_every_screen_works_on_uploaded_data(loaded):
    info = loaded.get("/api/data/info").json()
    assert info["records"] > 500 and not info["sample"] and info["as_of"] == "2026-11-30" and info["file"] == "data.xlsx"
    home = loaded.get("/api/home").json()
    assert home["customers"] > 100 and home["needs"] and home["leads"] and home["trend"]
    rows = loaded.get("/api/companies").json()["items"]
    for a in rows[:3] + rows[-3:]:
        i = a["account_id"]
        for url in (f"/api/briefs/{i}", f"/api/companies/{i}/next", f"/api/merge/{i}", f"/api/graph/customer/{i}"):
            assert loaded.get(url).status_code == 200, url
    for url in ("/api/merge", "/api/needs", "/api/newcustomers", "/api/newsradar", "/api/territory/summary"):
        assert loaded.get(url).status_code == 200, url


@pytest.mark.parametrize("q,kind", [("Pune customers buying lidar", "product"), ("Bengaluru drone companies", "vertical"), ("jetson buyers with open tickets", "open_tickets")])
def test_questions_use_the_words_of_the_uploaded_data(loaded, q, kind):
    r = loaded.post("/api/territory/query", json={"query": q}).json()
    assert r["rows"] and kind in {f["type"] for f in r["facets"]}, r["facets"]


def test_matching_an_uploaded_month(loaded):
    """130 companies and 26 leads were written into the sample, with spelling mistakes in every sheet."""
    with opened() as conn:
        st = get_state(conn)
        m = merge.summary(st)
        assert abs(m["funnel"]["companies"] - 156) <= 3 and m["decided"]["Trained model"] > 20
        for c in m["companies"][:40]:
            s = merge.story(st, c["account_id"])
            assert sum(1 + x["more"] for x in s["steps"]) == c["records"] and all(x["link"] or i == 0 for i, x in enumerate(s["steps"])), c["name"]
            assert len({st.records[r]["gstin"][2:12] for r in st.accounts[c["account_id"]]["record_ids"] if st.records[r]["gstin"] and r not in {i["record_id"] for i in st.invalid_gstins}}) <= 1


def test_needs_have_proof_and_beat_the_simple_guess(loaded):
    with opened() as conn:
        st = get_state(conn)
        n = needs.everyone(st)
    assert {"ASKED", "REORDER", "ALSO_BUY"} <= set(n["kinds"])
    assert all(r["evidence"] and all(e in st.ev_index for e in r["evidence"]) and r["how"] for x in n["items"] for r in x["reasons"])
    t = n["tested"]
    rate = {m["method"]: m["hit3"] for m in t["methods"]}
    assert t["cases"] >= 100 and rate[t["used"]] == max(rate.values()) > rate["popular"] + 0.2
    for x in n["items"]:
        a = st.accounts[x["account_id"]]
        if x["kind"] == "ALSO_BUY":
            assert x["sku"] not in {s["sku"] for s in a["skus"]} and a["account_id"] not in {p["account_id"] for p in x["peers"]}


def test_a_new_lead_never_ordered(loaded):
    with opened() as conn:
        st = get_state(conn)
        found = leads.find(st)
    assert found["items"] and found["tested"]["hit"] > found["tested"]["popular"]
    for x in found["items"]:
        assert not st.accounts[x["account_id"]]["invoices"] and x["evidence"]
        assert x["score"] == round(sum(p["score"] for p in x["parts"])) and all(0 <= p["score"] <= p["max"] for p in x["parts"])


# ============================================================================ odd files
def test_odd_layout_and_unknown_words(client):
    f = book(Sales_Register=[["Nimbus Sales Register"], [], ["Inv No", "Inv Date", "Party", "Place", "Particulars", "Qty", "Rate"], ["A1", "03-11-2026", "Zenlith Foods Pvt Ltd", "Surat", "Conveyor Belt 2m", 3, 1200],
                             ["A2", "05-11-2026", "ZENLITH FOODS", "Surat", "Conveyor Belt 2m", 2, 1200], ["A3", "09-11-2026", "Omkar Textiles", "Surat", "Loom Motor", 1, 9000]])
    r = send(client, "read", f).json()
    assert r["ok"] and r["sheets"][0]["kind"] == "orders" and r["records"] == 3
    done = send(client, "load", f).json()
    assert done["customers"] == 2 and done["products"] == 2
    rows = {a["name"]: a for a in client.get("/api/companies").json()["items"]}
    assert max(a["revenue"] for a in rows.values()) in (9000, 6000)
    # adding the same file again changes nothing; a new month is added to the old one
    assert send(client, "load", f, "add").status_code == 400
    more = book(Orders=[["Invoice No", "Date", "Company Name", "City", "Item", "Qty", "Rate"], ["B1", "03-12-2026", "Zenlith Foods Private Limited", "Surat", "Conveyor Belt 2m", 1, 1200]])
    assert send(client, "load", more, "add").json()["records"] == 4 and len(client.get("/api/companies").json()["items"]) == 2


def test_csv_and_bad_files(client):
    csv = "Company Name,City,Phone,Email\nAlpha Robots,Pune,9845011223,a@alpharobots.in\nBeta Labs,Pune,9845011224,b@betalabs.in\n".encode()
    assert send(client, "read", csv, name="c.csv").json()["records"] == 2
    n = client.get("/api/data/info").json()["records"]
    for name, content in (("x.xlsx", b"not a workbook"), ("x.xlsx", b"PK\x03\x04broken"), ("x.exe", b"MZ"), ("e.csv", b""), ("j.csv", b"a,b\n1,2\n")):
        r = send(client, "load", content, name=name)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), (name, r.text)
    assert send(client, "read", csv, name="c.csv", choices="[1]").status_code == 400
    assert client.get("/api/data/info").json()["records"] == n


def test_a_failed_load_keeps_the_old_data(client, monkeypatch):
    n = client.get("/api/data/info").json()["records"]
    monkeypatch.setattr(workbook, "run_pipeline", lambda conn: 1 / 0)
    with pytest.raises(ZeroDivisionError), opened() as conn:
        workbook.load(conn, "a.csv", b"Company Name,City\nAlpha,Pune\n", 100, "replace", None, None)
    monkeypatch.undo()
    assert client.get("/api/data/info").json()["records"] == n


def test_who_may_replace_the_data(client, as_user):
    f = b"Company Name,City\nAlpha Robots,Pune\n"
    assert send(as_user("rep.south@sutra.local"), "load", f, name="a.csv").status_code == 403
    assert send(as_user("reviewer@sutra.local"), "load", f, name="a.csv").status_code == 403
    assert send(as_user("analyst@sutra.local"), "read", f, name="a.csv").status_code == 403


# ============================================================================ compare two
@pytest.mark.parametrize("a,b,same", [
    ({"name": "Kaveri Institute of Technology", "city": "Bengaluru"}, {"name": "Kaveri Instt of Tecnology", "city": "Bangalore"}, True),
    ({"name": "ABC Robotics Pvt Ltd", "phone": "9845011223"}, {"name": "A.B.C Robotic", "phone": "+91 98450 11223"}, True),
    ({"name": "ABC Robotics", "city": "Pune"}, {"name": "ABC Rubber", "city": "Pune"}, False),
    ({"name": "Asha Drones", "gstin": "29AAKCA4821M1ZM"}, {"name": "Usha Pumps"}, False)])
def test_compare_two(client, a, b, same):
    r = client.post("/api/merge/compare", json={"a": a, "b": b}).json()
    assert r["same"] is same and r["link"]["said"]


# ============================================================================ news
@pytest.mark.parametrize("title,name", [
    ("Defence-tech startup UNMANND raises $5 Mn led by Accel", "UNMANND"), ("Five Lasercut Raises ₹20 Crore in Negen-Led Round", "Five Lasercut"), ("Exclusive: Bengaluru-based Skylark Drones secures Rs 40 Cr", "Skylark Drones"),
    ("How India raises its drone game", None), ("Government launches drone scheme", None), ("Top 10 robotics startups to watch", None), ("Students build robot for floods", None)])
def test_company_in_a_headline(title, name):
    assert newsradar.company(title) == name


def test_food_and_finance_are_not_leads():
    assert not newsradar.judge({"title": "Ice cream brand Hocco raises Rs 460 Cr", "summary": "It will build a plant"})["related"]
    j = newsradar.judge({"title": "Skylark Drones raises Rs 40 Cr", "summary": "Bengaluru drone maker"})
    assert j["related"] and j["kind"] == "Funding" and j["city"] == "Bengaluru" and j["score"] == sum(p["score"] for p in j["parts"])


def test_news_to_lead(client, monkeypatch):
    from backend.security import iso
    client.post("/api/admin/reset")
    known = next(a for a in client.get("/api/companies").json()["items"] if a["customer"])["name"]
    items = [{"title": "Skylark Drones raises Rs 40 Cr to build a new plant", "url": "https://news.example/1", "summary": "Bengaluru drone maker", "published": iso()},
             {"title": f"{known} opens new robotics factory", "url": "https://news.example/2", "summary": "", "published": iso()},
             {"title": "Hocco raises Rs 460 Cr for ice cream", "url": "https://news.example/3", "summary": "", "published": iso()}]
    monkeypatch.setattr(newsradar, "_feed", lambda src: (src, items, None) if src["name"] == "Inc42" else (src, [], "HTTP 500"))
    r = client.post("/api/newsradar/refresh").json()
    assert r["added"] == 3 and len(r["failed"]) == len(newsradar.FEEDS) - 1
    assert client.post("/api/newsradar/refresh").json()["added"] == 0
    b = client.get("/api/newsradar").json()
    assert [x["company"] for x in b["new"]] == ["Skylark Drones"] and [x["account"]["name"] for x in b["ours"]] == [known] and b["not_related"] == 1
    saved = client.post(f"/api/newsradar/{b['new'][0]['id']}/save").json()
    lead = next(x for x in client.get("/api/newcustomers").json()["items"] if x["account_id"] == saved["account_id"])
    assert lead["name"] == "Skylark Drones" and lead["reasons"][0]["url"] == "https://news.example/1"
    assert client.post(f"/api/newsradar/{b['new'][0]['id']}/save").json()["account_id"] == saved["account_id"]
    assert client.post("/api/newsradar/999999/save").status_code == 404
    client.post("/api/admin/reset")
