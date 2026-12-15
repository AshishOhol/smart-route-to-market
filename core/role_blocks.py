"""Role screens for the RSM, ASM, TSE and DSR dashboards (CONTRACT 3.13): a strip of six KPI cards, for ASM and RSM the
lowest and highest DSR, for the TSE a short "My tasks" list (the DSR page has its own "My open tasks" list).

Drawing only. The numbers, captions and statuses come from engine.role_kpis (or core/mock_kpis.py while
USE_STAND_IN_KPI is True). A status is never worked out here: green, amber or red colours the value and the caption;
null, missing or anything else stays as it is. The page must call ui.dashboard_css() first (the card look is its .kpi).
"""
import re
from html import escape

import streamlit as st

from core import exec_blocks, mock_kpis
from engine import clock, tasks
from engine.errors import ContractError

USE_STAND_IN_KPI = True        # THE SWITCH: True draws core/mock_kpis.py, False calls engine.role_kpis once it exists

ROLES = ("RSM", "ASM", "TSE", "DSR")
LOWEST_HIGHEST_ROLES = ("RSM", "ASM")
TASK_ROLES = ("TSE",)                                             # the DSR dashboard has its own "My open tasks" list
SHOW_TASKS = 3
CACHE_SECONDS = 300
NO_TASKS = "No open tasks."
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
    moved = f'<span class="rb-change">{change:+.1f} pts</span>' if change is not None else ""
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


def task_html(task: dict) -> str:
    """Title, due date and status; an overdue task says so."""
    late = ' · <span class="x-late">overdue</span>' if task.get("is_overdue") else ""
    due = f"{exec_blocks.day(task['due_at'])} {task['due_at'][11:16]}"
    return (f'<div class="x-task"><b>{escape(task["title"])}</b>'
            f'<div class="x-meta">due {escape(due)} · {escape(task["status"])}{late}</div></div>')


def draw_tasks(viewer: str) -> None:
    """Read-only list; read on every draw (not cached), so a task made a moment ago shows."""
    st.subheader("My tasks")
    rows = open_tasks(viewer)
    if not rows:
        st.caption(NO_TASKS)
        return
    st.html(exec_blocks.CSS + '<div class="x">' + "".join(task_html(t) for t in rows) + "</div>")


# ---------------------------------------------------------------- the page part
def draw(viewer: str, role: str) -> None:
    """The strip (and the lowest and highest, or my tasks for a TSE) for an RSM, ASM, TSE or DSR viewer."""
    try:
        data = strip_data(viewer, str(clock.now_dt()))
    except ContractError as error:
        st.error(str(error))
        return
    st.html(exec_blocks.CSS + CSS + strip_html(data))
    if role in LOWEST_HIGHEST_ROLES:
        block = lowest_highest_html(data)
        if block:
            st.html(exec_blocks.CSS + CSS + block)
    if role in TASK_ROLES:
        draw_tasks(viewer)
