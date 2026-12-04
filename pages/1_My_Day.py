"""My Day page: today's checklist, visit check-in/out, skip, close day."""
import streamlit as st

from core import api, auth

STATUS_COLOUR = {"Open": "blue", "Done": "green", "Flagged": "red", "Missed": "red",
                 "Skipped": "gray", "Awaiting approval": "orange"}
CHECK_IN_MODES = {"Check in at outlet": "at_outlet", "Check in 300 m away": "away_300m"}
NOT_BUILT = "Today's checklist isn't built yet. It is built by the 07:30 job (Head of GT)."


def act(action, *args, **kwargs) -> None:
    """Run an action; rerun on success, show the message if it is refused."""
    try:
        result = action(*args, **kwargs)
    except api.ContractError as error:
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


def show_progress(user: dict, progress: dict | None, attendance: dict) -> None:
    """Show progress toward today's visit target."""
    if attendance["status"] in ("Leave", "Absent"):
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


def show_pending_plans(user: dict) -> None:
    """TSE only: DSR plans waiting for approval."""
    st.subheader("DSR plans waiting for your approval")
    plans = api.pending_plans(user["persona_code"])
    if not plans:
        st.caption("None waiting.")
        return
    for plan in plans:
        st.write(f"{plan['dsr_name']} ({plan['dsr_code']}): {plan['total_outlets']} outlets, "
                 f"{plan['carry_outlets']} carry-overs")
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
        outcome = st.radio("Outcome", api.OUTCOMES, index=None, key=f"outcome_{visit_id}")
        reason = None
        if outcome == "No order":
            reason = st.selectbox("No order reason", api.no_order_reasons(user["persona_code"]),
                                  index=None, key=f"reason_{visit_id}")
        if st.button("Check out", type="primary"):
            if minutes is None:
                st.error("Enter the minutes spent.")
                return
            act(api.check_out, visit_id, outcome, reason, demo_minutes=minutes, caller_code=user["persona_code"])


def outlet_actions(user: dict, item: dict, locks: dict) -> None:
    """Check-in and skip controls for one Open outlet."""
    key, persona = item["ref_id"], user["persona_code"]
    stopped = locks["locked"] or locks["closed"]
    columns = st.columns([2, 2, 3, 1], vertical_alignment="bottom")
    for column, (label, mode) in zip(columns, CHECK_IN_MODES.items()):
        if column.button(label, key=f"{mode}_{key}", disabled=stopped or locks["visiting"]):
            act(api.check_in, persona, item["outlet_code"], mode)
    reasons = api.SKIP_REASONS + ((api.TSE_ONLY_SKIP,) if user["role"] == "TSE" else ())
    why = columns[2].selectbox("Skip reason", reasons, index=None, key=f"why_{key}",
                               disabled=stopped)
    if columns[3].button("Skip", key=f"skip_{key}", disabled=stopped):
        act(api.skip_outlet, persona, key, why)


def visit_card(user: dict, item: dict, outlet: dict, locks: dict, visit: dict | None) -> None:
    """One planned outlet on the checklist."""
    status = item["status"]
    # Carry-overs of an unapproved plan are still waiting for the approver.
    if locks["locked"] and item["is_carry_over"] and status == "Open":
        status = "Awaiting approval"
    with st.container(border=True):
        badge = " :violet-badge[Carry-over]" if item["is_carry_over"] else ""
        st.markdown(f"**{item['title']}** · {item['outlet_code']} · "
                    f"class {outlet.get('outlet_class', '?')}{badge} "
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


def close_day_section(user: dict, locks: dict) -> None:
    """Close day button with confirmation."""
    if locks["closed"]:
        st.info("Day closed. Check-in is disabled.")
        return
    if st.button("Close day", disabled=locks["locked"]):
        if locks["visiting"]:
            st.error("Check out of the open visit before closing the day.")
        else:
            st.session_state["confirm_close"] = True
    if not st.session_state.get("confirm_close") or locks["visiting"]:
        return
    st.warning("Close the day? Open items will be marked Missed.")
    yes, cancel = st.columns(2)
    if yes.button("Yes, close day"):
        st.session_state.pop("confirm_close")
        act(api.close_day, user["persona_code"])
    if cancel.button("Cancel"):
        st.session_state.pop("confirm_close")
        st.rerun()


def field_day(user: dict) -> None:
    """My Day for a DSR or TSE."""
    me = user["persona_code"]
    day, attendance = api.my_day(me), api.attendance_today(me, me)
    visit = api.open_visit(me, me)
    outlets = {o["plan_id"]: o for o in api.plan_outlets(me, me)}
    locks = {"locked": bool(day["plan"] and day["plan"]["locked"]),
             "closed": attendance["closed"], "visiting": visit is not None}
    if locks["locked"]:
        st.warning(f"{day['plan']['lock_message']}. Check-in is disabled.")
    show_progress(user, day["progress"], attendance)
    show_last_result()
    if visit:
        check_out_form(user, visit, {o["outlet_code"]: o["outlet_name"] for o in outlets.values()})
    if user["role"] == "TSE":
        show_pending_plans(user)
    st.subheader("Today's checklist")
    visits = [i for i in day["items"] if i["item_type"] == "Visit"]
    if outlets and not visits:
        st.info(NOT_BUILT)
    elif not day["items"]:
        st.caption("Nothing on your checklist today.")
    other_items([i for i in day["items"] if i["item_type"] != "Visit"])
    for item in visits:
        visit_card(user, item, outlets.get(item["ref_id"], {}), locks, visit)
    close_day_section(user, locks)


def leader_day(user: dict) -> None:
    """My Day for a leader: task and approval items."""
    day = api.my_day(user["persona_code"])
    st.subheader("Today's checklist")
    if not day["items"]:
        st.info("Nothing on your checklist today." if day["built"] else NOT_BUILT)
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
