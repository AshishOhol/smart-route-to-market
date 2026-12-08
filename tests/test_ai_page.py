"""pages/6_AI.py is visible only to GT, CH and RSM (PROJECT_BRIEF section 5). core.auth is Lane B's, so a stub is used."""
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from tests.test_ai import numbers_from

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "6_AI.py")


def team_llm(prompt, system=None):
    """Three bullets that only use numbers of the viewer's own team."""
    t = numbers_from(prompt)["team"]
    return (f"- The team met the target on {t['dsr_target_days_pct']}% of working days.\n"
            f"- There were {t['invalid_visits']} invalid visits out of {t['visits']}.\n"
            f"- Coach the DSRs with the lowest target days first.")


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


@pytest.mark.parametrize("persona,role", [("GT001", "GT"), ("CH001", "CH"), ("RS003", "RSM")])
def test_leaders_above_asm_see_the_page(page, persona, role):
    at = page(persona, role)
    assert not at.exception and not at.error
    assert sum(1 for m in at.markdown if m.value.startswith("- ")) == 3 and [t.value for t in at.text_input]


@pytest.mark.parametrize("persona,role", [("AS003", "ASM"), ("TS003", "TSE"), ("DS005", "DSR")])
def test_asm_tse_and_dsr_are_blocked(page, persona, role):
    at = page(persona, role)
    assert not at.exception
    assert [e.value for e in at.error] == ["The AI page is for the Head of GT, Cluster Heads and RSMs."]
    assert not at.text_input and not any(m.value.startswith("- ") for m in at.markdown)


def test_fallback_summary_is_labelled_and_still_shows_the_numbers_table(page, monkeypatch):
    from engine.errors import AIError

    def down(prompt, system=None):
        raise AIError("AI quota reached, try again in a minute.")
    monkeypatch.setattr(llm, "complete", down)
    at = page("GT001", "GT")
    assert not at.exception and not at.error
    assert [w.value for w in at.warning] == ["Auto-generated from data, AI summary unavailable."]
    assert sum(1 for m in at.markdown if m.value.startswith("- ")) >= 3
    assert len(at.dataframe) == 1 and "DS008" in at.dataframe[0].value["DSR"].tolist()     # numbers table visible
