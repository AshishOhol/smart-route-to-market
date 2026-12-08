"""DSR dashboard: "Today so far", the stand-in for engine/kpi.py, scope and "Waiting for data" boxes."""
import re
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import api, auth
from engine import clock, jobs, tasks, visits

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Demo@123"


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def dashboard(login_name: str) -> AppTest:
    """Run the dashboard page for a user (through app.py's login state)."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


def cards(app: AppTest) -> dict:
    """{title: (value, whole card text)} of every card on the page."""
    found = {}
    for element in app.get("html"):
        body = unescape(element.proto.body)
        title = re.search(r'class="kpi-title">(.*?)</div>', body)
        if title:
            value = re.search(r'class="kpi-value">(.*?)</div>', body).group(1)
            found[title.group(1)] = (value, re.sub(r"<[^>]+>", " ", body))
    return found


def test_ds005_today_cards():
    jobs.run_job("0730", "GT001")
    app = dashboard("ds005")
    assert not app.exception and not app.error
    shown = cards(app)
    items = [i for i in visits.my_day("DS005")["items"] if i["item_type"] == "Visit"]
    still_open = [i for i in items if i["status"] == "Open"]
    assert shown["Today's target"][0] == "7 of 20"
    assert "13 more needed" in shown["Today's target"][1]
    assert shown["Pending outlets"][0] == str(len(still_open))
    assert "4 carry-overs" in shown["Pending outlets"][1]
    assert shown["Plan"][0] == "Pending" and "Waiting for TSE approval" in shown["Plan"][1]
    assert len(app.dataframe[0].value) == len(still_open)


def test_open_tasks_are_counted():
    before = len([t for t in tasks.list_tasks("DS005") if t["status"] != "Done"])
    tasks.create_task("TS003", "DS005", "Call two outlets", "2026-12-01 09:00:00")
    shown = cards(dashboard("ds005"))
    assert shown["Open tasks"][0] == str(before + 1)
    assert "overdue" in shown["Open tasks"][1]


def test_before_0730_no_checklist_figures_are_invented():
    shown = cards(dashboard("ds005"))
    assert shown["Pending outlets"][0] == "Waiting for data"
    assert shown["Checklist"][0] == "Waiting for data"


def test_absent_day_shows_no_today_cards():
    clock.set_now("2026-12-08 12:00")
    app = dashboard("ds006")
    assert any("Not a working day (Absent)" in i.value for i in app.info)
    assert "Today's target" not in cards(app)


def test_a_dsr_sees_only_their_own_figures():
    jobs.run_job("0730", "GT001")
    mine = {i["title"] for i in visits.my_day("DS006")["items"] if i["item_type"] == "Visit" and i["status"] == "Open"}
    app = dashboard("ds006")
    assert set(app.dataframe[0].value["Outlet"]) == mine


# Days at target stated in Veeru's spec (they include 10 Dec); A8 must give the same.
DSR_DAYS = {"DS001": (7, 8), "DS002": (6, 7), "DS003": (7, 8), "DS004": (5, 6),
            "DS005": (6, 8), "DS006": (2, 5), "DS007": (6, 7), "DS008": (1, 7)}
NAMES = ("kpi_summary", "kpi_by_report", "kpi_daily", "kpi_sales", "kpi_quality", "kpi_open", "attendance_today",
         "attendance_days", "escalation_counts", "escalation_list", "today_progress", "today_by_report",
         "behind_pace")
NOT_IN_A8 = ("attendance_today", "attendance_days", "escalation_counts", "escalation_list", "behind_pace")


def charts_on(app: AppTest) -> int:
    """Number of charts on the page."""
    return len(app.get("arrow_vega_lite_chart")) + len(app.get("vega_lite_chart"))


@pytest.mark.parametrize("code", DSR_DAYS)
def test_dsr_month_figures(code):
    app = dashboard(code.lower())
    assert not app.exception and not app.error
    shown = cards(app)
    met, days = DSR_DAYS[code]
    assert shown["Days at target, incl. 10 Dec"][0] == f"{met} of {days}"
    assert shown["Score (completed days)"][0] == "Waiting for data"
    assert charts_on(app) == 3


def test_ds008_real_values():
    shown = cards(dashboard("ds008"))
    assert "103 of 195 visits" in shown["Days at target, incl. 10 Dec"][1]
    assert shown["Invalid visits"][0] == "41"


def test_waiting_boxes_show_no_number():
    shown = cards(dashboard("ds005"))
    for title in ("Score (completed days)", "Behind the usual pace"):
        value, text = shown[title]
        assert value == "Waiting for data" and not re.search(r"\d", text)


def test_same_thirteen_names_viewer_first():
    for name in NAMES:
        function = getattr(api, name)
        assert function.__code__.co_varnames[0] == "viewer_code"
    for name in NOT_IN_A8:
        assert getattr(api, name)("TS003") is None


def test_only_the_stated_scores_exist():
    got = {c: api.kpi_summary(c)["score_pct"] for c in ("GT001", "CH001", "CH002", "RS003", "TS003", "DS006")}
    assert got == {"GT001": 0.815, "CH001": 1.0, "CH002": 0.631, "RS003": None, "TS003": None, "DS006": None}
    summary = api.kpi_summary("GT001")
    assert summary["provisional"] and summary["score_source"] == "sample values from Veeru's spec"
    assert summary["score_target_pct"] == 0.66 and summary["score_trend_pts"] is None


@pytest.mark.parametrize("viewer", ["DS005", "TS003", "AS003", "CH002"])
def test_stand_in_stays_inside_the_viewers_team(viewer):
    team = set(auth.check_login(viewer.lower(), PASSWORD)["scope"])
    for read in (api.kpi_by_report, api.today_by_report):
        assert {r["persona_code"] for r in read(viewer)} <= team - {viewer}
    for read in (api.kpi_summary, api.kpi_quality, api.kpi_open, api.today_progress):
        row = read(viewer)
        assert row is None or row["persona_code"] == viewer
    for read in (api.kpi_daily, api.kpi_sales):
        assert all(r.get("persona_code", viewer) == viewer for r in read(viewer))


@pytest.mark.parametrize("score,trend,band,arrow", [
    (0.50, -7.0, "50% to target", "down -7.0 pts"), (0.167, 3.0, "Below 50%", "flat +3.0 pts"),
    (0.815, 8.0, "At target", "up +8.0 pts"), (0.66, -5.0, "At target", "flat -5.0 pts")])
def test_score_card_bands_and_trend(monkeypatch, score, trend, band, arrow):
    """Test inputs only: how the card reads once score_pct and score_trend_pts arrive."""
    real = api.kpi_summary
    monkeypatch.setattr(api, "kpi_summary", lambda viewer: {
        **real(viewer), "score_pct": score, "score_trend_pts": trend, "score_source": None})
    value, text = cards(dashboard("ds006"))["Score (completed days)"]
    assert value == f"{score:.1%}" and band in text and arrow in text


def test_page_has_one_swap_line_and_no_database_access():
    source = (ROOT / "pages/8_Dashboard.py").read_text(encoding="utf-8")
    assert source.count("from core import api as kpi") == 1
    assert "db." not in source and "APP." not in source


@pytest.mark.parametrize("login_name", ["gt001", "ch002", "rs003", "as003", "ts003"])
def test_other_roles_have_no_dashboard_yet(login_name):
    app = AppTest.from_file(str(ROOT / "pages/8_Dashboard.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    app.run()
    assert app.error[0].value == "This page is not available for your role."
    assert "dashboard" not in auth.menu_for(app.session_state["user"]["role"])
