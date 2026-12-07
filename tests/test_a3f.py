"""A3f: close_day creates a missing attendance row; open visits survive advance_day; 19:00 force-closes them."""
import pytest

from engine import checklist, clock, jobs, plans, visits
from engine._util import fetch_one
from engine.errors import InvalidState


def _open_visit():
    """Approve DS005's pending 10 Dec plan and check in at OL000584; returns the visit id."""
    plans.approve_plan("PH000800", "TS003")
    return visits.check_in("DS005", "OL000584", "at_outlet")["visit_id"]


# ---------------------------------------------------------------- 1. close_day without an attendance row
def test_close_day_on_next_day_creates_attendance_row_and_sticks(fresh_db):
    clock.advance_day()                                                      # 11 Dec 07:00, no ATTENDANCE_LOG rows
    assert clock.today() == "2026-12-11" and visits.day_closed("DS005") is False
    visits.close_day("DS005")
    assert visits.day_closed("DS005") is True
    att = visits.my_day("DS005")["attendance"]
    assert att["status"] == "Present" and att["day_start"] is None and att["day_end"] == "2026-12-11 07:00:00"
    visits.close_day("DS005")                                                # twice: still one row
    n = fetch_one("SELECT COUNT(*) AS n FROM CORE.ATTENDANCE_LOG WHERE persona_code = 'DS005' "
                  "AND att_date = '2026-12-11'")["n"]
    assert n == 1


def test_close_day_new_row_uses_first_check_in_as_day_start(fresh_db):
    from core import db
    vid = _open_visit()
    visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")
    first = fetch_one("SELECT MIN(check_in) AS t FROM CORE.VISIT_LOG WHERE persona_code = 'DS005' "
                      "AND visit_date = '2026-12-10'")["t"]
    db.execute("DELETE FROM CORE.ATTENDANCE_LOG WHERE persona_code = 'DS005' AND att_date = '2026-12-10'")
    clock.set_now("2026-12-10 15:30:00")
    visits.close_day("DS005")
    att = visits.my_day("DS005")["attendance"]
    assert att["day_start"] == first == "2026-12-10 10:04:00" and att["day_end"] == "2026-12-10 15:30:00"
    assert att["hours_worked"] == 5.43 and visits.day_closed("DS005") is True


def test_close_day_keeps_existing_row_behaviour(fresh_db):
    vid = _open_visit()
    visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")
    visits.close_day("DS005")
    att = visits.my_day("DS005")["attendance"]
    assert att["day_start"] == "2026-12-10 09:57:00" and att["day_end"] == "2026-12-10 12:00:00"


# ---------------------------------------------------------------- 2a. open visit across days
def test_open_visit_found_and_checked_out_after_advance_day(fresh_db):
    vid = _open_visit()
    clock.advance_day()
    assert clock.today() == "2026-12-11"
    ov = visits.open_visit("DS005")
    assert ov["visit_id"] == vid and ov["visit_date"] == "2026-12-10" and ov["outlet_code"] == "OL000584"
    assert visits.open_visit("DS005", "2026-12-11") is None                  # an explicit date is exact
    day = visits.my_day("DS005")
    assert day["date"] == "2026-12-11" and day["open_visit_id"] == vid and day["open_visit_date"] == "2026-12-10"
    with pytest.raises(InvalidState, match="open visit"):
        visits.close_day("DS005")
    out = visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")
    assert out["status"] == "Done" and visits.open_visit("DS005") is None
    assert visits.my_day("DS005")["open_visit_id"] is None
    assert fetch_one("SELECT visit_status FROM CORE.JOURNEY_PLAN WHERE visit_id = ?", [vid])["visit_status"] == "Visited"


# ---------------------------------------------------------------- 2b. 19:00 force close
def test_1900_job_force_closes_open_visit_as_outcome_not_recorded(fresh_db):
    checklist.build("2026-12-10")
    vid = _open_visit()
    res = jobs.run_job("1900", "GT001")
    assert res["force_closed"] == ["DS005"] and "not_closed" not in res
    v = fetch_one("SELECT check_out, duration_min, outcome, is_genuine, invalid_reason, plan_id "
                  "FROM CORE.VISIT_LOG WHERE visit_id = ?", [vid])
    assert v["check_out"] == "2026-12-10 19:00:00" and v["duration_min"] == 420.0 and v["outcome"] is None
    assert v["is_genuine"] is False and v["invalid_reason"] == "outcome not recorded"
    jp = fetch_one("SELECT visit_status, miss_reason, visit_id FROM CORE.JOURNEY_PLAN WHERE plan_id = ?", [v["plan_id"]])
    assert jp == {"visit_status": "Missed", "miss_reason": "Invalid visit - outcome not recorded", "visit_id": vid}
    item = fetch_one("SELECT status, status_note FROM APP.DAILY_CHECKLIST WHERE persona_code = 'DS005' "
                     "AND item_type = 'Visit' AND ref_id = ?", [v["plan_id"]])
    assert item == {"status": "Flagged", "status_note": "outcome not recorded"}
    assert visits.day_closed("DS005") is True


def test_1900_job_force_close_is_idempotent(fresh_db):
    _open_visit()
    jobs.run_job("1900", "GT001")
    before = fetch_one("SELECT check_out FROM CORE.VISIT_LOG WHERE persona_code = 'DS005' AND outcome IS NULL")
    assert jobs.run_job("1900", "GT001")["force_closed"] == []
    assert fetch_one("SELECT check_out FROM CORE.VISIT_LOG WHERE persona_code = 'DS005' AND outcome IS NULL") == before


def test_1900_job_closes_a_visit_left_open_from_an_earlier_day(fresh_db):
    vid = _open_visit()
    clock.advance_day()
    assert jobs.run_job("1900", "GT001")["force_closed"] == ["DS005"]
    assert fetch_one("SELECT is_genuine FROM CORE.VISIT_LOG WHERE visit_id = ?", [vid])["is_genuine"] is False
    assert visits.open_visit("DS005") is None and visits.day_closed("DS005") is True
