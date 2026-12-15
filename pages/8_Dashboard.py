"""Dashboards for all six roles: "Today so far" (what needs action) above "This month". Pages only display."""
import pandas as pd
import streamlit as st

from core import auth, charts, exec_blocks, role_blocks, ui
from engine import checklist, kpi, plans, tasks, team, visits
from engine.errors import ContractError

REFRESH_SECONDS = 30
NOT_WORKING = ("Leave", "Absent")
PLAN_STATUS = {"Pending": "a", "Rejected": "r"}
BAND_COLOUR = {"At target": "g", "50% to target": "a", "Below 50%": "r"}
ARROWS = {"up": "↑ up", "down": "↓ down", "flat": "→ flat"}


def cards(entries: list) -> None:
    """A row of cards; each entry is a function that draws one."""
    for column, draw in zip(st.columns(len(entries)), entries):
        with column:
            draw()


def percent(value) -> str:
    """A fraction as a percentage, or a dash when there is no figure."""
    return "-" if value is None else f"{value:.1%}"


def short_date(text) -> str:
    """'2026-12-09' -> '09 Dec'."""
    return pd.to_datetime(text).strftime("%d %b")


def chart(title: str, drawing, source=None, note_key=None) -> None:
    """A titled chart with its source line."""
    st.markdown(f"**{title}**")
    st.altair_chart(drawing, width="stretch")
    if source:
        ui.dash_caption(source, note_key)


# ---------------------------------------------------------------- DSR today
def progress_card(day: dict) -> None:
    """Genuine visits against today's target."""
    progress = day["progress"]
    if progress is None:
        ui.kpi_card("Today's target", "No plan", "No plan for today", source="V_DSR_DAY")
        return
    short = progress["target"] - progress["genuine"]
    if progress["target_met"]:
        status = ("g", "Target met")
    elif day["day_closed"]:
        status = ("r", "Target missed")
    else:
        status = ("a", f"{short} more needed")
    ui.kpi_card("Today's target", f"{progress['genuine']} of {progress['target']}",
                f"genuine visits needed ({progress['target_pct']:.0%} of {progress['planned']} planned)", status,
                source="V_DSR_DAY")


def outlets_card(day: dict, visit_items: list) -> None:
    """Outlets still open, and how many of them are carry-overs."""
    if not visit_items:
        ui.waiting_card("Pending outlets", "The checklist is built by the 07:30 job")
        return
    open_outlets = [i for i in visit_items if i["status"] == "Open"]
    carried = sum(bool(i["is_carry_over"]) for i in open_outlets)
    ui.kpi_card("Pending outlets", str(len(open_outlets)), f"{carried} carry-overs among them", source="DAILY_CHECKLIST")


def plan_card(day: dict) -> None:
    """Approval status of today's plan."""
    plan = day["plan"]
    if plan is None:
        ui.kpi_card("Plan", "No plan", source="PLAN_HEADER")
        return
    note = plan["lock_message"] or "Check-in is not blocked by approval"
    ui.kpi_card("Plan", plan["status"], note, (PLAN_STATUS.get(plan["status"], "g"), plan["status"]), source="PLAN_HEADER")


def tasks_card(title: str, open_tasks: list, sub: str) -> None:
    """Open tasks and how many are overdue."""
    overdue = sum(bool(t["is_overdue"]) for t in open_tasks)
    ui.kpi_card(title, str(len(open_tasks)), sub, ("r", f"{overdue} overdue") if overdue else None, source="TASKS")


def checklist_card(day: dict) -> None:
    """My checklist items done."""
    if not day["built"]:
        ui.waiting_card("Checklist", "The checklist is built by the 07:30 job")
        return
    done = sum(i["status"] == "Done" for i in day["items"])
    ui.kpi_card("Checklist", f"{done} of {len(day['items'])}", "items done today", source="DAILY_CHECKLIST")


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
        ui.dash_caption(["DAILY_CHECKLIST", "OUTLET_MASTER"])
        st.page_link("pages/1_My_Day.py", label="Open My Day to check in")
    with todo:
        st.markdown("**My open tasks**")
        for task in open_tasks:
            st.text(f"{task['title']} · due {task['due_at']}")
        if not open_tasks:
            st.caption("None open.")
        ui.dash_caption("TASKS")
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


# ---------------------------------------------------------------- shared month pieces
def score_card(title: str, row: dict) -> None:
    """The score: completed days only. Today is in "Today so far", never in here."""
    score, target = row["score_pct"], row["score_target_pct"]
    if score is None:
        ui.waiting_card(title, "No completed working day yet")
        return
    notes = [f"target {target:.0%}"]
    if row["score_days"] is not None:
        notes.insert(0, f"{row['score_days_met']} of {row['score_days']} days")
    elif row["score_from"]:
        notes.insert(0, f"average of {row['score_from']} below")
    if row["score_trend"]:
        notes.append(f"{ARROWS[row['score_trend']]} {row['score_trend_pts']:+.1f} pts")
    if row["score_through"]:
        notes.append(f"through {short_date(row['score_through'])}")
    band = charts.band(score, target)
    ui.kpi_card(title, percent(score), " · ".join(notes), (BAND_COLOUR[band], band), source="V_KPI_SUMMARY")


def visits_card(row: dict) -> None:
    """Genuine of planned visits on completed days."""
    if not row["planned_done"]:
        ui.waiting_card("Genuine of planned visits", "No completed working day yet")
        return
    ui.kpi_card("Genuine of planned visits", percent(row["completion_done_pct"]),
                f"{row['genuine_done']} of {row['planned_done']} on completed days", source="V_KPI_SUMMARY")


def invalid_card(me: str) -> None:
    """Invalid visits this month: count and share of visits, with the reasons. A visit can fail on two rules, so the
    reasons are written side by side (they can add up to more than the count), never stacked."""
    rows = kpi.kpi_quality(me, me)
    row = rows[0] if rows else None
    if row is None or not row["visits"]:
        ui.waiting_card("Invalid visits", "No visits yet this month")
        return
    reasons = (f"outside geo-fence {row['invalid_geofence']} · mock GPS {row['invalid_mock']} · "
               f"too short {row['invalid_too_short']}")
    ui.kpi_card("Invalid visits", f"{row['invalid']} of {row['visits']}",
                f"{row['invalid_pct']:.0%} of visits · reasons (a visit can fail on two): {reasons}", source="V_KPI_QUALITY")


def sales_card(me: str) -> None:
    """Invoiced value this month against the month's target (a person: own sales; a manager: the team's total)."""
    row = next((r for r in kpi.sales_by_person(me, "all") if r["persona_code"] == me), None)
    if row is None or not row["target_value"]:
        ui.waiting_card("Sales vs target", "No sales target this month")
        return
    ui.kpi_card("Sales vs target", percent(row["achievement_pct"]),
                f"{row['invoiced_value']:,.0f} invoiced of a {row['target_value']:,.0f} target for the whole month",
                source="V_KPI_SALES")


def completed_days(viewer: str, persona: str) -> pd.DataFrame:
    """This month's finished days of one person."""
    return pd.DataFrame([d for d in kpi.kpi_daily(viewer, persona) if d["is_complete"]])


# ---------------------------------------------------------------- DSR month
def pace_card(today: dict) -> None:
    """Whether I am behind the usual pace right now."""
    if today["behind_pace"] is None:
        ui.kpi_card("Pace today", "-", "Not a working day", source="V_KPI_TODAY")
        return
    status = ("a", "behind the usual pace") if today["behind_pace"] else ("g", "not behind")
    ui.kpi_card("Pace today", f"{today['genuine_today']} genuine",
                f"about {today['expected_genuine']:g} are usual by now", status, source="V_KPI_TODAY", note_key="pace")


def dsr_month(me: str) -> None:
    """A DSR's month so far."""
    row = kpi.kpi_summary(me)
    cards([lambda: score_card("My score", row), lambda: visits_card(row), lambda: invalid_card(me),
           lambda: sales_card(me), lambda: pace_card(kpi.today_progress(me))])
    days = completed_days(me, me)
    if not days.empty:
        chart("Daily completion, finished days", charts.trend(days, row["score_target_pct"]), "V_KPI_DAILY")


# ---------------------------------------------------------------- TSE today
def market_card(today: dict) -> None:
    """My own visits toward a market day."""
    done, need = today["tse_genuine_today"], today["tse_min_visits"]
    if done is None:
        ui.kpi_card("My market day today", "-", "No visits planned", source="V_KPI_TODAY")
        return
    status = ("g", "Market day") if done >= need else ("a", f"{need - done} more needed")
    ui.kpi_card("My market day today", f"{done} of {need}", "my own genuine visits", status, source="V_KPI_TODAY")


def pace_list_card(behind: list) -> None:
    """DSRs behind the usual pace."""
    names = ", ".join(f"{r['persona_name']} ({r['genuine_visits']} of {r['target']})" for r in behind)
    ui.kpi_card("Behind the usual pace", str(len(behind)), names or "Nobody", source="V_DSR_DAY", note_key="pace")


def absent_today_card(people: list) -> None:
    """Who is absent or on leave today."""
    away = [f"{p['persona_name']} ({p['today_status']})" for p in people if p["absent_today"] or p["leave_today"]]
    late = [p["persona_name"] for p in people if p["is_late_today"]]
    note = ", ".join(away) or "Nobody"
    ui.kpi_card("Absent or on leave today", str(len(away)),
                note + (f" · late today: {', '.join(late)}" if late else ""), source="V_KPI_ATTENDANCE_MTD",
                note_key="absent_today")


def checklist_card_team(me: str) -> None:
    """Checklist completion of everyone below me (every role, not only DSRs)."""
    done = checklist.team_completion(me)
    if not done["items_total"]:
        ui.waiting_card("Checklist of everyone below me", "The checklist is built by the 07:30 job")
        return
    ui.kpi_card("Checklist of everyone below me", f"{done['completion_pct']:.0%}",
                f"{done['items_done']} of {done['items_total']} items done today", source="V_TEAM_CHECKLIST",
                note_key="team_checklist")


def dsr_today_table(rows: list) -> None:
    """Each DSR's progress today."""
    table = [{"DSR": f"{r['persona_name']} ({r['persona_code']})", "Genuine": r["genuine_today"],
              "Target": r["target_today"], "Planned": r["planned_today"], "Invalid": r["invalid_today"],
              "Pace": "-" if r["behind_pace"] is None else
              ("behind the usual pace" if r["behind_pace"] else "not behind")}
             for r in rows if r["role"] == "DSR"]
    st.dataframe(table, hide_index=True)
    ui.dash_caption("V_KPI_TODAY", "pace")


def tse_today(me: str) -> None:
    """What needs a TSE's action today."""
    people = kpi.attendance_today(me)
    waiting = plans.pending_plans(me)
    assigned = [t for t in tasks.list_tasks(me, "assigned_by_me") if t["status"] != "Done"]
    cards([lambda: market_card(kpi.today_progress(me)), lambda: pace_list_card(kpi.behind_pace(me)),
           lambda: absent_today_card(people),
           lambda: ui.kpi_card("Plans waiting", str(len(waiting)), "for my approval",
                               source=["PLAN_HEADER", "ESCALATION_LOG"]),
           lambda: tasks_card("Tasks I assigned", assigned, "not done yet"), lambda: checklist_card_team(me)])
    dsr_today_table(kpi.today_by_report(me))
    if waiting:
        st.page_link("pages/2_Plans.py", label="Open Plans")


# ---------------------------------------------------------------- TSE month
def absent_month_card(people: list) -> None:
    """Absences this month: names, days and the last date."""
    away = [f"{p['persona_name']}: {p['absent_days']} (last {short_date(p['last_absent_date'])})"
            for p in people if p["absent_days"]]
    total = sum(p["absent_days"] or 0 for p in people)
    ui.kpi_card("Absent this month", f"{total} days", "; ".join(away) or "Nobody", source="V_KPI_ATTENDANCE_MTD")


def late_card(people: list) -> None:
    """Late starts this month."""
    late = [f"{p['persona_name']}: {p['late_days']}" for p in people if p["late_days"]]
    total = sum(p["late_days"] or 0 for p in people)
    ui.kpi_card("Late starts this month", str(total), "; ".join(late) or "Nobody", source="V_KPI_ATTENDANCE_MTD")


def side_by_side(me: str, reports: list) -> None:
    """My DSRs' scores, then each DSR's daily progress next to the other's."""
    target = reports[0]["score_target_pct"]
    chart("My DSRs: score", charts.score_bars(pd.DataFrame(
        [{"name": r["persona_name"], "score": r["score_pct"],
          "label": f"{percent(r['score_pct'])} · {r['score_days_met']} of {r['score_days']} days"}
         for r in reports]), target), "V_KPI_SUMMARY")
    frames = []
    for column, report in zip(st.columns(len(reports)), reports):
        days = completed_days(me, report["persona_code"])
        if days.empty:
            continue
        frames.append(days.assign(persona_code=report["persona_code"], persona_name=report["persona_name"]))
        with column:
            chart(f"{report['persona_name']}: daily completion", charts.trend(days, target), "V_KPI_DAILY")
    if frames:
        chart("Completion by DSR and day", charts.heat_map(pd.concat(frames, ignore_index=True), target), "V_KPI_DAILY")


def tse_month(me: str) -> None:
    """A TSE's month so far."""
    row, people = kpi.kpi_summary(me), kpi.attendance_today(me)
    cards([lambda: score_card("Team score", row),
           lambda: ui.market_days_card(row, kpi.today_progress(me)["tse_min_visits"]),
           lambda: invalid_card(me), lambda: sales_card(me),
           lambda: absent_month_card(people), lambda: late_card(people)])
    reports = [r for r in kpi.kpi_by_report(me) if r["role"] == "DSR"]
    if reports:
        side_by_side(me, sorted(reports, key=lambda r: r["persona_code"]))


# ---------------------------------------------------------------- Head of GT today
def on_target_card(today: dict) -> None:
    """DSRs already at their daily target."""
    ui.kpi_card("DSRs at target so far", f"{today['dsrs_on_target']} of {today['dsrs_working']}",
                f"{today['genuine_today']} of {today['target_today']} genuine visits needed", source="V_KPI_TODAY")


def pending_card(people: list) -> None:
    """DSR plans of today that are still waiting for approval."""
    waiting = [p["persona_name"] for p in people if p["plan_status"] == "Pending"]
    ui.kpi_card("DSR plans pending today", str(len(waiting)), ", ".join(waiting) or "None", source="V_DSR_DAY",
                note_key="plans_pending_today")


def top_escalations_card(received: list) -> None:
    """Open escalations that have reached me."""
    still_open = [e for e in received if e["status"] == "Open"]
    ui.kpi_card("Open escalations with me", str(len(still_open)), f"{len(received)} received in total",
                source="V_KPI_ESCALATIONS", note_key="escalations_with_me")


def units_today_table(rows: list, heading: str) -> None:
    """Each direct report's team today."""
    st.markdown(f"**Today by {heading.lower()}**")
    st.dataframe([{heading: f"{r['persona_name']} ({r['persona_code']})", "DSRs working": r["dsrs_working"],
                   "Genuine": r["genuine_today"], "Target": r["target_today"], "Planned": r["planned_today"],
                   "Invalid": r["invalid_today"], "DSRs at target": r["dsrs_on_target"]} for r in rows],
                 hide_index=True)
    ui.dash_caption("V_KPI_TODAY")


def escalation_table(title: str, rows: list, empty: str) -> None:
    """Escalations with their holder. "Resolved" means the cause was cleared, not who did it."""
    st.markdown(f"**{title}**")
    if not rows:
        st.caption(empty)
        return
    st.dataframe([{"About": e["subject_name"], "Reason": e["reason"], "From": e["from_name"], "Holder": e["to_name"],
                   "State": "Open" if e["status"] == "Open" else f"resolved while held by {e['to_name']}",
                   "Age (hours)": e["age_hours"]} for e in rows], hide_index=True)
    ui.dash_caption("V_KPI_ESCALATIONS")


def escalations_section(me: str, with_reports: bool = False) -> None:
    """Who holds escalations, the ones that reached me and, if asked, those held by my direct reports."""
    counts = [c for c in kpi.escalation_counts(me) if c["received_total"]]
    if counts:
        chart("Escalations by holder", charts.escalation_bars(pd.DataFrame(counts)), "V_KPI_ESCALATION_COUNTS",
              "escalations_by_holder")
    escalation_table("Latest escalations to me", kpi.escalation_list(me, "received", limit=10),
                     "None have reached you.")
    if with_reports:
        escalation_table("Held by my direct reports", kpi.escalation_list(me, "held_by_reports", limit=10),
                         "None held by your direct reports.")


def open_assigned(me: str) -> list:
    """Tasks I assigned that are not done."""
    return [t for t in tasks.list_tasks(me, "assigned_by_me") if t["status"] != "Done"]


def senior_today(me: str, unit: str, with_reports: bool) -> None:
    """RSM, Cluster Head and Head of GT: what needs attention today."""
    people, assigned = team.team_table(me), open_assigned(me)
    cards([lambda: on_target_card(kpi.today_progress(me)), lambda: pace_list_card(kpi.behind_pace(me)),
           lambda: absent_today_card(kpi.attendance_today(me)), lambda: pending_card(people),
           lambda: top_escalations_card(kpi.escalation_list(me, "received")),
           lambda: checklist_card_team(me), lambda: tasks_card("Tasks I assigned", assigned, "not done yet")])
    units_today_table(kpi.today_by_report(me), unit)
    escalations_section(me, with_reports)


def gt_today(me: str) -> None:
    """Head of GT: clusters."""
    senior_today(me, "Cluster", False)


def ch_today(me: str) -> None:
    """Cluster Head: regions, with the escalations the RSMs hold."""
    senior_today(me, "Region", True)


def rsm_today(me: str) -> None:
    """RSM: the area below."""
    senior_today(me, "ASM", True)


# ---------------------------------------------------------------- ASM today
def queue_card(waiting: list) -> None:
    """Plans escalated to me because the TSE did not approve them in time."""
    names = ", ".join(p["dsr_name"] for p in waiting)
    ui.kpi_card("Approval queue", str(len(waiting)), names or "Nothing escalated to me",
                source=["PLAN_HEADER", "ESCALATION_LOG"])


def asm_today(me: str) -> None:
    """ASM: the approval queue first, then the people."""
    waiting, assigned = plans.pending_plans(me), open_assigned(me)
    cards([lambda: queue_card(waiting), lambda: pace_list_card(kpi.behind_pace(me)),
           lambda: absent_today_card(kpi.attendance_today(me)),
           lambda: top_escalations_card(kpi.escalation_list(me, "received")),
           lambda: checklist_card_team(me), lambda: tasks_card("Tasks I assigned", assigned, "not done yet")])
    if waiting:
        st.page_link("pages/2_Plans.py", label="Open Plans")
    for tse in kpi.today_by_report(me):
        st.markdown(f"**{tse['persona_name']}'s DSRs today**")
        dsr_today_table(kpi.today_by_report(me, tse["persona_code"]))
    escalations_section(me, True)


# ---------------------------------------------------------------- Head of GT month
def dsr_rows(me: str) -> list:
    """The score card of every DSR below me, best first."""
    codes = [p["persona_code"] for p in kpi.attendance_today(me) if p["role"] == "DSR"]
    rows = [kpi.kpi_summary(me, code) for code in codes]
    return sorted(rows, key=lambda r: (r["score_pct"] is None, -(r["score_pct"] or 0), r["persona_code"]))


def unit_label(row: dict) -> str:
    """Score, then what it rests on, then the trend."""
    basis = (f"{row['score_days_met']} of {row['score_days']} days" if row["score_days"] is not None
             else f"average of {row['score_from']}")
    arrow = f" · {ARROWS[row['score_trend']]}" if row["score_trend"] else ""
    return f"{percent(row['score_pct'])} · {basis}{arrow}"


def score_chart(title: str, rows: list) -> None:
    """Score bars for a list of score cards, in the order given."""
    data = pd.DataFrame([{"name": f"{r['persona_name']} ({r['persona_code']})", "score": r["score_pct"],
                          "label": unit_label(r)} for r in rows])
    chart(title, charts.score_bars(data, rows[0]["score_target_pct"]), "V_KPI_SUMMARY")


def unit_trends(me: str, units: list) -> None:
    """Daily completion of each direct report's team, side by side."""
    for column, unit in zip(st.columns(len(units)), units):
        days = completed_days(me, unit["persona_code"])
        if not days.empty:
            with column:
                chart(f"{unit['persona_name']}: daily completion", charts.trend(days, unit["score_target_pct"]),
                      "V_KPI_DAILY")


def dsr_heat_map(me: str, dsrs: list) -> None:
    """Completion of every DSR by finished day."""
    frames = []
    for row in sorted(dsrs, key=lambda r: r["persona_code"]):
        days = completed_days(me, row["persona_code"])
        if not days.empty:
            frames.append(days.assign(persona_code=row["persona_code"], persona_name=row["persona_name"]))
    if frames:
        chart("Completion by DSR and day", charts.heat_map(pd.concat(frames, ignore_index=True),
                                                           dsrs[0]["score_target_pct"]), "V_KPI_DAILY")


# ---------------------------------------------------------------- RSM, CH, ASM and GT month
def month_cards(me: str, title: str) -> dict:
    """Score, quality, sales and attendance cards; returns my score card row."""
    row, people = kpi.kpi_summary(me), kpi.attendance_today(me)
    cards([lambda: score_card(title, row), lambda: invalid_card(me), lambda: sales_card(me),
           lambda: absent_month_card(people), lambda: late_card(people)])
    return row


def own_trend(me: str, row: dict, title: str) -> None:
    """Daily completion of my whole team."""
    days = completed_days(me, me)
    if not days.empty:
        chart(title, charts.trend(days, row["score_target_pct"]), "V_KPI_DAILY")


def ranking_and_heat_map(me: str) -> None:
    """Every DSR below me: ranked, then day by day."""
    dsrs = dsr_rows(me)
    if dsrs:
        score_chart("DSR ranking, best first", dsrs)
        dsr_heat_map(me, dsrs)


def compare_units(me: str, title: str) -> None:
    """My direct reports side by side, with each one's daily completion."""
    units = sorted(kpi.kpi_by_report(me), key=lambda r: r["persona_code"])
    if units:
        score_chart(title, units)
        unit_trends(me, units)


def people_below(me: str, code: str) -> list:
    """Score cards of everyone below `code`, each manager followed by their own people."""
    found = []
    for row in sorted(kpi.kpi_by_report(me, code), key=lambda r: r["persona_code"]):
        found += [row] + people_below(me, row["persona_code"])
    return found


def breakdown_table(rows: list) -> None:
    """ASM, TSE and DSR scores in reporting order."""
    st.markdown("**Breakdown: ASM, TSE, DSR**")
    st.dataframe([{"Role": r["role"], "Person": f"{r['persona_name']} ({r['persona_code']})",
                   "Reports to": r["reports_to"], "Score": percent(r["score_pct"]),
                   "Based on": f"{r['score_days_met']} of {r['score_days']} days" if r["score_days"] is not None
                   else f"average of {r['score_from']}",
                   "Trend": ARROWS.get(r["score_trend"], "-")} for r in rows], hide_index=True)
    ui.dash_caption("V_KPI_SUMMARY")


def gt_month(me: str) -> None:
    """All clusters and every DSR."""
    month_cards(me, "All clusters score")
    compare_units(me, "Clusters side by side")
    ranking_and_heat_map(me)


def ch_month(me: str) -> None:
    """My cluster: the regions compared, then the DSRs."""
    month_cards(me, "Cluster score")
    compare_units(me, "My regions")
    ranking_and_heat_map(me)


def rsm_month(me: str) -> None:
    """My region: trend, breakdown, then the DSRs."""
    row = month_cards(me, "Region score")
    own_trend(me, row, "Region: daily completion")
    breakdown_table(people_below(me, me))
    ranking_and_heat_map(me)


def asm_month(me: str) -> None:
    """My area: the TSE's and DSRs' scores, then day by day."""
    month_cards(me, "Area score")
    rows = people_below(me, me)
    if rows:
        score_chart("My TSE and DSRs", rows)
        dsr_heat_map(me, [r for r in rows if r["role"] == "DSR"])


# ---------------------------------------------------------------- hero band (leaders): only values this page already reads
HERO = {"GT": ("All clusters score", "Lowest cluster"), "CH": ("Cluster score", "Lowest region"),
        "RSM": ("Region score", "Lowest ASM"), "ASM": ("Area score", "Lowest TSE")}


def lowest(rows: list):
    """The row with the lowest score (ties: the lower code); None when nobody has a score."""
    scored = [r for r in rows if r["score_pct"] is not None]
    return min(scored, key=lambda r: (r["score_pct"], r["persona_code"])) if scored else None


def person_line(row: dict) -> str:
    """'Priya Nair (CH002)'."""
    return f"{row['persona_name']} ({row['persona_code']})"


def hero(me: str, role: str) -> None:
    """The big team score with the target and the change since the previous day, then the lowest unit, the lowest DSR and the
    invalid-visit share. A small card is left out when its figure is not there; no hero without a score."""
    title, lowest_label = HERO[role]
    row = kpi.kpi_summary(me)
    if row["score_pct"] is None:
        return
    target = row["score_target_pct"]
    lines = [f"{'above' if row['score_pct'] >= target else 'below'} the {target:.0%} target"]
    if row["score_trend"]:
        lines.append(f"{ARROWS[row['score_trend']]} {row['score_trend_pts']:+.1f} pts since the previous day")
    small = []
    unit = lowest(kpi.kpi_by_report(me))
    if unit:
        small.append((lowest_label, percent(unit["score_pct"]), person_line(unit)))
    dsr = lowest(dsr_rows(me))
    if dsr:
        small.append(("Lowest DSR", percent(dsr["score_pct"]), person_line(dsr)))
    quality = kpi.kpi_quality(me, me)
    if quality and quality[0]["visits"]:
        small.append(("Invalid visits", f"{quality[0]['invalid_pct']:.0%}", f"{quality[0]['invalid']} of {quality[0]['visits']} visits"))
    ui.hero_band(title, percent(row["score_pct"]), lines, small)


# ---------------------------------------------------------------- page
SECTIONS = {"DSR": (dsr_today, dsr_month), "TSE": (tse_today, tse_month), "ASM": (asm_today, asm_month),
            "RSM": (rsm_today, rsm_month), "CH": (ch_today, ch_month), "GT": (gt_today, gt_month)}


@st.fragment(run_every=REFRESH_SECONDS)
def live_sections(me: str, role: str) -> None:
    """Both sections; refreshes by itself."""
    today, month = SECTIONS[role]
    try:
        if role in HERO:
            hero(me, role)
        if role in exec_blocks.ROLES:
            exec_blocks.draw(me)
        if role in role_blocks.ROLES:
            role_blocks.draw(me, role)
        st.subheader("Today so far")
        today(me)
        st.subheader("This month")
        month(me)
    except ContractError as error:
        st.error(str(error))


def main() -> None:
    """Show the dashboard for the logged-in role."""
    user = auth.require_login(auth.PAGES["dashboard"][2])
    st.title("Dashboard")
    ui.dashboard_css()
    live_sections(user["persona_code"], user["role"])
    if user["role"] in exec_blocks.ROLES:
        exec_blocks.draw_method(user["persona_code"])          # last on the page


main()
