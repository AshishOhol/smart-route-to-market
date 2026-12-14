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
ROLE = {"GT001": "GT", "CH001": "CH", "CH002": "CH", "RS003": "RSM"}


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
    heads = kpi.kpi_by_report("GT001")                  # Score tab, first level: GT001's direct reports
    assert list(frames["score"]["score"]) == [r["score_pct"] for r in heads] and set(frames["score"]["code"]) == {"CH001", "CH002"}
    assert frames["score"].attrs["target"] == heads[0]["score_target_pct"] == pytest.approx(0.66)
    days = [r for r in kpi.attendance_today("GT001") if r["role"] == "DSR"]
    assert frames["attendance"][["absent", "leave", "late"]].values.tolist() == [
        [r["absent_days"], r["leave_days"], r["late_days"]] for r in days]
    sales = kpi.sales_by_person("GT001", "dsr")
    assert list(frames["sales"]["achievement"]) == [float(r["achievement_pct"]) for r in sales]
    assert "DS006" in " ".join(frames["attendance"]["name"])


def test_a_manager_sees_only_their_own_dsrs(fresh_db):
    frames = charts.summary_frames("RS003")
    assert set(frames["score"]["code"]) == {"AS003"}           # Score: RS003's direct report only
    assert {n.split("(")[1][:-1] for n in frames["sales"]["name"]} == {"DS005", "DS006"}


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
    assert '"t": 0.66' in spec and "63.1%" in spec and "100.0%" in spec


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
    next(b for b in at.button if b.key == "page_generate").click().run()
    assert not at.exception and not at.error
    assert [m.value for m in at.markdown if m.value.startswith("- ")] or 'class="ai-text">•' in " ".join(
        h.proto.body for h in at.get("html"))                       # plain bullets, or bullets with their sources
    assert charts_on(at) == expected_charts("GT001")


def test_charts_also_work_when_the_summary_is_the_fallback_template(page, monkeypatch):
    monkeypatch.setattr(llm, "complete", down)
    at = page("GT001")
    next(b for b in at.button if b.key == "page_generate").click().run()
    assert not at.exception
    assert any("Auto-generated from data" in w.value for w in at.warning)
    assert charts_on(at) == expected_charts("GT001")


def test_no_ai_call_is_made_to_draw_the_charts(page, monkeypatch):
    def never(prompt, system=None):
        raise AssertionError("the charts must not call the LLM")
    monkeypatch.setattr(llm, "complete", never)
    assert not page("GT001").exception


# ---------------------------------------------------------------- Score tab: hierarchy drill-down
def codes_shown(at) -> set:
    """Person codes in the Score-tab bars on screen (read from the charts' Arrow datasets)."""
    import pyarrow as pa
    codes = set()
    for chart in at.get("vega_lite_chart"):
        for named in chart.proto.datasets:
            table = pa.ipc.open_stream(named.data.data).read_all()
            if "code" in table.column_names:
                codes |= set(table.column("code").to_pylist())
    return codes


@pytest.mark.parametrize("viewer,person,expected", [
    ("GT001", None, {"CH001", "CH002"}), ("GT001", "CH002", {"RS003", "RS004"}),
    ("CH002", None, {"RS003", "RS004"}), ("CH002", "RS003", {"AS003"}), ("GT001", "TS003", {"DS005", "DS006"}),
    ("GT001", "DS005", set())])
def test_each_level_is_the_direct_reports_from_the_engine(fresh_db, viewer, person, expected):
    level, rows = charts.score_level(viewer, person), kpi.kpi_children(viewer, person)
    assert set(level["code"]) == expected
    assert list(level["score"]) == [r["score_pct"] for r in rows]          # scores straight from the engine, same order
    assert list(level["has_team"]) == [r["has_children"] for r in rows]
    assert level.attrs["path"] == ([p["persona_code"] for p in rows[0]["path"]] if rows else [])


def test_the_breadcrumb_comes_from_the_engine_path(fresh_db):
    assert charts.score_level("GT001", "CH002").attrs["path"] == ["GT001", "CH002"]
    assert charts.score_level("CH002", "RS003").attrs["path"] == ["CH002", "RS003"]


@pytest.mark.parametrize("viewer,person,error", [("CH002", "RS001", "NotAllowed"), ("GT001", "ZZ999", "NotFound")])
def test_a_person_outside_the_team_cannot_be_drilled_into(fresh_db, viewer, person, error):
    from engine import errors
    with pytest.raises(getattr(errors, error)):
        charts.score_level(viewer, person)


@pytest.mark.parametrize("bad", ["RS001", "ZZ999"])
def test_the_page_survives_a_drill_outside_the_team(page, bad):
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.session_state["persona_code"], at.session_state["role"] = "CH002", "CH"
    at.session_state["ai_drill_CH002"] = [bad]
    at.run()
    assert not at.exception
    assert any("Showing your direct reports again" in e.value for e in at.error)
    assert codes_shown(at) & {"RS001", "RS003", "RS004"} == {"RS003", "RS004"}


def crumbs(at) -> str:
    """The breadcrumb as text: crumb buttons plus the current level (bold)."""
    parts = [b.label for b in at.button if b.key.startswith("drill_crumb")]
    current = [m.value.strip("*") for m in at.markdown if m.value.startswith("**") and m.value.endswith("**")]
    return " ".join(parts + current[:1])


def open_team(at, code: str):
    """Click Open team for one person."""
    return next(b for b in at.button if b.key.startswith("drill_open") and b.key.endswith("_" + code)).click().run()


def open_buttons(at) -> set:
    return {b.key.rsplit("_", 1)[1] for b in at.button if b.key.startswith("drill_open")}


@pytest.mark.parametrize("viewer,first", [("GT001", {"CH001", "CH002"}), ("CH001", {"RS001", "RS002"}),
                                          ("CH002", {"RS003", "RS004"})])
def test_the_default_view_is_the_first_level(page, viewer, first):
    at = page(viewer)
    assert not at.exception and not at.error
    assert codes_shown(at) & {"CH001", "CH002", "RS001", "RS002", "RS003", "RS004"} == first
    assert crumbs(at) == viewer and not [b for b in at.button if b.key.startswith("drill_back")]
    assert open_buttons(at) == first                                   # everyone at this level has a team


def test_the_chart_is_display_only(page):
    at = page("GT001")
    assert not at.selectbox and all(not c.proto.selection_mode for c in at.get("vega_lite_chart"))


def test_the_list_writes_name_role_score_and_target_status_worst_first(page):
    at = page("GT001")
    rows = charts.score_level("GT001")
    texts = [m.value for m in at.markdown]
    for r in rows.itertuples():
        assert r.name in texts and r.label in texts and r.status in texts
    assert list(rows["code"]) == ["CH002", "CH001"]                    # worst score first, as the engine orders it
    assert set(rows["status"]) == {"On target", "Below target"}


def test_drill_down_breadcrumb_buttons_and_back(page):
    at = open_team(page("GT001"), "CH002")
    assert not at.exception and codes_shown(at) & {"RS003", "RS004", "CH001"} == {"RS003", "RS004"}
    assert crumbs(at) == "GT001 > CH002"
    at = open_team(at, "RS003")
    assert crumbs(at) == "GT001 > CH002 > RS003" and "AS003" in codes_shown(at)
    next(b for b in at.button if b.key.startswith("drill_back")).click().run()
    assert crumbs(at) == "GT001 > CH002"
    at = open_team(at, "RS004")
    next(b for b in at.button if b.key.startswith("drill_crumb") and b.label == "GT001").click().run()   # jump to the top
    assert crumbs(at) == "GT001" and not [b for b in at.button if b.key.startswith("drill_back")]


def test_a_dsr_row_has_no_open_team_button(page):
    at = open_team(open_team(page("RS003"), "AS003"), "TS003")
    assert not at.exception and {"DS005", "DS006"} <= codes_shown(at)
    assert open_buttons(at) == set() and crumbs(at) == "RS003 > AS003 > TS003"
