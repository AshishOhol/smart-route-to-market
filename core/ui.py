"""Shared screen pieces: header, notification bell, nudge dialog."""
import streamlit as st

from core import auth
from engine import clock, messages, notifications
from engine.errors import ContractError

BELL_REFRESH_SECONDS = 20


def dm_thread(first: str, second: str) -> str:
    """Thread id of a direct chat (CONTRACT 1.5 format)."""
    return "DM:" + "|".join(sorted((first, second)))


def show_notification(persona_code: str, item: dict) -> None:
    """One notification, with a button to mark it read."""
    key = item["notification_id"]
    with st.container(border=True):
        new = "" if item["is_read"] else " :blue-badge[New]"
        st.markdown(f"**{item['title']}**{new}")
        st.text(item["body"] or "")
        st.caption(item["created_at"])
        if not item["is_read"]:
            st.button("Mark read", key=f"read_{key}", on_click=notifications.mark_read,
                      args=(persona_code, [key]))


@st.fragment(run_every=BELL_REFRESH_SECONDS)
def bell(persona_code: str) -> None:
    """Show the unread count and the notification list; refreshes by itself."""
    unread = notifications.unread_count(persona_code)
    with st.popover(f"🔔 {unread}"):
        items = notifications.list_notifications(persona_code, limit=20)
        if not items:
            st.caption("No notifications")
        if unread:
            st.button("Mark all read", key="read_all", on_click=notifications.mark_read,
                      args=(persona_code,))
        for item in items:
            show_notification(persona_code, item)


@st.dialog("Send a nudge")
def nudge_dialog(persona_code: str, recipient: str | None = None) -> None:
    """Pick someone below you and write a short nudge."""
    people = {p["persona_code"]: p for p in auth.people_below(persona_code)}
    target = st.selectbox(
        "To", list(people), index=list(people).index(recipient) if recipient else None,
        format_func=lambda c: f"{people[c]['persona_name']} ({c}, {people[c]['role']})",
    )
    text = st.text_input("Message")
    if not st.button("Send"):
        return
    if target is None:
        st.error("Choose who to nudge.")
        return
    try:
        messages.send_nudge(persona_code, target, text)
    except ContractError as error:
        st.error(str(error))
        return
    st.success("Nudge sent.")


def header(user: dict) -> None:
    """Show name, role, demo time, nudge button, bell and logout."""
    info, nudge, notes, out = st.columns([6, 2, 2, 2], vertical_alignment="center")
    with info:
        st.markdown(f"**{user['name']}** · {user['role']} · {user['persona_code']}")
        st.caption(f"Demo time: {clock.now_dt():%d %b %Y, %H:%M} IST")
    with nudge:
        if auth.people_below(user["persona_code"]) and st.button("Nudge"):
            nudge_dialog(user["persona_code"])
    with notes:
        bell(user["persona_code"])
    with out:
        if st.button("Log out"):
            auth.logout()
    st.divider()
