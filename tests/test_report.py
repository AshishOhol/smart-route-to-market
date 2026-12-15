"""engine/report.py: executive_report (CONTRACT 3.15) on the throw-away CSV-built test_db (never data/srtm.duckdb).

as_of '2026-12-10' is the demo date (1-9 Dec 2026 completed). The report must equal the existing functions' output.
"""
import json
import re
from pathlib import Path

import pytest

from engine import actions, clock, executive
from engine._util import fetch
from engine import report as rp
from engine.errors import BadInput, NotAllowed, NotFound

AS_OF = "2026-12-10"
KEYS = ["title", "viewer", "as_of", "period_start", "period_end", "impact_figures", "cards", "top_actions",
        "method_and_assumptions", "demo_note"]
SAMPLE = Path(__file__).resolve().parent.parent / "docs" / "samples" / "report_GT001.json"


def plain(x):
    """JSON round trip, so dates compare as the sample file holds them."""
    return json.loads(json.dumps(x, default=str))


def first_of(role):
    return fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE role = ? ORDER BY persona_code", [role])[0]["persona_code"]


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_report_equals_the_existing_functions(test_db, viewer):
    out = rp.executive_report(viewer, AS_OF)
    assert list(out) == KEYS
    assert out["viewer"] == executive.viewer_row(viewer)
    assert out["as_of"] == AS_OF
    assert [{k: v for k, v in f.items() if k != "title"} for f in out["impact_figures"]] == executive.impact_figures(viewer, AS_OF)
    assert out["cards"] == executive.cards(viewer, AS_OF)
    assert out["top_actions"] == actions.top_actions(viewer, AS_OF)
    assert out["method_and_assumptions"] == executive.method_and_assumptions(viewer)
    assert len(out["impact_figures"]) == 6 and len(out["cards"]) == 5
    assert len(out["top_actions"]) <= int(executive.value_of("TOP_ACTIONS_N"))
    assert out["period_start"] == "2026-12-01" and out["period_end"] == "2026-12-09"


def test_none_is_the_demo_date(test_db):
    assert rp.executive_report("GT001") == rp.executive_report("GT001", AS_OF)
    assert clock.today() == AS_OF


@pytest.mark.parametrize("role", ["RSM", "ASM", "TSE", "DSR"])
def test_other_roles_are_not_allowed(test_db, role):
    with pytest.raises(NotAllowed):
        rp.executive_report(first_of(role), AS_OF)


def test_unknown_viewer_is_not_found(test_db):
    with pytest.raises(NotFound):
        rp.executive_report("XX999", AS_OF)


def test_a_cluster_head_sees_only_their_cluster(test_db):
    ch, gt = rp.executive_report("CH002", AS_OF), rp.executive_report("GT001", AS_OF)
    in_scope = {p["persona_code"] for p in executive.scope_people("CH002")}
    assert {a["owner_code"] for a in ch["top_actions"]} <= in_scope
    assert len(in_scope) < len(executive.scope_people("GT001"))
    assert ch["impact_figures"] != gt["impact_figures"]
    assert ch["viewer"]["role"] == "CH"


@pytest.mark.parametrize("bad", ["2026-12-09", "2026-12-11", "not-a-date", 5])
def test_as_of_other_than_the_demo_date_is_bad_input(test_db, bad):
    with pytest.raises(BadInput):
        rp.executive_report("GT001", bad)


def test_viewer_is_checked_before_as_of(test_db):
    with pytest.raises(NotAllowed):
        rp.executive_report(first_of("DSR"), "not-a-date")


def test_demo_note_present_and_exact(test_db):
    assert rp.executive_report("CH002", AS_OF)["demo_note"] == "Rupee estimates use demo values that the manager has not confirmed."


def test_titles_and_note_equal_the_page_side_constants():
    """Import core only here: engine/report.py itself must not import core."""
    from core import exec_blocks
    assert rp.IMPACT_TITLES == exec_blocks.IMPACT_TITLES
    assert rp.DEMO_NOTE == exec_blocks.DEMO_NOTE
    assert not re.search(r"^\s*(from|import)\s+core", Path(rp.__file__).read_text(encoding="utf-8"), re.M)


def test_every_impact_figure_has_a_title(test_db):
    figs = rp.executive_report("GT001", AS_OF)["impact_figures"]
    assert [f["title"] for f in figs] == list(rp.IMPACT_TITLES.values())
    assert [f["key"] for f in figs] == list(rp.IMPACT_TITLES)


def test_early_month_passes_none_and_empty_through(fresh_db):
    clock.set_now("2026-12-01 12:00:00")
    out = rp.executive_report("GT001")
    assert out["as_of"] == "2026-12-01" and out["period_end"] is None
    assert out["top_actions"] == []
    assert all(f["value"] in (0, None) for f in out["impact_figures"])
    assert len(out["cards"]) == 5


def test_the_gt001_sample_is_the_real_output_and_names_no_table_or_view(test_db):
    raw = SAMPLE.read_text(encoding="utf-8")
    assert json.loads(raw) == plain(rp.executive_report("GT001", AS_OF))          # regenerate the file if the figures change
    assert not names_a_table(raw)


SCHEMA = re.compile(r"\b(CORE|APP)\.")                      # case-sensitive: "outside the app." is not a schema prefix
OTHER_NAMES = re.compile(r"(?i)\bV_[A-Z_]+|HIERARCHY_MASTER|VISIT_LOG|JOURNEY_PLAN|ATTENDANCE_LOG|INVOICE_LINE|"
                         r"OUTLET_MASTER|CONFIG_THRESHOLD|\bSELECT\b")


def names_a_table(text: str) -> bool:
    """True if the text names a schema, table or view."""
    return bool(SCHEMA.search(text) or OTHER_NAMES.search(text))


def test_the_table_name_checker_still_catches_real_references():
    for real in ("APP.ACTION_ITEM", "CORE.HIERARCHY_MASTER", "APP.V_KPI_SALES"):
        assert names_a_table(real), real
    assert not names_a_table("outside the app. Next")
