"""The ABC Robotics example, the merge simulation and the phone-sized customer graph."""
from __future__ import annotations

from backend import simulation
from backend.entity_resolution import different_business, fold_name, normalize_name

from .conftest import login


def test_dotted_and_spaced_initials_are_one_word():
    assert normalize_name("A.B.C. Robotics") == normalize_name("A B C Robotics") == normalize_name("ABC Robotics Pvt Ltd")
    assert normalize_name("M/s Rao Drones") == ["m", "s", "rao", "drones"] and normalize_name("M.S. Rao Drones") == ["rao", "drones"]
    assert normalize_name("S Kumar Robotics") == ["s", "kumar", "robotics"]  # one initial is left alone


def test_a_word_cut_short_is_not_another_business():
    assert not different_business(fold_name("ABC Rob."), fold_name("ABC Robotics"))
    assert different_business(fold_name("ABC Rubber"), fold_name("ABC Robotics"))
    assert different_business(fold_name("Rudra Industries"), fold_name("Rudra Mechatronics"))


def test_six_records_of_one_company_become_one_customer_and_the_lookalikes_stay_out():
    r = simulation.run()
    assert [g["records"] for g in r["groups"]] == [["R01", "R02", "R03", "R04", "R05", "R06"], ["R07"], ["R08"]]
    assert r["groups"][0]["total"] == 605000 and r["groups"][0]["places"] == ["Bengaluru", "Pune"]
    f = r["funnel"]
    assert f["records"] == 8 and f["possible"] == 28 and f["joined"] <= f["compared"] <= f["possible"] and f["customers"] == 3
    where = {rid: i for i, g in enumerate(r["groups"]) for rid in g["records"]}
    for p in r["pairs"]:  # what the screen says about a pair is what happened to it
        assert (p["result"] == "apart") == (where[p["a"]] != where[p["b"]]) and p["why"]


def test_a_typed_record_joins_or_stays_out_on_its_clues():
    same = simulation.run([{"name": "ABC Robotix", "phone": "98450 11223", "city": "Bengaluru", "state_code": "29"}])
    assert "R09" in same["groups"][0]["records"]
    other = simulation.run([{"name": "Tata Motors", "city": "Pune", "state_code": "27"}])
    assert ["R09"] in [g["records"] for g in other["groups"]]


def test_simulation_api_saves_nothing(client):
    before = client.get("/api/status").json()["raw_records"]
    r = client.post("/api/simulate", json={"extra": [{"name": "ABC Robotics", "gstin": "bad"}]})
    assert r.status_code == 200 and r.json()["all"]["customers"] == 48
    assert client.get("/api/status").json()["raw_records"] == before
    assert client.post("/api/simulate", json={"extra": [{"name": "xx"}] * 5}).status_code == 422


def test_customer_map_counts_and_links(client):
    brief = client.get("/api/briefs/1").json()
    m = client.get("/api/graph/customer/1").json()
    b = {x["key"]: x for x in m["branches"]}
    assert b["orders"]["total"] == len(brief["invoices"]) and b["products"]["total"] == len(brief["skus"])
    assert b["records"]["total"] == m["records"] == len(brief["account"]["record_ids"])
    assert all(o["account_id"] != 1 for i in b["products"]["items"] for o in i["others"])
    ev = b["orders"]["items"][0]["evidence"]
    assert client.get(f"/api/evidence/{ev}").status_code == 200
    assert client.get("/api/graph/customer/99999").status_code == 404


def test_graph_hides_contact_details_from_roles_that_may_not_see_them(client):
    from backend.security import mask_pii
    for path in ("/api/graph/customer/1", "/api/graph/ego/1"):
        raw = client.get(path).json()
        assert "ananya.bhat@" in str(raw)
        assert "ananya.bhat@" not in str(mask_pii(raw)) and "siddharth.sharma@" not in str(mask_pii(raw))
    masked = mask_pii(client.get("/api/graph/ego/1").json())  # every link still points at a node
    ids = {n["id"] for n in masked["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in masked["edges"])
