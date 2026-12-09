"""AI page (leaders): the saved executive summary and the question box draw first; the summary is written only on a click."""
import pandas as pd
import streamlit as st

from ai.ask import ai_ask
from ai.intents import suggestions
from ai.summary import ai_summary, ai_summary_cached
from core import charts
from core.auth import require_login
from engine.errors import ContractError

ALLOWED_ROLES = ["GT", "CH", "RSM"]          # PROJECT_BRIEF section 5: Head of GT, Cluster Head, RSM
user = require_login(roles=ALLOWED_ROLES)
role = (user or {}).get("role") or st.session_state.get("role")     # require_login returns the user dict
if role not in ALLOWED_ROLES:                                       # in case require_login does not filter by role
    st.error("The AI page is for the Head of GT, Cluster Heads and RSMs.")
    st.stop()
viewer = st.session_state["persona_code"]
SUGGESTED = suggestions(role, 5)
ANSWER_KEY, QUESTION_KEY = f"ai_answer_{viewer}", "ai_question"


def numbers_table(numbers: dict) -> pd.DataFrame:
    """The input numbers per DSR as a table (shown under the summary)."""
    return pd.DataFrame.from_dict(numbers.get("dsrs", {}), orient="index").rename_axis("DSR").reset_index()


def draw_summary(res: dict) -> None:
    """Bullets, notice, time stamp and the numbers behind them."""
    if res.get("notice"):
        st.warning(res["notice"])
    for bullet in res["bullets"]:
        st.markdown(f"- {bullet}")
    st.caption(f"Generated {res['generated_at']}" + (" (saved)" if res["cached"] else ""))
    with st.expander("Numbers used", expanded=bool(res.get("fallback"))):
        st.dataframe(numbers_table(res["numbers"]), hide_index=True)
    draw_charts()


def draw_charts() -> None:
    """Key numbers as charts under the summary: live numbers, so they are the same for an AI or a template summary."""
    st.caption("Charts show live numbers for your team's DSRs; the saved summary may be older.")
    frames = charts.summary_frames(viewer)
    tabs = st.tabs(["Score", "Attendance", "Escalations", "Sales"])
    score, attendance, escalations, sales = (frames[k] for k in ("score", "attendance", "escalations", "sales"))
    with tabs[0]:
        if score.empty:
            st.caption("No DSRs in your team.")
        else:
            st.altair_chart(charts.score_bars(score, score.attrs["target"]), width="stretch")
            st.caption(f"The dashed line is the {score.attrs['target']:.0%} score target (days at target).")
    for tab, frame, empty, make in (
            (tabs[1], attendance, "No attendance in your team.", charts.attendance_bars),
            (tabs[2], escalations, "No escalations in your team.", charts.escalation_bars),
            (tabs[3], sales, "No sales targets in your team this month.", charts.sales_bars)):
        with tab:
            if frame.empty:
                st.caption(empty)
            else:
                st.altair_chart(make(frame), width="stretch")


def pick(question: str) -> None:
    """Button callback: put the suggested question in the box and ask it on this run."""
    st.session_state[QUESTION_KEY] = question
    st.session_state["ai_run"] = True


def draw_suggestions(items: list, where: str) -> None:
    """Clickable plain-language questions."""
    if not items:
        return
    for column, text in zip(st.columns(len(items)), items):
        column.button(text, key=f"sug_{where}_{text}", on_click=pick, args=(text,), use_container_width=True)


def ask_now(question: str) -> None:
    """Call ai_ask; keep the answer (or a clean error with suggestions) in session state."""
    try:
        with st.spinner("Thinking..."):
            st.session_state[ANSWER_KEY] = ai_ask(viewer, question)
    except ContractError as err:
        st.session_state[ANSWER_KEY] = {"error": str(err), "suggestions": getattr(err, "suggestions", None)}


def draw_answer() -> None:
    """The last answer: text, source, table, SQL, and suggested questions when nothing was found."""
    res = st.session_state.get(ANSWER_KEY)
    if not res:
        return
    if "error" in res:
        st.error(res["error"])
        draw_suggestions(res.get("suggestions") or SUGGESTED[:4], "err")
        return
    st.write(res["answer"])
    if res.get("suggestions"):
        draw_suggestions(res["suggestions"], "none")
    if res["source"]:
        st.caption("Source: " + res["source"])
    if res["table"]:
        st.dataframe(pd.DataFrame(res["table"]), hide_index=True)
    if res["sql"]:
        with st.expander("Show SQL"):
            st.code(res["sql"], language="sql")


st.title("AI")
st.subheader("Executive summary")
saved = None
try:
    saved = ai_summary_cached(viewer)
except ContractError as err:
    st.error(str(err))
generate = st.button("Refresh summary" if saved else "Generate summary", key="ai_generate")   # the only summary button
summary_slot = st.empty()                      # ONE slot: the saved summary is drawn first, the fresh one replaces it
with summary_slot.container():
    if saved:
        draw_summary(saved)
    else:
        st.info("No summary has been written for today yet. Click the button to write one.")
        draw_charts()
st.divider()
st.subheader("Ask a question")
st.caption("About your team's numbers or about the rules. Try one of these:")
draw_suggestions(SUGGESTED, "top")
question = st.text_input("Your question", key=QUESTION_KEY)
asked = st.button("Ask", key="ai_ask_button")
run_suggested = st.session_state.pop("ai_run", False)
if (asked or run_suggested) and question.strip():
    ask_now(question)
elif asked:
    st.session_state[ANSWER_KEY] = {"error": "Type a question first", "suggestions": None}
draw_answer()

if generate:                          # last, so the saved summary and the question box are on screen while the model runs
    try:
        with st.spinner("Writing the summary..."):
            fresh = ai_summary(viewer, refresh=bool(saved))
    except ContractError as err:
        st.error(str(err))
    else:
        with summary_slot.container():        # replaces the slot's content in place
            draw_summary(fresh)
