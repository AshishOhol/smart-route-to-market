"""A3 plans: DS005's Pending plan PH000800 (approver TS003, ASM AS003) on 10 Dec 2026."""
import pytest

from engine import jobs, notifications, plans, visits
from engine._util import fetch, fetch_one
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound, PlanLocked


def test_pending_plans_for_tse_matches_contract(fresh_db):
    got = plans.pending_plans("TS003")
    assert len(got) == 1
    p = got[0]
    assert (p["plan_header_id"], p["plan_date"], p["dsr_code"], p["dsr_name"], p["beat_code"]) == \
        ("PH000800", "2026-12-10", "DS005", "Mahesh Rao", "BT024")
    assert (p["total_outlets"], p["carry_outlets"], p["needs_approval_from"], p["escalated_to"]) == (29, 4, "TS003", None)
    first = p["outlets"][0]
    assert (first["plan_id"], first["outlet_code"], first["plan_seq"], first["source"], first["carry_from_beat"],
            first["priority_score"]) == ("JP0017133", "OL000572", 1, "Carry-over", "BT023", 5.14)
    assert len(p["outlets"]) == 29


def test_pending_plans_other_people_see_nothing(fresh_db):
    assert plans.pending_plans("TS001") == []
    assert plans.pending_plans("AS003") == []          # not escalated yet
    assert plans.pending_plans("DS005") == []


def test_approve_unlocks_check_in(fresh_db):
    with pytest.raises(PlanLocked):
        visits.check_in("DS005", "OL000584", "at_outlet")
    r = plans.approve_plan("PH000800", "TS003")
    assert (r["plan_header_id"], r["status"], r["approved_by"], r["approved_at"]) == \
        ("PH000800", "Approved", "TS003", "2026-12-10 12:00:00")
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800' "
                     "AND visit_status = 'Awaiting approval'")["n"] == 0
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    assert v["within_geofence"] is True
    log = fetch("SELECT action, acted_by FROM APP.PLAN_APPROVAL_LOG WHERE plan_header_id = 'PH000800'")
    assert log == [{"action": "Approved", "acted_by": "TS003"}]
    n = notifications.list_notifications("DS005", unread_only=True)
    assert [x["notif_type"] for x in n] == ["Plan"] and n[0]["ref_id"] == "PH000800"


def test_approve_permissions_and_state(fresh_db):
    with pytest.raises(NotAllowed):
        plans.approve_plan("PH000800", "TS001")
    with pytest.raises(NotAllowed):
        plans.approve_plan("PH000800", "AS003")        # ASM only after R6
    with pytest.raises(NotFound):
        plans.approve_plan("PH999999", "TS003")
    plans.approve_plan("PH000800", "TS003")
    with pytest.raises(InvalidState):
        plans.approve_plan("PH000800", "TS003")


def test_edit_remove_matches_contract(fresh_db):
    r = plans.edit_plan("PH000800", "TS003", remove=["OL000571"])
    assert r == {"plan_header_id": "PH000800", "status": "Approved", "total_outlets": 28, "action": "Edited"}
    hdr = fetch_one("SELECT plan_status, total_outlets, carry_outlets FROM CORE.PLAN_HEADER "
                    "WHERE plan_header_id = 'PH000800'")
    assert hdr == {"plan_status": "Approved", "total_outlets": 28, "carry_outlets": 3}
    assert fetch_one("SELECT visit_status FROM CORE.JOURNEY_PLAN WHERE plan_id = 'JP0017136'")["visit_status"] == "Removed"
    log = fetch_one("SELECT action, note FROM APP.PLAN_APPROVAL_LOG WHERE plan_header_id = 'PH000800'")
    assert log == {"action": "Edited", "note": "removed=OL000571; added="}


def test_edit_add_reorder_and_cap(fresh_db):
    mine = [o["outlet_code"] for o in plans.addable_outlets("PH000800", "TS003")]
    r = plans.edit_plan("PH000800", "TS003", add=[mine[0]])           # 29 + 1 = 30 = cap
    assert r["total_outlets"] == 30
    row = fetch_one("SELECT source, visit_status FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800' "
                    f"AND outlet_code = '{mine[0]}'")
    assert row == {"source": "Approver add", "visit_status": "Open"}


def test_edit_over_cap_and_bad_input(fresh_db):
    mine = [o["outlet_code"] for o in plans.addable_outlets("PH000800", "TS003")]
    with pytest.raises(BadInput, match="at most 30"):
        plans.edit_plan("PH000800", "TS003", add=mine[:2])                      # 31 > cap
    with pytest.raises(BadInput):
        plans.edit_plan("PH000800", "TS003", add=["OL999999"])
    with pytest.raises(BadInput):
        plans.edit_plan("PH000800", "TS003", remove=["OL000576"])               # already visited
    with pytest.raises(BadInput):
        plans.edit_plan("PH000800", "TS003", remove=["OL000571"], order=["OL000572"])
    assert fetch_one("SELECT plan_status FROM CORE.PLAN_HEADER WHERE plan_header_id = 'PH000800'")["plan_status"] \
        == "Pending"                                                             # nothing changed


def test_edit_reorder(fresh_db):
    codes = [o["outlet_code"] for o in plans.pending_plans("TS003")[0]["outlets"]]
    new_order = codes[1:] + codes[:1]
    plans.edit_plan("PH000800", "TS003", order=new_order)
    got = fetch("SELECT outlet_code FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800' ORDER BY plan_seq")
    assert [g["outlet_code"] for g in got][:2] == new_order[:2]


def test_reject_falls_back_to_beat(fresh_db):
    with pytest.raises(BadInput):
        plans.reject_plan("PH000800", "TS003", " ")
    r = plans.reject_plan("PH000800", "TS003", "Too far for one day")
    assert r == {"plan_header_id": "PH000800", "status": "Rejected", "total_outlets": 25}
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800' "
                     "AND visit_status = 'Removed'")["n"] == 4
    assert visits.check_in("DS005", "OL000584", "at_outlet")["status"] == "Open"   # DSR can check in on the beat
    log = fetch_one("SELECT action, note FROM APP.PLAN_APPROVAL_LOG WHERE action = 'Rejected'")
    assert log["note"] == "Too far for one day"


def test_asm_can_approve_after_r6(fresh_db):
    jobs.run_job("0730", "GT001")
    got = plans.pending_plans("AS003")
    assert [p["plan_header_id"] for p in got] == ["PH000800"] and got[0]["escalated_to"] == "AS003"
    assert plans.approve_plan("PH000800", "AS003")["approved_by"] == "AS003"
    assert fetch_one("SELECT status FROM APP.ESCALATION_LOG")["status"] == "Open"   # resolved at next sweep
    jobs.run_job("0730", "GT001")
    assert fetch_one("SELECT status FROM APP.ESCALATION_LOG")["status"] == "Resolved"
