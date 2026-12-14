"""ai/assistant_panel.py: the reusable summary + question body. No Ollama: the model is mocked or never called."""
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from ai.intents import suggestions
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
