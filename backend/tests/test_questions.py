"""Plain questions a salesperson types, and what the box has to understand."""
from __future__ import annotations

import pytest


def ask(client, q):
    r = client.get("/api/ask", params={"q": q})
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def clean(client):
    client.post("/api/admin/reset")


def rows(client, q):
    return client.post("/api/territory/query", json={"query": q}).json()["rows"]


@pytest.mark.parametrize("q,out", [("customers not in agri", {"Agri-Drones"}), ("customers except colleges", {"STEAM/University Robotics Labs"}), ("not in medical or agri", {"Agri-Drones", "Medical Robotics"}), ("non agri customers in Pune", {"Agri-Drones"})])
def test_an_industry_can_be_ruled_out(client, q, out):
    found = rows(client, q)
    assert found and not out & {r["vertical"] for r in found}


def test_not_ordered_for_a_while(client):
    from backend.workflows import days_ago
    everyone = rows(client, "all customers")
    quiet = rows(client, "customers who have not ordered in 6 months")
    assert {r["account_id"] for r in quiet} == {r["account_id"] for r in everyone if days_ago(r["last_order"]) > 180}
    assert 0 < len(rows(client, "no orders for a year")) < len(quiet)
    # the opposite question still means the opposite
    assert all(days_ago(r["last_order"]) <= 180 for r in rows(client, "customers who bought lidar in the last 6 months"))


@pytest.mark.parametrize("q", ["overdue payments", "who owes us money", "customers with unpaid invoices"])
def test_overdue(client, q):
    a = ask(client, q)
    assert a["status"] == "found" and a["facets"][0]["type"] == "overdue" and 0 < len(a["matches"]) < 10


@pytest.mark.parametrize("q", ["who should i call today", "whom should I visit first?", "my call list"])
def test_today_question_gives_the_same_first_name_as_the_today_screen(client, q):
    assert ask(client, q)["matches"][0]["name"] == client.get("/api/today").json()["items"][0]["name"]


@pytest.mark.parametrize("q,word", [("what should I pitch to vayu", "Offer"), ("what did vayu buy", "Last order"), ("vayu gstin", "Karnataka"), ("contact of vayu", "Ananya"), ("tell me about vaayu autonomus", "Name match")])
def test_questions_about_one_customer(client, q, word):
    a = ask(client, q)
    assert a["status"] == "found" and a["matches"][0]["account_id"] == 1 and word in " ".join(a["matches"][0]["why"])


def test_new_companies_are_not_customers(client):
    a = ask(client, "new leads in hyderabad")
    assert a["matches"] and {m["kind"] for m in a["matches"]} == {"prospect"} and {m["city"] for m in a["matches"]} == {"Hyderabad"}


@pytest.mark.parametrize("q", ["who is tata motors", "tell me about zomato", "what should i pitch to zomato", "Lead Robotics", "Outstanding Robotics Pvt Ltd"])
def test_an_unknown_company_stays_unknown(client, q):
    a = ask(client, q)
    assert a["status"] == "unknown" and not a["matches"], a["headline"]


def test_every_answer_says_where_it_comes_from(client):
    for q in ("vayu", "560103", "customers in Pune", "who should i call today"):
        for m in ask(client, q)["matches"]:
            assert m["from"]["records"] >= 1 and m["from"]["evidence"]
            assert client.get(f"/api/evidence/{m['from']['evidence'][0]}").json()["account"]["account_id"] == m["account_id"]
