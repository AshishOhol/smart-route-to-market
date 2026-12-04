"""A3 visits: DS005 (plan PH000800, Pending, approver TS003) on 10 Dec 2026, real data."""
import pytest

from core import db
from engine import visits
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound, PlanLocked
from engine._util import fetch, fetch_one


def approve_ds005_directly():
    """Stand-in for plans.approve_plan (Part 2): flips the plan and its carry-over rows like an approval."""
    db.execute("UPDATE CORE.PLAN_HEADER SET plan_status = 'Approved', approved_by = 'TS003' "
               "WHERE plan_header_id = 'PH000800'")
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Open' WHERE plan_header_id = 'PH000800' "
               "AND visit_status = 'Awaiting approval'")


# ---- validate_visit (pure)
def test_validate_genuine():
    assert visits.validate_visit(35.0, 5.0, False, "Order") == \
        {"is_genuine": True, "reasons": [], "invalid_reason": None}


def test_validate_300m_matches_contract(test_db):
    assert visits.validate_visit(300.0, 5.0, False, "Order") == {
        "is_genuine": False, "reasons": ["outside geo-fence (300 m)"],
        "invalid_reason": "outside geo-fence (300 m)"}


def test_validate_boundaries_and_other_reasons(test_db):
    assert visits.validate_visit(100.0, 3.0, False, "Order")["is_genuine"] is True     # <=100 and >=3
    assert visits.validate_visit(40, 2.7, False, "Order")["reasons"] == ["too short (2.7 min)"]
    assert visits.validate_visit(40, 5, True, "Order")["reasons"] == ["mock location"]
    assert visits.validate_visit(40, 5, False, None)["is_genuine"] is False
    both = visits.validate_visit(300, 2, False, "Order")["invalid_reason"]
    assert both == "outside geo-fence (300 m); too short (2.0 min)"


# ---- plan lock
def test_pending_plan_blocks_check_in(fresh_db):
    with pytest.raises(PlanLocked, match="Waiting for TSE approval"):
        visits.check_in("DS005", "OL000584", "at_outlet")
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG WHERE visit_id > 'VS0014071'")["n"] == 0


def test_check_in_works_after_approval(fresh_db):
    approve_ds005_directly()
    r = visits.check_in("DS005", "OL000584", "at_outlet")
    assert r["visit_id"] == "VS0014072" and r["within_geofence"] is True and r["status"] == "Open"
    assert 15 <= r["distance_m"] <= 45


# ---- valid / flagged visits
def test_at_outlet_then_check_out_is_valid(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    out = visits.check_out(v["visit_id"], "Order", demo_minutes=5, caller_code="DS005")
    assert out["is_genuine"] is True and out["status"] == "Done" and out["duration_min"] == 5.0
    assert out["progress"]["planned"] == 29 and out["progress"]["genuine"] == 8   # 7 existing + this one
    assert out["progress"]["target"] == 20 and out["progress"]["target_met"] is False
    jp = fetch_one("SELECT visit_status, visit_id FROM CORE.JOURNEY_PLAN WHERE plan_id = 'JP0017145'")
    assert jp == {"visit_status": "Visited", "visit_id": v["visit_id"]}
    row = fetch_one("SELECT is_genuine, outcome, duration_min FROM CORE.VISIT_LOG WHERE visit_id = ?",
                    [v["visit_id"]])
    assert row == {"is_genuine": True, "outcome": "Order", "duration_min": 5.0}


def test_300m_away_is_flagged_outside_geofence(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "away_300m")
    assert v["distance_m"] == 300.0 and v["within_geofence"] is False
    assert v["status"] == "Flagged" and v["reason"] == "outside geo-fence (300 m)"
    out = visits.check_out(v["visit_id"], "Order", demo_minutes=5, caller_code="DS005")
    assert out["is_genuine"] is False and out["invalid_reason"] == "outside geo-fence (300 m)"
    assert out["status"] == "Flagged"
    jp = fetch_one("SELECT visit_status, miss_reason FROM CORE.JOURNEY_PLAN WHERE plan_id = 'JP0017145'")
    assert jp == {"visit_status": "Missed", "miss_reason": "Invalid visit - outside geo-fence"}


def test_too_short_visit_is_flagged(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    out = visits.check_out(v["visit_id"], "Order", demo_minutes=2, caller_code="DS005")
    assert out["invalid_reason"] == "too short (2.0 min)"


def test_mock_gps_flagged_at_check_in(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "at_outlet", mock_gps=True)
    assert v["status"] == "Flagged" and v["reason"] == "mock location"


def test_checklist_item_follows_visit(fresh_db):
    approve_ds005_directly()
    db.execute("INSERT INTO APP.DAILY_CHECKLIST (checklist_id, checklist_date, persona_code, item_type, ref_id, "
               "title, outlet_code, plan_seq, is_carry_over, status) VALUES ('CK000001', '2026-12-10', 'DS005', "
               "'Visit', 'JP0017145', 'x', 'OL000584', 9, FALSE, 'Open')")
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    visits.check_out(v["visit_id"], "No order", "Price concern", demo_minutes=4, caller_code="DS005")
    assert fetch_one("SELECT status FROM APP.DAILY_CHECKLIST")["status"] == "Done"


# ---- errors
def test_check_out_and_check_in_errors(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    with pytest.raises(InvalidState):                               # second check-in before check-out
        visits.check_in("DS005", "OL000585", "at_outlet")
    with pytest.raises(BadInput):                                   # No order needs a reason
        visits.check_out(v["visit_id"], "No order", demo_minutes=5, caller_code="DS005")
    with pytest.raises(BadInput):
        visits.check_out(v["visit_id"], "Coffee", demo_minutes=5, caller_code="DS005")
    visits.check_out(v["visit_id"], "Order", demo_minutes=5, caller_code="DS005")
    with pytest.raises(InvalidState):                               # already checked out
        visits.check_out(v["visit_id"], "Order", demo_minutes=5, caller_code="DS005")
    with pytest.raises(InvalidState):                               # outlet already visited
        visits.check_in("DS005", "OL000584", "at_outlet")
    with pytest.raises(NotFound):                                   # not in DS005's plan
        visits.check_in("DS005", "OL000001", "at_outlet")
    with pytest.raises(NotAllowed):
        visits.check_in("AS003", "OL000584", "at_outlet")


def test_check_out_without_demo_minutes_is_too_short(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000584", "at_outlet")
    assert visits.check_out(v["visit_id"], "Order", caller_code="DS005")["invalid_reason"] == "too short (0.0 min)"


# ---- shop closed twice -> move-day suggestion
def test_second_shop_closed_on_thursday_suggests_move(fresh_db):
    approve_ds005_directly()
    v = visits.check_in("DS005", "OL000586", "at_outlet")
    visits.check_out(v["visit_id"], "Shop closed", demo_minutes=4, caller_code="DS005")
    rows = fetch("SELECT outlet_code, dsr_code, reason, status FROM CORE.MOVE_DAY_SUGGESTION "
                 "WHERE outlet_code = 'OL000586'")
    assert rows == [{"outlet_code": "OL000586", "dsr_code": "DS005", "reason": "Shop closed on Thursday twice",
                     "status": "Open"}]


# ---- skip, close day, my_day
def test_skip_outlet(fresh_db):
    approve_ds005_directly()
    r = visits.skip_outlet("DS005", "JP0017146", "Shop closed")
    assert r["outlet_code"] == "OL000585" and r["status"] == "Skipped"
    assert fetch_one("SELECT visit_status, miss_reason FROM CORE.JOURNEY_PLAN WHERE plan_id = 'JP0017146'") == \
        {"visit_status": "Missed", "miss_reason": "Shop closed"}
    with pytest.raises(BadInput):
        visits.skip_outlet("DS005", "JP0017147", "Office / review work")      # TSE-only reason
    with pytest.raises(InvalidState):
        visits.skip_outlet("DS005", "JP0017146", "Shop closed")


def test_close_day_marks_open_rows_missed_and_sets_day_end(fresh_db):
    approve_ds005_directly()
    r = visits.close_day("DS005")
    assert r["date"] == "2026-12-10" and r["planned"] == 29 and r["genuine"] == 7 and r["marked_missed"] == 21
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = 'DS005' "
                     "AND plan_date = '2026-12-10' AND visit_status = 'Open'")["n"] == 0
    att = fetch_one("SELECT day_end, hours_worked FROM CORE.ATTENDANCE_LOG WHERE persona_code = 'DS005' "
                    "AND att_date = '2026-12-10'")
    assert att == {"day_end": "2026-12-10 12:00:00", "hours_worked": 2.05}
    again = visits.close_day("DS005")                                            # safe to run twice
    assert again["marked_missed"] == 0


def test_my_day_ds005_matches_contract(fresh_db):
    d = visits.my_day("DS005")
    assert d["plan"] == {"plan_header_id": "PH000800", "status": "Pending", "approver": "TS003",
                         "locked": True, "lock_message": "Waiting for TSE approval"}
    p = d["progress"]
    assert (p["planned"], p["genuine"], p["completion_pct"], p["target"], p["target_met"]) == \
        (29, 7, 0.24, 20, False)
    assert d["built"] is False and d["items"] == []


def test_my_day_scope(fresh_db):
    assert visits.my_day("DS005", viewer_code="AS003")["persona_code"] == "DS005"
    assert visits.my_day("DS005", viewer_code="TS003")["role"] == "DSR"
    with pytest.raises(NotAllowed):
        visits.my_day("DS005", viewer_code="DS006")
    tse = visits.my_day("TS003")["progress"]
    assert tse["min_visits"] == 10 and tse["market_day"] is False
