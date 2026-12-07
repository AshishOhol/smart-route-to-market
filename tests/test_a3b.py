"""A3b: fixes requested by Lane B (nudge replies, close_day / check_out rules, own-outlet edits, new read helpers)."""
import pytest

from engine import accounts, jobs, messages, plans, team, visits
from engine._util import fetch, fetch_one
from engine.errors import BadInput, InvalidState, NotAllowed


def _open_visit(who="DS005"):
    """Approve DS005's pending 10 Dec plan and check in at OL000584; returns the visit id."""
    plans.approve_plan("PH000800", "TS003")
    return visits.check_in(who, "OL000584", "at_outlet")["visit_id"]


# ---------------------------------------------------------------- 1. nudge replies
def test_dsr_can_reply_to_a_nudge_sender(fresh_db):
    thread = "DM:AS003|DS005"
    assert "AS003" not in {c["persona_code"] for c in accounts.chat_contacts("DS005")}
    with pytest.raises(NotAllowed):
        messages.send_message("DS005", thread, "hello")                      # not allowed before a nudge
    messages.send_nudge("AS003", "DS005", "Please finish the plan")
    contacts = {c["persona_code"]: c["relation"] for c in accounts.chat_contacts("DS005")}
    assert contacts == {"TS003": "manager", "DS006": "peer", "AS003": "nudge_sender"}
    assert messages.send_message("DS005", thread, "On it")["thread_id"] == thread
    with pytest.raises(NotAllowed):                                          # still no chat with someone unrelated
        messages.send_message("DS005", "DM:DS001|DS005", "hi")


def test_system_nudge_does_not_add_a_contact(fresh_db):
    messages.send_nudge("SYSTEM", "DS005", "Check in by 11:00")
    assert [c["persona_code"] for c in accounts.chat_contacts("DS005")] == ["TS003", "DS006"]


# ---------------------------------------------------------------- 2. close_day and check_out
def test_close_day_refuses_while_a_visit_is_open_then_check_out_is_blocked(fresh_db):
    vid = _open_visit()
    with pytest.raises(InvalidState, match="Check out of your open visit first"):
        visits.close_day("DS005")
    assert visits.my_day("DS005")["open_visit_id"] == vid and visits.my_day("DS005")["day_closed"] is False
    att = visits.my_day("DS005")["attendance"]
    assert att["status"] == "Present" and att["day_start"] == "2026-12-10 09:57:00" and att["day_end"] is None
    visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")
    assert visits.open_visit_id("DS005") is None
    visits.close_day("DS005")
    assert visits.day_closed("DS005") is True and visits.my_day("DS005")["day_closed"] is True
    with pytest.raises(InvalidState, match="closed"):
        visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")


def test_check_out_after_close_day_is_blocked_for_a_visit_opened_later(fresh_db):
    vid = _open_visit()
    visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")
    visits.close_day("DS005")
    with pytest.raises(InvalidState):                                        # the day is closed, nothing can be checked out
        visits.check_out(vid, "No order", "Price concern", caller_code="DS005")


def test_1900_job_force_closes_open_visits_instead_of_skipping(fresh_db):
    """A3f: replaces the A3b 'skip and list as not_closed' behaviour."""
    vid = _open_visit()
    first = jobs.run_job("1900", "GT001")
    assert first["force_closed"] == ["DS005"]
    assert visits.day_closed("DS005") is True and visits.open_visit_id("DS005") is None
    assert jobs.run_job("1900", "GT001")["force_closed"] == []
    with pytest.raises(InvalidState, match="closed"):
        visits.check_out(vid, "Order", demo_minutes=5, caller_code="DS005")


# ---------------------------------------------------------------- 3. ownership and own outlets
def test_check_out_only_by_owner_or_their_tse(fresh_db):
    vid = _open_visit()
    for stranger in ("DS006", "AS003", "TS001", "GT001"):
        with pytest.raises(NotAllowed):
            visits.check_out(vid, "Order", demo_minutes=5, caller_code=stranger)
    assert visits.check_out(vid, "Order", demo_minutes=5, caller_code="TS003")["status"] == "Done"   # the DSR's TSE


def test_check_out_requires_caller_code(fresh_db):
    vid = _open_visit()
    with pytest.raises(TypeError):
        visits.check_out(vid, "Order", demo_minutes=5)
    with pytest.raises(BadInput):
        visits.check_out(vid, "Order", demo_minutes=5, caller_code="")


def test_edit_plan_rejects_outlets_of_another_dsr(fresh_db):
    other = fetch_one("SELECT outlet_code FROM CORE.OUTLET_MASTER WHERE dsr_code = 'DS001' LIMIT 1")["outlet_code"]
    with pytest.raises(BadInput, match="does not belong to DS005"):
        plans.edit_plan("PH000800", "TS003", add=[other])
    assert fetch_one("SELECT plan_status FROM CORE.PLAN_HEADER WHERE plan_header_id = 'PH000800'")["plan_status"] == "Pending"
    mine = plans.addable_outlets("PH000800", "TS003")[0]["outlet_code"]
    assert plans.edit_plan("PH000800", "TS003", add=[mine])["total_outlets"] == 30


# ---------------------------------------------------------------- 4. new read helpers
def test_no_order_reasons_come_from_the_data(fresh_db):
    assert visits.no_order_reasons() == ["Competitor scheme", "Credit limit issue", "Owner not available",
                                         "Price concern", "Stock sufficient"]


def test_my_day_items_have_outlet_class(fresh_db):
    jobs.run_job("0730", "GT001")
    items = [i for i in visits.my_day("DS005")["items"] if i["item_type"] == "Visit"]
    assert items and all(i["outlet_class"] in ("A", "B", "C") for i in items)


def test_addable_outlets(fresh_db):
    got = plans.addable_outlets("PH000800", "TS003")
    codes = {o["outlet_code"] for o in got}
    in_plan = {r["outlet_code"] for r in fetch("SELECT outlet_code FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800'")}
    assert got and not codes & in_plan
    assert {r["dsr_code"] for r in fetch("SELECT dsr_code FROM CORE.OUTLET_MASTER WHERE outlet_code IN ("
                                         + ",".join(f"'{c}'" for c in codes) + ")")} == {"DS005"}
    assert set(got[0]) == {"outlet_code", "outlet_name", "outlet_class", "beat_code"}
    for who in ("DS005", "TS001"):                                           # self and out of scope
        with pytest.raises(NotAllowed):
            plans.addable_outlets("PH000800", who)


def test_plan_detail_for_read_only_viewers(fresh_db):
    for who in ("DS005", "TS003", "AS003", "GT001"):
        d = plans.plan_detail("PH000800", who)
        assert (d["dsr_code"], d["status"], d["total_outlets"]) == ("DS005", "Pending", 29)
        first = d["outlets"][0]
        assert (first["source"], first["carry_from_beat"], first["priority_score"]) == ("Carry-over", "BT023", 5.14)
        assert first["outlet_class"] in ("A", "B", "C")
    with pytest.raises(NotAllowed):
        plans.plan_detail("PH000800", "TS001")


def test_chat_member_names(fresh_db):
    team_thread = next(t for t in messages.chat_threads("DS005") if t["thread_id"] == "GRP:TSE:TS003")
    assert team_thread["member_names"] == {"TS003": "Kiran Naik", "DS005": "Mahesh Rao", "DS006": "Ganesh Nayak"}
    got = messages.thread_members("TEAM:TS003", "DS005")
    assert [(m["persona_code"], m["persona_name"], m["role"]) for m in got] == \
        [("TS003", "Kiran Naik", "TSE"), ("DS005", "Mahesh Rao", "DSR"), ("DS006", "Ganesh Nayak", "DSR")]
    with pytest.raises(NotAllowed):
        messages.thread_members("TEAM:TS003", "DS001")


def test_team_table_open_escalations(fresh_db):
    assert {r["open_escalations"] for r in team.team_table("AS003")} == {0}
    jobs.run_job("0730", "GT001")                                            # R6: plan PH000800 not approved
    rows = {r["persona_code"]: r["open_escalations"] for r in team.team_table("AS003")}
    assert sum(rows.values()) == 1 and rows["DS005"] + rows["TS003"] == 1
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE status = 'Open'")["n"] == 1
