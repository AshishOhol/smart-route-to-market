"""Shared screen pieces: header, notification bell, nudge dialog, dashboard cards."""
from html import escape

import streamlit as st

from core import a11, auth
from engine import clock, notifications

BELL_REFRESH_SECONDS = 20
EMAIL_NOTES = {
    "Sent": ("success", "Message sent and emailed to the test inbox."),
    "Skipped": ("warning", "Message sent. Email isn't set up (check EMAIL_MODE and the [smtp] settings)."),
    "Failed": ("error", "Message sent, but the email failed."),
}

# Dashboard colour tokens and card style. Status is always written as text too, never colour alone.
DASHBOARD_CSS = """<style>
:root{--surface:#FFFFFF;--sunk:#F5F8FA;--ink:#111A3A;--ink2:#43506A;--ink3:#6F7D93;--line:#D9E2EA;
--r:#C0392B;--r-s:#FBE9E7;--a:#B7700A;--a-s:#FDF1DD;--g:#1E7B47;--g-s:#E4F3EA;}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:6px;padding:9px 11px;min-height:96px;
font-family:"Segoe UI",system-ui,sans-serif;color:var(--ink)}
.kpi-title{font-size:11.5px;color:var(--ink2)}
.kpi-value{font-size:19px;font-weight:600;font-variant-numeric:tabular-nums}
.kpi-sub{font-size:11px;color:var(--ink3)}
.kpi-status{display:inline-block;font-size:11px;border-radius:12px;padding:1px 8px;margin-top:4px}
.kpi-g{color:var(--g);background:var(--g-s)}
.kpi-a{color:var(--a);background:var(--a-s)}
.kpi-r{color:var(--r);background:var(--r-s)}
.kpi-wait{background:var(--sunk);border-style:dashed;color:var(--ink3)}
</style>"""


def dashboard_css() -> None:
    """Add the dashboard styles to the page."""
    st.html(DASHBOARD_CSS)


def kpi_card(title: str, value: str, sub: str = "", status: tuple | None = None) -> None:
    """One figure; status is (colour "g" | "a" | "r", label)."""
    chip = f'<div class="kpi-status kpi-{status[0]}">{escape(status[1])}</div>' if status else ""
    st.html(f'<div class="kpi"><div class="kpi-title">{escape(title)}</div>'
            f'<div class="kpi-value">{escape(value)}</div><div class="kpi-sub">{escape(sub)}</div>{chip}</div>')


def waiting_card(title: str, why: str) -> None:
    """A box for a figure that has no data source yet; it never shows a number."""
    st.html(f'<div class="kpi kpi-wait"><div class="kpi-title">{escape(title)}</div>'
            f'<div class="kpi-value">Waiting for data</div><div class="kpi-sub">{escape(why)}</div></div>')


def market_days_card(row: dict, min_visits) -> None:
    """A TSE's own market days this month; 'Not applicable' for anyone else (only a TSE has them)."""
    title = "My market days"
    if row["role"] != "TSE":
        kpi_card(title, "Not applicable", "only a TSE has market days")
        return
    if not row["tse_working_days"]:
        waiting_card(title, "No working day yet this month")
        return
    share = row["tse_market_days"] / row["tse_working_days"]
    kpi_card(title, f"{row['tse_market_days']} of {row['tse_working_days']}",
             f"working days with at least {min_visits} own genuine visits · {share:.0%} of working days")


def show_email_note(status: str | None) -> None:
    """Say what happened to the email of a message that is already saved (nothing for a message without email)."""
    if status in EMAIL_NOTES:
        level, text = EMAIL_NOTES[status]
        getattr(st, level)(text)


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
    """Pick someone below you and write a short nudge (with a suggested text, AI polish and Send to Gmail)."""
    from core import drafts          # imported here: core/drafts.py imports this module for the email wording
    people = {p["persona_code"]: p for p in auth.people_below(persona_code)}
    target = st.selectbox(
        "To", list(people), index=list(people).index(recipient) if recipient else None,
        format_func=lambda c: f"{people[c]['persona_name']} ({c}, {people[c]['role']})",
    )
    if target is None:
        st.caption("Choose who to nudge.")
        return
    drafts.draft_box(persona_code, target, "nudge", f"nudge_{persona_code}_{target}",
                     lambda text: a11.send_nudge(persona_code, target, text), "Nudge sent.",
                     prefill=True)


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
