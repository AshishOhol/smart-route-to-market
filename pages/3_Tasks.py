"""Tasks page: assign below, done, snooze, escalate."""
from datetime import datetime

import streamlit as st

from core import auth
from engine import accounts, clock, tasks
from engine.errors import ContractError

VIEWS = {"Assigned to me": "assigned_to_me", "Assigned by me": "assigned_by_me",
         "Escalated to me": "escalated_to_me"}


def act(action, *args, after=None, **kwargs) -> None:
    """Run a task action; rerun on success, show the message if refused."""
    try:
        result = action(*args, **kwargs)
    except ContractError as error:
        st.error(str(error))
        return
    st.session_state["task_message"] = f"Task {result['task_id']}: {result['status']}."
    if after:
        after()
    st.rerun()


def new_assign_form() -> None:
    """Give the assign form new widget keys, so it comes back empty."""
    st.session_state["assign_round"] = st.session_state.get("assign_round", 0) + 1


def assign_form(user: dict) -> None:
    """Assign a task to someone below. Hidden when nobody is below."""
    people = {p["persona_code"]: p for p in auth.people_below(user["persona_code"])}
    if not people:
        return
    st.subheader("Assign a task")
    round_ = st.session_state.get("assign_round", 0)  # changes only after a successful assign
    with st.form("assign"):
        title = st.text_input("Title", key=f"title_{round_}")
        detail = st.text_area("Detail", key=f"detail_{round_}")
        owner = st.selectbox("Owner", list(people), index=None, key=f"owner_{round_}",
                             format_func=lambda c: f"{people[c]['persona_name']} ({c})")
        left, right = st.columns(2)
        due_date = left.date_input("Due date", value=clock.now_dt().date(), key=f"date_{round_}")
        due_time = right.time_input("Due time", value=None, key=f"time_{round_}")
        if not st.form_submit_button("Assign"):
            return
    if owner is None:
        st.error("Choose an owner.")
        return
    if not (due_date and due_time):
        st.error("Choose a due date and time.")
        return
    due = f"{datetime.combine(due_date, due_time):%Y-%m-%d %H:%M:%S}"
    act(tasks.create_task, user["persona_code"], owner, title, due, detail or None,
        after=new_assign_form)


def task_actions(user: dict, task: dict, view: str) -> None:
    """Done, snooze and escalate controls."""
    key, me = f"{view}_{task['task_id']}", user["persona_code"]
    done, hours, snooze, escalate = st.columns([1, 2, 1, 1], vertical_alignment="bottom")
    if done.button("Done", key=f"done_{key}"):
        act(tasks.update_task, task["task_id"], me, "done")
    amount = hours.number_input("Snooze hours", min_value=0.0, value=None, key=f"hours_{key}")
    if snooze.button("Snooze", key=f"snooze_{key}"):
        act(tasks.update_task, task["task_id"], me, "snooze", hours=amount)
    if escalate.button("Escalate", key=f"escalate_{key}"):
        act(tasks.escalate_task, task["task_id"], me)


def person_label(user: dict, code: str) -> str:
    """Name of someone below or a chat contact; otherwise the code."""
    known = auth.people_below(user["persona_code"]) + accounts.chat_contacts(user["persona_code"])
    return next((p["persona_name"] for p in known if p["persona_code"] == code), code)


def task_card(user: dict, task: dict, view: str) -> None:
    """One task with its details."""
    with st.container(border=True):
        overdue = " :red-badge[Overdue]" if task["is_overdue"] else ""
        st.markdown(f"**{task['title']}** :blue-badge[{task['status']}]{overdue}")
        extra = f" · snoozed until {task['snoozed_until']}" if task["status"] == "Snoozed" else ""
        if task["escalated_to"]:
            extra += f" · escalated to {person_label(user, task['escalated_to'])}"
        st.caption(f"{task['task_id']} · from {task['assigned_by_name']} to "
                   f"{task['assigned_to_name']} · due {task['due_at']}{extra}")
        if task["description"]:
            st.text(task["description"])
        if task["status"] != "Done":
            task_actions(user, task, view)


def main() -> None:
    """Assign form and the task lists."""
    user = auth.require_login(auth.PAGES["tasks"][2])
    st.title("Tasks")
    st.caption("Escalating a task also emails the test inbox, if email is set up.")
    message = st.session_state.pop("task_message", None)
    if message:
        st.success(message)
    assign_form(user)
    labels = list(VIEWS) if auth.people_below(user["persona_code"]) else ["Assigned to me"]
    for tab, label in zip(st.tabs(labels), labels):
        with tab:
            found = tasks.list_tasks(user["persona_code"], VIEWS[label])
            if not found:
                st.caption("No tasks.")
            for task in found:
                task_card(user, task, VIEWS[label])


main()
