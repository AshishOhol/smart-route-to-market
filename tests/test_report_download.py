"""core/report.py: the Download report button and file for the Head of GT and the Cluster Heads (CONTRACT 3.15).

The report is one self-contained HTML file (no PDF library is installed). Everything is read from engine.report on the shared
throwaway test database (the demo clock, 10 Dec 12:00); nothing writes to data/srtm.duckdb.
"""
import json
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, report
from engine import accounts, clock
from engine import report as engine_report
from engine.errors import BadInput, NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = json.loads((ROOT / "docs" / "samples" / "report_GT001.json").read_text(encoding="utf-8"))
SCRIPT = """
import streamlit as st
from core import report
report.draw_download(st.session_state["viewer"], st.session_state["role"])
"""
ROLES = {"gt001": "GT", "ch002": "CH", "ch001": "CH", "rs003": "RSM", "as003": "ASM", "ts003": "TSE", "ds005": "DSR"}
FIGURE_TITLES = ["Field cost, no market work", "Field cost, month-end", "Market days lost", "Outlet visits not made",
                 "Outlets with no TSE in market", "Secondary sales at risk"]


@pytest.fixture(autouse=True)
def fresh_cache():
    report.report_data.clear()


def buttons(at) -> list:
    return [e for e in at.get("download_button")]


def strip(code: str, role: str) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    at.session_state["viewer"], at.session_state["role"] = code.upper(), role
    return at.run()


def plain(document: str) -> str:
    """The visible words of the file: styles and tags out, entities in."""
    from html import unescape
    return unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", document, flags=re.S)))


# ---- the file --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["GT001", "CH002"])
def test_the_file_has_the_six_figures_the_five_cards_the_actions_and_the_notes(test_db, code):
    data = engine_report.executive_report(code)
    document = report.html_document(data)
    words = " ".join(plain(document).split())
    assert [f["title"] for f in data["impact_figures"]] == FIGURE_TITLES and len(data["cards"]) == 5
    for figure in data["impact_figures"]:
        assert figure["title"] in words and figure["kind"] in words
    for card in data["cards"]:
        assert card["headline"] in words and card["why"] in words and card["so_what"] in words and card["now_what"] in words
    for action in data["top_actions"]:
        assert action["title"] in words and action["owner_name"] in words and f"Due {report.exec_blocks.day(action['due_date'])}" in words
    assert data["method_and_assumptions"]["text"] in words and data["demo_note"] in words
    assert report.DEMO_TAG in words and data["viewer"]["persona_name"] in words and f"({code})" in words
    assert f"As of {report.exec_blocks.day(data['as_of'])}." in words and data["title"] in words


def test_a_figure_is_printed_as_the_function_returned_it(test_db):
    data = engine_report.executive_report("GT001")
    words = " ".join(plain(report.html_document(data)).split())
    for figure in data["impact_figures"]:
        assert f"{figure['value']:,}" in words
    assert [f["value"] for f in data["impact_figures"]] == [f["value"] for f in SAMPLE["impact_figures"]]


def test_the_sample_of_the_contract_builds_too():
    document = report.html_document(SAMPLE)
    assert report.file_name(SAMPLE) == "Smart-RTM-report-GT001-2026-12-10.html"
    assert all(t in plain(document) for t in FIGURE_TITLES) and all(c["headline"] in plain(document) for c in SAMPLE["cards"])


def test_the_file_is_self_contained_and_has_no_source_tables(test_db):
    for code in ("GT001", "CH002"):
        document = report.html_document(engine_report.executive_report(code))
        assert "<table" not in document and "<script" not in document and "<link" not in document
        assert not re.search(r"https?://|src=|href=|@import|url\(", document)                   # nothing from outside
        assert document.startswith("<!DOCTYPE html>") and "@page{size:A4" in document
        assert not re.search(r"\b(?:V_KPI_\w+|V_SCOPE|CORE\.|APP\.|SELECT )", document)         # no source names, no raw rows


@pytest.mark.parametrize("code,as_of", [("GT001", "2026-12-10"), ("CH002", "2026-12-10"), ("CH001", "2026-12-10")])
def test_the_file_name_is_smart_rtm_report_code_date(test_db, code, as_of):
    data = engine_report.executive_report(code)
    assert re.fullmatch(r"Smart-RTM-report-(GT|CH)\d{3}-\d{4}-\d{2}-\d{2}\.html", report.file_name(data))
    assert report.file_name(data) == f"Smart-RTM-report-{code}-{as_of}.html"


# ---- the scope -------------------------------------------------------------------------------------------------------
def test_a_cluster_head_report_mentions_only_that_cluster(test_db):
    data = engine_report.executive_report("CH002")
    words = plain(report.html_document(data))
    own = {p["persona_code"] for p in accounts.scope("CH002")}
    assert data["viewer"]["cluster_code"] == "CL002" and "CL001" not in words
    assert set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", words)) <= own
    others = {p["persona_name"] for p in accounts.scope("GT001")} - {p["persona_name"] for p in accounts.scope("CH002")}
    assert not [name for name in others if name in words]


def test_the_head_of_gt_report_may_name_both_clusters(test_db):
    words = plain(report.html_document(engine_report.executive_report("GT001")))
    assert "CL001" in words and "CL002" in words


# ---- no data ---------------------------------------------------------------------------------------------------------
def emptied() -> dict:
    data = json.loads(json.dumps(SAMPLE))
    data["period_end"] = None
    for figure in data["impact_figures"]:
        figure["value"] = None
    for card in data["cards"]:
        card["headline_value"] = None
    data["top_actions"] = []
    return data


def test_none_values_and_an_empty_top_five_are_handled():
    words = " ".join(plain(report.html_document(emptied())).split())
    assert words.count("No data") >= 11 and "No actions need attention" in words        # six figures and five cards
    assert "No completed working day yet this month." in words and "None" not in words


def test_a_none_expected_impact_and_due_date_show_no_data():
    data = json.loads(json.dumps(SAMPLE))
    data["top_actions"][0]["expected_impact"]["value"], data["top_actions"][1]["due_date"] = None, None
    words = " ".join(plain(report.html_document(data)).split())
    assert "Expected impact: No data" in words and "Due No data" in words and "No actions need attention" not in words


def test_the_real_early_month_report_builds(fresh_db):
    clock.set_now("2026-12-01 12:00:00")                         # no completed working day yet
    data = engine_report.executive_report("GT001")
    words = " ".join(plain(report.html_document(data)).split())
    assert data["period_end"] is None and "No completed working day yet this month." in words and "None" not in words
    assert data["top_actions"] == [] and "No actions need attention" in words


# ---- the button ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,role", ROLES.items())
def test_the_button_is_for_the_head_of_gt_and_the_cluster_heads_only(test_db, login_name, role):
    at = strip(login_name, role)
    assert not at.exception and not at.error
    found = buttons(at)
    if role in ("GT", "CH"):
        assert [b.proto.label for b in found] == ["Download report"] and not at.caption
    else:
        assert found == [] and not at.caption


def dashboard(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


@pytest.mark.parametrize("login_name,expect", [("gt001", True), ("ch002", True), ("ds005", False)])
def test_the_dashboard_shows_the_button_near_the_top_only_for_the_leaders(test_db, login_name, expect):
    page = dashboard(login_name)
    assert not page.exception and not page.error
    assert [b.proto.label for b in buttons(page)] == (["Download report"] if expect else [])
    if expect:
        kinds = [e.type for e in page.main]
        assert kinds.index("download_button") < kinds.index("subheader") if "subheader" in kinds else True


# ---- errors ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("error", [NotAllowed, NotFound, BadInput])
def test_each_error_is_a_short_grey_line_and_never_a_crash(test_db, monkeypatch, error):
    def refuse(viewer_code, as_of=None):
        raise error(f"{error.__name__}: refused")
    monkeypatch.setattr(engine_report, "executive_report", refuse)
    at = strip("GT001", "GT")
    assert not at.exception and not at.error and [c.value for c in at.caption] == [f"{error.__name__}: refused"]
    assert buttons(at) == []


def test_the_real_refusals(test_db):
    for code, name in (("DS005", "NotAllowed"), ("DS999", "NotFound")):                  # a DSR asking for the report; an unknown code
        at = strip(code, "GT")
        assert not at.exception and not at.error and len(at.caption) == 1 and at.caption[0].value and buttons(at) == [], name


# ---- the cache -------------------------------------------------------------------------------------------------------
def test_the_report_is_read_once_per_five_minutes_and_again_on_a_new_demo_time(test_db, monkeypatch):
    calls = []
    real = engine_report.executive_report
    monkeypatch.setattr(engine_report, "executive_report", lambda *a, **kw: calls.append(a) or real(*a, **kw))
    assert report.CACHE_SECONDS == 300
    first = report.report_data("GT001", "2026-12-10 12:00:00")
    assert report.report_data("GT001", "2026-12-10 12:00:00") == first and len(calls) == 1
    report.report_data("GT001", "2026-12-10 12:05:00")
    assert len(calls) == 2
