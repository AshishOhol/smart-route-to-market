"""Reusable assistant body: executive summary + question box + answer. Moved from pages/6_AI.py, logic unchanged.

Drawing goes through core.ui (render_summary, render_answer) exactly as the AI page did. Every widget key and every
session-state key starts with `key_prefix`, so two panels (the AI page and a floating one) can share a screen.
"""
import pandas as pd
import streamlit as st

from ai import ask, summary                  # called as ask.ai_ask / summary.ai_summary so tests can patch the module
from ai.intents import suggestions
from core import ui
from engine.errors import ContractError

CHAT_HEIGHT = 340                            # the scrolling conversation; the input sits under it

def numbers_table(numbers: dict) -> pd.DataFrame:
    """The input numbers per DSR as a table (shown under the summary)."""
    return pd.DataFrame.from_dict(numbers.get("dsrs", {}), orient="index").rename_axis("DSR").reset_index()


def draw_summary(res: dict) -> None:
    """Bullets, notice, time stamp and the numbers behind them."""
    if res.get("notice"):
        st.warning(res["notice"])
    if res.get("sources"):               # CONTRACT A16: plain figures, one closed Sources and one closed How calculated
        ui.render_summary(res["bullets"], res.get("pointers") or [], res["sources"])
    else:                                # a summary saved before sources existed draws as before, with one grey line
        for bullet in res["bullets"]:
            st.markdown(f"- {bullet}")
        st.caption(ui.NO_SOURCES_NOTE)
    st.caption(f"Generated {res['generated_at']}" + (" (saved)" if res["cached"] else ""))
    with st.expander("Numbers used", expanded=bool(res.get("fallback"))):
        st.dataframe(numbers_table(res["numbers"]), hide_index=True)


def pick(question_key: str, run_key: str, question: str) -> None:
    """Button callback: put the suggested question in the box and ask it on this run."""
    st.session_state[question_key] = question
    st.session_state[run_key] = True


def draw_suggestions(items: list, where: str, p: str) -> None:
    """Clickable plain-language questions."""
    if not items:
        return
    for column, text in zip(st.columns(len(items)), items):
        column.button(text, key=f"{p}_sug_{where}_{text}", on_click=pick, args=(f"{p}_question", f"{p}_run", text),
                      use_container_width=True)


def ask_now(viewer: str, question: str, answer_key: str) -> None:
    """Call ai_ask; keep the answer (or a clean error with suggestions) in session state."""
    try:
        with st.spinner("Thinking..."):
            st.session_state[answer_key] = ask.ai_ask(viewer, question)
    except ContractError as err:
        st.session_state[answer_key] = {"error": str(err), "suggestions": getattr(err, "suggestions", None)}


def draw_answer(answer_key: str, fallback: list, p: str) -> None:
    """The last answer: text, source, table, SQL, and suggested questions when nothing was found."""
    res = st.session_state.get(answer_key)
    if not res:
        return
    if "error" in res:
        st.error(res["error"])
        draw_suggestions(res.get("suggestions") or fallback[:4], "err", p)
        return
    if res.get("sources"):               # CONTRACT A16: highlighted figures, then source line, used rows and logic
        ui.render_answer(res["answer"], res["sources"], res.get("highlights") or [])
        if res.get("suggestions"):
            draw_suggestions(res["suggestions"], "none", p)
        return
    st.write(res["answer"])
    if res.get("suggestions"):
        draw_suggestions(res["suggestions"], "none", p)
    if res["source"]:
        st.caption("Source: " + res["source"])
    if res["table"]:
        st.dataframe(pd.DataFrame(res["table"]), hide_index=True)
    if res["sql"]:
        with st.expander("Show SQL"):
            st.code(res["sql"], language="sql")


def reply_to(viewer: str, question: str) -> dict:
    """ai_ask's result, or {"error": message} for a clean refusal."""
    try:
        with st.spinner("Thinking..."):
            return ask.ai_ask(viewer, question)
    except ContractError as err:
        return {"error": str(err)}


def draw_reply(res: dict) -> None:
    """One chat answer: the same content as draw_answer, without suggested questions."""
    if "error" in res:
        st.error(res["error"])
        return
    if res.get("sources"):
        ui.render_answer(res["answer"], res["sources"], res.get("highlights") or [], plain=True)
        return
    st.write(res["answer"])
    if res["source"] or res["table"] or res["sql"]:
        with st.expander("Sources"):
            if res["source"]:
                st.caption("Source: " + res["source"])
            if res["table"]:
                st.dataframe(pd.DataFrame(res["table"]), hide_index=True)
            if res["sql"]:
                st.code(res["sql"], language="sql")


def render_chat(viewer: str, p: str) -> None:
    """Question and answer only: the conversation (oldest first, kept in session state) with the input under it."""
    turns = st.session_state.setdefault(f"{p}_chat_{viewer}", [])
    history = st.container(height=CHAT_HEIGHT, border=False, autoscroll=True, key=f"{p}_history")
    question = (st.chat_input("Ask a question", key=f"{p}_chat_input") or "").strip()
    with history:
        if not turns and not question:
            st.caption("Ask about your team's numbers or about the rules.")
        for turn in turns:
            with st.chat_message("user"):
                st.write(turn["question"])
            with st.chat_message("assistant"):
                draw_reply(turn["res"])
        if question:
            with st.chat_message("user"):
                st.write(question)
            with st.chat_message("assistant"):
                res = reply_to(viewer, question)
                draw_reply(res)
            turns.append({"question": question, "res": res})


def render_assistant_body(user: dict, key_prefix: str = "asst", chat_only: bool = False) -> None:
    """Draw the summary (leaders only), the question chips, the question box and the answer for `user`.

    `user` needs persona_code and role. Nothing is written until a button is clicked.
    With chat_only=True only the conversation is drawn (no summary, no suggested questions), for every role.
    """
    viewer, role, p = user["persona_code"], user["role"], key_prefix
    if chat_only:
        render_chat(viewer, p)
        return
    answer_key, question_key, run_key = f"{p}_answer_{viewer}", f"{p}_question", f"{p}_run"
    suggested = suggestions(role, 5)
    generate = saved = summary_slot = None
    if role in summary.LEADER_ROLES:
        st.subheader("Executive summary")
        try:
            saved = summary.ai_summary_cached(viewer)
        except ContractError as err:
            st.error(str(err))
        generate = st.button("Refresh summary" if saved else "Generate summary", key=f"{p}_generate")   # the only summary button
        summary_slot = st.empty()                  # ONE slot: the saved summary is drawn first, the fresh one replaces it
        with summary_slot.container():
            if saved:
                draw_summary(saved)
            else:
                st.info("No summary has been written for today yet. Click the button to write one.")
        st.divider()
    st.subheader("Ask a question")
    st.caption("About your team's numbers or about the rules. Try one of these:")
    draw_suggestions(suggested, "top", p)
    question = st.text_input("Your question", key=question_key)
    asked = st.button("Ask", key=f"{p}_ask")
    run_suggested = st.session_state.pop(run_key, False)
    if (asked or run_suggested) and question.strip():
        ask_now(viewer, question, answer_key)
    elif asked:
        st.session_state[answer_key] = {"error": "Type a question first", "suggestions": None}
    draw_answer(answer_key, suggested, p)

    if generate:                      # last, so the saved summary and the question box are on screen while the model runs
        try:
            with st.spinner("Writing the summary..."):
                fresh = summary.ai_summary(viewer, refresh=bool(saved))
        except ContractError as err:
            st.error(str(err))
        else:
            with summary_slot.container():    # replaces the slot's content in place
                draw_summary(fresh)
