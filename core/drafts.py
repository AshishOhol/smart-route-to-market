"""The draft box: Suggest text, Polish with AI, Clear and Send, plus the Send to Gmail tick. Nothing is ever sent by itself.

One box per (sender, recipient, context). The text stays while a dialog is closed and reopened. All calls to Lane A's
functions go through core/a11.py.
"""
import logging
import re
from typing import Callable

import streamlit as st

from core import a11, ui
from engine.errors import ContractError

log = logging.getLogger("core.drafts")
POLISH_FELL_BACK = "AI polish didn't change the text (not available now, or its rewrite was rejected). Your text is unchanged."


def _names(key: str) -> dict:
    """The session-state names of one box."""
    rnd = st.session_state.setdefault(f"draft_round_{key}", 0)
    return {"round": f"draft_round_{key}", "text": f"draft_text_{key}_{rnd}", "store": f"draft_store_{key}",
            "facts": f"draft_facts_{key}", "note": f"draft_note_{key}"}


def suggest(sender: str, recipient: str, context: str, nudge_id, names: dict) -> None:
    """Fill the box with the rule-based draft; a refusal becomes a note, never a crash."""
    try:
        res = a11.suggest_draft(sender, recipient, context, nudge_id=nudge_id)
    except ContractError as err:
        st.session_state[names["note"]] = ("warning", str(err))
        return
    st.session_state[names["text"]] = res["text"]
    st.session_state[names["facts"]] = res["facts"]
    st.session_state[names["note"]] = ("caption", f"Suggested from rule {res['rule_id']}. Edit it before you send.")


def prefill_text(sender: str, recipient: str, context: str, nudge_id, names: dict) -> None:
    """Fill the empty box with the rule-based draft when a chat opens; any failure or empty text leaves it empty, silently."""
    try:
        res = a11.suggest_draft(sender, recipient, context, nudge_id=nudge_id)
    except (ContractError, ValueError) as err:
        log.info("No draft pre-filled for %s -> %s (%s): %s", sender, recipient, context, err)
        return
    if not str(res.get("text") or "").strip():
        return
    st.session_state[names["text"]] = res["text"]
    st.session_state[names["facts"]] = res["facts"]
    st.session_state[names["note"]] = ("caption", f"Suggested from rule {res['rule_id']}. Edit it before you send.")


def forget(key: str) -> None:
    """Drop everything one box remembers (its text, notes and 'already pre-filled' mark): used when the thread changes."""
    pattern = re.compile(rf"^draft_(round|text|store|facts|note|prefilled|gmail)_{re.escape(key)}(_\d+)?$")
    for name in [n for n in st.session_state if pattern.match(n)]:
        del st.session_state[name]


def show_flash() -> None:
    """Show the result lines of a message sent just before the page reran."""
    for level, line in st.session_state.pop("draft_flash", []):
        getattr(st, level)(line)


def polish(sender: str, names: dict) -> None:
    """Rewrite the text with AI (spinner); when AI is unavailable or its rewrite is rejected the text stays and a grey note says so."""
    text = st.session_state.get(names["text"], "")
    if not text.strip():
        st.session_state[names["note"]] = ("caption", "Write or suggest some text first.")
        return
    with st.spinner("Polishing with AI..."):
        try:
            res = a11.polish_draft(text, st.session_state.get(names["facts"], {}), sender)
        except ContractError as err:
            st.session_state[names["note"]] = ("warning", str(err))
            return
    st.session_state[names["text"]] = res["text"]
    st.session_state[names["note"]] = ("caption", f"Polished by {res['provider']}. Edit it before you send.") \
        if res["polished"] else ("caption", POLISH_FELL_BACK)


def email_note(sender: str, message_id: str) -> tuple:
    """(level, text) of emailing a message that is already saved; the message stays saved whatever happens here."""
    try:
        status = a11.email_message(sender, message_id)["status"]
    except ContractError as err:
        return "warning", f"Message sent, but it could not be emailed: {err}"
    except (ValueError, OSError) as err:               # a bad [smtp] setting or a network fault: logged, not shown in full
        log.warning("Email of %s failed: %s %s", message_id, type(err).__name__, err)
        return "error", ui.EMAIL_NOTES["Failed"][1]
    return ui.EMAIL_NOTES[status]


def draft_box(sender: str, recipient: str, context: str, key: str, send: Callable[[str], dict], sent_text: str,
              nudge_id=None, prefill: bool = False, rerun: bool = False) -> dict | None:
    """Draw the box for `recipient`; `send(text)` posts the message. Returns the send result on the run it was sent.

    prefill: fill the empty box with the suggested text once (the first time this box is drawn; Clear stays cleared and
    typed text is never overwritten). rerun: after a send, rerun the page (so its message list updates) and show the
    result lines at the top through show_flash().
    """
    names = _names(key)
    text_area, controls, results = st.container(), st.container(), st.container()
    with controls:
        left, middle, right, last = st.columns(4)
        do_suggest = left.button("Suggest text", key=f"draft_suggest_{key}", width="stretch")
        do_polish = middle.button("Polish with AI", key=f"draft_polish_{key}", width="stretch")
        do_clear = right.button("Clear", key=f"draft_clear_{key}", width="stretch")
        do_send = last.button("Send", key=f"draft_send_{key}", type="primary", width="stretch")
        gmail = st.checkbox("Send to Gmail too", key=f"draft_gmail_{key}")
    if names["text"] not in st.session_state:
        st.session_state[names["text"]] = st.session_state.get(names["store"], "")
    messages_out, result = [], None
    marker = f"draft_prefilled_{key}"
    if prefill and not st.session_state.get(marker):
        st.session_state[marker] = True
        if not st.session_state[names["text"]].strip():
            prefill_text(sender, recipient, context, nudge_id, names)
    if do_suggest:
        suggest(sender, recipient, context, nudge_id, names)
    elif do_polish:
        polish(sender, names)
    elif do_clear:
        st.session_state[names["text"]] = st.session_state[names["store"]] = ""
        st.session_state[names["note"]] = None
    elif do_send:
        try:
            result = send(st.session_state[names["text"]])
        except ContractError as err:
            messages_out.append(("error", str(err)))
        else:
            messages_out.append(("success", sent_text))
            if gmail:
                messages_out.append(email_note(sender, result["message_id"]))
            st.session_state[names["round"]] += 1                       # a fresh, empty box (the old widget cannot be reset)
            st.session_state[names["store"]] = ""
            st.session_state[names["note"]] = None
            names = _names(key)
            st.session_state[names["text"]] = ""
            if rerun:
                st.session_state["draft_flash"] = messages_out
                st.rerun()
    with text_area:
        text = st.text_area("Message", key=names["text"], height=110)
    st.session_state[names["store"]] = text
    note = st.session_state.get(names["note"])
    with results:
        for level, line in messages_out + ([note] if note else []):
            getattr(st, level)(line)
    return result
