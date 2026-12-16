"""Plans page: approve, edit or reject pending plans; read-only status for leaders."""
import streamlit as st

from core import auth
from engine import plans, team, visits
from engine.errors import ContractError

CARD_CSS = """<style>
[class*="st-key-planrow_"],[class*="st-key-planopen_"]{background:#FFFFFF;border-radius:10px}
[class*="st-key-planopen_"]{border:2px solid #0069A8}
</style>"""
STATUS_COLOUR = {"Approved": "green", "Pending": "orange", "Rejected": "red"}


def act(action, *args, **kwargs) -> None:
    """Run a plan decision; rerun on success, show the message if refused."""
    try:
        result = action(*args, **kwargs)
    except ContractError as error:
        st.error(str(error))
        return
    st.session_state["plan_message"] = f"Plan {result['plan_header_id']}: {result['status']}."
    st.rerun()


def outlet_table(outlets: list) -> None:
    """Show planned outlets with their source and score."""
    st.dataframe([{"#": o["plan_seq"], "Outlet": o["outlet_code"], "Name": o["outlet_name"],
                   "Class": o["outlet_class"], "Source": o["source"],
                   "From beat": o["carry_from_beat"], "Score": o["priority_score"],
                   "Status": o["visit_status"]} for o in outlets], hide_index=True)


def reorder(key: str, codes: list, label) -> tuple[list, bool]:
    """Let the approver move outlets; return the draft order and whether it was changed."""
    moved = st.session_state.get(f"order_{key}", [])
    order = [c for c in moved if c in codes] + [c for c in codes if c not in moved]
    which, where, button = st.columns([3, 1, 1], vertical_alignment="bottom")
    code = which.selectbox("Move outlet", order, index=None, format_func=label, key=f"move_{key}")
    position = where.number_input("To position", 1, max(len(order), 1), key=f"pos_{key}")
    if button.button("Move", key=f"do_move_{key}") and code:
        order.remove(code)
        order.insert(int(position) - 1, code)
        st.session_state[f"order_{key}"] = order
        moved = order
    return order, bool(moved)


def edit_form(user: dict, plan: dict) -> None:
    """Remove, add and reorder outlets, then save (which also approves)."""
    key = plan["plan_header_id"]
    names = {o["outlet_code"]: o["outlet_name"] for o in plan["outlets"]}
    addable = plans.addable_outlets(key, user["persona_code"])
    extra = {o["outlet_code"]: o["outlet_name"] for o in addable}
    names.update(extra)

    def label(code: str) -> str:
        return f"{code} {names[code]}"

    remove = st.multiselect("Remove outlets", [o["outlet_code"] for o in plan["outlets"]],
                            format_func=label, key=f"remove_{key}")
    add = st.multiselect("Add outlets", list(extra), format_func=label, key=f"add_{key}")
    final = [o["outlet_code"] for o in plan["outlets"] if o["outlet_code"] not in remove] + add
    order, moved = reorder(key, final, label)
    st.caption(f"{len(order)} outlets after saving. Order: {', '.join(order)}")
    if st.button("Save changes and approve", key=f"save_{key}"):
        act(plans.edit_plan, key, user["persona_code"], remove=remove, add=add,
            order=order if moved else None)


def pending_plan(user: dict, plan: dict) -> None:
    """One plan waiting for this user."""
    key = plan["plan_header_id"]
    title = (f"{plan['dsr_name']} ({plan['dsr_code']}) · {plan['total_outlets']} outlets, "
             f"{plan['carry_outlets']} carry-overs · plan for {plan['plan_date']}")
    if plan["escalated_to"]:
        title += f" · escalated to {plan['escalated_to']}"
    with st.expander(title, expanded=True):
        outlet_table(plan["outlets"])
        if st.button("Approve", type="primary", key=f"approve_{key}"):
            act(plans.approve_plan, key, user["persona_code"])
        st.markdown("**Edit**")
        edit_form(user, plan)
        st.markdown("**Reject**")
        note = st.text_input("Reject note (required)", key=f"note_{key}")
        if st.button("Reject", key=f"reject_{key}"):
            act(plans.reject_plan, key, user["persona_code"], note)


def show_outlets(user: dict, dsr: str) -> None:
    """Today's planned outlets of one DSR."""
    plan = visits.my_day(dsr, viewer_code=user["persona_code"])["plan"]
    if plan is None:
        st.caption("No plan for today.")
        return
    outlet_table(plans.plan_detail(plan["plan_header_id"], user["persona_code"])["outlets"])


def toggle_person(key: str, code: str) -> None:
    """Button callback: open this person's outlets, or close them when they are already open."""
    st.session_state[key] = None if st.session_state.get(key) == code else code


def status_badge(status: str | None) -> str:
    """The plan status as a coloured badge; the word is always written."""
    return f":{STATUS_COLOUR.get(status, 'gray')}-badge[{status or 'No plan'}]"


def person_card(user: dict, row: dict, key: str) -> None:
    """One DSR: name, plan status, outlet count and a button; the outlets open inside the same card."""
    code, name = row["persona_code"], row["persona_name"]
    opened = st.session_state.get(key) == code
    with st.container(border=True, key=f"{'planopen' if opened else 'planrow'}_{code}"):
        who, status, count, action = st.columns([4, 2, 2, 2], vertical_alignment="center")
        who.markdown(f"**{name}** ({code})")
        status.markdown(status_badge(row["plan_status"]))
        count.markdown("–" if row["planned"] is None else f"{row['planned']} outlets")
        action.button("Hide outlets" if opened else "Show outlets", key=f"plan_show_{code}", on_click=toggle_person,
                      args=(key, code), width="stretch")
        if opened:
            st.markdown(f"**Today's outlets of {name}**")
            show_outlets(user, code)


def plan_overview(user: dict) -> None:
    """Read-only list of today's DSR plans in the viewer's team: every person is listed, one can be opened."""
    st.subheader("Today's DSR plans")
    rows = [r for r in team.team_table(user["persona_code"]) if r["role"] == "DSR"]
    if not rows:
        st.caption("No DSRs in your team.")
        return
    st.caption("Press Show outlets to see a person's outlets for today.")
    st.html(CARD_CSS)
    for row in rows:
        person_card(user, row, f"plan_open_{user['persona_code']}")


def main() -> None:
    """Pending plans for approvers, then the read-only overview."""
    user = auth.require_login(auth.PAGES["plans"][2])
    st.title("Plans")
    message = st.session_state.pop("plan_message", None)
    if message:
        st.success(message)
    if user["role"] in auth.PLAN_ACTION_ROLES:
        st.subheader("Waiting for you")
        waiting = plans.pending_plans(user["persona_code"])
        if not waiting:
            st.caption("Nothing waiting for your approval.")
        for plan in waiting:
            pending_plan(user, plan)
    else:
        st.caption("Read-only for your role.")
    plan_overview(user)


main()
