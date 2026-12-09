"""B-A11 item 3: key numbers as charts under the AI summary (core/charts.py + the summary section of pages/6_AI.py)."""
import json
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from core import charts
from engine import escalation, kpi
from engine.errors import AIError

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "6_AI.py")
ROLE = {"GT001": "GT", "CH002": "CH", "RS003": "RSM"}


def team_llm(prompt, system=None):
    """Action lines only: no digit, no code, no name."""
    return "- Coach the lowest scoring DSRs first.\n- Clear the plans that wait for approval today."


def down(prompt, system=None):
    raise AIError("LLM is down in this test")


@pytest.fixture
def page(fresh_db, monkeypatch):
    stub = types.ModuleType("core.auth")        # the AI page's own tests stub login the same way
    stub.require_login = lambda roles=None: st.stop() if st.session_state.get("persona_code") is None else None
    monkeypatch.setitem(sys.modules, "core.auth", stub)
    monkeypatch.setattr(llm, "complete", team_llm)

    def run(persona):
        at = AppTest.from_file(PAGE, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = persona, ROLE[persona]
        return at.run()
    return run


def charts_on(at) -> int:
    return len(at.get("arrow_vega_lite_chart")) + len(at.get("vega_lite_chart"))


def expected_charts(viewer: str) -> int:
    return sum(not f.empty for f in charts.summary_frames(viewer).values())


# ---------------------------------------------------------------- the numbers equal engine/kpi.py
def test_frames_equal_the_engine_numbers_for_gt001(fresh_db):
    frames = charts.summary_frames("GT001")
    dsrs = kpi.kpi_people("GT001", "DSR")
    assert list(frames["score"]["score"]) == [r["score_pct"] for r in dsrs] and len(dsrs) == 8
    assert frames["score"].attrs["target"] == dsrs[0]["score_target_pct"] == pytest.approx(0.66)
    days = [r for r in kpi.attendance_today("GT001") if r["role"] == "DSR"]
    assert frames["attendance"][["absent", "leave", "late"]].values.tolist() == [
        [r["absent_days"], r["leave_days"], r["late_days"]] for r in days]
    sales = kpi.sales_by_person("GT001", "dsr")
    assert list(frames["sales"]["achievement"]) == [float(r["achievement_pct"]) for r in sales]
    assert "DS006" in " ".join(frames["attendance"]["name"])


def test_a_manager_sees_only_their_own_dsrs(fresh_db):
    frames = charts.summary_frames("RS003")
    codes = {n.split("(")[1][:-1] for n in frames["score"]["name"]}
    assert codes == {"DS005", "DS006"} == {n.split("(")[1][:-1] for n in frames["sales"]["name"]}


def test_a_missing_score_is_written_not_drawn_as_a_number(fresh_db):
    frames = charts.summary_frames("GT001")
    assert not frames["score"]["label"].str.contains("nan|None").any()


def test_escalations_chart_lists_holders_with_escalations_only(fresh_db):
    before = charts.summary_frames("GT001")["escalations"]
    escalation.raise_escalation("R5", "Visit", "V-TEST", "DS005", "DS005", "TS003", 1, "A test escalation", channel="Notification")
    after = charts.summary_frames("GT001")["escalations"]
    row = after[after["persona_code"] == "TS003"].iloc[0]
    assert row["received_open"] >= 1 and len(after) == len(before) + (0 if "TS003" in set(before.get("persona_code", [])) else 1)


# ---------------------------------------------------------------- the chart specs print the values
def test_attendance_bars_write_the_counts(fresh_db):
    frame = charts.summary_frames("GT001")["attendance"]
    spec = json.dumps(charts.attendance_bars(frame).to_dict())
    for _, r in frame.iterrows():
        assert f"{r['absent']} absent \\u00b7 {r['leave']} leave \\u00b7 {r['late']} late" in spec
    assert "Present" in spec and "Absent" in spec and "Leave" in spec


def test_sales_bars_write_invoiced_of_target_and_mark_the_whole_month_target(fresh_db):
    frame = charts.summary_frames("GT001")["sales"]
    spec = json.dumps(charts.sales_bars(frame).to_dict())
    assert "37.8% \\u00b7 597,544 of 1,579,300" in spec and '"t": 1.0' in spec


def test_score_bars_use_the_target_from_the_data(fresh_db):
    frame = charts.summary_frames("GT001")["score"]
    spec = json.dumps(charts.score_bars(frame, frame.attrs["target"]).to_dict())
    assert '"t": 0.66' in spec and "16.7%" in spec


# ---------------------------------------------------------------- the page
@pytest.mark.parametrize("persona", ["GT001", "CH002", "RS003"])
def test_charts_show_before_any_summary_is_written(page, persona):
    at = page(persona)
    assert not at.exception and not at.error
    assert any("No summary has been written" in i.value for i in at.info)
    assert charts_on(at) == expected_charts(persona) >= 3
    assert any("live numbers" in c.value and "may be older" in c.value for c in at.caption)


def test_charts_stay_under_an_ai_summary(page):
    at = page("GT001")
    next(b for b in at.button if b.key == "ai_generate").click().run()
    assert not at.exception and not at.error
    assert [m.value for m in at.markdown if m.value.startswith("- ")]
    assert charts_on(at) == expected_charts("GT001")


def test_charts_also_work_when_the_summary_is_the_fallback_template(page, monkeypatch):
    monkeypatch.setattr(llm, "complete", down)
    at = page("GT001")
    next(b for b in at.button if b.key == "ai_generate").click().run()
    assert not at.exception
    assert any("Auto-generated from data" in w.value for w in at.warning)
    assert charts_on(at) == expected_charts("GT001")


def test_no_ai_call_is_made_to_draw_the_charts(page, monkeypatch):
    def never(prompt, system=None):
        raise AssertionError("the charts must not call the LLM")
    monkeypatch.setattr(llm, "complete", never)
    assert not page("GT001").exception
