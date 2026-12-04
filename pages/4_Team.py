"""Team page: one row per person below, drill-down and nudge."""
import streamlit as st

from core import api, auth, ui

WIDTHS = [3, 1.4, 1, 1.1, 1.1, 1.2, 1.4, 0.9, 1.1, 1.3]
HEADINGS = ["Person", "Checklist", "66% met", "Market day", "Invalid", "Genuine",
            "Plan", "Tasks", "", ""]


def yes_no(value) -> str:
    """Yes, No, or a dash when the column does not apply."""
    return "–" if value is None else ("Yes" if value else "No")


def shown(value) -> str:
    """A value, or a dash when missing."""
    return "–" if value is None else str(value)


def team_row(user: dict, row: dict) -> None:
    """One person with View and Nudge buttons."""
    code = row["persona_code"]
    cells = st.columns(WIDTHS, vertical_alignment="center")
    pct = None if row["checklist_pct"] is None else f"{row['checklist_pct']:.0%}"
    genuine = None if row["planned"] is None else f"{row['genuine_visits']}/{row['planned']}"
    values = [f"{row['persona_name']} ({code}, {row['role']})", shown(pct),
              yes_no(row["target_met"]), yes_no(row["market_day"]),
              shown(row["invalid_visits"]), shown(genuine), shown(row["plan_status"]),
              str(row["open_tasks"])]
    for cell, value in zip(cells, values):
        cell.write(value)
    if cells[8].button("View", key=f"view_{code}"):
        st.session_state["team_view"] = code
    if cells[9].button("Nudge", key=f"nudge_{code}"):
        ui.nudge_dialog(user["persona_code"], code)


def day_summary(day: dict) -> str:
    """One line with the person's visits and plan status."""
    progress, plan = day["progress"], day["plan"]
    parts = []
    if progress:
        target = progress.get("target", progress.get("min_visits"))
        parts.append(f"Genuine visits: {progress['genuine']} of {target} needed.")
    if plan:
        parts.append(f"Plan: {plan['status']}.")
    return " ".join(parts)


def item_table(user: dict, code: str, items: list) -> None:
    """The person's checklist items."""
    outlets = {o["plan_id"]: o for o in api.plan_outlets(user["persona_code"], code)}
    st.dataframe([{"Type": i["item_type"], "#": i["plan_seq"], "Outlet": i["outlet_code"],
                   "Title": i["title"], "Class": outlets.get(i["ref_id"], {}).get("outlet_class"),
                   "Carry-over": bool(i["is_carry_over"]), "Due": i["due_at"] or "",
                   "Status": i["status"], "Note": i["status_note"] or ""} for i in items],
                 hide_index=True)


def drill_down(user: dict, rows: list) -> None:
    """Show the selected person's day."""
    code = st.session_state.get("team_view")
    row = next((r for r in rows if r["persona_code"] == code), None)
    if row is None:
        return
    st.subheader(f"{row['persona_name']} ({code}): today")
    try:
        day = api.my_day(code, viewer_code=user["persona_code"])
    except api.ContractError as error:
        st.error(str(error))
        return
    summary = day_summary(day)
    if summary:
        st.write(summary)
    if not day["items"]:
        st.info("Nothing on the checklist." if day["built"] else
                "No checklist yet today. It is built by the 07:30 job.")
        return
    item_table(user, code, day["items"])


def main() -> None:
    """The drill-down and the team table."""
    user = auth.require_login(auth.PAGES["team"][2])
    st.title("Team")
    rows = api.team_table(user["persona_code"])
    picked = st.container()
    for cell, heading in zip(st.columns(WIDTHS), HEADINGS):
        cell.markdown(f"**{heading}**")
    for row in rows:
        team_row(user, row)
    with picked:
        drill_down(user, rows)


main()
