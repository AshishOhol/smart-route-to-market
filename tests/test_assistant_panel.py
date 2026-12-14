"""ai/assistant_panel.py: the reusable summary + question body. No Ollama: the model is mocked or never called."""
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from ai.intents import suggestions
from core import ui
from tests.test_ai_page import summary_lines

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
import streamlit as st
from ai.assistant_panel import render_assistant_body
user = {"persona_code": st.session_state["persona_code"], "role": st.session_state["role"]}
for prefix in st.session_state["prefixes"]:
    render_assistant_body(user, key_prefix=prefix)
"""


def team_llm(prompt, system=None):
    """Action lines only: no digit, no code, no name (same mock as tests/test_ai_page.py)."""
    return "- Coach the lowest scoring DSRs first.\n- Clear the plans that wait for approval today."


def never(prompt, system=None):
    raise AssertionError("the LLM must not be called here")


@pytest.fixture
def panel(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", team_llm)

    def run(persona, role, prefixes=("asst",)):
        at = AppTest.from_string(SCRIPT, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"], at.session_state["prefixes"] = persona, role, list(prefixes)
        return at.run()
    return run


def bullets(at):
    return summary_lines(at)          # the same reader the AI page tests use (plain markdown or source-panel bullets)


@pytest.mark.parametrize("persona,role", [("GT001", "GT"), ("CH001", "CH"), ("DS005", "DSR")])
def test_runs_for_gt_ch_and_dsr_without_calling_the_model(panel, monkeypatch, persona, role):
    monkeypatch.setattr(llm, "complete", never)
    at = panel(persona, role)
    assert not at.exception and not at.error
    assert len(at.text_input) == 1 and not bullets(at)
    assert [b.label for b in at.button if b.key == "asst_generate"] == (["Generate summary"] if role != "DSR" else [])


def test_no_summary_yet_path(panel):
    at = panel("GT001", "GT")
    assert [i.value for i in at.info] == ["No summary has been written for today yet. Click the button to write one."]


def test_generate_then_the_saved_summary_shows_without_the_model(panel, monkeypatch):
    at = panel("GT001", "GT")
    at.button(key="asst_generate").click().run()
    assert not at.exception and not at.error and len(bullets(at)) >= 5
    first = bullets(at)
    monkeypatch.setattr(llm, "complete", never)
    again = panel("GT001", "GT")                                              # a new session reads the saved summary
    assert not again.exception and bullets(again) == first
    assert [c.value for c in again.caption if c.value.startswith("Generated")][0].endswith("(saved)")
    assert [b.label for b in again.button if b.key == "asst_generate"] == ["Refresh summary"]
    assert not again.info


def test_summary_has_no_extra_expanders_beyond_the_existing_ones(panel):
    at = panel("GT001", "GT")
    at.button(key="asst_generate").click().run()
    allowed = {"Numbers used", "Sources", "How this was calculated"}
    assert {e.label for e in at.expander} <= allowed
    assert all(not e.proto.expanded for e in at.expander if e.label in ("Sources", "How this was calculated"))


def test_two_panels_with_different_prefixes_do_not_clash(panel):
    at = panel("GT001", "GT", prefixes=("page", "float"))                     # a duplicate key raises in Streamlit
    assert not at.exception and not at.error
    keys = [w.key for w in list(at.button) + list(at.text_input)]
    assert len(keys) == len(set(keys))
    assert all(k.startswith(("page_", "float_")) for k in keys)
    assert {k.split("_")[0] for k in keys} == {"page", "float"}
    at.button(key="float_generate").click().run()                              # one panel acts, the other keeps its state
    assert not at.exception and not at.error


def test_the_same_prefix_twice_is_a_duplicate_key(panel):
    assert panel("GT001", "GT", prefixes=("asst", "asst")).exception


@pytest.mark.parametrize("persona,role", [("GT001", "GT"), ("CH001", "CH"), ("DS005", "DSR")])
def test_chips_render_for_the_role(panel, persona, role):
    at = panel(persona, role)
    assert [b.label for b in at.button if b.key.startswith("asst_sug_top_")] == suggestions(role, 5)


def test_a_chip_asks_the_question_with_one_click(panel, monkeypatch):
    monkeypatch.setattr(llm, "complete", never)                               # a fixed-rule intent needs no model
    at = panel("GT001", "GT")
    first = next(b for b in at.button if b.key.startswith("asst_sug_top_"))
    first.click().run()
    assert not at.exception and not at.error
    assert at.text_input[0].value == first.label
    assert at.session_state["asst_answer_GT001"]["answer"]


def test_an_empty_question_gives_a_clean_message(panel):
    at = panel("GT001", "GT")
    at.button(key="asst_ask").click().run()
    assert [e.value for e in at.error] == ["Type a question first"]


# ---- chat_only=True: the floating panel -------------------------------------------------------------------------
CHAT_SCRIPT = SCRIPT.replace("key_prefix=prefix)", "key_prefix=prefix, chat_only=True)")


@pytest.fixture
def chat(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", never)                     # fixed-rule questions need no model

    def run(persona, role):
        at = AppTest.from_string(CHAT_SCRIPT, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = persona, role
        at.session_state["prefixes"] = ["asst"]
        return at.run()
    return run


def say(at, text):
    at.chat_input(key="asst_chat_input").set_value(text).run()
    assert not at.exception
    return at


def turns(at):
    """(speaker, first text) of every chat message, top to bottom."""
    return [(m.name, m.markdown[0].value if m.markdown else "") for m in at.chat_message]


@pytest.mark.parametrize("persona,role", [("GT001", "GT"), ("CH001", "CH"), ("DS005", "DSR")])
def test_chat_only_shows_no_summary_and_no_suggestion_chips(chat, persona, role):
    at = chat(persona, role)
    assert not at.exception and not at.error
    assert len(at.chat_input) == 1 and not at.chat_message
    assert not at.button and not at.text_input                      # no chips, no Generate / Refresh, no Ask box
    assert not at.subheader and not at.info and not at.tabs and not bullets(at)


def test_chat_only_ignores_a_saved_summary(panel, chat, monkeypatch):
    monkeypatch.setattr(llm, "complete", team_llm)
    page = panel("GT001", "GT")
    page.button(key="asst_generate").click().run()
    monkeypatch.setattr(llm, "complete", never)
    at = chat("GT001", "GT")
    assert not at.exception and not at.button and not at.subheader and not bullets(at)
    assert not [e for e in at.expander if e.label == "Numbers used"]


def test_chat_keeps_the_conversation_in_order_newest_at_the_bottom(chat):
    first, second = suggestions("GT", 5)[:2]
    at = say(chat("GT001", "GT"), first)
    say(at, second)
    assert [t for t in turns(at) if t[0] == "user"] == [("user", first), ("user", second)]
    assert [name for name, _ in turns(at)] == ["user", "assistant", "user", "assistant"]
    assert [t["question"] for t in at.session_state["asst_chat_GT001"]] == [first, second]
    assert not at.button                                            # an answer brings no suggestion chips either
    assert all(not e.proto.expanded for e in at.expander if e.label == "Sources")
    at.run()                                                        # an unrelated rerun keeps it on screen
    assert len(at.chat_message) == 4


def test_the_same_question_twice_is_two_turns(chat):
    question = suggestions("GT", 5)[0]
    at = say(say(chat("GT001", "GT"), question), question)
    assert len(at.chat_message) == 4


def drawn(at):
    """Everything drawn with st.html, as one string."""
    return "".join(h.proto.body for h in at.get("html"))


def test_chat_answers_are_plain_and_the_default_keeps_colours_and_the_legend(chat, panel):
    question = suggestions("GT", 5)[0]
    at = say(chat("GT001", "GT"), question)
    assert ui.LEGEND not in drawn(at) and '<span class="fig"' not in drawn(at) and '<span class="dot"' not in drawn(at)
    assert [e.label for e in at.expander] == ["Sources"] and not at.expander[0].proto.expanded
    assert "How this was calculated" in "".join(h.proto.body for h in at.expander[0].get("html"))

    page = panel("GT001", "GT")
    next(b for b in page.button if b.label == question).click().run()
    assert ui.LEGEND in drawn(page) and '<span class="fig"' in drawn(page) and '<span class="dot"' in drawn(page)
    assert "How this was calculated" in [e.label for e in page.expander]


def test_the_default_still_shows_summary_and_chips_and_no_chat(panel):
    at = panel("GT001", "GT")
    assert not at.chat_input and not at.chat_message
    assert [s.value for s in at.subheader] == ["Executive summary", "Ask a question"]
    assert [b.label for b in at.button if b.key.startswith("asst_sug_top_")] == suggestions("GT", 5)
    assert len(at.text_input) == 1 and [b.label for b in at.button if b.key == "asst_ask"] == ["Ask"]


# ---- pages/7_Admin.py: the job result is a plain if / else -----------------------------------------------------
@pytest.fixture
def admin(fresh_db, monkeypatch):
    stub = types.ModuleType("core.auth")
    stub.require_login = lambda roles=None: None
    monkeypatch.setitem(sys.modules, "core.auth", stub)

    def run(result):
        at = AppTest.from_file(str(ROOT / "pages" / "7_Admin.py"), default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = "GT001", "GT"
        at.session_state["admin_result"] = result
        return at.run()
    return run


def test_admin_shows_an_error_or_a_success_not_a_dump(admin):
    bad = admin({"title": "Run 07:30 job", "error": "boom"})
    assert not bad.exception and [e.value for e in bad.error] == ["boom"] and not bad.success
    ok = admin({"title": "Run 07:30 job", "data": {"x": 1}})
    assert not ok.exception and [s.value for s in ok.success] == ["Run 07:30 job done"] and not ok.error
