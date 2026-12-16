"""B3: plans, tasks, team and messages through the engine."""
from datetime import time
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, ui
from engine import accounts, action_store, actions, clock, jobs, messages, notifications, plans, tasks, team, visits
from engine.errors import BadInput, InvalidState, NotAllowed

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
    return plans.plan_detail(PLAN, "TS003")["outlets"]


def addable() -> list[str]:
    """Outlet codes that can be added to DS005's plan."""
    return [o["outlet_code"] for o in plans.addable_outlets(PLAN, "TS003")]


def visit_items() -> list[dict]:
    """DS005's outlet items on the checklist."""
    return [i for i in visits.my_day("DS005")["items"] if i["item_type"] == "Visit"]


def test_pending_plans_only_for_the_approver():
    plan = plans.pending_plans("TS003")[0]
    assert (plan["plan_header_id"], plan["total_outlets"], plan["carry_outlets"]) == (PLAN, 29, 4)
    carry = [o for o in plan["outlets"] if o["source"] == "Carry-over"]
    assert {o["outlet_code"] for o in carry} == CARRY
    first = plan["outlets"][0]
    assert (first["carry_from_beat"], first["priority_score"]) == ("BT023", 5.14)
    for viewer in ("AS003", "RS003", "GT001", "TS001"):
        assert plans.pending_plans(viewer) == []
        with pytest.raises(NotAllowed):
            plans.approve_plan(PLAN, viewer)


def test_0730_job_escalates_the_pending_plan_to_the_asm():
    jobs.run_job("0730", "GT001")
    assert plans.pending_plans("AS003")[0]["escalated_to"] == "AS003"
    assert "Approve" in [b.label for b in page("as003", "2_Plans.py").button]


def test_approve_unlocks_all_carry_overs():
    jobs.run_job("0730", "GT001")
    assert plans.approve_plan(PLAN, "TS003")["status"] == "Approved"
    progress = visits.my_day("DS005")["progress"]
    assert (len(visit_items()), progress["target"]) == (29, 20)
    assert [i["status"] for i in visit_items() if i["is_carry_over"]] == ["Open"] * 4
    assert {o["visit_status"] for o in outlets() if o["source"] == "Carry-over"} == {"Open"}


def test_edit_removes_approves_and_unlocks_ds005():
    jobs.run_job("0730", "GT001")
    result = plans.edit_plan(PLAN, "TS003", remove=["OL000571"])
    assert result == {"plan_header_id": PLAN, "status": "Approved", "total_outlets": 28,
                      "action": "Edited"}
    day = visits.my_day("DS005")
    assert (day["plan"]["status"], day["progress"]["target"], day["progress"]["genuine"]) == (
        "Approved", 19, 7)
    assert len(visit_items()) == 28
    started = visits.check_in("DS005", "OL000572")
    assert visits.check_out(started["visit_id"], "Order", demo_minutes=5, caller_code="DS005")["is_genuine"]
    with pytest.raises(InvalidState, match="already Approved"):
        plans.approve_plan(PLAN, "TS003")


def test_edit_add_cap_and_order():
    extra = addable()
    with pytest.raises(BadInput, match="at most 30"):
        plans.edit_plan(PLAN, "TS003", add=extra[:2])
    with pytest.raises(BadInput, match="Unknown outlet"):
        plans.edit_plan(PLAN, "TS003", add=["OL999999"])
    with pytest.raises(BadInput, match="not in this plan"):
        plans.edit_plan(PLAN, "TS003", remove=["OL000001"])
    with pytest.raises(BadInput, match="order must list"):
        plans.edit_plan(PLAN, "TS003", order=["OL000571"])
    order = [o["outlet_code"] for o in outlets()]
    order.insert(0, order.pop(order.index("OL000571")))
    assert plans.edit_plan(PLAN, "TS003", add=extra[:1],
                         order=order + extra[:1])["total_outlets"] == 30
    assert outlets()[0]["outlet_code"] == "OL000571"
    assert outlets()[-1]["source"] == "Approver add"


def test_edit_refuses_another_dsrs_outlet():
    assert "OL000001" not in addable()
    with pytest.raises(BadInput):
        plans.edit_plan(PLAN, "TS003", add=["OL000001"])


def test_reorder_reaches_the_built_checklist():
    jobs.run_job("0730", "GT001")
    order = [o["outlet_code"] for o in outlets()]
    order.insert(0, order.pop(order.index("OL000571")))
    plans.edit_plan(PLAN, "TS003", order=order)
    assert [i["outlet_code"] for i in visit_items() if i["is_carry_over"]][0] == "OL000571"


def test_reject_needs_note_and_drops_carry_overs():
    with pytest.raises(BadInput, match="note"):
        plans.reject_plan(PLAN, "TS003", " ")
    assert plans.reject_plan(PLAN, "TS003", "Too far")["total_outlets"] == 25
    assert not CARRY & {o["outlet_code"] for o in outlets()}
    assert visits.my_day("DS005")["plan"]["status"] == "Rejected"


def test_task_rules():
    with pytest.raises(NotAllowed):
        tasks.create_task("DS005", "TS003", "x", DUE)
    with pytest.raises(NotAllowed):
        tasks.create_task("TS003", "DS001", "x", DUE)
    task = tasks.create_task("TS003", "DS005", "Carry-overs first", DUE)
    assert task["task_id"] == "TK000001"
    assert tasks.list_tasks("DS005")[0]["assigned_by_name"] == "Kiran Naik"
    assert notifications.unread_count("DS005") == 1
    snoozed = tasks.update_task("TK000001", "DS005", "snooze", hours=2)
    assert snoozed["snoozed_until"] == "2026-12-10 19:00:00"
    with pytest.raises(BadInput):
        tasks.update_task("TK000001", "DS005", "snooze")
    with pytest.raises(NotAllowed):
        tasks.update_task("TK000001", "DS006", "done")
    tasks.update_task("TK000001", "DS005", "done")
    with pytest.raises(InvalidState, match="already done"):
        tasks.update_task("TK000001", "DS005", "done")


def test_escalation_goes_one_level_up_and_stops_at_the_top():
    tasks.create_task("TS003", "DS005", "x", DUE)
    actor = "DS005"
    for expected in ("TS003", "AS003", "RS003", "CH002", "GT001"):
        assert tasks.escalate_task("TK000001", actor)["escalated_to"] == expected
        actor = expected
    assert tasks.list_tasks("GT001", "escalated_to_me")[0]["task_id"] == "TK000001"
    with pytest.raises(InvalidState, match="top"):
        tasks.escalate_task("TK000001", "GT001")


def test_team_table():
    rows = {r["persona_code"]: r for r in team.team_table("AS003")}
    assert sorted(rows) == ["DS005", "DS006", "TS003"]
    ts, ds = rows["TS003"], rows["DS005"]
    assert (ts["checklist_pct"], ts["genuine_visits"], ts["market_day"], ts["target_met"]) == (
        None, 5, False, None)
    assert (ds["checklist_pct"], round(ds["completion_pct"], 2), ds["target_met"],
            ds["plan_status"]) == (None, 0.24, False, "Pending")
    assert len(team.team_table("GT001")) == 22
    with pytest.raises(NotAllowed):
        visits.my_day("DS001", viewer_code="TS003")


def test_team_checklist_after_the_0730_job():
    jobs.run_job("0730", "GT001")
    rows = {r["persona_code"]: r for r in team.team_table("AS003")}
    assert round(rows["DS005"]["checklist_pct"], 2) == 0.24
    # 5 visits done of 12 outlets + the approval item (old mock: 0.42, outlets only)
    assert round(rows["TS003"]["checklist_pct"], 2) == 0.38


def test_chat_rules():
    assert [c["persona_code"] for c in accounts.chat_contacts("DS005")] == ["TS003", "DS006"]      # manager + peer
    assert [c["persona_code"] for c in accounts.chat_contacts("TS003")] == ["AS003", "DS005", "DS006"]
    assert sorted(t["thread_id"] for t in messages.chat_threads("DS005")) == [
        "GRP:ASM:AS003", "GRP:ROLE:DSR", "GRP:TSE:TS003"]
    with pytest.raises(NotAllowed, match="cannot chat"):
        messages.send_message("DS005", ui.dm_thread("DS005", "DS001"), "hi")                       # another TSE's DSR
    with pytest.raises(BadInput, match="not in this conversation"):
        messages.send_message("TS003", "GRP:TSE:TS003", "@DS001 hello")
    with pytest.raises(NotAllowed):
        messages.list_messages("GRP:TSE:TS003", "DS001")
    sent = messages.send_message("TS003", "GRP:TSE:TS003", "@DS005 please call", send_as_email=True)
    assert (sent["mentions"], sent["email_status"], sent["sent_as_email"]) == (
        ["DS005"], "Skipped", True)
    assert messages.send_message("DS005", "GRP:TSE:TS003", "@DS006 ok")["mentions"] == ["DS006"]
    assert notifications.unread_count("DS005") == 1


def test_peers_can_chat():
    messages.send_message("DS005", ui.dm_thread("DS005", "DS006"), "hi")


def test_nudges():
    with pytest.raises(NotAllowed):
        messages.send_nudge("DS005", "TS003", "hi")
    nudge = messages.send_nudge("GT001", "DS005", "Start now")
    assert nudge["thread_id"] == "DM:DS005|GT001"
    assert messages.list_messages(nudge["thread_id"], "DS005")[0]["msg_type"] == "Nudge"
    assert notifications.unread_count("DS005") == 1


def test_reply_to_a_nudge():
    nudge = messages.send_nudge("GT001", "DS005", "Start now")
    messages.send_message("DS005", nudge["thread_id"], "On it")


def test_no_check_out_after_close_day():
    """close_day refuses while a visit is open, so check out first; after the day is closed nothing can be checked out."""
    jobs.run_job("0730", "GT001")
    item = next(i for i in visits.my_day("DS006")["items"]
                if i["item_type"] == "Visit" and i["status"] == "Open")
    visit_id = visits.check_in("DS006", item["outlet_code"])["visit_id"]
    with pytest.raises(InvalidState, match="open visit"):
        visits.close_day("DS006")
    visits.check_out(visit_id, "Order", demo_minutes=5, caller_code="DS006")
    visits.close_day("DS006")
    with pytest.raises(InvalidState):
        visits.check_out(visit_id, "Order", demo_minutes=5, caller_code="DS006")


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
    tasks.create_task("TS003", "DS005", "Call", DUE)
    dsr = page("ds005", "3_Tasks.py")
    assert "Assign" not in [b.label for b in dsr.button]
    button(dsr, "Done").click().run()
    assert tasks.list_tasks("DS005")[0]["status"] == "Done"


def test_tasks_page_escalate():
    tasks.create_task("TS003", "DS005", "Call", DUE)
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
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    app.text_area[0].input("please call")
    app.multiselect[0].set_value(["DS005"])
    app.checkbox[0].check()
    button(app, "Send").click().run()
    assert app.warning[0].value == ui.EMAIL_NOTES["Skipped"][1]
    assert "check EMAIL_MODE and the [smtp] settings" in app.warning[0].value
    assert messages.list_messages("GRP:TSE:TS003", "TS003")[0]["body"] == "@DS005 please call"


def test_messages_page_shows_the_engine_refusal():
    messages.send_nudge("GT001", "DS005", "Start now")
    app = page("ds005", "5_Messages.py")
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    app.text_area[0].input("@DS001 hello")                      # DS001 is not in this team chat
    button(app, "Send").click().run()
    assert app.error[0].value == "@DS001 is not in this conversation"


def test_messages_page_peer_chat():
    thread = "DM:DS005|DS006"
    app = page("ds005", "5_Messages.py")
    app.selectbox(key="thread_dm").set_value(thread).run()
    assert not app.multiselect                                   # a direct chat has one other person: no @ picker, the draft box instead
    assert app.text_area[0].value                                # pre-filled with the suggested text
    app.text_area[0].input("Which beat are you on?")
    button(app, "Send").click().run()
    assert not app.exception and not app.error
    other = page("ds006", "5_Messages.py")
    other.selectbox(key="thread_dm").set_value(thread).run()
    assert any(t.value == "Which beat are you on?" for t in other.text)


@pytest.mark.parametrize("built,expected", [(False, "0"), (True, "1")])
def test_team_page_shows_open_escalations(built, expected):
    if built:
        jobs.run_job("0730", "GT001")  # R6: TS003 has not approved DS005's plan
    app = page("as003", "4_Team.py")
    assert not app.exception
    assert any(m.value == "**Escalations**" for m in app.markdown)
    cells = list(app.columns)

    def escalations(name: str) -> str:
        """The Escalations cell of the row that starts with this name."""
        start = next(i for i, c in enumerate(cells)
                     if c.markdown and c.markdown[0].value.startswith(name))
        return cells[start + 9].markdown[0].value

    assert escalations("Kiran Naik (TS003") == expected  # the escalation's subject is the TSE
    assert escalations("Mahesh Rao (DS005") == "0"


def test_plans_page_approve():
    app = page("ts003", "2_Plans.py")
    button(app, "Approve").click().run()
    assert not app.exception and app.success[0].value == f"Plan {PLAN}: Approved."
    assert visits.my_day("DS005")["plan"]["status"] == "Approved"


def test_plans_page_move_then_save():
    app = page("ts003", "2_Plans.py")
    app.selectbox(key=f"move_{PLAN}").set_value("OL000571")
    app.number_input(key=f"pos_{PLAN}").set_value(1)
    app.button(key=f"do_move_{PLAN}").click().run()
    assert any("Order: OL000571," in c.value for c in app.caption)
    button(app, "Save changes and approve").click().run()
    assert not app.exception and outlets()[0]["outlet_code"] == "OL000571"


def test_plan_titles_show_the_plan_date():
    title = page("ts003", "2_Plans.py").expander[0].label
    assert title.endswith("29 outlets, 4 carry-overs · plan for 2026-12-10")
    my_day = page("ts003", "1_My_Day.py")
    assert any("(DS005): 29 outlets, 4 carry-overs · plan for 2026-12-10" in m.value for m in my_day.markdown)


def fill_assign_form(app: AppTest, title: str) -> None:
    """Fill every required field of the assign form and submit it."""
    app.text_input[0].input(title)
    app.selectbox[0].set_value("DS005")
    app.time_input[0].set_value(time(17, 0))
    button(app, "Assign").click().run()


def test_tasks_page_assign_once_and_clears_the_form():
    app = page("ts003", "3_Tasks.py")
    fill_assign_form(app, "Call the carry-overs")
    assert not app.exception and app.success[0].value == "Task TK000001: Open."
    assert tasks.list_tasks("DS005")[0]["due_at"] == DUE
    assert (app.text_input[0].value, app.selectbox[0].value, app.time_input[0].value) == ("", None, None)
    button(app, "Assign").click().run()  # a second click must not assign again
    assert app.error[0].value == "Choose an owner."
    assert len(tasks.list_tasks("DS005")) == 1


def test_tasks_page_keeps_the_form_when_refused():
    app = page("ts003", "3_Tasks.py")
    fill_assign_form(app, "  ")
    assert app.error[0].value == "A task needs a title"
    assert app.selectbox[0].value == "DS005"


def test_tasks_page_snooze():
    tasks.create_task("TS003", "DS005", "Call", DUE)
    app = page("ds005", "3_Tasks.py")
    app.number_input(key="hours_assigned_to_me_TK000001").set_value(2.0)
    button(app, "Snooze").click().run()
    assert not app.exception and app.success[0].value == "Task TK000001: Snoozed."
    assert tasks.list_tasks("DS005")[0]["snoozed_until"] == "2026-12-10 19:00:00"


def test_team_row_nudge():
    app = page("ts003", "4_Team.py")
    app.button(key="nudge_DS005").click().run()
    assert app.selectbox[0].value == "DS005"  # the row's person is already chosen
    app.text_area[0].input("Please start")
    app.button(key="nudge_DS005").click()  # the test harness needs the dialog reopened on each run
    button(app, "Send").click().run()
    assert not app.exception and app.success[0].value == "Nudge sent."
    assert messages.list_messages("DM:DS005|TS003", "DS005")[0]["body"] == "Please start"


def test_team_page_shows_leave_and_absent():
    clock.set_now("2026-12-08 12:00")  # DS006 is absent
    app = page("ts003", "4_Team.py")
    cells = list(app.columns)
    start = next(i for i, c in enumerate(cells)
                 if c.markdown and c.markdown[0].value.startswith("Ganesh Nayak (DS006"))
    assert any(m.value == "**Day**" for m in app.markdown)
    assert cells[start + 1].markdown[0].value == "Absent"
    app.button(key="view_DS006").click().run()
    assert any(m.value.startswith("Day: Absent.") for m in app.markdown)


def test_messages_page_send_once_and_clears_the_form():
    app = page("ts003", "5_Messages.py")
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    app.text_area[0].input("please call")
    app.checkbox[0].check()
    button(app, "Send").click().run()
    assert (app.text_area[0].value, app.checkbox[0].value) == ("", False)
    button(app, "Send").click().run()  # a second click must not send or email again
    assert app.error[0].value == "Write a message."
    assert len(messages.list_messages("GRP:TSE:TS003", "TS003")) == 1


def test_messages_page_keeps_the_text_when_refused():
    app = page("ts003", "5_Messages.py")
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    app.text_area[0].input("@DS001 hello")
    button(app, "Send").click().run()
    assert app.error[0].value == "@DS001 is not in this conversation"
    assert app.text_area[0].value == "@DS001 hello"


def test_system_nudge_thread_has_no_reply_box():
    messages.send_nudge("SYSTEM", "DS005", "Please check in")
    app = page("ds005", "5_Messages.py")
    app.selectbox(key="thread_dm").set_value("DM:DS005|SYSTEM").run()
    assert not app.exception and any(t.value == "Please check in" for t in app.text)
    assert not app.text_area and "Send" not in [b.label for b in app.button]
    assert any(c.value == "System messages can't be replied to." for c in app.caption)
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    assert app.text_area  # other threads keep the box


def test_messages_page_has_a_dropdown_for_groups_and_one_for_people():
    app = page("ds005", "5_Messages.py")
    assert [s.label for s in app.selectbox] == ["Group chat", "One-to-one chat"]
    groups = app.selectbox(key="thread_group").options
    people = app.selectbox(key="thread_dm").options
    assert {"TSE team - Kiran Naik", "ASM area - Arjun Singh", "All DSRs"} <= set(groups)
    assert "Kiran Naik (TSE)" in people and not set(groups) & set(people)
    assert not [name for name in groups + people if re.search(r"\b[A-Z]{2}\d{3}\b", name)]      # names, not codes
    manager = page("rs003", "5_Messages.py").selectbox(key="thread_group").options
    assert "Team of Kavitha Reddy" in manager and "All RSMs" in manager


def test_picking_in_one_dropdown_empties_the_other():
    app = page("ds005", "5_Messages.py")
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    assert app.multiselect                                       # the group form, with the @ picker
    app.selectbox(key="thread_dm").set_value("DM:DS005|DS006").run()
    assert app.selectbox(key="thread_group").value is None and not app.multiselect
    app.selectbox(key="thread_group").set_value("GRP:ROLE:DSR").run()
    assert app.selectbox(key="thread_dm").value is None and app.multiselect and not app.exception


def test_messages_page_marks_a_reply_to_a_nudge():
    thread = messages.send_nudge("TS003", "DS005", "Please start")["thread_id"]
    messages.send_message("DS005", thread, "On my way")
    app = page("ts003", "5_Messages.py")
    app.selectbox(key="thread_dm").set_value(thread).run()
    names = [m.value for m in app.markdown]
    assert "**Kiran Naik** :orange-badge[Nudge]" in names
    assert "**Mahesh Rao** :blue-badge[Reply]" in names


# ---- Tasks page: Accept and Comment for every role ----------------------------------------------------------------
VIEW = "assigned_to_me"


def badges(app: AppTest) -> str:
    return " ".join(m.value for m in app.markdown if m.value.startswith("**"))


@pytest.mark.parametrize("code", ["CH002", "RS003", "AS003", "TS003", "DS005"])
def test_tasks_page_every_role_can_work_on_their_own_task(code):
    task_id = tasks.create_task("GT001", code, "Visit the A-class outlets", DUE)["task_id"]
    app = page(code.lower(), "3_Tasks.py")
    key = f"{VIEW}_{task_id}"
    keys = {b.key for b in app.button}
    assert {f"tp_{VIEW}_accept_{task_id}", f"done_{key}", f"snooze_{key}", f"escalate_{key}"} <= keys
    assert "Visit the A-class outlets** :blue-badge[Open]" in badges(app)
    app.button(key=f"tp_{VIEW}_accept_{task_id}").click().run()
    assert not app.exception and not app.error and ":blue-badge[Accepted]" in badges(app)
    assert f"tp_{VIEW}_accept_{task_id}" not in {b.key for b in app.button}
    app.text_input(key=f"tp_{VIEW}_text_{task_id}").set_value("Starting today")
    app.button(key=f"tp_{VIEW}_save_{task_id}").click().run()
    assert not app.exception and not app.error
    assert any(t.value.endswith(": Starting today") for t in app.text)
    assert action_store.latest_comments([task_id])[task_id]["author"] == code
    app.button(key=f"done_{key}").click().run()
    assert not app.exception and tasks.list_tasks(code)[0]["status"] == "Done"


def test_tasks_page_shows_accepted_for_a_task_accepted_elsewhere():
    task_id = tasks.create_task("TS003", "DS005", "Call", DUE)["task_id"]
    actions.accept_task(task_id, "DS005")
    app = page("ts003", "3_Tasks.py")                                        # the assigner sees it as well
    assert "Call** :blue-badge[Accepted]" in badges(app)
    keys = {b.key for b in app.button}
    assert f"tp_assigned_by_me_save_{task_id}" in keys                       # the assigner comments but cannot accept
    assert f"tp_assigned_by_me_accept_{task_id}" not in keys


def test_tasks_page_a_task_in_two_tabs_has_its_own_controls_in_each():
    task_id = tasks.create_task("TS003", "DS005", "Call", DUE)["task_id"]
    tasks.escalate_task(task_id, "DS005")                                    # now in 'Assigned by me' and 'Escalated to me'
    app = page("ts003", "3_Tasks.py")
    keys = {b.key for b in app.button}
    assert not app.exception
    assert {f"tp_assigned_by_me_save_{task_id}", f"tp_escalated_to_me_save_{task_id}"} <= keys


def test_tasks_page_shows_a_refused_accept_once(monkeypatch):
    task_id = tasks.create_task("TS003", "DS005", "Call", DUE)["task_id"]

    def refuse(*args):
        raise InvalidState("Task is already done")
    monkeypatch.setattr(actions, "accept_task", refuse)
    app = page("ds005", "3_Tasks.py")
    app.button(key=f"tp_{VIEW}_accept_{task_id}").click().run()
    assert not app.exception and [e.value for e in app.error] == ["Task is already done"]
    app.run()
    assert not app.error


# ---- Messages page: the engine's group and people lists -----------------------------------------------------------
def test_messages_page_offers_a_cluster_head_the_cluster_groups_and_sends_to_one():
    app = page("ch002", "5_Messages.py")
    groups = app.selectbox(key="thread_group").options
    offered = {g["name"] for g in messages.message_groups("CH002")}
    assert {"ASMs · Cluster CH002", "DSRs · Cluster CH002"} <= set(groups) and len(groups) == len(offered)
    app.selectbox(key="thread_group").set_value("GRP:ROLE:ASM:CH002").run()
    app.text_area[0].set_value("Plan review at 4 pm")
    button(app, "Send").click().run()
    assert not app.exception and not app.error
    assert [m["body"] for m in messages.list_messages("GRP:ROLE:ASM:CH002", "CH002")] == ["Plan review at 4 pm"]


def test_messages_page_people_come_from_the_engine_messaged_first():
    messages.send_message("DS005", ui.dm_thread("DS005", "DS006"), "hi")
    app = page("ds005", "5_Messages.py")
    people = app.selectbox(key="thread_dm").options
    found = messages.message_people("DS005")
    assert len(people) == len(found) and found[0]["persona_code"] == "DS006"
    assert people[0] == f"{found[0]['persona_name']} ({found[0]['role']})"


def test_messages_page_legacy_team_thread_still_works():
    team_id = next(g["thread_id"] for g in messages.message_groups("RS003") if g["kind"] == "team")
    assert team_id.startswith("TEAM:")
    app = page("rs003", "5_Messages.py")
    app.selectbox(key="thread_group").set_value(team_id).run()
    app.text_area[0].set_value("Team call tomorrow")
    button(app, "Send").click().run()
    assert not app.exception and not app.error
    assert [m["body"] for m in messages.list_messages(team_id, "RS003")][-1] == "Team call tomorrow"
