"""My Day page: today's checklist, visit check-in/out, skip, close day."""
import streamlit as st

from core import auth
from engine import plans, visits
from engine.errors import ContractError

STATUS_COLOUR = {"Open": "blue", "Done": "green", "Flagged": "red", "Missed": "red",
                 "Skipped": "gray", "Awaiting approval": "orange"}
CHECK_IN_MODES = {"Check in at outlet": "at_outlet", "Check in 300 m away": "away_300m"}
NOT_WORKING = ("Leave", "Absent")
NOT_BUILT = "Today's checklist isn't built yet. It is built by the 07:30 job (Head of GT)."
LEADER_EMPTY = "Nothing on your checklist today. Your team's numbers are on the Dashboard."


def act(action, *args, **kwargs) -> None:
    """Run an action; rerun on success, show the message if it is refused."""
    try:
        result = action(*args, **kwargs)
    except ContractError as error:
        st.error(str(error))
        return
    st.session_state["last_result"] = result
    st.rerun()


def show_last_result() -> None:
    """Say what the last action did."""
    result = st.session_state.pop("last_result", None) or {}
    if "is_genuine" in result:
        if result["is_genuine"]:
            st.success("Valid visit")
        else:
            st.error(f"Flagged: {result['invalid_reason']}")
    elif result.get("status") == "Flagged" and "within_geofence" in result:
        st.error(f"Flagged at check-in: {result['reason']}")
    elif "marked_missed" in result:
        st.success(f"Day closed. Marked Missed: {result['marked_missed']}.")


def show_progress(user: dict, progress: dict | None, attendance: dict | None, closed: bool) -> None:
    """Show progress toward today's visit target, and the DSR's result once the day is closed."""
    if attendance and attendance["status"] in NOT_WORKING:
        st.info(f"Not a working day ({attendance['status']}).")
        return
    if progress is None:
        st.caption("No plan for today.")
        return
    done = progress["genuine"]
    if user["role"] == "DSR":
        target = progress["target"]
        label = (f"{done} of {target} needed ({progress['target_pct']:.0%}) · genuine visits, "
                 f"{progress['planned']} outlets planned")
    else:
        target = progress["min_visits"]
        label = f"{done} of {target} genuine visits needed for a market day"
    st.progress(min(done / target, 1.0) if target else 0.0, text=label)
    if closed and user["role"] == "DSR" and progress["target_met"] is not None:
        if progress["target_met"]:
            st.success("Target met")
        else:
            st.error("Target missed")


def show_pending_plans(user: dict) -> None:
    """TSE only: DSR plans waiting for approval."""
    st.subheader("DSR plans waiting for your approval")
    waiting = plans.pending_plans(user["persona_code"])
    if not waiting:
        st.caption("None waiting.")
        return
    for plan in waiting:
        st.write(f"{plan['dsr_name']} ({plan['dsr_code']}): {plan['total_outlets']} outlets, "
                 f"{plan['carry_outlets']} carry-overs · plan for {plan['plan_date']}")
    st.page_link("pages/2_Plans.py", label="Open Plans")


def check_out_form(user: dict, visit: dict, names: dict) -> None:
    """Form to finish the open visit."""
    visit_id, code = visit["visit_id"], visit["outlet_code"]
    with st.container(border=True):
        st.subheader(f"Checked in: {names.get(code, code)}")
        st.caption(f"Distance from outlet: {visit['distance_m']:g} m")
        # The demo clock does not move, so the time spent is typed in (CONTRACT demo_minutes).
        minutes = st.number_input("Minutes spent (manual entry)", min_value=0.0,
                                  value=None, key=f"minutes_{visit_id}")
        outcome = st.radio("Outcome", visits.OUTCOMES, index=None, key=f"outcome_{visit_id}")
        reason = None
        if outcome == "No order":
            reason = st.selectbox("No order reason", visits.no_order_reasons(user["role"]),
                                  index=None, key=f"reason_{visit_id}")
        if st.button("Check out", type="primary"):
            if minutes is None:
                st.error("Enter the minutes spent.")
                return
            act(visits.check_out, visit_id, outcome, reason, demo_minutes=minutes, caller_code=user["persona_code"])


def outlet_actions(user: dict, item: dict, locks: dict) -> None:
    """Check-in and skip controls for one Open outlet."""
    key, persona = item["ref_id"], user["persona_code"]
    stopped = locks["locked"] or locks["closed"]
    columns = st.columns([2, 2, 3, 1], vertical_alignment="bottom")
    for column, (label, mode) in zip(columns, CHECK_IN_MODES.items()):
        if column.button(label, key=f"{mode}_{key}", disabled=stopped or locks["visiting"]):
            act(visits.check_in, persona, item["outlet_code"], mode)
    reasons = visits.SKIP_REASONS + ((visits.TSE_ONLY_SKIP,) if user["role"] == "TSE" else ())
    why = columns[2].selectbox("Skip reason", reasons, index=None, key=f"why_{key}",
                               disabled=stopped)
    if columns[3].button("Skip", key=f"skip_{key}", disabled=stopped):
        act(visits.skip_outlet, persona, key, why)


def visit_card(user: dict, item: dict, locks: dict, visit: dict | None) -> None:
    """One planned outlet on the checklist."""
    status = item["status"]
    # Carry-overs of an unapproved plan are still waiting for the approver.
    if locks["locked"] and item["is_carry_over"] and status == "Open":
        status = "Awaiting approval"
    with st.container(border=True):
        badge = " :violet-badge[Carry-over]" if item["is_carry_over"] else ""
        st.markdown(f"**{item['title']}** · {item['outlet_code']} · "
                    f"class {item['outlet_class']}{badge} "
                    f":{STATUS_COLOUR.get(status, 'gray')}-badge[{status}]")
        if item["status_note"]:
            st.caption(item["status_note"])
        visiting = visit is not None and visit["outlet_code"] == item["outlet_code"]
        if status == "Open" and not visiting:
            outlet_actions(user, item, locks)


def other_items(items: list) -> None:
    """Task and approval items."""
    for item in items:
        with st.container(border=True):
            colour = STATUS_COLOUR.get(item["status"], "gray")
            st.markdown(f"**{item['title']}** · {item['item_type']} "
                        f":{colour}-badge[{item['status']}]")
            if item["due_at"]:
                st.caption(f"Due {item['due_at']}")


def close_day_section(user: dict, day: dict, locks: dict) -> None:
    """Close day button with confirmation; hidden when there is no working day to close."""
    if locks["closed"]:
        st.info("Day closed. Check-in is disabled.")
        return
    off = day["attendance"] and day["attendance"]["status"] in NOT_WORKING
    if off or day["plan"] is None:
        return
    # A task item can exist before 07:30, so "built" means the outlet items are there.
    built = any(i["item_type"] == "Visit" for i in day["items"])
    if st.button("Close day", disabled=locks["locked"] or not built):
        if locks["visiting"]:
            st.error("Check out of the open visit before closing the day.")
        else:
            st.session_state["confirm_close"] = True
    if not st.session_state.get("confirm_close") or locks["visiting"] or not built:
        return
    st.warning("Close the day? Open items will be marked Missed.")
    yes, cancel = st.columns(2)
    if yes.button("Yes, close day"):
        st.session_state.pop("confirm_close")
        act(visits.close_day, user["persona_code"])
    if cancel.button("Cancel"):
        st.session_state.pop("confirm_close")
        st.rerun()


def field_day(user: dict) -> None:
    """My Day for a DSR or TSE."""
    me = user["persona_code"]
    day = visits.my_day(me)
    visit = visits.open_visit(me)
    visits_today = [i for i in day["items"] if i["item_type"] == "Visit"]
    locks = {"locked": bool(day["plan"] and day["plan"]["locked"]),
             "closed": day["day_closed"], "visiting": visit is not None}
    if locks["locked"]:
        st.warning(f"{day['plan']['lock_message']}. Check-in is disabled.")
    show_progress(user, day["progress"], day["attendance"], day["day_closed"])
    show_last_result()
    if visit:
        check_out_form(user, visit, {i["outlet_code"]: i["title"] for i in visits_today})
    st.subheader("Today's checklist")
    if day["plan"] and not visits_today:
        st.info(NOT_BUILT)
    elif not day["items"]:
        st.caption("Nothing on your checklist today.")
    other_items([i for i in day["items"] if i["item_type"] != "Visit"])
    for item in visits_today:
        visit_card(user, item, locks, visit)
    close_day_section(user, day, locks)
    if user["role"] == "TSE":
        show_pending_plans(user)


def leader_day(user: dict) -> None:
    """My Day for a leader: task and approval items."""
    day = visits.my_day(user["persona_code"])
    st.subheader("Today's checklist")
    if not day["items"]:
        st.info(LEADER_EMPTY)
        return
    other_items(day["items"])
    if user["role"] == "ASM" and any(i["item_type"] == "Approval" for i in day["items"]):
        st.page_link("pages/2_Plans.py", label="Open Plans")


def main() -> None:
    """Show the checklist for the logged-in user."""
    user = auth.require_login(auth.PAGES["my_day"][2])
    st.title("My Day")
    if user["role"] in ("DSR", "TSE"):
        field_day(user)
    else:
        leader_day(user)


main()
