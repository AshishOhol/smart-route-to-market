"""DSR dashboard: "Today so far" (what needs action) above "This month". Pages only display."""
import pandas as pd
import streamlit as st

from core import api as kpi  # SWAP when A8b lands: from engine import kpi
from core import auth, charts, ui
from engine import tasks, visits
from engine.errors import ContractError

REFRESH_SECONDS = 30
NOT_WORKING = ("Leave", "Absent")
PLAN_STATUS = {"Pending": "a", "Rejected": "r"}
WAITING = "Needs Lane A's KPI functions"
FLAT_POINTS = 5
BAND_COLOUR = {"At target": "g", "50% to target": "a", "Below 50%": "r"}


def cards(entries: list) -> None:
    """A row of cards; each entry is a function that draws one."""
    for column, draw in zip(st.columns(len(entries)), entries):
        with column:
            draw()


# ---------------------------------------------------------------- DSR today
def progress_card(day: dict) -> None:
    """Genuine visits against today's target."""
    progress = day["progress"]
    if progress is None:
        ui.kpi_card("Today's target", "No plan", "No plan for today")
        return
    short = progress["target"] - progress["genuine"]
    if progress["target_met"]:
        status = ("g", "Target met")
    elif day["day_closed"]:
        status = ("r", "Target missed")
    else:
        status = ("a", f"{short} more needed")
    ui.kpi_card("Today's target", f"{progress['genuine']} of {progress['target']}",
                f"genuine visits needed ({progress['target_pct']:.0%} of {progress['planned']} planned)", status)


def outlets_card(day: dict, visit_items: list) -> None:
    """Outlets still open, and how many of them are carry-overs."""
    if not visit_items:
        ui.waiting_card("Pending outlets", "The checklist is built by the 07:30 job")
        return
    open_outlets = [i for i in visit_items if i["status"] == "Open"]
    carried = sum(bool(i["is_carry_over"]) for i in open_outlets)
    ui.kpi_card("Pending outlets", str(len(open_outlets)), f"{carried} carry-overs among them")


def plan_card(day: dict) -> None:
    """Approval status of today's plan."""
    plan = day["plan"]
    if plan is None:
        ui.kpi_card("Plan", "No plan")
        return
    note = plan["lock_message"] or "Check-in is not blocked by approval"
    ui.kpi_card("Plan", plan["status"], note, (PLAN_STATUS.get(plan["status"], "g"), plan["status"]))


def tasks_card(title: str, open_tasks: list, sub: str) -> None:
    """Open tasks and how many are overdue."""
    overdue = sum(bool(t["is_overdue"]) for t in open_tasks)
    ui.kpi_card(title, str(len(open_tasks)), sub, ("r", f"{overdue} overdue") if overdue else None)


def checklist_card(day: dict) -> None:
    """My checklist items done."""
    if not day["built"]:
        ui.waiting_card("Checklist", "The checklist is built by the 07:30 job")
        return
    done = sum(i["status"] == "Done" for i in day["items"])
    ui.kpi_card("Checklist", f"{done} of {len(day['items'])}", "items done today")


def pending_lists(visit_items: list, open_tasks: list) -> None:
    """The open outlets and open tasks behind the cards."""
    outlets, todo = st.columns(2)
    with outlets:
        st.markdown("**Outlets still to visit**")
        rows = [{"Outlet": i["title"], "Class": i["outlet_class"],
                 "Carry-over": "Yes" if i["is_carry_over"] else "No"}
                for i in visit_items if i["status"] == "Open"]
        if rows:
            st.dataframe(rows, hide_index=True)
        else:
            st.caption("None open.")
        st.page_link("pages/1_My_Day.py", label="Open My Day to check in")
    with todo:
        st.markdown("**My open tasks**")
        for task in open_tasks:
            st.text(f"{task['title']} · due {task['due_at']}")
        if not open_tasks:
            st.caption("None open.")
        st.page_link("pages/3_Tasks.py", label="Open Tasks")


def dsr_today(me: str) -> None:
    """A DSR's day."""
    day = visits.my_day(me)
    if day["attendance"] and day["attendance"]["status"] in NOT_WORKING:
        st.info(f"Not a working day ({day['attendance']['status']}).")
        return
    open_tasks = [t for t in tasks.list_tasks(me) if t["status"] != "Done"]
    visit_items = [i for i in day["items"] if i["item_type"] == "Visit"]
    cards([lambda: progress_card(day), lambda: outlets_card(day, visit_items), lambda: plan_card(day),
           lambda: tasks_card("Open tasks", open_tasks, "assigned to me"), lambda: checklist_card(day)])
    pending_lists(visit_items, open_tasks)


# ---------------------------------------------------------------- this month
def trend_text(points) -> str:
    """Arrow plus points; flat within 5 points either way."""
    if points is None:
        return ""
    arrow = "→ flat" if abs(points) <= FLAT_POINTS else ("↑ up" if points > 0 else "↓ down")
    return f"{arrow} {points:+.1f} pts"


def score_card(row: dict | None) -> None:
    """score_pct: completed days only. 10 Dec is in "Today so far", never in here."""
    if not row or row["score_pct"] is None:
        ui.waiting_card("Score (completed days)", WAITING)
        return
    score, target = row["score_pct"], row["score_target_pct"]
    band = charts.band(score, target)
    notes = [f"target {target:.0%}", trend_text(row["score_trend_pts"]),
             "provisional" if row["provisional"] else "", row["score_source"] or ""]
    ui.kpi_card("Score (completed days)", f"{score:.1%}", " · ".join(n for n in notes if n),
                (BAND_COLOUR[band], band))


def days_card(row: dict | None) -> None:
    """Days at target and visits from A8; both include today, so neither is the score."""
    if not row or not row["working_days"]:
        ui.waiting_card("Days at target, incl. 10 Dec", "No working day with a plan yet")
        return
    ui.kpi_card("Days at target, incl. 10 Dec", f"{row['days_target_met']} of {row['working_days']}",
                f"not the score · {row['genuine_visits']} of {row['planned']} visits genuine")


def invalid_card(row: dict | None) -> None:
    """Invalid visits this month."""
    if not row or not row["visits"]:
        ui.waiting_card("Invalid visits", "No visits yet this month")
        return
    ui.kpi_card("Invalid visits", str(row["invalid"]),
                f"{row['invalid_pct']:.0%} of {row['visits']} visits, incl. 10 Dec")


def sales_card(rows: list) -> None:
    """Sales against target, month to date."""
    current = next((r for r in rows if r["is_current_month"]), None)
    if current is None or current["achievement_pct"] is None:
        ui.waiting_card("Sales vs target", "No sales figures this month")
        return
    ui.kpi_card("Sales vs target", f"{current['achievement_pct']:.0%}",
                f"Rs {current['invoiced_value'] / 1e5:.1f} of {current['target_value'] / 1e5:.1f} lakh, month to date")


def pace_card(behind: list | None) -> None:
    """Whether I am behind the usual pace."""
    if behind is None:
        ui.waiting_card("Behind the usual pace", WAITING)
        return
    ui.kpi_card("Behind the usual pace", "Yes" if behind else "No")


def chart(title: str, drawing) -> None:
    """A titled chart."""
    st.markdown(f"**{title}**")
    st.altair_chart(drawing, width="stretch")


def month_charts(me: str, target: float, quality: dict | None, sales: list) -> None:
    """Daily completion, invalid reasons and sales by month."""
    daily = kpi.kpi_daily(me)
    left, right = st.columns(2)
    with left:
        if daily:
            chart("Daily completion (genuine of planned)", charts.trend(pd.DataFrame(daily), target))
        if quality and quality["visits"]:
            chart("Why visits were invalid", charts.invalid_reasons(pd.Series(quality)))
    with right:
        if sales:
            chart("Sales by month", charts.sales_by_month(pd.DataFrame(sales)))


def month_section(me: str) -> None:
    """The month so far; anything without data waits."""
    row, quality, sales = kpi.kpi_summary(me), kpi.kpi_quality(me), kpi.kpi_sales(me)
    cards([lambda: score_card(row), lambda: days_card(row), lambda: invalid_card(quality),
           lambda: sales_card(sales), lambda: pace_card(kpi.behind_pace(me))])
    if row:
        month_charts(me, row["score_target_pct"], quality, sales)


# ---------------------------------------------------------------- page
@st.fragment(run_every=REFRESH_SECONDS)
def live_sections(me: str) -> None:
    """Both sections; refreshes by itself."""
    try:
        st.subheader("Today so far")
        dsr_today(me)
        st.subheader("This month")
        month_section(me)
    except ContractError as error:
        st.error(str(error))


def main() -> None:
    """Show the dashboard for the logged-in DSR."""
    user = auth.require_login(auth.PAGES["dashboard"][2])
    st.title("Dashboard")
    ui.dashboard_css()
    live_sections(user["persona_code"])


main()
