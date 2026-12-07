"""A3d: visits.open_visit and visits.no_order_reasons(role), real cases from the data (DS005 / TS003)."""
from engine import jobs, plans, visits
from engine._util import fetch_one


def test_open_visit_none_then_outlet_and_distance_after_check_in(fresh_db):
    assert visits.open_visit("DS005") is None and visits.open_visit_id("DS005") is None
    jobs.run_job("0730", "GT001")
    plans.approve_plan("PH000800", "TS003")
    outlet = fetch_one("SELECT outlet_code FROM CORE.JOURNEY_PLAN WHERE persona_code = 'DS005' "
                       "AND plan_date = '2026-12-10' AND visit_status = 'Open' ORDER BY plan_seq LIMIT 1")["outlet_code"]
    done = visits.check_in("DS005", outlet, "away_300m")
    got = visits.open_visit("DS005")
    assert got == {"visit_id": done["visit_id"], "visit_date": "2026-12-10", "outlet_code": outlet, "distance_m": 300.0}
    assert visits.open_visit_id("DS005") == done["visit_id"]          # still works
    visits.check_out(done["visit_id"], "Order", demo_minutes=5, caller_code="DS005")
    assert visits.open_visit("DS005") is None


def test_no_order_reasons_are_per_role(fresh_db):
    dsr, tse = visits.no_order_reasons("DSR"), visits.no_order_reasons("TSE")
    assert dsr == ["Competitor scheme", "Credit limit issue", "Owner not available", "Price concern",
                   "Stock sufficient"]
    assert "TSE review call" not in dsr
    assert tse == ["TSE review call"]
    assert visits.no_order_reasons() == dsr                           # default stays DSR, never leaks the TSE reason
    assert visits.no_order_reasons("ASM") == []
