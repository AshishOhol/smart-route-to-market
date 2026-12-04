"""B3: plans, tasks, team and messages through the engine."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import api, auth
from engine import jobs, visits

ROOT = Path(__file__).resolve().parent.parent
CARRY = {"OL000572", "OL000570", "OL000569", "OL000571"}
PLAN = "PH000800"
DUE = "2026-12-10 17:00:00"


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def page(login_name: str, file: str) -> AppTest:
    """Run one page for a user. My Day runs inside app.py (its page links need the menu)."""
    inside_app = file == "1_My_Day.py"
    path = ROOT / "app.py" if inside_app else ROOT / "pages" / file
    app = AppTest.from_file(str(path), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    if inside_app and app.title[0].value != "My Day":
        app.switch_page("pages/1_My_Day.py").run()
    return app


def button(app: AppTest, label: str):
    """First button with this label."""
    return next(b for b in app.button if b.label == label)


def outlets() -> list[dict]:
    """DS005's planned outlets today."""
    return api.plan_outlets("TS003", "DS005")


def addable() -> list[str]:
    """Outlet codes that can be added to DS005's plan."""
    return [o["outlet_code"] for o in api.addable_outlets("TS003", "DS005", PLAN)]


def visit_items() -> list[dict]:
    """DS005's outlet items on the checklist."""
    return [i for i in api.my_day("DS005")["items"] if i["item_type"] == "Visit"]


def test_pending_plans_only_for_the_approver():
    plan = api.pending_plans("TS003")[0]
    assert (plan["plan_header_id"], plan["total_outlets"], plan["carry_outlets"]) == (PLAN, 29, 4)
    carry = [o for o in plan["outlets"] if o["source"] == "Carry-over"]
    assert {o["outlet_code"] for o in carry} == CARRY
    first = plan["outlets"][0]
    assert (first["carry_from_beat"], first["priority_score"]) == ("BT023", 5.14)
    for viewer in ("AS003", "RS003", "GT001", "TS001"):
        assert api.pending_plans(viewer) == []
        with pytest.raises(api.NotAllowed):
            api.approve_plan(PLAN, viewer)


def test_0730_job_escalates_the_pending_plan_to_the_asm():
    jobs.run_job("0730", "GT001")
    assert api.pending_plans("AS003")[0]["escalated_to"] == "AS003"
    assert "Approve" in [b.label for b in page("as003", "2_Plans.py").button]


def test_approve_unlocks_all_carry_overs():
    jobs.run_job("0730", "GT001")
    assert api.approve_plan(PLAN, "TS003")["status"] == "Approved"
    progress = api.my_day("DS005")["progress"]
    assert (len(visit_items()), progress["target"]) == (29, 20)
    assert [i["status"] for i in visit_items() if i["is_carry_over"]] == ["Open"] * 4
    assert {o["visit_status"] for o in outlets() if o["source"] == "Carry-over"} == {"Open"}


def test_edit_removes_approves_and_unlocks_ds005():
    jobs.run_job("0730", "GT001")
    result = api.edit_plan(PLAN, "TS003", remove=["OL000571"])
    assert result == {"plan_header_id": PLAN, "status": "Approved", "total_outlets": 28,
                      "action": "Edited"}
    day = api.my_day("DS005")
    assert (day["plan"]["status"], day["progress"]["target"], day["progress"]["genuine"]) == (
        "Approved", 19, 7)
    assert len(visit_items()) == 28
    started = api.check_in("DS005", "OL000572")
    assert api.check_out(started["visit_id"], "Order", demo_minutes=5)["is_genuine"]
    with pytest.raises(api.InvalidState, match="already Approved"):
        api.approve_plan(PLAN, "TS003")


def test_edit_add_cap_and_order():
    extra = addable()
    with pytest.raises(api.BadInput, match="at most 30"):
        api.edit_plan(PLAN, "TS003", add=extra[:2])
    with pytest.raises(api.BadInput, match="Unknown outlet"):
        api.edit_plan(PLAN, "TS003", add=["OL999999"])
    with pytest.raises(api.BadInput, match="not in this plan"):
        api.edit_plan(PLAN, "TS003", remove=["OL000001"])
    with pytest.raises(api.BadInput, match="order must list"):
        api.edit_plan(PLAN, "TS003", order=["OL000571"])
    order = [o["outlet_code"] for o in outlets()]
    order.insert(0, order.pop(order.index("OL000571")))
    assert api.edit_plan(PLAN, "TS003", add=extra[:1],
                         order=order + extra[:1])["total_outlets"] == 30
    assert outlets()[0]["outlet_code"] == "OL000571"
    assert outlets()[-1]["source"] == "Approver add"


@pytest.mark.xfail(strict=True, reason="Lane A bug: edit_plan accepts another DSR's outlet")
def test_edit_refuses_another_dsrs_outlet():
    assert "OL000001" not in addable()
    with pytest.raises(api.BadInput):
        api.edit_plan(PLAN, "TS003", add=["OL000001"])


@pytest.mark.xfail(strict=True, reason="Lane A bug: reorder does not update the built checklist")
def test_reorder_reaches_the_built_checklist():
    jobs.run_job("0730", "GT001")
    order = [o["outlet_code"] for o in outlets()]
    order.insert(0, order.pop(order.index("OL000571")))
    api.edit_plan(PLAN, "TS003", order=order)
    assert [i["outlet_code"] for i in visit_items() if i["is_carry_over"]][0] == "OL000571"


def test_reject_needs_note_and_drops_carry_overs():
    with pytest.raises(api.BadInput, match="note"):
        api.reject_plan(PLAN, "TS003", " ")
    assert api.reject_plan(PLAN, "TS003", "Too far")["total_outlets"] == 25
    assert not CARRY & {o["outlet_code"] for o in outlets()}
    assert api.my_day("DS005")["plan"]["status"] == "Rejected"


def test_task_rules():
    with pytest.raises(api.NotAllowed):
        api.create_task("DS005", "TS003", "x", DUE)
    with pytest.raises(api.NotAllowed):
        api.create_task("TS003", "DS001", "x", DUE)
    task = api.create_task("TS003", "DS005", "Carry-overs first", DUE)
    assert task["task_id"] == "TK000001"
    assert api.list_tasks("DS005")[0]["assigned_by_name"] == "Kiran Naik"
    assert api.unread_count("DS005") == 1
    snoozed = api.update_task("TK000001", "DS005", "snooze", hours=2)
    assert snoozed["snoozed_until"] == "2026-12-10 19:00:00"
    with pytest.raises(api.BadInput):
        api.update_task("TK000001", "DS005", "snooze")
    with pytest.raises(api.NotAllowed):
        api.update_task("TK000001", "DS006", "done")
    api.update_task("TK000001", "DS005", "done")
    with pytest.raises(api.InvalidState, match="already done"):
        api.update_task("TK000001", "DS005", "done")


def test_escalation_goes_one_level_up_and_stops_at_the_top():
    api.create_task("TS003", "DS005", "x", DUE)
    actor = "DS005"
    for expected in ("TS003", "AS003", "RS003", "CH002", "GT001"):
        assert api.escalate_task("TK000001", actor)["escalated_to"] == expected
        actor = expected
    assert api.list_tasks("GT001", "escalated_to_me")[0]["task_id"] == "TK000001"
    with pytest.raises(api.InvalidState, match="top"):
        api.escalate_task("TK000001", "GT001")


def test_team_table():
    rows = {r["persona_code"]: r for r in api.team_table("AS003")}
    assert sorted(rows) == ["DS005", "DS006", "TS003"]
    ts, ds = rows["TS003"], rows["DS005"]
    assert (ts["checklist_pct"], ts["genuine_visits"], ts["market_day"], ts["target_met"]) == (
        None, 5, False, None)
    assert (ds["checklist_pct"], round(ds["completion_pct"], 2), ds["target_met"],
            ds["plan_status"]) == (None, 0.24, False, "Pending")
    assert len(api.team_table("GT001")) == 22
    with pytest.raises(api.NotAllowed):
        api.my_day("DS001", viewer_code="TS003")


def test_team_checklist_after_the_0730_job():
    jobs.run_job("0730", "GT001")
    rows = {r["persona_code"]: r for r in api.team_table("AS003")}
    assert round(rows["DS005"]["checklist_pct"], 2) == 0.24
    # 5 visits done of 12 outlets + the approval item (old mock: 0.42, outlets only)
    assert round(rows["TS003"]["checklist_pct"], 2) == 0.38


def test_chat_rules():
    assert [c["persona_code"] for c in api.chat_contacts("DS005")] == ["TS003"]
    assert [c["persona_code"] for c in api.chat_contacts("TS003")] == ["AS003", "DS005", "DS006"]
    assert [t["thread_id"] for t in api.chat_threads("DS005")] == ["TEAM:TS003"]
    with pytest.raises(api.NotAllowed, match="cannot chat"):
        api.send_message("DS005", api.dm_thread("DS005", "DS006"), "hi")
    with pytest.raises(api.BadInput, match="not in this conversation"):
        api.send_message("TS003", "TEAM:TS003", "@DS001 hello")
    with pytest.raises(api.NotAllowed):
        api.list_messages("TEAM:TS003", "DS001")
    sent = api.send_message("TS003", "TEAM:TS003", "@DS005 please call", send_as_email=True)
    assert (sent["mentions"], sent["email_status"], sent["sent_as_email"]) == (
        ["DS005"], "Skipped", True)
    assert api.send_message("DS005", "TEAM:TS003", "@DS006 ok")["mentions"] == ["DS006"]
    assert api.unread_count("DS005") == 1


@pytest.mark.xfail(strict=True, reason="PROJECT_BRIEF 4 allows chat with peers; engine and "
                                       "CONTRACT 3.1 do not")
def test_peers_can_chat():
    api.send_message("DS005", api.dm_thread("DS005", "DS006"), "hi")


def test_nudges():
    with pytest.raises(api.NotAllowed):
        api.send_nudge("DS005", "TS003", "hi")
    nudge = api.send_nudge("GT001", "DS005", "Start now")
    assert nudge["thread_id"] == "DM:DS005|GT001"
    assert api.list_messages(nudge["thread_id"], "DS005")[0]["msg_type"] == "Nudge"
    assert api.unread_count("DS005") == 1


@pytest.mark.xfail(strict=True, reason="Lane A bug: a DSR cannot answer a nudge from above the TSE")
def test_reply_to_a_nudge():
    nudge = api.send_nudge("GT001", "DS005", "Start now")
    api.send_message("DS005", nudge["thread_id"], "On it")


@pytest.mark.xfail(strict=True, reason="Lane A bug: check_out works after the day is closed")
def test_no_check_out_after_close_day():
    jobs.run_job("0730", "GT001")
    item = next(i for i in api.my_day("DS006")["items"]
                if i["item_type"] == "Visit" and i["status"] == "Open")
    visit_id = api.check_in("DS006", item["outlet_code"])["visit_id"]
    api.close_day("DS006")
    with pytest.raises(api.InvalidState):
        visits.check_out(visit_id, "Order", demo_minutes=5)


@pytest.mark.parametrize("login_name", ["gt001", "ch002", "rs003", "as003", "ts003", "ds005"])
@pytest.mark.parametrize("built", [False, True])
def test_pages_load_for_allowed_roles_only(login_name, built):
    if built:
        jobs.run_job("0730", "GT001")
    role = auth.check_login(login_name, "Demo@123")["role"]
    for key in ("my_day", "plans", "tasks", "team", "messages"):
        path, title, roles = auth.PAGES[key]
        app = page(login_name, Path(path).name)
        assert not app.exception, (login_name, key)
        if role in roles:
            assert app.title[0].value == title
            if key != "my_day":  # My Day shows Flagged results as errors
                assert not app.error
        else:
            assert app.error[0].value == "This page is not available for your role."


@pytest.mark.parametrize("login_name", ["as003", "rs003", "gt001"])
def test_no_approve_button_without_a_plan_to_act_on(login_name):
    assert "Approve" not in [b.label for b in page(login_name, "2_Plans.py").button]


def test_plans_page_edit():
    app = page("ts003", "2_Plans.py")
    app.multiselect(key=f"remove_{PLAN}").set_value(["OL000571"])
    button(app, "Save changes and approve").click().run()
    assert not app.exception and app.success[0].value == f"Plan {PLAN}: Approved."
    assert len(outlets()) == 28


def test_plans_page_reject_without_note():
    app = page("ts003", "2_Plans.py")
    button(app, "Reject").click().run()
    assert app.error[0].value == "A reject note is required"


def test_tasks_page():
    app = page("ts003", "3_Tasks.py")
    app.text_input[0].input("Call the carry-overs")
    app.selectbox[0].set_value("DS005")
    button(app, "Assign").click().run()
    assert app.error[0].value == "Choose a due date and time."
    api.create_task("TS003", "DS005", "Call", DUE)
    dsr = page("ds005", "3_Tasks.py")
    assert "Assign" not in [b.label for b in dsr.button]
    button(dsr, "Done").click().run()
    assert api.list_tasks("DS005")[0]["status"] == "Done"


def test_tasks_page_escalate():
    api.create_task("TS003", "DS005", "Call", DUE)
    app = page("ds005", "3_Tasks.py")
    button(app, "Escalate").click().run()
    assert not app.exception and app.success[0].value == "Task TK000001: Escalated."
    assert any("escalated to Kiran Naik" in c.value for c in app.caption)


@pytest.mark.parametrize("built", [False, True])
def test_team_page_drill_down(built):
    if built:
        jobs.run_job("0730", "GT001")
    app = page("ts003", "4_Team.py")
    app.button(key="view_DS005").click().run()
    assert not app.exception
    assert any("(DS005): today" in h.value for h in app.subheader)
    assert len(app.dataframe) == (1 if built else 0)


def test_messages_page_tag_and_email():
    app = page("ts003", "5_Messages.py")
    app.selectbox(key="thread").set_value("TEAM:TS003").run()
    app.text_area[0].input("please call")
    app.multiselect[0].set_value(["DS005"])
    app.checkbox[0].check()
    button(app, "Send").click().run()
    assert app.warning[0].value == "Message sent. Email skipped: email isn't configured."
    assert api.list_messages("TEAM:TS003", "TS003")[0]["body"] == "@DS005 please call"


def test_messages_page_shows_the_engine_refusal():
    api.send_nudge("GT001", "DS005", "Start now")
    app = page("ds005", "5_Messages.py")
    app.selectbox(key="thread").set_value("DM:DS005|GT001").run()
    app.text_area[0].input("On it")
    button(app, "Send").click().run()
    assert app.error[0].value == "You cannot chat with this person"
