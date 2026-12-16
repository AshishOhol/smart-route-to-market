"""The executive summary on the Head of GT and Cluster Head dashboards (core/exec_blocks.py, draw_summary_block).

The summary moved here from the AI tab. Drawing only reads the saved copy; the model runs only after a click on the button.
The model is always stubbed and counted; every test runs on a private copy of the database (fresh_db).
"""
import re
from html import unescape
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm, summary
from core import auth, db, exec_blocks
from engine.errors import AIError, NotAllowed, NotFound
from tests.test_ai_page import summary_lines

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Demo@123"
ACTION = "Coach the lowest scoring DSRs first."
KEY = "exec_sum_generate"


class Model:
    """A stand-in for llm.complete that counts its calls: action lines only (no digit, no code, no name)."""

    def __init__(self):
        self.calls = 0

    def __call__(self, prompt, system=None):
        self.calls += 1
        return f"- {ACTION}\n- Clear the plans that wait for approval today."


@pytest.fixture
def model(fresh_db, monkeypatch):
    seen = Model()
    monkeypatch.setattr(llm, "complete", seen)
    monkeypatch.setattr(llm, "provider_name", lambda: "stub")
    return seen


def dashboard(login_name: str) -> AppTest:
    """Run the dashboard page for a user (through app.py's login state)."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


def rows(persona: str) -> int:
    """How many AI_SUMMARY rows the person has."""
    return len(db.query("SELECT summary_id FROM APP.AI_SUMMARY WHERE persona_code = ?", [persona]))


def headings(app: AppTest) -> list:
    return [s.value for s in app.subheader]


def generate_button(app: AppTest) -> list:
    """Labels of the summary button (none, or one)."""
    return [b.label for b in app.button if b.key == KEY]


def page_text(app: AppTest) -> str:
    """All markdown and st.html text on the page, tags removed."""
    return " ".join([m.value for m in app.markdown] + [unescape(re.sub(r"<[^>]+>", " ", h.proto.body)) for h in app.get("html")])


# ---- who sees it --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,shown", [("gt001", True), ("ch002", True), ("rs003", False), ("as003", False),
                                              ("ts003", False), ("ds005", False)])
def test_the_summary_block_shows_for_gt_and_ch_only(model, login_name, shown):
    app = dashboard(login_name)
    assert not app.exception and not app.error
    assert ("Executive summary" in headings(app)) is shown
    assert generate_button(app) == (["Generate summary"] if shown else [])
    assert (exec_blocks.NO_SUMMARY in [i.value for i in app.info]) is shown
    assert not [b for b in app.button if "summary" in b.label.lower()] or shown
    assert model.calls == 0 and rows(app.session_state["user"]["persona_code"]) == 0
    if shown:                                            # between the impact figures and the "Root causes" subheader
        heads = headings(app)
        assert heads.index("Executive summary") + 1 == heads.index("Root causes")


# ---- drawing never calls the model --------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name", ["gt001", "ch002"])
def test_drawing_and_redrawing_make_no_model_call(model, login_name):
    app = dashboard(login_name)
    app.run()                                            # what the 30-second refresh does
    app.run()
    assert not app.exception and not app.error
    assert model.calls == 0 and rows(app.session_state["user"]["persona_code"]) == 0
    assert generate_button(app) == ["Generate summary"]


def test_the_empty_state_is_the_old_text_and_one_generate_button(model):
    app = dashboard("gt001")
    assert "No summary has been written for today yet. Click the button to write one." in [i.value for i in app.info]
    assert exec_blocks.NO_SUMMARY == "No summary has been written for today yet. Click the button to write one."
    assert generate_button(app) == ["Generate summary"]
    assert not summary_lines(app) and "Numbers used" not in [e.label for e in app.expander]


# ---- a click writes exactly one row -------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name", ["gt001", "ch002"])
def test_a_click_writes_exactly_one_row_and_shows_it(model, login_name):
    persona = login_name.upper()
    app = dashboard(login_name)
    app.button(key=KEY).click().run()
    assert not app.exception and not app.error
    assert rows(persona) == 1 and model.calls >= 1
    assert any(ACTION in line for line in summary_lines(app))
    assert any(c.value.startswith("Generated") for c in app.caption)
    assert generate_button(app) == ["Refresh summary"] and exec_blocks.NO_SUMMARY not in [i.value for i in app.info]
    asked = model.calls
    app.run()                                            # a refresh tick: the saved summary, no new call
    assert not app.exception and rows(persona) == 1 and model.calls == asked
    assert any(ACTION in line for line in summary_lines(app))
    assert [c.value for c in app.caption if c.value.startswith("Generated")][0].endswith("(saved)")
    assert generate_button(app) == ["Refresh summary"]
    assert "Numbers used" in [e.label for e in app.expander]


def test_refresh_calls_the_model_again_and_still_leaves_one_row(model):
    app = dashboard("gt001")
    app.button(key=KEY).click().run()
    first = model.calls
    app.button(key=KEY).click().run()
    assert not app.exception and not app.error
    assert model.calls > first and rows("GT001") == 1 and generate_button(app) == ["Refresh summary"]


def test_no_button_label_on_the_dashboard_has_ai_in_it(model):
    app = dashboard("gt001")
    assert not [b for b in app.button if "AI" in b.label]
    app.button(key=KEY).click().run()
    assert not [b for b in app.button if "AI" in b.label]


# ---- the 30-second refresh cannot lose a click --------------------------------------------------------------------
def test_a_refresh_tick_before_the_model_call_leaves_the_click_pending_and_the_next_run_writes_it(model, monkeypatch):
    app = dashboard("gt001")

    def tick(*args, **kwargs):
        raise RuntimeError("the refresh tick stopped this run")

    with monkeypatch.context() as patched:               # the run stops at the spinner, before the model is called
        patched.setattr(st, "spinner", tick)
        app.button(key=KEY).click().run()
    assert app.exception and model.calls == 0 and rows("GT001") == 0
    assert app.session_state["exec_sum_run_GT001"] == {"refresh": False}          # the click is still waiting
    app.run()                                            # the tick's own run finishes the job
    assert not app.exception and not app.error
    assert model.calls >= 1 and rows("GT001") == 1 and "exec_sum_run_GT001" not in app.session_state
    assert any(ACTION in line for line in summary_lines(app))
    asked = model.calls
    app.run()
    assert model.calls == asked and rows("GT001") == 1


def test_a_refresh_tick_after_the_model_call_finds_the_summary_saved(model, monkeypatch):
    app = dashboard("gt001")

    class StopsAfterTheCall:
        """A spinner whose exit is where the refresh tick stops the run."""

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            raise RuntimeError("the refresh tick stopped this run")

    with monkeypatch.context() as patched:
        patched.setattr(st, "spinner", lambda *args, **kwargs: StopsAfterTheCall())
        app.button(key=KEY).click().run()
    assert app.exception
    asked = model.calls
    assert asked >= 1 and rows("GT001") == 1 and "exec_sum_run_GT001" not in app.session_state     # saved, click forgotten
    app.run()
    assert not app.exception and not app.error
    assert model.calls == asked and rows("GT001") == 1                           # nothing is written twice
    assert any(ACTION in line for line in summary_lines(app)) and generate_button(app) == ["Refresh summary"]


# ---- errors -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("error", [NotFound("Unknown person GT001"), NotAllowed("The executive summary is for leaders only")])
def test_not_found_and_not_allowed_give_one_grey_line_and_the_rest_still_draws(model, monkeypatch, error):
    def refuse(viewer):
        raise error
    monkeypatch.setattr(summary, "ai_summary_cached", refuse)
    app = dashboard("gt001")
    assert not app.exception and not app.error
    assert exec_blocks.SUMMARY_UNAVAILABLE in [c.value for c in app.caption]
    assert generate_button(app) == [] and exec_blocks.NO_SUMMARY not in [i.value for i in app.info]
    assert "Executive summary" in headings(app) and "Root causes" in headings(app)        # the other blocks still draw
    assert model.calls == 0


@pytest.mark.parametrize("error,shown", [(AIError("The summary numbers did not pass the checks: x"),
                                          "The summary numbers did not pass the checks: x"),
                                         (RuntimeError("the database is busy"), exec_blocks.SUMMARY_FAILED)])
def test_a_failed_write_shows_a_message_once_and_is_not_retried_by_the_refresh(model, monkeypatch, error, shown):
    calls = []

    def fails(viewer, refresh=False):
        calls.append(refresh)
        raise error
    monkeypatch.setattr(summary, "ai_summary", fails)
    app = dashboard("gt001")
    app.button(key=KEY).click().run()
    assert not app.exception and [e.value for e in app.error] == [shown]
    assert calls == [False] and "exec_sum_run_GT001" not in app.session_state
    assert generate_button(app) == ["Generate summary"] and "Root causes" in headings(app)
    app.run()                                            # a refresh tick: no new call, the message stays until the next click
    assert not app.exception and calls == [False] and [e.value for e in app.error] == [shown]
    app.button(key=KEY).click().run()
    assert calls == [False, False]


# ---- the old tab and its code are not involved --------------------------------------------------------------------
def test_the_summary_block_is_drawn_by_the_dashboard_and_not_by_the_ai_page_file():
    source = (ROOT / "core" / "exec_blocks.py").read_text(encoding="utf-8")
    assert "assistant_panel.draw_summary" in source and "summary.ai_summary_cached" in source
    assert exec_blocks.ROLES == ("GT", "CH")
