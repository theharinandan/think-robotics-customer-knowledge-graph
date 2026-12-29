"""Senzing as the matching engine. Tests that need Senzing are skipped where it is not installed; the rest always run."""
from __future__ import annotations

from pathlib import Path

import pytest

from backend import benchmark, confidence, outage, senzing_engine as sz
from backend import database as db
from backend.entity_resolution import Resolver, resolve
from backend.gstin_utils import make_gstin
from backend.pipeline import get_state, load_decisions, run_pipeline

from .conftest import with_senzing

needs = pytest.mark.skipif(not with_senzing(), reason="Senzing is not installed or is switched off")


def _rec(n, name, **k):
    return {"record_id": f"T{n}", "seq": n, "source": "CRM_MASTER", "name": name, "gstin": None, "email": None, "phone": None, "city": "Pune", "area": None, "state_code": "27", "pin": "411001",
            "contact_name": None, "contact_title": None, "vertical": None, "website": None, "event_date": "2026-01-01", "payload": {}, **k}


def test_key_becomes_a_number():
    assert sz.read_key("+NAME+TAX_ID-ADDRESS") == ({"NAME", "TAX_ID"}, {"ADDRESS"})
    assert sz.strength("+NAME+TAX_ID+OTHER_ID") == 0.98 > sz.strength("+NAME+TAX_ID") > sz.strength("+NAME+PHONE") > sz.strength("+NAME+WEBSITE") > sz.strength("+NAME")
    assert sz.strength("+NAME+PHONE-WEBSITE") < sz.strength("+NAME+PHONE")
    assert sz.POSSIBLE < min(v for _, _, v in sz.STRENGTH)


def test_company_is_as_sure_as_its_weakest_link():
    def pair(a, b, s, status="system"):
        return {"rec_a": a, "rec_b": b, "score": s, "status": status, "band": "auto", "reasons": []}
    assert confidence.identity(["a", "b", "c"], [pair("a", "b", 0.98), pair("b", "c", 0.80)], True)["confidence"] == 0.80
    assert confidence.identity(["a", "b"], [pair("a", "b", 0.60, "approved")], True)["confidence"] == 0.97


def test_too_many_records_or_no_senzing_uses_the_backup_rules(monkeypatch):
    monkeypatch.delenv("SUTRA_ENGINE", raising=False)
    monkeypatch.setattr(sz, "home", lambda: None)
    assert "not installed" in sz.why_not(10) and sz.engine_for(10) == "SUTRA rules"
    monkeypatch.setattr(sz, "home", lambda: "somewhere")
    assert "licence allows 500" in sz.why_not(501) and sz.engine_for(501) == "SUTRA rules"
    monkeypatch.setenv("SUTRA_ENGINE", "rules")
    assert "switched off" in sz.why_not(10)


@needs
def test_senzing_makes_the_match_and_shows_why():
    g = make_gstin("27", "ABCCT1234K", "1")
    res = resolve([_rec(1, "Trishul Mechatronics", gstin=g), _rec(2, "Trisul Mechatronics Pvt Ltd", gstin=g), _rec(3, "Zenith Foods", phone="9822011111")])
    assert res["engine"] == "Senzing" and res["clusters"] == [["T1", "T2"], ["T3"]]
    r = res["pairs"][0]["reasons"][0]
    assert r["signal"] == "SENZING_MATCH" and "+OTHER_ID" in r["key"] and "GSTIN" in r["detail"] and r["compared"]


@needs
def test_two_pans_never_share_a_company_even_if_everything_else_agrees():
    same = {"phone": "9822011111", "email": "a@trishulmech.in"}
    res = resolve([_rec(1, "Trishul Mechatronics", gstin=make_gstin("27", "ABCCT1234K", "1"), **same), _rec(2, "Trishul Mechatronics", gstin=make_gstin("27", "ABCCX9999K", "1"), **same)],
                  [{"action": "approve", "rec_a": "T1", "rec_b": "T2"}])
    assert res["clusters"] == [["T1"], ["T2"]]


@needs
def test_same_pan_is_one_company_even_after_a_change_of_name():
    a, b = _rec(1, "Trishul Mechatronics", gstin=make_gstin("27", "ABCCT1234K", "1")), _rec(2, "Vajra Aerospace", gstin=make_gstin("29", "ABCCT1234K", "1"), city="Bengaluru", state_code="29", pin="560001")
    assert resolve([a, b])["clusters"] == [["T1", "T2"]]
    assert resolve([a, b], [{"action": "reject", "rec_a": "T1", "rec_b": "T2"}])["clusters"] == [["T1"], ["T2"]]


@needs
def test_a_person_overrules_senzing():
    a, b = _rec(1, "Trishul Mechatronics", phone="9822011111"), _rec(2, "Trishul Mechatronics", phone="9822011111")
    assert len(resolve([a, b])["clusters"]) == 1
    assert len(resolve([a, b], [{"action": "reject", "rec_a": "T1", "rec_b": "T2"}])["clusters"]) == 2
    c = _rec(3, "Zenith Foods")
    assert len(resolve([a, c], [{"action": "approve", "rec_a": "T1", "rec_b": "T3"}])["clusters"]) == 1


@needs
def test_a_crash_is_survived(monkeypatch):
    recs = benchmark.generate(5, 200)[0]
    good = resolve(recs)
    sz._HELPERS["what-if"].proc.kill()
    again = resolve(recs)
    assert again["engine"] == "Senzing" and again["clusters"] == good["clusters"]
    monkeypatch.setattr(sz._Helper, "broken", None)

    def fail(self, q):
        raise sz.EngineDown("Senzing stopped unexpectedly")
    monkeypatch.setattr(sz._Helper, "ask", fail)
    res = resolve(recs)
    rules = Resolver()
    rules.update(recs)
    assert res["engine"] == "SUTRA rules" and res["clusters"] == rules.result()["clusters"] and sz.why_not(10) == "Senzing stopped unexpectedly"


@needs
def test_a_helper_that_dies_between_updates_is_replaced(client):
    conn = db.connect()
    try:
        run_pipeline(conn, full=True)
        before = get_state(conn).account_of
        sz._HELPERS["live"].proc.kill()
        m = run_pipeline(conn)
        assert m["engine"] == "Senzing" and get_state(conn).account_of == before
    finally:
        conn.close()


@needs
def test_no_working_copy_is_left_behind():
    resolve(benchmark.generate(5, 200)[0])
    h = sz._HELPERS["what-if"]
    proc, folder = h.proc, Path(h.dir)
    assert folder.exists()
    proc.stdin.close()  # what the helper sees when the app is force-stopped
    assert proc.wait(20) == 0 and not folder.exists()


@needs
def test_what_if_does_not_touch_the_live_copy(client):
    conn = db.connect()
    try:
        run_pipeline(conn, full=True)
        st = get_state(conn)
        outage.simulate(st, load_decisions(conn), None, "WEB_RFQ")
        assert run_pipeline(conn)["engine"] == "Senzing" and get_state(conn).account_of == st.account_of
    finally:
        conn.close()


def test_engine_screen_data(client):
    d = client.get("/api/proof/engine").json()
    assert d["records"] == 238 and d["limit"] == 500 and d["strength"] and (d["engine"] == "Senzing") == with_senzing()
    if with_senzing():
        assert d["note"] is None and [e["title"] for e in d["examples"]] == ["The least certain join", "An unclear pair, decided automatically"] and d["examples"][1]["decided"] and all(e["compared"] and e["key"] for e in d["examples"])
    else:
        assert d["note"]


# ---------------------------------------------------------------- unclear pairs decide themselves (either engine)
A, B, MAIL = "Sharma Robotics Pvt Ltd", "New Sharma Robotics Pvt Ltd", {"email": "info@sharmarobotics.in"}
P1, P2 = make_gstin("27", "AAKCS1234K"), make_gstin("27", "ABLCS9876Q")


@pytest.mark.parametrize("a, b, one", [
    ((A, MAIL), (B, MAIL), False),                                     # a divided company that kept the e-mail
    ((A, {**MAIL, "gstin": P1}), (B, MAIL), False),
    ((A, {**MAIL, "gstin": P1}), (B, {**MAIL, "gstin": P2}), False),
    ((A, {**MAIL, "gstin": P1}), (B, {**MAIL, "gstin": P1}), True),    # the tax ID says one company
    ((A, MAIL), ("Sharma Automation Pvt Ltd", MAIL), False),           # sister companies
    ((A, MAIL), ("Deccan Foods", MAIL), False),
    ((A, MAIL), ("Sharma Robotix", MAIL), True),                       # a spelling mistake
    ((A, {**MAIL, "phone": "9822011111"}), ("Sharma Robotics", {"email": "sharmarobotics.purchase@gmail.com", "phone": "9833022222"}), True),
    ((A, {**MAIL, "phone": "9822011111"}), ("Sharma Robotics", {"email": "sharma1985@gmail.com", "phone": "9833022222"}), False),  # could be anyone called Sharma
])
def test_no_pair_waits_for_a_person(a, b, one):
    res = resolve([_rec(1, a[0], **a[1]), _rec(2, b[0], **b[1])])
    assert (len(res["clusters"]) == 1) == one
    assert not any(p["band"] == "review" for p in res["pairs"])


def test_a_later_record_changes_the_automatic_decision():
    from backend.entity_resolution import Resolver
    recs = [_rec(1, A, gstin=P1, **MAIL), _rec(2, B, **MAIL), _rec(3, B, gstin=P1, **MAIL)]
    r = Resolver()
    r.update(recs[:2])
    assert len(r.result()["clusters"]) == 2
    r.update(recs[2:])
    full = Resolver()
    full.update(recs)
    assert r.result()["clusters"] == full.result()["clusters"] and any({"T1", "T3"} <= set(c) for c in r.result()["clusters"])


def test_a_mailbox_is_not_a_company_by_its_first_word_alone():
    from backend.entity_resolution import named_mailbox
    assert named_mailbox("krishidrones.accounts@gmail.com", "Krishi Drone Works") and named_mailbox("akashmaps@gmail.com", "Akaash Maping Drones")
    assert not named_mailbox("akash1987@gmail.com", "Akash Mapping Drones") and not named_mailbox("akashmaps@akashmaps.in", "Akash Mapping Drones")
