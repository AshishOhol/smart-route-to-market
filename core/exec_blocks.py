"""Executive screen blocks for the Head of GT and Cluster Heads (CONTRACT 3.12): impact figures, the executive summary, five
cards, the Top 5 next actions, the tasks you assigned, and Method and assumptions.

Drawing only. The figures, texts, chips and scope come from engine.executive and engine.actions (or core/mock.py).
Assign, comment, done, remind and task comments are the real save functions of engine.actions (CONTRACT 3.12); after each
successful write the cached reads are cleared, and the click reruns this block, so the screen never shows an old status.
The executive summary is read from ai.summary (saved copy only); the model is called only after a click on its button.
"""
import logging
import time
from datetime import date
from html import escape

import streamlit as st

from ai import assistant_panel, summary
from core import mock
from engine import clock, messages
from engine.errors import ContractError, NotAllowed, NotFound

log = logging.getLogger("exec_blocks")

USE_STAND_IN = False           # THE SWITCH: True draws core/mock.py instead of engine.executive and engine.actions
REAL_WRITES = True             # the save functions of engine.actions exist (CONTRACT 3.12); the screen always calls them

TIMING_LOG = True              # prints the seconds of each engine call after an Assign / Done / Comment / Remind click to the
                               # terminal (never on the screen). SWITCH IT OFF (False) BEFORE THE DEMO.
CLICK_KEY = "exec_click"       # the click being timed (session_state)

ROLES = ("GT", "CH")
TOP = 5
MAX_PEOPLE = 3                 # an action goes to at most 3 people OR one group (engine.actions.assign_action_multi)
PEOPLE, GROUP = "People", "One group"
CACHE_SECONDS = 300            # the cards cover completed days only; the key also holds the demo time
NO_TASKS = "No tasks assigned yet."
STATUSES = ("green", "amber", "red")       # card["status"] from engine.executive.cards(); None = no colour
IMPACT_TITLES = {"field_cost_no_market_work": "Field cost, no market work", "field_cost_forecast": "Field cost, month-end",
                 "market_days_lost": "Market days lost", "outlet_visits_not_made": "Outlet visits not made",
                 "outlets_no_tse_in_market": "Outlets with no TSE in market",
                 "secondary_sales_at_risk": "Secondary sales at risk"}          # the function returns no title of its own
DEMO_NOTE = "Rupee estimates use demo values that the manager has not confirmed."
NO_SUMMARY = "No summary has been written for today yet. Click the button to write one."      # the same words the AI tab used
SUMMARY_UNAVAILABLE = "No summary is available for this account."
SUMMARY_FAILED = "The summary could not be written. Try again in a moment."

CSS = """<style>
[class*="st-key-execcard_"],[class*="st-key-execact_"]{background:#FFFFFF;border-radius:10px}
.x{font-family:Inter,"Segoe UI",system-ui,sans-serif;color:#0F1B3D;overflow-wrap:anywhere}
.x-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.x-title{font:500 12px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;letter-spacing:.04em;color:#5B6577}
.x-value{font:700 30px/1.15 "Space Grotesk",Inter,system-ui,sans-serif;font-variant-numeric:tabular-nums}
.x-change{font-size:13px;color:#43506A}
.x-st-green{color:#1F7A4D}.x-st-amber{color:#8A6500}.x-st-red{color:#C0392B}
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
.x-imps{display:flex;flex-wrap:wrap;gap:12px}
.x-imp{flex:1 1 180px;min-width:0;box-sizing:border-box;background:#FFFFFF;border:1px solid #DDE3EC;border-radius:10px;
padding:12px 14px}
.x-num{font:700 24px/1.2 "Space Grotesk",Inter,system-ui,sans-serif;font-variant-numeric:tabular-nums;margin:6px 0 4px}
.x-unit{font:500 12px Inter,system-ui,sans-serif;color:#5B6577;margin-left:5px}
.x-task,.x-who{border-top:1px solid #DDE3EC;padding:8px 2px;font-size:14px}.x-task:first-child{border-top:0}
.x-meta{color:#43506A;font-size:13px}.x-late{color:#C0392B;font-weight:600}
</style>"""


def cards_source():
    """Where cards(), impact_figures() and method_and_assumptions() come from."""
    if USE_STAND_IN:
        return mock
    from engine import executive
    return executive


def actions_source():
    """Where top_actions, assigned_tasks, assign_action, comment_action and mark_action_done come from."""
    if USE_STAND_IN:
        return mock
    from engine import actions
    return actions


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Working out the figures...")
def real_figures_cards(viewer: str, demo_now: str) -> tuple:
    """(impact figures, cards) from the engine. A save does not change them, so a save never clears this cache."""
    return (engine_call("impact_figures", cards_source().impact_figures, viewer),
            engine_call("cards", cards_source().cards, viewer))


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def real_actions(viewer: str, demo_now: str) -> list:
    """The ranked actions. Assign and Done change them (status, who moves up), so those two clear this cache."""
    return engine_call("top_actions", actions_source().top_actions, viewer)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def real_people(viewer: str, action_id: str, demo_now: str) -> list:
    """Who the viewer may assign the action to. Not cleared by a write: who sits below the viewer does not change."""
    return engine_call("assignable_people", actions_source().assignable_people, viewer, action_id)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def real_groups(viewer: str, demo_now: str) -> list:
    """The named groups the viewer may assign to. Not cleared by a write: who sits below the viewer does not change."""
    return engine_call("groups", messages.groups, viewer)


def refresh_actions() -> None:
    """After Assign or Done: forget only the ranked actions (the tasks list is read fresh on every draw)."""
    real_actions.clear()


def refresh() -> None:
    """Forget every cached read (the tests use it to start clean)."""
    real_figures_cards.clear()
    real_actions.clear()
    real_people.clear()
    real_groups.clear()


def screen_data(viewer: str) -> tuple:
    """(impact figures, cards, at most TOP actions); the engine already drops Done actions, so the next one moves up."""
    if USE_STAND_IN:                                  # the stand-in reads the session itself
        return mock.impact_figures(viewer), mock.cards(viewer), mock.top_actions(viewer)[:TOP]
    now = str(clock.now_dt())
    figures, cards = real_figures_cards(viewer, now)
    return figures, cards, real_actions(viewer, now)[:TOP]


def people_for(viewer: str, action_id: str) -> list:
    """assignable_people: suggested owner first."""
    if USE_STAND_IN:
        return mock.assignable_people(viewer, action_id)
    return real_people(viewer, action_id, str(clock.now_dt()))


def groups_for(viewer: str) -> list:
    """[{group_id, name, size, ...}] of the groups the viewer may assign to."""
    if USE_STAND_IN:
        return mock.assignable_groups(viewer)
    return real_groups(viewer, str(clock.now_dt()))


def assign_many(viewer: str, action_id: str, people, group_id, due_at, note) -> dict:
    """One task per person: up to MAX_PEOPLE people, or one group."""
    function = mock.assign_action_to if USE_STAND_IN else actions_source().assign_action_multi
    return engine_call("assign_action_multi", function, viewer, action_id, people, group_id, due_at, note)


def assignees_of(viewer: str, action_id: str) -> dict:
    """Who has the action and how far each of them is. Never cached: read on every draw, so each 30 second refresh is current."""
    function = mock.action_assignments if USE_STAND_IN else actions_source().action_assignees
    return engine_call("action_assignees", function, viewer, action_id)


def comments_of(viewer: str, action_id: str, reload: bool = False) -> list:
    """The comments of one action, oldest first. Kept in this session, one entry per action: read once when the action is
    first drawn, and read again only for the action that just got a comment."""
    kept = st.session_state.setdefault(f"exec_comments_{viewer}", {})
    if reload or action_id not in kept:
        kept[action_id] = engine_call("action_comments", actions_source().action_comments, viewer, action_id)
    return kept[action_id]


# ---------------------------------------------------------------- timing log (terminal only)
def engine_call(name: str, function, *args):
    """Call an engine function; while a click is being timed, note how many seconds it took."""
    started = time.perf_counter()
    try:
        return function(*args)
    finally:
        record = st.session_state.get(CLICK_KEY) if TIMING_LOG else None
        if record is not None:
            record["calls"].append((name, time.perf_counter() - started))


def start_click(label: str) -> None:
    """A click begins: from now on the engine calls are noted."""
    if TIMING_LOG:
        st.session_state[CLICK_KEY] = {"label": label, "started": time.perf_counter(), "calls": []}


def finish_click() -> None:
    """The block has been drawn after the click: print one line to the terminal."""
    record = st.session_state.pop(CLICK_KEY, None) if TIMING_LOG else None
    if record is not None:
        parts = " | ".join(f"{name} {seconds:.2f}s" for name, seconds in record["calls"]) or "no engine call"
        print(f"[exec timing] {record['label']}: {parts} | click to redrawn {time.perf_counter() - record['started']:.2f}s",
              flush=True)


# ---------------------------------------------------------------- writes (button callbacks)
def memo(viewer: str, ref_id: str, what: str) -> str:
    """Session key of a short-lived message about one action or task (an error, the assigned result, a reminder sent)."""
    return f"exec_{what}_{viewer}_{ref_id}"


def attempt(viewer: str, ref_id: str, label: str, call, clear=None) -> None:
    """Run one write from a button callback. A refusal (InvalidState, NotAllowed, BadInput, NotFound) is kept as a message for
    st.error; a success runs `clear` (the caches this write makes stale). The click reruns the block by itself."""
    error_key = memo(viewer, ref_id, "error")
    st.session_state.pop(error_key, None)
    start_click(f"{label} {ref_id}")
    try:
        call()
    except ContractError as error:
        st.session_state[error_key] = str(error)
        return
    if clear:
        clear()


def do_assign(viewer: str, action: dict) -> None:
    """The Assign button: send the people OR the group, whichever the switch shows, with the optional due date and note."""
    key = action["action_id"]
    by_group = st.session_state.get(f"exec_mode_{key}") == GROUP
    people = None if by_group else list(st.session_state.get(f"exec_people_{key}") or []) or None
    group_id = st.session_state.get(f"exec_group_{key}") if by_group else None
    due = st.session_state.get(f"exec_due_{key}")
    due_at = f"{due.isoformat()} 17:00:00" if due else None             # 17:00 is the default time of an action task
    note = st.session_state.get(f"exec_note_{key}")
    attempt(viewer, key, "Assign", lambda: assign_many(viewer, key, people, group_id, due_at, note), refresh_actions)


def do_done(viewer: str, action: dict) -> None:
    """Mark the action done; it leaves the Top 5 on the next draw."""
    def call():
        engine_call("mark_action_done", actions_source().mark_action_done, viewer, action["action_id"])
        st.session_state[memo(viewer, "flash", "done")] = f"Marked done: {action['title']}"
    attempt(viewer, action["action_id"], "Done", call, refresh_actions)


def do_comment(viewer: str, action: dict) -> None:
    """Comment; only this action's comments are read again. The ranked actions do not change, so nothing is cleared."""
    key = action["action_id"]

    def call():
        engine_call("comment_action", actions_source().comment_action, viewer, key,
                    st.session_state.get(f"exec_text_{key}", ""))
        comments_of(viewer, key, reload=True)
    attempt(viewer, key, "Comment", call)


def do_remind(viewer: str, task: dict) -> None:
    """Remind the assignee of a task (a nudge)."""
    def call():
        engine_call("remind_task", actions_source().remind_task, task["task_id"], viewer)
        st.session_state[memo(viewer, task["task_id"], "reminded")] = f"Reminder sent to {task['assigned_to_name']}."
    attempt(viewer, task["task_id"], "Remind", call)


def do_task_comment(viewer: str, task: dict) -> None:
    attempt(viewer, task["task_id"], "Task comment", lambda: engine_call(
        "comment_task", actions_source().comment_task, task["task_id"], viewer,
        st.session_state.get(f"exec_ttext_{task['task_id']}", "")))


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


# ---------------------------------------------------------------- impact figures
def as_sent(value) -> str:
    """A figure as the function returned it: thousands separators only, nothing computed or rounded."""
    if value is None:
        return "-"
    if isinstance(value, float) and not value.is_integer():
        return str(value)
    return f"{int(value):,}" if isinstance(value, (int, float)) else str(value)


def impact_html(figures: list) -> str:
    """One small card per figure: title, value and unit, FACT or ESTIMATE, caption (the method is on hover)."""
    cards = "".join(
        f'<div class="x-imp" title="{escape(f.get("method") or "")}">'
        f'<div class="x-title">{escape(IMPACT_TITLES.get(f["key"], f["key"].replace("_", " ")))}</div>'
        f'<div class="x-num">{escape(as_sent(f["value"]))}<span class="x-unit">{escape(f["unit"])}</span></div>'
        f'{badge(f["kind"])}<div class="x-note">{escape(f.get("caption") or "")}</div></div>' for f in figures)
    note = f'<div class="x-note">{escape(DEMO_NOTE)}</div>' if rupee_estimate(figures) else ""
    return f'<div class="x"><div class="x-imps">{cards}</div>{note}</div>'


# ---------------------------------------------------------------- executive summary
def sum_key(viewer: str, what: str) -> str:
    """Session key of the summary block: 'run' = a click waiting to be carried out, 'error' = why the last write failed."""
    return f"exec_sum_{what}_{viewer}"


def ask_summary(viewer: str, refresh: bool) -> None:
    """Button callback: only notes the click. The model is called in the draw (with a spinner), never here and never on a
    plain redraw, so the dashboard's 30-second refresh cannot start it."""
    st.session_state[sum_key(viewer, "run")] = {"refresh": refresh}
    st.session_state.pop(sum_key(viewer, "error"), None)


def write_summary(viewer: str) -> dict | None:
    """Carry out the click noted by ask_summary (if any); return the fresh summary, or None when nothing was written.

    The click is forgotten right after the call returns, with no st call in between. A refresh tick that stops this run before
    the call (at the spinner) leaves the click pending, so the next run writes it; a tick that stops the run after the call
    finds the summary already saved (ai.summary saves it itself). A refusal is kept as a message for st.error."""
    run = st.session_state.get(sum_key(viewer, "run"))
    if run is None:
        return None
    fresh = None
    with st.spinner("Writing the summary..."):
        try:
            fresh = summary.ai_summary(viewer, refresh=run["refresh"])
        except ContractError as error:
            st.session_state[sum_key(viewer, "error")] = str(error)
        except Exception:                          # a bug or a database problem: say so, keep the detail in the log, do not retry
            log.exception("Executive summary for %s could not be written", viewer)
            st.session_state[sum_key(viewer, "error")] = SUMMARY_FAILED
        st.session_state.pop(sum_key(viewer, "run"), None)
    return fresh


def show_summary(slot, res: dict | None) -> None:
    """Put the summary (or the empty-state text) into the slot, replacing what it held."""
    with slot.container():
        if res:
            assistant_panel.draw_summary(res)
        else:
            st.info(NO_SUMMARY)


def draw_summary_block(viewer: str) -> None:
    """The saved summary exactly as the old AI tab drew it, with one button (Generate summary / Refresh summary).

    Drawing only reads the saved copy; the model runs only after a click."""
    st.subheader("Executive summary")
    try:
        saved = summary.ai_summary_cached(viewer)
    except (NotFound, NotAllowed) as error:
        log.info("No executive summary for %s: %s", viewer, error)
        st.caption(SUMMARY_UNAVAILABLE)
        return
    button_box, slot = st.container(), st.empty()
    show_summary(slot, saved)                       # the saved one stays on screen while the model runs
    fresh = write_summary(viewer)
    if fresh:
        show_summary(slot, fresh)
        saved = fresh
    failed = st.session_state.get(sum_key(viewer, "error"))
    if failed:
        st.error(failed)
    with button_box:
        st.button("Refresh summary" if saved else "Generate summary", key="exec_sum_generate", on_click=ask_summary,
                  args=(viewer, bool(saved)))


# ---------------------------------------------------------------- tasks you assigned
def task_html(task: dict) -> str:
    """Title, owner, due date and status; the latest comment only when there is one."""
    late = ' · <span class="x-late">overdue</span>' if task.get("is_overdue") else ""
    said = task.get("latest_comment")
    comment_line = (f'<div class="x-note">{escape(said["author_name"])}: {escape(said["text"])}</div>') if said else ""
    due = f"{day(task['due_at'])} {task['due_at'][11:16]}"
    return (f'<div class="x-task"><b>{escape(task["title"])}</b><div class="x-meta">{escape(task["assigned_to_name"])} '
            f'({escape(task["assigned_to"])}) · due {escape(due)} · {escape(task["status"])}{late}</div>{comment_line}</div>')


def comment_form(form_key: str, text_key: str, save_key: str, on_save, args: tuple) -> None:
    """A popover with a one-line comment form (the same for an action and for a task)."""
    with st.popover("Comment"):
        with st.form(form_key, clear_on_submit=True, border=False):
            st.text_input("Comment", key=text_key, placeholder="Add a comment", label_visibility="collapsed")
            st.form_submit_button("Save", key=save_key, on_click=on_save, args=args)


def show_memo(viewer: str, ref_id: str, what=None) -> None:
    """The refusal (st.error) kept for this action or task, then its short success line (`what`) if any."""
    error = st.session_state.get(memo(viewer, ref_id, "error"))
    if error:
        st.error(error)
    done = st.session_state.get(memo(viewer, ref_id, what)) if what else None
    if done:
        st.success(done)


def task_row(viewer: str, task: dict) -> None:
    """One task: its line, then Remind (not for a Done task) and Comment."""
    task_id = task["task_id"]
    st.html(CSS + '<div class="x">' + task_html(task) + "</div>")
    remind, comment, _ = st.columns([1, 1, 8], vertical_alignment="center")
    with remind:
        if task["status"] != "Done":
            st.button("Remind", key=f"exec_remind_{task_id}", on_click=do_remind, args=(viewer, task))
    with comment:
        comment_form(f"exec_tform_{task_id}", f"exec_ttext_{task_id}", f"exec_tsave_{task_id}", do_task_comment, (viewer, task))
    show_memo(viewer, task_id, "reminded")


def draw_tasks(viewer: str, rows: list) -> None:
    """The tasks you assigned (`rows` is read on every draw, not cached, so a task made a moment ago shows)."""
    st.subheader("Tasks you assigned")
    if not rows:
        st.caption(NO_TASKS)
        return
    with st.container(border=True, key="execcard_tasks"):
        for number, task in enumerate(rows):
            if number:
                st.divider()
            task_row(viewer, task)


# ---------------------------------------------------------------- method and assumptions
def draw_method(viewer: str) -> None:
    """One closed expander: the method in words, then each setting with its value and note."""
    try:
        method = cards_source().method_and_assumptions(viewer)
    except ContractError as error:
        st.error(str(error))
        return
    with st.expander("Method and assumptions"):
        st.write(method["text"])
        for row in method["settings"]:
            st.text(f"{row['name']} = {row['value']}\n    {row['note']}")


# ---------------------------------------------------------------- cards
def card_html(card: dict) -> str:
    """Title, big figure with its badge, then WHY / SO WHAT / NOW WHAT.

    An optional card["status"] in STATUSES colours the title, the big figure and the change line; anything else (null,
    missing, unknown) leaves them as they are. The screen never works a status out itself.
    """
    status = card.get("status")
    tone = f" x-st-{status}" if status in STATUSES else ""
    change = card.get("change_pts")
    moved = f'<span class="x-change{tone}">{change:+.1f} points vs last month</span>' if change is not None else ""
    three = "".join(f'<div><div class="x-k">{label}</div><div class="x-t">{escape(card[key])}</div></div>'
                    for label, key in (("WHY", "why"), ("SO WHAT", "so_what"), ("NOW WHAT", "now_what")))
    notes = []
    if card.get("method"):
        notes.append(f"Method: {card['method']}.")
    if rupee_estimate(card["detail"]):
        notes.append(DEMO_NOTE)
    note = f'<div class="x-note">{escape(" ".join(notes))}</div>' if notes else ""
    return (f'<div class="x"><div class="x-title{tone}">{escape(card["headline"])}</div><div class="x-head">'
            f'<span class="x-value{tone}">{escape(headline(card["headline_value"], card["headline_unit"]))}</span>'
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


def assigned_line(action: dict) -> str:
    """For a saved Assigned action that has no assignee rows: 'Assigned to <name>, due <date> (task <id>)'."""
    who = action.get("assigned_to_name") or action["owner_name"]
    due = action.get("due_at") or f"{action['due_date']} 17:00:00"
    task = f" (task {action['task_id']})" if action.get("task_id") else ""
    return f"Assigned to {who}, due {day(due)} {due[11:16]}{task}."


def is_late(row: dict, overdue: dict) -> bool:
    """The tasks list's own flag when the viewer assigned the task; else past due and neither Done nor Snoozed."""
    if row["task_id"] in overdue:
        return overdue[row["task_id"]]
    return row["status"] not in ("Done", "Snoozed") and row["due_at"] < clock.now()


def assignees_html(data: dict, roles: dict, overdue: dict) -> str:
    """'2 of 3 done', then per person: name, role, status, due date, overdue and the latest comment."""
    lines = []
    for row in data["assignees"]:
        status = row["status"]
        if row["accepted"] and status not in ("Accepted", "Done"):          # Snoozed or Escalated after being accepted
            status += " (accepted)"
        parts = [roles.get(row["persona_code"]), status, f"due {day(row['due_at'])} {row['due_at'][11:16]}"]
        meta = " · ".join(escape(part) for part in parts if part)
        late = ' · <span class="x-late">overdue</span>' if is_late(row, overdue) else ""
        said = row.get("last_comment")
        comment = f'<div class="x-note">{escape(said["author_name"])}: {escape(said["text"])}</div>' if said else ""
        lines.append(f'<div class="x-who"><b>{escape(row["persona_name"])}</b><div class="x-meta">{meta}{late}</div>'
                     f'{comment}</div>')
    return f'<div class="x"><div class="x-name">{escape(data["summary"])}</div>{"".join(lines)}</div>'


def person_label(person: dict) -> str:
    return f"{person['name']} ({person['code']}) · {person['role']}" + (" · suggested" if person["suggested"] else "")


def assign_form(viewer: str, action: dict, people: list) -> None:
    """People (up to 3, the suggested owner already picked) OR one group, an optional due date and note, one Assign button.
    The switch sits outside the form, so choosing it redraws the form at once."""
    key = action["action_id"]
    mode = st.radio("Assign to", [PEOPLE, GROUP], horizontal=True, key=f"exec_mode_{key}")
    with st.form(f"exec_aform_{key}", border=False):
        who, due, note, button = st.columns([3.6, 1.6, 2.6, 1], vertical_alignment="bottom")
        if mode == GROUP:
            try:
                names = {g["group_id"]: g["name"] for g in groups_for(viewer)}
            except ContractError as error:
                names = {}
                st.error(str(error))
            who.selectbox("Group (one task for each member)", list(names), index=None, format_func=names.get,
                          placeholder="Choose a group", key=f"exec_group_{key}")
        else:
            labels = {p["code"]: person_label(p) for p in people}
            who.multiselect(f"People (up to {MAX_PEOPLE})", list(labels), default=[p["code"] for p in people if p["suggested"]],
                            max_selections=MAX_PEOPLE, format_func=labels.get, key=f"exec_people_{key}")
        due.date_input("Due date (optional, 17:00)", value=None, min_value=date.fromisoformat(clock.today()),
                       key=f"exec_due_{key}")
        note.text_input("Note (optional)", key=f"exec_note_{key}")
        button.form_submit_button("Assign", key=f"exec_assign_{key}", on_click=do_assign, args=(viewer, action))


def assignment(viewer: str, action: dict, overdue: dict) -> None:
    """Who has the action and how far each is; while nobody has it, the assign form."""
    key = action["action_id"]
    try:
        data = assignees_of(viewer, key)
        if not data["total"] and action["status"] != "Open":
            if action["status"] == "Assigned":
                st.success(assigned_line(action))
            return
        people = people_for(viewer, key)
    except ContractError as error:
        st.error(str(error))
        return
    if data["total"]:
        st.html(CSS + assignees_html(data, {p["code"]: p["role"] for p in people}, overdue))
    else:
        assign_form(viewer, action, people)


def action_buttons(action: dict, viewer: str, overdue: dict) -> None:
    """The assignment (form or status lines), then Done and Comment, then the messages and the comments."""
    key, status = action["action_id"], action["status"]
    assignment(viewer, action, overdue)
    first, second, _ = st.columns([1, 1.3, 7.7], vertical_alignment="top")
    with first:
        st.button("Done", key=f"exec_done_{key}", on_click=do_done, args=(viewer, action), disabled=status in ("Done", "Dismissed"))
    with second:
        comment_form(f"exec_form_{key}", f"exec_text_{key}", f"exec_save_{key}", do_comment, (viewer, action))
    show_memo(viewer, key)
    comment_lines(viewer, key)


def comment_lines(viewer: str, action_id: str) -> None:
    """The comments on the action, compact, oldest first."""
    try:
        events = comments_of(viewer, action_id)
    except ContractError as error:
        st.error(str(error))
        return
    for event in events:
        st.text(f"{event.get('by_name') or event['by']} · {event['at']} · {event['body']}")


def draw_action(action: dict, viewer: str, overdue: dict) -> None:
    with st.container(border=True, key=f"execact_{action['action_id']}"):
        st.html(CSS + action_html(action))
        with st.expander("Show more details"):
            for label, key in (("Problem", "problem"), ("Evidence", "evidence"), ("Action", "action")):
                st.markdown(f"**{label}**")
                st.text(action[key])
            if action["expected_impact"].get("method"):
                st.caption("Impact method: " + action["expected_impact"]["method"])
        action_buttons(action, viewer, overdue)


@st.fragment
def draw(viewer: str) -> None:
    """The executive blocks for a GT or CH viewer. Its own fragment: a click here redraws these blocks, not the whole dashboard."""
    try:
        blocks(viewer)
    except ContractError as error:
        st.error(str(error))
    finally:
        finish_click()


def blocks(viewer: str) -> None:
    """Impact figures, the executive summary, the five cards, the ranked actions, then the tasks you assigned."""
    figures, cards, ranked = screen_data(viewer)
    if figures:
        st.html(CSS + impact_html(figures))
    if not USE_STAND_IN:                              # the stand-in draws no database data; the summary is read from the database
        draw_summary_block(viewer)
    st.subheader("Root causes")
    if cards and cards[0]["period_end"]:
        period = f"Completed working days, {day(cards[0]['period_start'])} to {day(cards[0]['period_end'])}."
    else:
        period = "No completed working day yet this month."
    st.caption(period + (" Stand-in figures, not computed from live data." if USE_STAND_IN else ""))
    for card in cards:
        draw_card(card, viewer)
    st.subheader("Top 5 next best actions")
    flash = st.session_state.pop(memo(viewer, "flash", "done"), None)
    if flash:
        st.success(flash)
    if not ranked:
        st.caption("No actions for your cluster.")
    assigned = engine_call("assigned_tasks", actions_source().assigned_tasks, viewer)     # once, for both blocks below
    overdue = {task["task_id"]: bool(task["is_overdue"]) for task in assigned}
    for action in ranked:
        draw_action(action, viewer, overdue)
    draw_tasks(viewer, assigned)
