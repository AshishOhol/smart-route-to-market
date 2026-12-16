"""The suggested-question chips of the floating assistant (core/ui.py: suggestion_chips, answer_chip) and the bigger panel.

The chips are drawn by core/ui.py above the chat; ai/assistant_panel.py (Lane A) is not changed. A chip click asks the
question through assistant_panel.reply_to and adds one turn {"question", "res"} to st.session_state["asst_chat_<viewer>"].
"""
import re

import pytest
from streamlit.testing.v1 import AppTest

from ai import assistant_panel, llm
from ai.intents import SUGGESTIONS, suggestions
from core import ui

OLD_WIDTH, OLD_HEIGHT = 342, 451                         # the panel before this change
ROLES = [("GT001", "GT", 5), ("CH001", "CH", 5), ("RS003", "RSM", 5), ("AS003", "ASM", 4), ("TS003", "TSE", 4), ("DS005", "DSR", 4)]


def never(prompt, system=None):
    raise AssertionError("the LLM must not be called here")


def script():
    """The popover's content: what core/ui.py puts inside the panel for the logged-in user."""
    import streamlit as st
    from core import ui
    ui._assistant_body(st.session_state["user"])


@pytest.fixture
def panel(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", never)          # the fixed-rule questions need no model

    def run(persona, role):
        at = AppTest.from_function(script, default_timeout=60)
        at.session_state["user"] = {"persona_code": persona, "role": role}
        return at.run()
    return run


def chips(at) -> list:
    """The chip buttons, top to bottom."""
    return [b for b in at.button if b.key.startswith("asst_chip_")]


def turns(at, viewer="GT001") -> list:
    return at.session_state[f"asst_chat_{viewer}"]


def reply(text="stub answer") -> dict:
    """The smallest reply the chat can draw (no sources)."""
    return {"answer": text, "source": "", "table": [], "sql": ""}


# ---- the chips ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("persona,role,count", ROLES)
def test_the_chips_show_for_each_role_with_the_right_count(panel, persona, role, count):
    at = panel(persona, role)
    assert not at.exception and not at.error
    assert count == len(SUGGESTIONS[role][:5]) and len(chips(at)) == count + 2        # the role's, then the two why-questions
    assert [b.label for b in chips(at)] == suggestions(role, 5) + ["Why are sales low this month?",
                                                                   "Why is attendance low this month?"]
    assert at.caption[0].value == "Try one of these:"       # above the chat, whose own grey line comes after
    assert len(at.chat_input) == 1 and not at.chat_message


@pytest.mark.parametrize("role", [None, "XX"])
def test_no_chips_when_ai_intents_has_no_list_for_the_role(panel, role):
    assert role not in SUGGESTIONS
    at = panel("GT001", role)
    assert not at.exception and not chips(at) and not at.button
    assert "Try one of these:" not in [c.value for c in at.caption]
    assert len(at.chat_input) == 1                           # the chat itself is still there


def test_the_chat_body_of_lane_a_still_draws_no_chips_of_its_own(panel):
    at = panel("GT001", "GT")
    assert [b.key for b in at.button if "_sug_" in b.key] == [] and all(b.key.startswith("asst_chip_") for b in at.button)


# ---- a click asks the question ------------------------------------------------------------------------------------
def test_a_chip_click_adds_one_turn_in_the_chat_shape(panel):
    at = panel("GT001", "GT")
    first = chips(at)[0]
    first.click().run()
    assert not at.exception and not at.error
    saved = turns(at)
    assert len(saved) == 1 and set(saved[0]) == {"question", "res"} and saved[0]["question"] == first.label
    assert saved[0]["res"].get("answer") and "error" not in saved[0]["res"]
    assert [m.name for m in at.chat_message] == ["user", "assistant"]
    assert "asst_chip_run_GT001" not in at.session_state     # nothing left waiting
    assert len(chips(at)) == 7                                # the chips stay


def test_chips_and_typed_questions_share_one_chat_with_the_newest_at_the_bottom(panel):
    first, second = suggestions("GT", 5)[:2]
    at = panel("GT001", "GT")
    chips(at)[0].click().run()
    at.chat_input(key="asst_chat_input").set_value(second).run()
    chips(at)[0].click().run()                                # the same chip again is a new turn
    assert not at.exception and not at.error
    assert [t["question"] for t in turns(at)] == [first, second, first]
    assert [m.name for m in at.chat_message] == ["user", "assistant"] * 3
    at.run()                                                  # an unrelated rerun keeps the chat
    assert len(at.chat_message) == 6 and len(turns(at)) == 3


def test_the_chip_goes_through_assistant_panel_reply_to(panel, monkeypatch):
    calls = []

    def fake(viewer, question):
        calls.append((viewer, question))
        return reply()
    monkeypatch.setattr(assistant_panel, "reply_to", fake)
    at = panel("GT001", "GT")
    target = chips(at)[2]
    target.click().run()
    assert not at.exception and calls == [("GT001", target.label)]
    assert turns(at) == [{"question": target.label, "res": reply()}]
    at.run()
    assert len(calls) == 1                                    # a plain redraw does not ask again


def test_a_refresh_tick_before_the_answer_leaves_the_chip_pending_and_the_next_run_adds_one_turn(panel, monkeypatch):
    mode, calls = ["tick"], []

    def fake(viewer, question):
        calls.append(question)
        if mode[0] == "tick":
            raise RuntimeError("the refresh tick stopped this run")
        return reply()
    monkeypatch.setattr(assistant_panel, "reply_to", fake)
    at = panel("GT001", "GT")
    target = chips(at)[0]
    target.click().run()
    assert at.exception and turns(at) == []                                # no turn added (render_chat made the empty list)
    assert at.session_state["asst_chip_run_GT001"] == target.label       # still waiting
    mode[0] = "ok"
    at.run()                                                  # the tick's own run finishes the job
    assert not at.exception and [t["question"] for t in turns(at)] == [target.label]
    assert "asst_chip_run_GT001" not in at.session_state
    at.run()
    assert len(turns(at)) == 1 and calls == [target.label, target.label]


# ---- the panel: a column that fits the window, with the typing box always at the bottom ---------------------------
def rule(selector: str) -> str:
    """The declarations of the CSS rule that ends with exactly this selector."""
    found = re.findall(rf"(?:^|[}}>\n,]){re.escape(selector)}\{{([^}}]*)\}}", ui.PANEL_CSS)
    assert found, selector
    return found[-1]


def test_the_panel_is_bigger_and_follows_the_window():
    assert (ui.PANEL_WIDTH, ui.PANEL_HEIGHT, ui.PANEL_MIN_HEIGHT, ui.PANEL_VH) == (520, 780, 420, 86)
    assert ui.PANEL_WIDTH > OLD_WIDTH and ui.PANEL_HEIGHT > OLD_HEIGHT and ui.PANEL_CSS in ui.SHELL_CSS
    pop = rule('[data-testid="stPopoverBody"]:has(.st-key-asst_body)')
    assert "height:min(max(420px,min(86vh,780px)),calc(100vh - 112px)) !important" in pop       # never taller than the window
    assert "max-height:calc(100vh - 112px) !important" in pop                                    # beats Streamlit's 70vh
    assert "width:min(520px,calc(100vw - 2rem)) !important" in pop
    assert "position:fixed !important" in pop and "bottom:100px !important" in pop and "top:auto !important" in pop
    assert "overflow:hidden !important" in pop                                # the popover itself never scrolls the input away


@pytest.mark.parametrize("window", [480, 600, 700, 800, 1080, 1440])
def test_the_panel_and_its_offset_fit_in_the_window(window):
    height = min(max(ui.PANEL_MIN_HEIGHT, min(ui.PANEL_VH * window / 100, ui.PANEL_HEIGHT)),
                 window - ui.PANEL_BOTTOM - ui.PANEL_TOP_GAP)
    assert ui.PANEL_BOTTOM + height <= window - ui.PANEL_TOP_GAP


def test_the_chat_takes_the_room_that_is_left_and_scrolls_by_itself():
    assert "flex:0 0 auto !important" in rule(".st-key-asst_body>*")          # header, chips and input keep their size
    history = rule(".st-key-asst_body .st-key-asst_history")
    assert "flex:1 1 0 !important" in history and "min-height:0 !important" in history
    assert "height:auto !important" in history and "max-height:none !important" in history    # no fixed height on the chat
    assert "overflow-y:auto !important" in rule(".st-key-asst_history")
    assert ui.SHELL_CSS.count(".st-key-asst_history{") == 2 and "clamp(200px" not in ui.SHELL_CSS
    assert assistant_panel.CHAT_HEIGHT == 340                                 # the Lane A constant is not touched


def test_many_chips_scroll_in_their_own_small_block():
    chip_block = rule(".st-key-asst_chips")
    assert "max-height:clamp(96px,calc(100vh - 640px),190px)" in chip_block and "overflow-y:auto" in chip_block


def scripts(at) -> list:
    return [h.proto for h in at.get("html") if "<script>" in h.proto.body]


def test_each_new_answer_runs_the_scroll_to_its_start_once(panel):
    at = panel("GT001", "GT")
    assert scripts(at) == []                                                  # nothing to scroll to yet
    chips(at)[0].click().run()
    first = scripts(at)
    assert len(first) == 1 and first[0].unsafe_allow_javascript and "/* answer 1 */" in first[0].body
    at.run()
    assert [s.body for s in scripts(at)] == [first[0].body]                   # unchanged, so it does not run again
    at.chat_input(key="asst_chat_input").set_value("How is my team doing?").run()
    assert "/* answer 2 */" in scripts(at)[0].body
    assert not at.exception and len(turns(at)) == 2


def test_the_scroll_aims_at_the_start_of_the_last_message_in_the_chat():
    js = ui.SCROLL_SCRIPT
    assert ".st-key-asst_history" in js and '[data-testid="stChatMessage"]' in js
    assert "messages[messages.length - 1].getBoundingClientRect().top" in js and "event.isTrusted" in js
    assert "scrollHeight" not in js                                           # never to the bottom
