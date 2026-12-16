"""Role screens for the RSM, ASM, TSE and DSR dashboards (CONTRACT 3.13): a strip of six KPI cards, for ASM and RSM the
lowest and highest DSR, for the TSE and the DSR a short "My tasks" list with Accept and Comment.

Drawing only. The numbers, captions and statuses come from engine.role_kpis (or core/mock_kpis.py when
USE_STAND_IN_KPI is True, which only the tests switch on). A status is never worked out here: green, amber or red colours the value and the caption;
null, missing or anything else stays as it is. The page must call ui.dashboard_css() first (the card look is its .kpi).
"""
import re
from html import escape

import streamlit as st

from core import exec_blocks, mock_kpis
from engine import action_store, actions, clock, tasks
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

USE_STAND_IN_KPI = False       # THE SWITCH: False calls engine.role_kpis (CONTRACT 3.13); True draws core/mock_kpis.py (tests only)

ROLES = ("RSM", "ASM", "TSE", "DSR")
LOWEST_HIGHEST_ROLES = ("RSM", "ASM")
TASK_ROLES = ("TSE", "DSR")
SHOW_TASKS = 3
CACHE_SECONDS = 300
NO_TASKS = "No open tasks."
STRIP_ERRORS = (NotFound, NotAllowed, BadInput)        # what role_kpis raises (CONTRACT 3.13): shown as a short grey line
TASK_ERRORS = (InvalidState, NotAllowed, BadInput, NotFound)      # what accept_task and comment_task raise (CONTRACT 3.12)
STAND_IN_NOTE = "Stand-in figures, not computed from live data."
DOT = {"green": "g", "amber": "a", "red": "r"}                      # the dot classes of ui.DASHBOARD_CSS
SINGULAR = {"visits": "visit", "days": "day", "outlets": "outlet", "people": "person", "points": "point"}

# the status colours are those of the executive cards, one level more specific so that they beat the grey caption of the card look
STATUS_RULES = "".join(".rb-card " + rule for rule in re.findall(r"\.x-st-\w+\{[^}]*\}", exec_blocks.CSS))

CSS = """<style>
.rb-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.rb-pair{display:grid;grid-template-columns:repeat(2,minmax(220px,1fr));gap:12px;max-width:680px}
.rb-card .kpi-value{font-size:24px;line-height:1.2}
.rb-unit{font:500 12px Inter,system-ui,sans-serif;color:#5B6577;margin-left:5px}
.rb-meta{display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-height:18px}
.rb-change{font-size:12px;color:#43506A}
.rb-sub{font:600 12px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;letter-spacing:.04em;color:#5B6577;
margin:14px 0 8px}
.rb-line{font-size:12px;color:#5B6577;margin-top:8px}
</style>""".replace("</style>", STATUS_RULES + "</style>")


def kpi_source():
    """Where role_kpis() comes from."""
    if USE_STAND_IN_KPI:
        return mock_kpis
    from engine import role_kpis
    return role_kpis


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def strip_data(viewer: str, demo_now: str) -> dict:
    """The viewer's own strip; cached, and keyed by the demo time so a clock change reads again."""
    return kpi_source().role_kpis(viewer)


# ---------------------------------------------------------------- formatting
def tone(status) -> str:
    """The class that colours text for a green, amber or red status; nothing for null, missing or anything else."""
    return f" x-st-{status}" if status in exec_blocks.STATUSES else ""


def dot(status) -> str:
    """The status dot of the card look: coloured for a known status, plain blue otherwise."""
    if status in exec_blocks.STATUSES:
        return f'<span class="kpi-dot kpi-dot-{DOT[status]}" aria-label="status {status}"></span>'
    return '<span class="kpi-dot"></span>'


def value_parts(value, unit: str) -> tuple:
    """(figure, unit text): a share as a percentage, rupees with their sign, counts with their unit; null as 'No data'."""
    if value is None:
        return "No data", ""
    if unit == "share":
        return f"{value:.1%}", ""
    if unit == "INR":
        return f"₹{value:,.0f}", ""
    shown = f"{value:,.0f}" if float(value).is_integer() else str(value)
    return shown, SINGULAR.get(unit, unit) if value == 1 else unit


def card_html(entry: dict) -> str:
    """One KPI card: status dot and label, value and unit, FACT or ESTIMATE, the change only when there is one, caption."""
    status = entry.get("status")
    figure, unit = value_parts(entry["value"], entry["unit"])
    suffix = f'<span class="rb-unit">{escape(unit)}</span>' if unit else ""
    change = entry.get("change_pts")
    moved = f'<span class="rb-change">{"flat" if change == 0 else f"{change:+.1f} pts"}</span>' if change is not None else ""
    return (f'<div class="rb-card kpi" data-key="{escape(entry["key"])}"><div class="kpi-head">{dot(status)}'
            f'<div class="kpi-title rb-title">{escape(entry["label"])}</div></div>'
            f'<div class="kpi-value{tone(status)}">{escape(figure)}{suffix}</div>'
            f'<div class="rb-meta">{exec_blocks.badge(entry["kind"])}{moved}</div>'
            f'<div class="kpi-sub{tone(status)}">{escape(entry["caption"])}</div></div>')


def person_card_html(heading: str, entry: dict) -> str:
    """The lowest or the highest DSR: the name, the month score and the caption, coloured by the entry's status."""
    status = entry.get("status")
    figure, _ = value_parts(entry["value"], entry["unit"])
    who = f"{heading} · {entry['persona_name']} ({entry['persona_code']})"
    return (f'<div class="rb-card kpi" data-key="{escape(heading.lower())}"><div class="kpi-head">{dot(status)}'
            f'<div class="kpi-title rb-title">{escape(who)}</div></div><div class="kpi-value{tone(status)}">{escape(figure)}</div>'
            f'<div class="kpi-sub{tone(status)}">{escape(entry["caption"])}</div></div>')


def period_line(data: dict) -> str:
    """'As of 10 Dec. Completed working days 1 Dec to 9 Dec.'"""
    if data["period_end"]:
        window = f"Completed working days {exec_blocks.day(data['period_start'])} to {exec_blocks.day(data['period_end'])}."
    else:
        window = "No completed working day yet this month."
    note = " " + STAND_IN_NOTE if USE_STAND_IN_KPI else ""
    return f"As of {exec_blocks.day(data['as_of'])}. {window}{note}"


def strip_html(data: dict) -> str:
    """The six cards in one row, then the as_of and period line."""
    cards = "".join(card_html(entry) for entry in data["kpis"])
    return f'<div class="x"><div class="rb-grid">{cards}</div><div class="rb-line">{escape(period_line(data))}</div></div>'


def lowest_highest_html(data: dict) -> str:
    """'Lowest and highest DSR' with two cards; empty when the strip has neither."""
    cards = "".join(person_card_html(heading, data[key]) for heading, key in (("Lowest", "lowest"), ("Highest", "highest"))
                    if data.get(key))
    return f'<div class="x"><div class="rb-sub">Lowest and highest DSR</div><div class="rb-pair">{cards}</div></div>' if cards else ""


# ---------------------------------------------------------------- my tasks
def open_tasks(viewer: str) -> list:
    """Up to SHOW_TASKS tasks assigned to the viewer that are not done, soonest due first (engine.tasks.list_tasks)."""
    return [t for t in tasks.list_tasks(viewer, "assigned_to_me") if t["status"] != "Done"][:SHOW_TASKS]


def task_html(task: dict, said: dict = None) -> str:
    """Title, due date and status; an overdue task says so; the latest comment, when there is one."""
    late = ' · <span class="x-late">overdue</span>' if task.get("is_overdue") else ""
    due = f"{exec_blocks.day(task['due_at'])} {task['due_at'][11:16]}"
    note = f'<div class="x-note">{escape(said["author_name"])}: {escape(said["text"])}</div>' if said else ""
    return (f'<div class="x-task"><b>{escape(task["title"])}</b>'
            f'<div class="x-meta">due {escape(due)} · {escape(task["status"])}{late}</div>{note}</div>')


# ---------------------------------------------------------------- accept and comment (engine.actions, CONTRACT 3.12)
def error_key(task_id: str) -> str:
    """Session key of the message a refused write leaves under its task."""
    return f"rb_error_{task_id}"


def write_task(task_id: str, call) -> None:
    """Button callback: run one write; a refusal becomes a message under the task. Streamlit reruns after a callback, and a
    successful write first clears the strip cache, so the screen never shows the old status. No cache of exec_blocks is
    cleared: a task Accept or Comment changes none of them, and the "Tasks you assigned" list is read on every draw."""
    st.session_state.pop(error_key(task_id), None)
    try:
        call()
    except TASK_ERRORS as error:
        st.session_state[error_key(task_id)] = str(error) or type(error).__name__
        return
    strip_data.clear()


def do_accept(viewer: str, task_id: str) -> None:
    """Accept button: the assignee accepts the task."""
    write_task(task_id, lambda: actions.accept_task(task_id, viewer))


def do_comment(viewer: str, task_id: str, text_key: str = None) -> None:
    """Save button of the comment box: the typed text is added to the task."""
    write_task(task_id, lambda: actions.comment_task(task_id, viewer, st.session_state.get(text_key or f"rb_text_{task_id}", "")))


def accept_control(viewer: str, task: dict, accepted: bool, prefix: str = "rb") -> None:
    """The Accept button, or 'Accepted'; nothing for a done task. `prefix` keeps the widget keys of two screens apart."""
    task_id = task["task_id"]
    shown = actions.display_status(task, {task_id} if accepted else set())          # a Snoozed, Escalated or Done task is never Accepted
    if shown == "Accepted":
        st.caption("Accepted")
    elif task["status"] != "Done" and not accepted:
        st.button("Accept", key=f"{prefix}_accept_{task_id}", on_click=do_accept, args=(viewer, task_id))


def comment_control(viewer: str, task_id: str, prefix: str = "rb") -> None:
    """A Comment popover with a one-line form."""
    with st.popover("Comment"):
        with st.form(f"{prefix}_form_{task_id}", clear_on_submit=True, border=False):
            st.text_input("Comment", key=f"{prefix}_text_{task_id}", placeholder="Add a comment", label_visibility="collapsed")
            st.form_submit_button("Save", key=f"{prefix}_save_{task_id}", on_click=do_comment,
                                  args=(viewer, task_id, f"{prefix}_text_{task_id}"))


def draw_task(viewer: str, task: dict, accepted: bool, said: dict = None) -> None:
    """One task: its text, then Accept (or 'Accepted', nothing when done) and Comment."""
    task_id = task["task_id"]
    with st.container(border=True, key=f"rb_task_{task_id}"):
        st.html(exec_blocks.CSS + '<div class="x">' + task_html(task, said) + "</div>")
        first, second, _ = st.columns([1, 1, 6], vertical_alignment="center")
        with first:
            accept_control(viewer, task, accepted)
        with second:
            comment_control(viewer, task_id)
        if st.session_state.get(error_key(task_id)):
            st.error(st.session_state[error_key(task_id)])


def draw_tasks(viewer: str) -> None:
    """The tasks, read on every draw (not cached), so a task made a moment ago shows."""
    st.subheader("My tasks")
    rows = open_tasks(viewer)
    ids = [t["task_id"] for t in rows]
    if rows:
        accepted, said = action_store.accepted_task_ids(ids), action_store.latest_comments(ids)
        for task in rows:
            draw_task(viewer, task, task["task_id"] in accepted, said.get(task["task_id"]))
    else:
        st.caption(NO_TASKS)
    draw_lost_errors(ids)


def draw_lost_errors(listed: list) -> None:
    """A refusal about a task that is no longer in the list (closed elsewhere): show it once, here, so it is never lost."""
    for key in [k for k in st.session_state if k.startswith("rb_error_") and k[len("rb_error_"):] not in listed]:
        st.error(st.session_state.pop(key))


# ---------------------------------------------------------------- the page part
def draw(viewer: str, role: str) -> None:
    """The strip (and the lowest and highest, or my tasks for a TSE or DSR) for an RSM, ASM, TSE or DSR viewer."""
    try:
        data = strip_data(viewer, str(clock.now_dt()))
    except STRIP_ERRORS as error:
        st.caption(str(error) or "The KPI strip is not available.")
        data = None
    if data:
        st.html(exec_blocks.CSS + CSS + strip_html(data))
        block = lowest_highest_html(data) if role in LOWEST_HIGHEST_ROLES else ""
        if block:
            st.html(exec_blocks.CSS + CSS + block)
    if role in TASK_ROLES:
        draw_tasks(viewer)
