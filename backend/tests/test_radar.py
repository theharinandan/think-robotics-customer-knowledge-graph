"""Project Radar: reading a tender, finding the customer, the parts list and the hand-off to a quote."""
from __future__ import annotations

import pytest

from backend import radar


def items(text, state="sell"):
    return {i["sku"] or i["text"]: i["qty"] for i in radar.read(text)["items"] if i["state"] == state}


def test_sample_is_read_in_full():
    t = radar.read(radar.SAMPLE)
    assert (t["org"], t["ref"], t["closes"], t["days_left"], t["budget"], t["pin"]) == ("Kaveri Instt. of Technology", "KIT/ROB/2026/017", "2027-01-15", 40, 2_800_000, "560103")
    assert items(radar.SAMPLE) == {"JETSON-ORIN-NANO-SUPER": 10, "LIDAR-SS-2D3D": 4, "COBOT-6DOF-KIT": 1, "RPI5-8G-IND": 10}
    assert all(i["quote"] in radar.SAMPLE for i in t["items"])  # every item can be traced to its line
    assert {c["what"] for c in t["checks"]} >= {"Deposit (EMD)", "Maker's authorisation", "Past experience", "Warranty", "Delivery time"}


@pytest.mark.parametrize("line,want", [
    ("1. Raspberry Pi 5 kit, 8 GB, 10 Nos", {"RPI5-8G-IND": 10}),
    ("- Quadcopter kit x 3", {"DRONE-SURVEY-KIT": 3}),
    ("- ESP32 development boards - Qty: 40", {"ESP32-S3-AI-MIC": 40}),
    ("2 | 7 | LiDAR sensor", {"LIDAR-SS-2D3D": 7}),
    ("- Mounting bracket for LiDAR sensor - 4 nos", {}),
    ("1. 3D printer, 2 Nos", {}),
    ("1. LiDAR sensor, 2 Nos (not required in phase 1)", {}),
    ("3. AI edge computer 100 TOPS, 2 Nos", {"JETSON-ORIN-NX-16": 2}),
    ("3. AI edge computer 40 TOPS, 32 GB RAM, 2 Nos", {"JETSON-AGX-ORIN-64": 2}),
    ("3. GPU board 1000 TOPS, 1 No", {}),
    ("The college invites bids for supply of 5 LiDAR sensors and 12 Jetson Orin NX modules.", {"LIDAR-SS-2D3D": 5, "JETSON-ORIN-NX-16": 12}),
])
def test_item_lines(line, want):
    assert items("Name of Organisation: Test College\n" + line) == want


@pytest.mark.parametrize("text,iso", [("Closing Date: 05/01/2027", "2027-01-05"), ("Last date for submission of bids: 15th January 2027", "2027-01-15"), ("Bids must reach us on or before 3 Feb 2027", "2027-02-03"), ("Closing Date: 45/99/2027", None)])
def test_closing_dates_are_day_first(text, iso):
    assert radar.read(text)["closes"] == iso


def test_what_they_own_never_cuts_a_tendered_quantity_and_only_stops_suggestions():
    acc = {"skus": [{"sku": "RPI5-8G-IND", "qty": 37, "evidence": ["EV-1"]}, {"sku": "ARDUCAM-STEREO-IND", "qty": 2, "evidence": ["EV-2"]}], "rfqs": []}
    p = radar.plan(radar.read(radar.SAMPLE), radar.SAMPLE, acc)
    pi = next(x for x in p["parts"] if x["sku"] == "RPI5-8G-IND")
    assert pi["qty"] == 10 and pi["owned"] == 37
    assert [x["sku"] for x in p["has"]] == ["ARDUCAM-STEREO-IND"]
    assert "YIHUA-938D" not in {x["sku"] for x in p["extra"]}  # the tender said no to it


def test_tender_finds_the_customer_and_joins_their_graph(client):
    client.post("/api/admin/reset")
    r = client.post("/api/radar/read", json={"text": radar.SAMPLE}).json()
    assert r["who"]["status"] == "customer" and r["who"]["account"]["name"].startswith("Kaveri Institute of Technology") and r["saved_to"] is None
    assert next(p for p in r["parts"] if p["sku"] == "RPI5-8G-IND")["owned"] > 0
    before = client.get("/api/status").json()
    a = client.post("/api/radar/save", json={"text": radar.SAMPLE}).json()
    assert a["account_id"] == r["who"]["account"]["account_id"]
    assert client.post("/api/radar/save", json={"text": radar.SAMPLE.upper()}).json() == a  # the same tender twice is saved once
    after = client.get("/api/status").json()
    assert after["raw_records"] == before["raw_records"] + 1 and after["accounts"] == before["accounts"] and after["over_merged_clusters"] == 0
    news = next(b for b in client.get(f"/api/graph/customer/{a['account_id']}").json()["branches"] if b["key"] == "news")
    assert any("Autonomous Robotics Teaching Laboratory" in i["label"] for i in news["items"])
    q = client.post("/api/quotes", json={"account_id": a["account_id"], "delivery_state": "29", "play": "NEXT_NEED", "lines": [{"sku": p["sku"], "qty": p["qty"]} for p in r["parts"]]})
    assert q.status_code == 200 and q.json()["totals"]["taxable"] == round(sum(p["qty"] * p["unit_price"] for p in r["parts"]), 2)


def test_unknown_buyer_becomes_a_prospect_that_can_be_quoted(client):
    client.post("/api/admin/reset")
    text = "Name of Organisation: Zenith Marine University\nDelivery Location: Chennai 600032\nClosing Date: 15-01-2027\n1. LiDAR sensor, 5 Nos"
    assert client.post("/api/radar/read", json={"text": text}).json()["who"]["status"] == "new"
    a = client.post("/api/radar/save", json={"text": text}).json()
    assert a["kind"] == "prospect" and client.get(f"/api/quotes/options/{a['account_id']}").status_code == 200


@pytest.mark.parametrize("name,place,status", [
    ("Kaveri Institute of Technology", "Bengaluru 560103", "customer"), ("Kaveri Instt. of Tech.", "Bengaluru", "customer"), ("The Registrar, Kaveri Institute of Technology", "Bengaluru", "customer"),
    ("Kaveri Institute of Management", "Bengaluru", "new"), ("Kaveri Institute of Pharmacy", "Bengaluru", "new"), ("Kaveri Institute of Technology", "Pune 411001", "unsure"),
])
def test_only_the_right_college_is_taken_for_our_customer(client, name, place, status):
    r = client.post("/api/radar/read", json={"text": f"Name of Organisation: {name}\nDelivery Location: {place}\n1. LiDAR sensor, 5 Nos"}).json()
    assert r["who"]["status"] == status, r["who"]


def test_tender_without_a_name_is_not_saved(client):
    r = client.post("/api/radar/read", json={"text": "1. LiDAR sensor, 5 Nos and nothing else"})
    assert r.status_code == 200 and r.json()["who"] is None
    assert client.post("/api/radar/save", json={"text": "1. LiDAR sensor, 5 Nos and nothing else"}).status_code == 400


def test_a_rep_cannot_see_or_take_another_teams_customer(client, as_user):
    client.post("/api/admin/reset")
    rep = as_user("rep.west@sutra.local")
    r = rep.post("/api/radar/read", json={"text": radar.SAMPLE}).json()
    assert r["who"]["account"]["account_id"] is None and r["who"]["account"]["name"] is None and "revenue" not in r["who"]
    assert all(p["owned"] == 0 for p in r["parts"])
    assert rep.post("/api/radar/save", json={"text": radar.SAMPLE}).status_code == 403
    assert as_user("analyst@sutra.local").post("/api/radar/save", json={"text": radar.SAMPLE}).status_code == 403
