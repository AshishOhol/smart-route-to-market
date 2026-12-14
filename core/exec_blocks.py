"""Executive screen blocks for the Head of GT and Cluster Heads (CONTRACT 3.12): five cards and the Top 5 next actions.

Drawing only. The figures, texts, chips and scope come from engine.executive and engine.actions (or core/mock.py).
Assign, comment and done have no write functions yet, so they are kept in st.session_state only.
"""
from html import escape

import streamlit as st

from core import mock
from engine import clock
from engine.errors import BadInput, ContractError, InvalidState

USE_STAND_IN = False           # THE SWITCH: True draws core/mock.py instead of engine.executive and engine.actions
REAL_WRITES = False            # True once engine.actions has assign_action, comment_action, mark_action_done, action_comments

ROLES = ("GT", "CH")
TOP = 5
CACHE_SECONDS = 300            # the cards cover completed days only; the key also holds the demo time
SCREEN_ONLY_NOTE = "Saved on this screen only until the action tables are added"
DEMO_NOTE = "Rupee estimates use demo values that the manager has not confirmed."

CSS = """<style>
[class*="st-key-execcard_"],[class*="st-key-execact_"]{background:#FFFFFF;border-radius:10px}
.x{font-family:Inter,"Segoe UI",system-ui,sans-serif;color:#0F1B3D;overflow-wrap:anywhere}
.x-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.x-title{font:500 12px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;letter-spacing:.04em;color:#5B6577}
.x-value{font:700 30px/1.15 "Space Grotesk",Inter,system-ui,sans-serif;font-variant-numeric:tabular-nums}
.x-change{font-size:13px;color:#43506A}
.x-badge{font:600 10px "IBM Plex Mono",ui-monospace,monospace;border-radius:999px;padding:2px 8px;letter-spacing:.05em}
.x-fact{background:#E4F3EA;color:#1F7A4D}.x-est{background:#FCF3D0;color:#8A6500}
.x-three{display:flex;flex-wrap:wrap;gap:16px;margin-top:8px}
.x-three>div{flex:1 1 220px;min-width:0;border-top:2px solid #0069A8;padding-top:6px}
.x-k{font:600 11px "IBM Plex Mono",ui-monospace,monospace;color:#0069A8;letter-spacing:.06em}
.x-t{font-size:14px;line-height:1.45;margin-top:3px}
.x-note{font-size:12px;color:#5B6577;margin-top:6px}
.x-rank{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;
background:#0F2A6B;color:#FFFFFF;font:700 14px "Space Grotesk",Inter,sans-serif;flex:none}
.x-name{font-size:16px;font-weight:600}
.x-chip{font-size:11px;font-weight:600;background:#E8F1FA;color:#0F2A6B;border-radius:999px;padding:2px 10px}
.x-chip-est{background:#FCF3D0;color:#8A6500}
.x-tab{width:100%;border-collapse:collapse;font-size:13px}
.x-tab th{font:600 10px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;text-align:left;color:#5B6577;
background:#F1F5F9;padding:6px 8px}
.x-tab td{border-top:1px solid #DDE3EC;padding:6px 8px}
</style>"""


def cards_source():
    """Where cards() comes from."""
    if USE_STAND_IN:
        return mock
    from engine import executive
    return executive


def actions_source():
    """Where top_actions, assign_action, comment_action and mark_action_done come from."""
    if USE_STAND_IN:
        return mock
    from engine import actions
    return actions


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Working out the figures...")
def real_data(viewer: str, demo_now: str) -> tuple:
    """(cards, actions) from the engine; cached briefly so a click does not recompute them."""
    return cards_source().cards(viewer), actions_source().top_actions(viewer)


def screen_data(viewer: str) -> tuple:
    """(cards, at most TOP actions) with what this screen has done to them."""
    if USE_STAND_IN:                                  # the stand-in reads the session itself
        return mock.cards(viewer), mock.top_actions(viewer)[:TOP]
    cards, ranked = real_data(viewer, str(clock.now_dt()))
    if REAL_WRITES:
        return cards, ranked[:TOP]
    return cards, [{**a, "status": st.session_state.get(saved_key(viewer, a, "status"), a["status"])} for a in ranked[:TOP]]


# ---------------------------------------------------------------- writes (on this screen only until REAL_WRITES)
def saved_key(viewer: str, action: dict, what: str) -> str:
    return f"exec_{what}_{viewer}_{action['action_id']}"


def assign(viewer: str, action: dict) -> dict:
    if USE_STAND_IN or REAL_WRITES:
        return actions_source().assign_action(viewer, action["action_id"])
    if action["status"] != "Open":
        raise InvalidState(f"The action is already {action['status']}")
    st.session_state[saved_key(viewer, action, "status")] = "Assigned"
    return {"assigned_to_name": action["owner_name"], "due_at": f"{action['due_date']} 17:00:00", "task_id": None}


def finish(viewer: str, action: dict) -> None:
    if USE_STAND_IN or REAL_WRITES:
        actions_source().mark_action_done(viewer, action["action_id"])
        return
    st.session_state[saved_key(viewer, action, "status")] = "Done"


def comment(viewer: str, action: dict, body: str) -> None:
    if USE_STAND_IN or REAL_WRITES:
        event = actions_source().comment_action(viewer, action["action_id"], body)
    elif not body.strip():
        raise BadInput("Type a comment first")
    else:
        event = {"by": viewer, "at": str(clock.now_dt()), "body": body.strip()}
    if not REAL_WRITES:
        st.session_state.setdefault(saved_key(viewer, action, "comments"), []).append(event)


def comments_of(viewer: str, action: dict) -> list:
    if REAL_WRITES:
        return actions_source().action_comments(viewer, action["action_id"])
    return st.session_state.get(saved_key(viewer, action, "comments"), [])


# ---------------------------------------------------------------- formatting
def figure(value, unit: str) -> str:
    """A table value as text: share as %, numbers with thousands separators, text as it is."""
    if isinstance(value, str):
        return value
    if value is None:
        return "-"
    return f"{value:.1%}" if unit == "share" else f"{value:,.0f}"


def headline(value, unit: str) -> str:
    """The big figure of a card or impact: rupees with their sign, counts with their unit."""
    if unit == "INR" and value is not None:
        return f"₹{value:,.0f}"
    return figure(value, unit) if unit in ("share", "INR") else f"{figure(value, unit)} {unit}"


def badge(kind: str) -> str:
    return f'<span class="x-badge {"x-est" if kind == "ESTIMATE" else "x-fact"}">{escape(kind)}</span>'


def day(text: str) -> str:
    """'2026-12-14' -> '14 Dec'."""
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return f"{int(text[8:10])} {months[int(text[5:7]) - 1]}"


def rupee_estimate(rows: list) -> bool:
    return any(r.get("unit") == "INR" and r.get("kind") == "ESTIMATE" for r in rows)


# ---------------------------------------------------------------- cards
def card_html(card: dict) -> str:
    """Title, big figure with its badge, then WHY / SO WHAT / NOW WHAT."""
    change = card.get("change_pts")
    moved = f'<span class="x-change">{change:+.1f} points vs last month</span>' if change is not None else ""
    three = "".join(f'<div><div class="x-k">{label}</div><div class="x-t">{escape(card[key])}</div></div>'
                    for label, key in (("WHY", "why"), ("SO WHAT", "so_what"), ("NOW WHAT", "now_what")))
    notes = []
    if card.get("method"):
        notes.append(f"Method: {card['method']}.")
    if rupee_estimate(card["detail"]):
        notes.append(DEMO_NOTE)
    note = f'<div class="x-note">{escape(" ".join(notes))}</div>' if notes else ""
    return (f'<div class="x"><div class="x-title">{escape(card["headline"])}</div><div class="x-head">'
            f'<span class="x-value">{escape(headline(card["headline_value"], card["headline_unit"]))}</span>'
            f'{badge(card["kind"])}{moved}</div><div class="x-three">{three}</div>{note}</div>')


def detail_html(rows: list) -> str:
    """The card's detail rows: name, value, unit, kind."""
    body = "".join(f'<tr><td>{escape(r["name"])}</td><td>{escape(figure(r["value"], r["unit"]))}</td>'
                   f'<td>{escape(r["unit"])}</td><td>{badge(r["kind"])}</td></tr>' for r in rows)
    note = f'<div class="x-note">{escape(DEMO_NOTE)}</div>' if rupee_estimate(rows) else ""
    return f'<div class="x"><table class="x-tab"><tr><th>Name</th><th>Value</th><th>Unit</th><th>Kind</th></tr>{body}</table>{note}</div>'


def toggle(key: str) -> None:
    st.session_state[key] = not st.session_state.get(key, False)


def draw_card(card: dict, viewer: str) -> None:
    with st.container(border=True, key=f"execcard_{card['id']}"):
        st.html(CSS + card_html(card))
        shown = f"exec_detail_{viewer}_{card['id']}"
        is_open = st.session_state.get(shown, False)
        st.button("Hide detail" if is_open else "Detail", key=f"exec_btn_{card['id']}", on_click=toggle, args=(shown,))
        if is_open:
            st.html(CSS + detail_html(card["detail"]))


# ---------------------------------------------------------------- Top 5 actions
def chips_html(action: dict) -> str:
    """The chips the function sent, ESTIMATE ones in amber. Nothing is added here."""
    return "".join(f'<span class="x-chip{" x-chip-est" if c["kind"] == "ESTIMATE" else ""}">{escape(c["text"])}</span>'
                   for c in action.get("chips") or [])


def action_html(action: dict) -> str:
    """Rank, headline, chips, owner, due date and the expected impact with its badge."""
    impact = action["expected_impact"]
    pills = chips_html(action)
    note = f" {DEMO_NOTE}" if rupee_estimate([impact]) else ""
    return (f'<div class="x"><div class="x-head"><span class="x-rank">{action["rank"]}</span>'
            f'<span class="x-name">{escape(action["title"])}</span>{pills}</div>'
            f'<div class="x-t">Owner: {escape(action["owner_name"])} ({escape(action["owner_code"])}) · '
            f'Due {day(action["due_date"])}</div>'
            f'<div class="x-t">Expected impact: <b>{escape(headline(impact["value"], impact["unit"]))}</b> '
            f'{badge(impact["kind"])}</div><div class="x-note">{escape(impact["caption"])}.{escape(note)}</div></div>')


def run(viewer: str, action: dict, call) -> None:
    """Button callback: run a write; keep a clean message when it is refused."""
    error_key = saved_key(viewer, action, "error")
    st.session_state.pop(error_key, None)
    try:
        call()
    except ContractError as error:
        st.session_state[error_key] = str(error)
    if REAL_WRITES:
        real_data.clear()


def do_assign(viewer: str, action: dict) -> None:
    def call():
        st.session_state[saved_key(viewer, action, "assigned")] = assign(viewer, action)
    run(viewer, action, call)


def do_done(viewer: str, action: dict) -> None:
    run(viewer, action, lambda: finish(viewer, action))


def do_comment(viewer: str, action: dict) -> None:
    run(viewer, action, lambda: comment(viewer, action, st.session_state.get(f"exec_text_{action['action_id']}", "")))


def action_buttons(action: dict, viewer: str) -> None:
    """One row: Assign (or 'for <owner>'), Done, and Comment, which opens a small input."""
    action_id, status = action["action_id"], action["status"]
    first, second, third, _ = st.columns([1.3, 1, 1.3, 6.4], vertical_alignment="center")
    with first:
        if not action["assignable"]:
            st.caption(f"for {action['owner_name']}")
        else:
            st.button("Assign", key=f"exec_assign_{action_id}", on_click=do_assign, args=(viewer, action),
                      disabled=status != "Open")
    with second:
        st.button("Done", key=f"exec_done_{action_id}", on_click=do_done, args=(viewer, action),
                  disabled=status in ("Done", "Dismissed"))
    with third:
        with st.popover("Comment"):
            with st.form(f"exec_form_{action_id}", clear_on_submit=True, border=False):
                st.text_input("Comment", key=f"exec_text_{action_id}", placeholder="Add a comment",
                              label_visibility="collapsed")
                st.form_submit_button("Save", key=f"exec_save_{action_id}", on_click=do_comment, args=(viewer, action))
    assigned = st.session_state.get(saved_key(viewer, action, "assigned"))
    if assigned:
        task = f" (task {assigned['task_id']})" if assigned.get("task_id") else ""
        st.success(f"Assigned to {assigned['assigned_to_name']}, due {day(assigned['due_at'])}{task}.")
    if status == "Done":
        st.success("Marked done.")
    if st.session_state.get(saved_key(viewer, action, "error")):
        st.error(st.session_state[saved_key(viewer, action, "error")])
    for event in comments_of(viewer, action):
        st.text(f"{event['by']} · {event['at']} · {event['body']}")


def draw_action(action: dict, viewer: str) -> None:
    with st.container(border=True, key=f"execact_{action['action_id']}"):
        st.html(CSS + action_html(action))
        with st.expander("Show more details"):
            for label, key in (("Problem", "problem"), ("Evidence", "evidence"), ("Action", "action")):
                st.markdown(f"**{label}**")
                st.text(action[key])
            if action["expected_impact"].get("method"):
                st.caption("Impact method: " + action["expected_impact"]["method"])
        action_buttons(action, viewer)


@st.fragment
def draw(viewer: str) -> None:
    """Both blocks for a GT or CH viewer. Its own fragment: a click here redraws these blocks, not the whole dashboard."""
    try:
        blocks(viewer)
    except ContractError as error:
        st.error(str(error))


def blocks(viewer: str) -> None:
    """The five cards, then the ranked actions."""
    cards, ranked = screen_data(viewer)
    st.subheader("Root causes")
    if cards and cards[0]["period_end"]:
        period = f"Completed working days, {day(cards[0]['period_start'])} to {day(cards[0]['period_end'])}."
    else:
        period = "No completed working day yet this month."
    st.caption(period + (" Stand-in figures, not computed from live data." if USE_STAND_IN else ""))
    for card in cards:
        draw_card(card, viewer)
    st.subheader("Top 5 next best actions")
    if not ranked:
        st.caption("No actions for your cluster.")
        return
    if not REAL_WRITES:
        st.caption(SCREEN_ONLY_NOTE)
    for action in ranked:
        draw_action(action, viewer)
