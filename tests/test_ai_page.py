"""pages/6_AI.py is visible only to GT, CH and RSM (PROJECT_BRIEF section 5). core.auth is Lane B's, so a stub is used."""
import re
import sys
import types
from html import unescape
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "6_AI.py")


def team_llm(prompt, system=None):
    """Action lines only: no digit, no code, no name."""
    return "- Coach the lowest scoring DSRs first.\n- Clear the plans that wait for approval today."


@pytest.fixture
def page(fresh_db, monkeypatch):
    stub = types.ModuleType("core.auth")
    stub.require_login = lambda roles=None: st.stop() if st.session_state.get("persona_code") is None else None
    monkeypatch.setitem(sys.modules, "core.auth", stub)
    monkeypatch.setattr(llm, "complete", team_llm)

    def run(persona, role):
        at = AppTest.from_file(PAGE, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = persona, role
        return at.run()
    return run


def summary_lines(at) -> list:
    """Summary bullets as '- text': markdown bullets (no sources) or the source-panel bullets (dots and notes removed)."""
    lines = [m.value for m in at.markdown if m.value.startswith("- ")]
    for h in at.get("html"):
        for body in re.findall(r'<div class="ai-text">• (.*?)</div>', h.proto.body):
            body = re.sub(r'<span class="(?:dot|note)"[^>]*>.*?</span>', "", body)
            lines.append("- " + unescape(re.sub(r"<[^>]+>", "", body)).replace(" (not verified)", "").strip())
    return lines


def page_text(at) -> str:
    """All markdown and HTML text on the page, tags removed."""
    return " ".join([m.value for m in at.markdown] + [unescape(re.sub(r"<[^>]+>", "", h.proto.body)) for h in at.get("html")])


def bullets(at):
    return summary_lines(at)


@pytest.mark.parametrize("persona,role", [("GT001", "GT"), ("CH001", "CH"), ("RS003", "RSM")])
def test_leaders_above_asm_see_the_page_without_waiting_for_the_ai(page, monkeypatch, persona, role):
    def never(prompt, system=None):
        raise AssertionError("the page must not call the LLM on load")
    monkeypatch.setattr(llm, "complete", never)
    at = page(persona, role)
    assert not at.exception and not at.error
    assert [t.value for t in at.text_input] and not bullets(at)                  # the question box is there, no summary yet
    assert [b.label for b in at.button if b.key == "page_generate"] == ["Generate summary"]
    assert len([b for b in at.button if b.key.startswith("page_sug_top_")]) == 5       # suggested questions per role


def test_generate_button_writes_the_summary_then_it_is_saved(page, monkeypatch):
    at = page("GT001", "GT")
    at.button(key="page_generate").click().run()
    assert not at.exception and not at.error
    lines = bullets(at)
    assert len(lines) == 5 + 2 and lines[0].startswith("- Team score 81.5% of days at target")
    monkeypatch.setattr(llm, "complete", lambda p, s=None: (_ for _ in ()).throw(AssertionError("saved: no LLM call")))
    again = page("GT001", "GT")                                                   # a new session reads the saved summary
    assert len(bullets(again)) == 7 and [b.label for b in again.button if b.key == "page_generate"] == ["Refresh summary"]


def test_a_suggested_question_is_asked_with_one_click(page):
    at = page("GT001", "GT")
    first = next(b for b in at.button if b.key.startswith("page_sug_top_"))
    first.click().run()
    assert not at.exception and not at.error
    assert at.text_input[0].value == first.label
    assert "Score" in page_text(at) or "score" in page_text(at)


@pytest.mark.parametrize("persona,role", [("AS003", "ASM"), ("TS003", "TSE"), ("DS005", "DSR")])
def test_asm_tse_and_dsr_are_blocked(page, persona, role):
    at = page(persona, role)
    assert not at.exception
    assert [e.value for e in at.error] == ["The AI page is for the Head of GT, Cluster Heads and RSMs."]
    assert not at.text_input and not bullets(at)


def test_fallback_summary_is_labelled_and_still_shows_the_numbers_table(page, monkeypatch):
    from engine.errors import AIError

    def down(prompt, system=None):
        raise AIError("AI quota reached, try again in a minute.")
    monkeypatch.setattr(llm, "complete", down)
    at = page("GT001", "GT")
    at.button(key="page_generate").click().run()
    assert not at.exception and not at.error
    assert [w.value for w in at.warning] == ["Auto-generated from data, AI summary unavailable."]
    assert len(bullets(at)) >= 3
    assert len(at.dataframe) == 1 and "DS008" in at.dataframe[0].value["DSR"].tolist()     # numbers table visible


def test_refresh_leaves_one_summary_and_one_refresh_button(page):
    """Regression (duplicate summary after Refresh). AppTest checks the element tree only, not the browser."""
    at = page("GT001", "GT")
    at.button(key="page_generate").click().run()                         # first write
    again = page("GT001", "GT")                                         # new session: saved summary shown
    assert [c.value for c in again.caption if c.value.startswith("Generated")][0].endswith("(saved)")
    again.button(key="page_generate").click().run()                       # Refresh
    assert not again.exception and not again.error
    assert len(bullets(again)) == 7                                     # one summary: 5 facts + 2 actions
    assert len([c for c in again.caption if c.value.startswith("Generated")]) == 1
    assert not any(c.value.endswith("(saved)") for c in again.caption)  # shown text is the fresh one
    assert [b.label for b in again.button if b.key == "page_generate"] == ["Refresh summary"]
    assert len([b for b in again.button if "Refresh summary" in b.label]) == 1
    assert not [b for b in again.button if b.key == "ai_generate_again"]
