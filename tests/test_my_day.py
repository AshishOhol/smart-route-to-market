"""B2: My Day through the engine, and page behaviour."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth
from engine import clock, jobs, messages, plans, visits
from engine.errors import BadInput, InvalidState, NotAllowed, PlanLocked

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Demo@123"


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


@pytest.fixture
def built():
    """Run the 07:30 job so today's checklist exists."""
    jobs.run_job("0730", "GT001")


def visit_items(persona: str) -> list[dict]:
    """Today's outlet items on the checklist."""
    return [i for i in visits.my_day(persona)["items"] if i["item_type"] == "Visit"]


def open_items(persona: str) -> list[dict]:
    """Today's Open outlet items."""
    return [i for i in visit_items(persona) if i["status"] == "Open"]


def visit(mode: str, minutes: float, outcome: str = "Order") -> tuple:
    """Check in and out at ds006's next Open outlet; return (item, check-out result)."""
    item = open_items("DS006")[0]
    started = visits.check_in("DS006", item["outlet_code"], mode)
    return item, visits.check_out(started["visit_id"], outcome, demo_minutes=minutes, caller_code="DS006")


def test_checklist_needs_the_0730_job():
    day = visits.my_day("DS005")
    assert (day["built"], day["items"]) == (False, [])
    assert (day["progress"]["genuine"], day["progress"]["target"]) == (7, 20)


def test_ds005_pending_is_locked_but_visits_stay(built):
    day = visits.my_day("DS005")
    items = visit_items("DS005")
    assert day["plan"]["status"] == "Pending" and day["plan"]["locked"]
    assert (day["progress"]["genuine"], day["progress"]["target"], len(items)) == (7, 20, 29)
    assert [bool(i["is_carry_over"]) for i in items[:5]] == [True] * 4 + [False]
    assert sum(i["status"] == "Done" for i in items) == 7
    with pytest.raises(PlanLocked, match="Waiting for TSE approval"):
        visits.check_in("DS005", open_items("DS005")[0]["outlet_code"])


def test_skip_is_locked_while_pending(built):
    """A3b: skip_outlet raises PlanLocked while the plan is Pending, like check-in."""
    item = open_items("DS005")[-1]
    with pytest.raises(PlanLocked, match="Waiting for TSE approval"):
        visits.skip_outlet("DS005", item["ref_id"], "Shop closed")


def test_engine_allows_close_day_while_pending(built):
    """Changed expectation: only check-in is locked (PROJECT_BRIEF 5). The page still blocks it."""
    assert visits.close_day("DS005")["marked_missed"] > 0


def test_valid_and_flagged_visits(built):
    before = visits.my_day("DS006")["progress"]
    assert (before["genuine"], before["target"], len(visit_items("DS006"))) == (7, 20, 30)
    assert visit("at_outlet", 3)[1]["is_genuine"]
    away, result = visit("away_300m", 5)
    assert result["invalid_reason"] == "outside geo-fence (300 m)"
    assert visit("at_outlet", 2)[1]["invalid_reason"] == "too short (2.0 min)"
    assert visit("away_300m", 2)[1]["invalid_reason"] == (
        "outside geo-fence (300 m); too short (2.0 min)")
    assert visits.my_day("DS006")["progress"]["genuine"] == 8
    with pytest.raises(InvalidState, match="already Missed"):
        visits.check_in("DS006", away["outlet_code"])


def test_away_check_in_is_flagged_at_once(built):
    item = open_items("DS006")[0]
    started = visits.check_in("DS006", item["outlet_code"], "away_300m")
    assert (started["status"], started["reason"]) == ("Flagged", "outside geo-fence (300 m)")
    assert visits.open_visit("DS006") == {"visit_id": started["visit_id"], "outlet_code": item["outlet_code"],
                                           "distance_m": 300.0}
    visits.check_out(started["visit_id"], "Order", demo_minutes=5, caller_code="DS006")
    assert visits.open_visit("DS006") is None


def test_geofence_and_duration_boundaries():
    assert visits.validate_visit(100, 3, False, "Order")["reasons"] == []
    assert len(visits.validate_visit(100.1, 2.9, False, "Order")["reasons"]) == 2


def test_check_out_requires_inputs(built):
    first, second = open_items("DS006")[:2]
    visit_id = visits.check_in("DS006", first["outlet_code"])["visit_id"]
    with pytest.raises(BadInput, match="outcome must be one of"):
        visits.check_out(visit_id, None, demo_minutes=5, caller_code="DS006")
    with pytest.raises(BadInput, match="No order needs a reason"):
        visits.check_out(visit_id, "No order", demo_minutes=5, caller_code="DS006")
    with pytest.raises(InvalidState, match="check out first"):
        visits.check_in("DS006", second["outlet_code"])
    assert visits.check_out(visit_id, "No order", "Price concern", demo_minutes=5, caller_code="DS006")["is_genuine"]


def test_check_out_without_minutes_uses_the_clock(built):
    """Changed expectation: the engine does not require minutes (CONTRACT 3.3). The page does."""
    visit_id = visits.check_in("DS006", open_items("DS006")[0]["outlet_code"])["visit_id"]
    assert visits.check_out(visit_id, "Order", caller_code="DS006")["invalid_reason"] == "too short (0.0 min)"


def test_no_order_reasons():
    assert visits.no_order_reasons("DSR") == [
        "Competitor scheme", "Credit limit issue", "Owner not available",
        "Price concern", "Stock sufficient"]
    assert visits.no_order_reasons("TSE") == ["TSE review call"]
    assert visits.no_order_reasons("ASM") == []


def test_skip_needs_a_listed_reason(built):
    item = open_items("DS006")[0]
    for reason in ("  ", "Road blocked", "Office / review work"):
        with pytest.raises(BadInput, match="reason must be one of"):
            visits.skip_outlet("DS006", item["ref_id"], reason)
    visits.skip_outlet("DS006", item["ref_id"], "Ran out of time")
    office = open_items("TS003")[0]
    assert visits.skip_outlet("TS003", office["ref_id"], "Office / review work")["status"] == "Skipped"


def test_close_day(built):
    skipped = open_items("DS006")[0]
    visits.skip_outlet("DS006", skipped["ref_id"], "Shop closed")
    other = open_items("DS006")[0]
    assert not visits.day_closed("DS006")
    assert visits.close_day("DS006")["marked_missed"] > 0
    statuses = {i["ref_id"]: i["status"] for i in visit_items("DS006")}
    assert statuses[skipped["ref_id"]] == "Skipped" and "Open" not in statuses.values()
    assert visits.day_closed("DS006")
    with pytest.raises(InvalidState, match="already Missed"):
        visits.check_in("DS006", other["outlet_code"])


def test_close_day_refused_with_open_visit(built):
    visits.check_in("DS006", open_items("DS006")[0]["outlet_code"])
    with pytest.raises(InvalidState):
        visits.close_day("DS006")


def test_absent_day(built):
    """Changed expectation: the engine still returns a target; completion and target_met are empty."""
    clock.set_now("2026-12-08 12:00")
    progress = visits.my_day("DS006")["progress"]
    assert (progress["is_working_day"], progress["completion_pct"], progress["target_met"]) == (
        False, None, None)
    assert visits.my_day("DS006")["attendance"]["status"] == "Absent"
    app = page("ds006")
    assert not app.exception
    assert any(i.value == "Not a working day (Absent)." for i in app.info)


def test_engine_replacements_are_scoped(built):
    for call in (lambda: plans.plan_detail("PH000800", "TS001"),
                 lambda: plans.addable_outlets("PH000800", "TS001"),
                 lambda: plans.addable_outlets("PH000800", "DS005"),
                 lambda: messages.thread_members("TEAM:TS003", "DS001"),
                 lambda: visits.my_day("DS005", viewer_code="TS001")):
        with pytest.raises(NotAllowed):
            call()
    assert plans.plan_detail("PH000800", "TS003")["outlets"]
    assert sorted(m["persona_code"] for m in messages.thread_members("TEAM:TS003", "DS005")) == [
        "DS005", "DS006", "TS003"]


def page(login_name: str) -> AppTest:
    """Run My Day inside app.py for a user (page links need the app's menu)."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    app.run()
    if app.title[0].value != "My Day":
        app.switch_page("pages/1_My_Day.py").run()
    return app


def buttons(app: AppTest, label: str) -> list:
    """All buttons with this label."""
    return [b for b in app.button if b.label == label]


def test_page_before_the_checklist_is_built():
    app = page("ds006")
    assert not app.exception
    assert app.info[0].value.startswith("Today's checklist isn't built yet")
    assert not buttons(app, "Check in at outlet")


def test_page_ds005_locked(built):
    app = page("ds005")
    assert not app.exception
    assert app.warning[0].value.startswith("Waiting for TSE approval")
    controls = (buttons(app, "Check in at outlet") + buttons(app, "Skip")
                + buttons(app, "Close day"))
    assert controls and all(b.disabled for b in controls)
    assert sum(":orange-badge[Awaiting approval]" in m.value for m in app.markdown) == 4


def test_page_ds006_visit_flow(built):
    app = page("ds006")
    buttons(app, "Check in 300 m away")[0].click().run()
    assert app.error[0].value == "Flagged at check-in: outside geo-fence (300 m)"
    buttons(app, "Check out")[0].click().run()
    assert app.error[0].value == "Enter the minutes spent."
    buttons(app, "Close day")[0].click().run()
    assert any(e.value == "Check out of the open visit before closing the day." for e in app.error)
    app.number_input[0].set_value(5.0)
    app.radio[0].set_value("Order")
    buttons(app, "Check out")[0].click().run()
    assert not app.exception
    assert app.error[0].value == "Flagged: outside geo-fence (300 m)"
    buttons(app, "Close day")[0].click().run()
    assert not visits.day_closed("DS006")
    buttons(app, "Yes, close day")[0].click().run()
    assert visits.day_closed("DS006")
    assert any(i.value == "Day closed. Check-in is disabled." for i in app.info)


def test_page_skip(built):
    app = page("ds006")
    key = open_items("DS006")[0]["ref_id"]
    app.selectbox(key=f"why_{key}").set_value("Owner not available")
    app.button(key=f"skip_{key}").click().run()
    assert not app.exception
    assert {i["ref_id"]: i["status"] for i in visit_items("DS006")}[key] == "Skipped"


def test_page_ts003_progress_and_pending_plan(built):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login("ts003", PASSWORD)
    app.run()
    assert not app.exception
    progress = visits.my_day("TS003")["progress"]
    assert (progress["genuine"], progress["min_visits"]) == (5, 10)
    assert [p["dsr_code"] for p in plans.pending_plans("TS003")] == ["DS005"]
    assert any("(DS005): 29 outlets, 4 carry-overs" in m.value for m in app.markdown)


def test_page_leader_items():
    """Changed expectation: leaders now see real items instead of a placeholder."""
    assert page("as003").info[0].value.startswith("Today's checklist isn't built yet")
    jobs.run_job("0730", "GT001")
    app = page("as003")
    assert not app.exception
    assert any("Approve plan for" in m.value and "Approval" in m.value for m in app.markdown)
