"""What a customer is building, who is leaving, the source switch and the map, on the 12-month sample file with known answers."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from rapidfuzz import process

from backend import leaving, merge, robots
from backend import database as db
from backend.pipeline import get_state
from backend.tests.test_site import opened, send

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(scope="module")
def year(client):
    from make_sample_workbook import year as make
    r = send(client, "load", (ROOT / "samples" / "SUTRA_sample_year.xlsx").read_bytes())
    assert r.status_code == 200, r.text
    truth = make()[1]
    low = {k: k.lower() for k in truth}
    yield client, lambda name: truth[process.extractOne(name.lower(), low)[2]]
    client.post("/api/admin/reset")


@pytest.mark.parametrize("name,job", [
    ("NVIDIA Jetson Orin NX 16GB", "computer"), ("RPLiDAR A1M8 360 Laser Scanner", "lidar"), ("Intel RealSense D435i Depth Camera", "camera"), ("Raspberry Pi HQ Camera Module", "camera"),
    ("Hub Motor 6.5 inch with Encoder", "drive"), ("2212 920KV Brushless Drone Motor", "rotor"), ("30A Brushless ESC", "esc"), ("NEMA 17 Stepper Motor", "stepper"), ("TMC2209 Stepper Driver", "driver"),
    ("Pixhawk 6C Flight Controller", "flight"), ("6-DOF Robotic Arm Kit", "arm"), ("Two-Finger Electric Gripper", "gripper"), ("LiPo Battery 4S 5200mAh", "battery")])
def test_a_product_name_tells_its_job(name, job):
    assert robots.jobs_of(name) == (job,)


def test_things_that_are_no_robot_part():
    for n in ("PLA Filament 1 kg", "LiPo Battery Charger", "Soldering Station", "Jetson Camera Cable"):
        assert robots.jobs_of(n) == (), n


def test_not_sure_when_the_parts_fit_more_than_one_machine():
    assert robots.decide({"camera"}, None)[0] is None
    assert robots.decide({"battery"}, None)[0] is None
    assert robots.decide(set(), "Warehouse Robotics")[0] is None
    assert robots.decide({"lidar", "drive", "wheels"}, None)[0] == "amr"
    assert robots.decide({"flight", "props", "esc"}, None)[0] == "drone"


def test_machines_are_told_right(year):
    c, truth = year
    page = c.get("/api/robots").json()
    known = [(truth(r["account"]), r) for r in page["items"]]
    assert len(known) > 70 and sum(t["kind"] == r["machine"] for t, r in known) / len(known) > 0.97
    gaps = [(set(t["elsewhere"]), {p["sku"] for p in r["parts"] if p["state"] == "missing"}) for t, r in known if t["kind"] == r["machine"]]
    right = sum(len(a & b) for a, b in gaps)
    assert right / sum(len(b) for _, b in gaps) > 0.9 and right / sum(len(a) for a, _ in gaps) > 0.75
    assert page["check"]["enough"] and page["check"]["found"] > 0.8 > 4 * page["check"]["random"]
    assert all(t["kind"] is None or not r["machine"] for t, r in ((truth(r["account"]), r) for r in page["unsure"]) if t["kind"] is None)


def test_every_part_has_proof_or_a_price(year):
    c, _ = year
    for r in c.get("/api/robots").json()["items"]:
        assert r["have"] + sum(p["state"] in ("missing", "unsold") for p in r["parts"]) == r["total"]
        for p in r["parts"]:
            assert p["evidence"] if p["state"] in ("bought", "asked") else p["state"] == "unsold" or p["price"] > 0 and p["qty"] >= 1


def test_the_gap_becomes_a_quote(year):
    c, _ = year
    r = next(x for x in c.get("/api/robots").json()["items"] if x["value"])
    lines = [{"sku": p["sku"], "qty": p["qty"], "discount": 0} for p in r["parts"] if p["state"] == "missing"]
    q = c.post("/api/quotes/preview", json={"account_id": r["account_id"], "lines": lines, "delivery_state": c.get(f"/api/quotes/options/{r['account_id']}").json()["delivery_state"]}).json()
    assert q["totals"]["taxable"] == pytest.approx(r["value"]) and q["totals"]["total"] > q["totals"]["taxable"]


def test_who_is_leaving(year):
    c, truth = year
    page = c.get("/api/leaving").json()
    flagged = {r["account_id"] for r in page["items"]}
    left = {a["account_id"] for a in c.get("/api/companies").json()["items"] if a["customer"] and truth(a["name"])["left"]}
    assert len(flagged & left) / len(left) > 0.9 and len(flagged - left) <= 2
    assert page["tested"]["right"] > 4 * page["tested"]["normal"]
    assert sum(bool(r["why"]) for r in page["items"]) > len(flagged) / 2 and all(w["ev"] for r in page["items"] for w in r["why"])


def test_leaving_rules():
    now = date(2026, 11, 30)
    weekly = [now - timedelta(days=d) for d in (100, 80, 60, 40)]
    assert leaving._judge(weekly, now, [])["level"] == "Slowing down"
    assert leaving._judge(weekly[:3], now, []) is None
    assert leaving._judge([now - timedelta(days=d) for d in (70, 50, 30, 10)], now, [])["level"] is None
    assert leaving._judge([now - timedelta(days=d) for d in (16, 14, 12, 10)], now, [])["level"] is None  # ten days is never an alarm


def test_one_month_is_too_short_for_the_alert(client):
    send(client, "load", (ROOT / "samples" / "SUTRA_sample_month.xlsx").read_bytes())
    page = client.get("/api/leaving").json()
    assert not page["enough"] and page["items"] == []
    client.post("/api/admin/reset")


def test_loose_records_join_the_only_company_with_the_name(client):
    send(client, "load", (ROOT / "samples" / "SUTRA_sample_year.xlsx").read_bytes())
    with opened() as conn:
        m = merge.summary(get_state(conn))
    assert abs(m["funnel"]["companies"] - 96) <= 2 and m["decided"]["Only match"] > 10
    client.post("/api/admin/reset")


def test_a_source_can_be_switched_off(client):
    s = client.get("/api/sources").json()
    assert {i["key"] for i in s["items"]} >= {"CRM_MASTER", "ERP_GST_INVOICE"} and all(i["last_seen"] for i in s["items"]) and 0 < s["one_source"] < s["facts"]
    before = client.get("/api/data/info").json()["records"]
    aid = client.get("/api/companies").json()["items"][5]["account_id"]
    r = client.get(f"/api/sources/off?source=CRM_MASTER&focus={aid}").json()
    assert r["after"]["Unknown"] > r["before"]["Unknown"] and r["changed"][0]["account_id"] == aid and r["machines_after"] > 0
    assert client.get("/api/data/info").json()["records"] == before
    assert client.get("/api/sources/off?source=NOPE").status_code == 400


def test_the_map(client):
    m = client.get("/api/map").json()
    assert len(m["dots"]) > 800 and m["cities"] and all(6 < c["lat"] < 37.5 and 68 < c["lon"] < 98 for c in m["cities"])


def test_old_company_page_carries_robot_and_rhythm(client):
    for a in client.get("/api/companies").json()["items"][:8]:
        x = client.get(f"/api/companies/{a['account_id']}/next").json()
        assert "robot" in x and "rhythm" in x
