"""A3b additions: peers in chat, skip_outlet plan lock, edit_plan re-sync of plan_seq and the built checklist."""
import pytest

from engine import accounts, jobs, messages, plans, visits
from engine._util import fetch, fetch_one
from engine.errors import NotAllowed, PlanLocked


# ---------------------------------------------------------------- peers (proposed, please confirm)
def test_peers_are_people_with_the_same_reports_to(fresh_db):
    rel = {c["persona_code"]: c["relation"] for c in accounts.chat_contacts("DS005")}
    assert rel == {"TS003": "manager", "DS006": "peer"}
    assert {c["persona_code"]: c["relation"] for c in accounts.chat_contacts("CH001")}["CH002"] == "peer"
    assert all(c["relation"] != "peer" for c in accounts.chat_contacts("GT001"))      # no manager, no peers
    assert all(c["relation"] != "peer" for c in accounts.chat_contacts("TS003"))      # AS003 has one TSE


def test_peers_can_chat_but_other_teams_cannot(fresh_db):
    sent = messages.send_message("DS005", "DM:DS005|DS006", "Can you cover OL000584?")
    assert sent["thread_id"] == "DM:DS005|DS006"
    assert [m["body"] for m in messages.list_messages("DM:DS005|DS006", "DS006")] == ["Can you cover OL000584?"]
    with pytest.raises(NotAllowed):
        messages.send_message("DS005", "DM:DS001|DS005", "hi")
    other = fetch_one("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE reports_to = 'TS004' LIMIT 1")["persona_code"]
    with pytest.raises(NotAllowed):
        messages.send_message("DS005", f"DM:{other}|DS005", "hi")


# ---------------------------------------------------------------- skip_outlet and the plan lock
def test_skip_outlet_is_locked_while_the_plan_is_pending(fresh_db):
    with pytest.raises(PlanLocked, match="Waiting for TSE approval"):
        visits.skip_outlet("DS005", "JP0017133", "Shop closed")
    assert fetch_one("SELECT visit_status FROM CORE.JOURNEY_PLAN WHERE plan_id = 'JP0017133'")["visit_status"] \
        == "Awaiting approval"
    plans.approve_plan("PH000800", "TS003")
    assert visits.skip_outlet("DS005", "JP0017133", "Shop closed")["status"] == "Skipped"


def test_close_day_still_works_with_a_pending_plan(fresh_db):
    assert visits.close_day("DS005")["date"] == "2026-12-10"


# ---------------------------------------------------------------- edit_plan re-sync
def _plan_rows():
    return fetch("SELECT plan_id, outlet_code, plan_seq FROM CORE.JOURNEY_PLAN WHERE plan_header_id = 'PH000800' "
                 "AND visit_status <> 'Removed' ORDER BY plan_seq")


def _items():
    return fetch("SELECT ref_id, outlet_code, plan_seq FROM APP.DAILY_CHECKLIST WHERE persona_code = 'DS005' "
                 "AND checklist_date = '2026-12-10' AND item_type = 'Visit' ORDER BY plan_seq")


def test_edit_plan_keeps_plan_seq_and_built_checklist_in_sync(fresh_db):
    jobs.run_job("0730", "GT001")                                         # the checklist for 10 Dec is built
    assert len(_items()) == 29
    codes = [r["outlet_code"] for r in _plan_rows()]
    new = plans.addable_outlets("PH000800", "TS003")[0]["outlet_code"]
    final = [c for c in codes if c != codes[3]] + [new]                  # remove the 4th, add one at the end
    order = [final[-1]] + final[:-1]                                      # then move the new outlet first
    plans.edit_plan("PH000800", "TS003", remove=[codes[3]], add=[new], order=order)
    rows = _plan_rows()
    assert [r["outlet_code"] for r in rows] == order
    assert [r["plan_seq"] for r in rows] == list(range(1, 30))            # contiguous 1..n
    items = _items()
    assert [i["outlet_code"] for i in items] == order                     # removed item gone, new one present, same order
    assert [i["plan_seq"] for i in items] == list(range(1, 30))
    assert {i["ref_id"] for i in items} == {r["plan_id"] for r in rows}
    assert len(fetch("SELECT 1 FROM APP.DAILY_CHECKLIST WHERE persona_code = 'DS005' AND checklist_date = '2026-12-10' "
                     "AND item_type = 'Visit'")) == 29


def test_edit_plan_remove_only_closes_the_gap_in_plan_seq(fresh_db):
    jobs.run_job("0730", "GT001")
    victim = _plan_rows()[1]["outlet_code"]
    plans.edit_plan("PH000800", "TS003", remove=[victim])
    assert [r["plan_seq"] for r in _plan_rows()] == list(range(1, 29))
    assert [i["plan_seq"] for i in _items()] == list(range(1, 29))


def test_edit_plan_before_the_checklist_is_built_touches_no_checklist(fresh_db):
    plans.edit_plan("PH000800", "TS003", remove=[_plan_rows()[0]["outlet_code"]])
    assert _items() == []
    assert [r["plan_seq"] for r in _plan_rows()] == list(range(1, 29))
