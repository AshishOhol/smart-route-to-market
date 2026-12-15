"""All six role dashboards on engine/kpi.py, with "Waiting for data" only where no function exists."""
import re
from html import unescape
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from core import auth, charts, ui
from engine import clock, jobs, kpi, tasks, visits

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


# score_pct on completed days (before 10 Dec): (days met, days)
DSR_SCORE = {"DS001": (7, 7), "DS004": (5, 5), "DS006": (2, 4), "DS008": (1, 6)}


def charts_on(app: AppTest) -> int:
    """Number of charts on the page."""
    return len(app.get("arrow_vega_lite_chart")) + len(app.get("vega_lite_chart"))


@pytest.mark.parametrize("code", DSR_SCORE)
def test_dsr_score_is_completed_days_only(code):
    app = dashboard(code.lower())
    assert not app.exception and not app.error
    value, text = cards(app)["My score"]
    met, days = DSR_SCORE[code]
    assert value == f"{met / days:.1%}" and f"{met} of {days} days" in text and "target 66%" in text
    assert charts_on(app) == 1


@pytest.mark.parametrize("code,band", [("DS001", "At target"), ("DS006", "50% to target"), ("DS008", "Below 50%")])
def test_score_band_is_written_out(code, band):
    assert band in cards(dashboard(code.lower()))["My score"][1]


def test_only_ds004_is_behind_the_usual_pace():
    assert "behind the usual pace" in cards(dashboard("ds004"))["Pace today"][1]
    assert "not behind" in cards(dashboard("ds005"))["Pace today"][1]


def test_dsr_sales_card_shows_invoiced_against_the_month_target():
    value, text = cards(dashboard("ds005"))["Sales vs target"]
    assert value == "37.8%" and "597,544 invoiced of a 1,579,300 target for the whole month" in text


@pytest.mark.parametrize("code", ["GT001", "CH002", "RS003", "AS003", "TS003", "DS005", "DS006"])
def test_sales_card_equals_the_engine_row_for_every_role(code):
    row = next(r for r in kpi.sales_by_person(code, "all") if r["persona_code"] == code)
    value, text = cards(dashboard(code.lower()))["Sales vs target"]
    assert value == f"{row['achievement_pct']:.1%}"
    assert f"{row['invoiced_value']:,.0f} invoiced of a {row['target_value']:,.0f} target" in text


def test_ts003_today_cards():
    jobs.run_job("0730", "GT001")
    app = dashboard("ts003")
    assert not app.exception and not app.error
    shown = cards(app)
    own = kpi.today_progress("TS003")
    assert shown["My market day today"][0] == f"{own['tse_genuine_today']} of 10"
    assert shown["Plans waiting"][0] == "1"
    assert set(app.dataframe[0].value["DSR"].str.extract(r"\((\w+)\)")[0]) == {"DS005", "DS006"}


def test_ts003_month_cards_and_charts():
    app = dashboard("ts003")
    shown = cards(app)
    assert shown["Team score"][0] == "67.9%" and "average of 2 below" in shown["Team score"][1]
    assert shown["Absent this month"][0] == "3 days" and "3 (last 09 Dec)" in shown["Absent this month"][1]
    own = kpi.kpi_summary("TS003")
    assert shown["My market days"][0] == f"{own['tse_market_days']} of {own['tse_working_days']}"
    assert shown["Sales vs target"][0] == "33.6%"
    assert charts_on(app) == 4                     # score bars, two daily trends, heat map


def test_ts002_late_starts_and_pace():
    shown = cards(dashboard("ts002"))
    assert shown["Late starts this month"][0] == str(sum(p["late_days"] for p in kpi.attendance_today("TS002")))
    assert shown["Behind the usual pace"][0] == "1" and "(" in shown["Behind the usual pace"][1]


def test_tse_sees_only_their_own_dsrs():
    app = dashboard("ts003")
    text = " ".join(card[1] for card in cards(app).values())
    others = [p["persona_name"] for p in kpi.attendance_today("GT001")
              if p["role"] == "DSR" and p["persona_code"] not in ("DS005", "DS006")]
    assert not any(name in text for name in others)


@pytest.mark.parametrize("value,expected", [(0.66, "At target"), (0.659, "50% to target"),
                                            (0.50, "50% to target"), (0.499, "Below 50%"), (None, "No figure")])
def test_heat_bands(value, expected):
    assert charts.band(value, 0.66) == expected


def test_a_value_just_under_target_does_not_read_as_the_target():
    """DS006 on 1 Dec: 19 of 29 is 65.5%, amber; whole percentages would print it as 66%."""
    row = pd.DataFrame([{"persona_code": "DS006", "persona_name": "G", "plan_date": "2026-12-01",
                         "day_status": "Present", "completion_pct": 19 / 29}])
    drawn = str(charts.heat_map(row, 0.66).to_dict())
    assert "65.5%" in drawn and "50% to target" in drawn
    assert ".1%" in str(charts.trend(row, 0.66).to_dict())


def test_gt_month_scores_and_charts():
    app = dashboard("gt001")
    assert not app.exception and not app.error
    shown = cards(app)
    assert shown["All clusters score"][0] == "81.5%" and "average of 2 below" in shown["All clusters score"][1]
    assert "Ganesh Nayak: 3 (last 09 Dec)" in shown["Absent this month"][1]
    assert shown["Sales vs target"][0] == "33.5%" and "4,039,291 invoiced of a 12,048,600 target" in shown["Sales vs target"][1]
    assert charts_on(app) >= 5                  # clusters, two cluster trends, ranking, heat map
    assert [kpi.kpi_summary("GT001", c)["score_pct"] for c in ("CH001", "CH002")] == pytest.approx([1.0, 0.631], abs=0.001)


def test_gt_today_cards_and_escalation_wording():
    jobs.run_job("0730", "GT001")
    jobs.run_job("1100", "GT001")
    app = dashboard("gt001")
    assert not app.exception and not app.error
    shown = cards(app)
    today = kpi.today_progress("GT001")
    assert shown["DSRs at target so far"][0] == f"{today['dsrs_on_target']} of {today['dsrs_working']}"
    assert shown["DSR plans pending today"][0] == "1" and "Mahesh Rao" in shown["DSR plans pending today"][1]
    assert shown["Behind the usual pace"][0] == "1"
    assert list(app.dataframe[0].value["Cluster"].str.extract(r"\((\w+)\)")[0]) == ["CH001", "CH002"]
    words = " ".join(str(frame.value.to_dict()) for frame in app.dataframe)
    assert "resolved by" not in words.lower()
    assert not [b for b in app.button if "AI" in b.label]


def test_escalation_chart_wording():
    row = pd.DataFrame([{"persona_code": "TS001", "persona_name": "T", "received_total": 3,
                         "received_open": 1, "received_resolved": 2}])
    drawn = str(charts.escalation_bars(row).to_dict())
    assert "1 open · 2 resolved" in drawn and "Resolved while held" in drawn and "resolved by" not in drawn.lower()


def test_page_uses_the_engine_and_no_database_or_temporary_reader():
    source = (ROOT / "pages/8_Dashboard.py").read_text(encoding="utf-8")
    assert "from engine import checklist, kpi," in source
    assert "db." not in source and "APP." not in source and "api" not in source
    assert not (ROOT / "core/api.py").exists()


EVERY_LOGIN = ["gt001", "ch001", "ch002", "rs001", "rs002", "rs003", "rs004", "as001", "as002", "as003", "as004",
               "ts001", "ts002", "ts003", "ts004", "ds001", "ds002", "ds003", "ds004", "ds005", "ds006", "ds007",
               "ds008"]


def codes_on(app: AppTest) -> set:
    """Persona codes written in the cards and tables."""
    text = " ".join(card[1] for card in cards(app).values())
    text += " ".join(str(frame.value.to_dict()) for frame in app.dataframe)
    return set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", text))


@pytest.mark.parametrize("login_name", EVERY_LOGIN)
def test_every_persona_loads_and_stays_in_scope(login_name):
    app = dashboard(login_name)
    assert not app.exception and not app.error
    expected = ["Today so far", "This month"]
    if app.session_state["user"]["role"] in ("GT", "CH"):       # the executive blocks come first for these two roles
        expected = ["Root causes", "Top 5 next best actions", "Tasks you assigned"] + expected
    elif app.session_state["user"]["role"] == "TSE":                     # the KPI strip, then my tasks (a DSR has its own list)
        expected = ["My tasks"] + expected
    assert [s.value for s in app.subheader][:len(expected)] == expected
    assert charts_on(app) >= 1
    assert codes_on(app) <= set(app.session_state["user"]["scope"])
    assert not [b for b in app.button if "AI" in b.label]
    for value, text in cards(app).values():
        if value == "Waiting for data":
            assert not re.search(r"\d", text.replace("07:30", ""))


def test_ch_scores_and_regions():
    for login_name, score in (("ch001", "100.0%"), ("ch002", "63.1%")):
        shown = cards(dashboard(login_name))
        assert shown["Cluster score"][0] == score and "average of 2 below" in shown["Cluster score"][1]


def test_rsm_region_score_and_breakdown():
    app = dashboard("rs003")
    assert cards(app)["Region score"][0] == "67.9%"
    table = next(f.value for f in app.dataframe if "Based on" in f.value.columns)
    assert list(table["Role"]) == ["ASM", "TSE", "DSR", "DSR"]
    assert list(table["Score"])[-2:] == ["85.7%", "50.0%"]


def test_asm_queue_fills_after_the_0730_job():
    assert cards(dashboard("as003"))["Approval queue"][0] == "0"
    jobs.run_job("0730", "GT001")
    app = dashboard("as003")
    assert cards(app)["Approval queue"][0] == "1" and "Mahesh Rao" in cards(app)["Approval queue"][1]
    assert cards(app)["Area score"][0] == "67.9%"



# ---------------------------------------------------------------- invalid-visit share and reasons, TSE market days
def test_ds008_invalid_card_shows_count_share_and_overlapping_reasons():
    value, text = cards(dashboard("ds008"))["Invalid visits"]
    assert value == "41 of 144" and "28% of visits" in text
    assert "outside geo-fence 36 · mock GPS 3 · too short 5" in text
    assert "a visit can fail on two" in text and "waiting for data" not in text.lower()


@pytest.mark.parametrize("code", ["GT001", "CH002", "RS003", "AS003", "TS003", "TS004", "DS005", "DS006", "DS008"])
def test_invalid_card_equals_the_engine_row_for_every_role(code):
    row = kpi.kpi_quality(code, code)[0]
    value, text = cards(dashboard(code.lower()))["Invalid visits"]
    assert value == f"{row['invalid']} of {row['visits']}" and f"{row['invalid_pct']:.0%} of visits" in text
    assert (f"outside geo-fence {row['invalid_geofence']} · mock GPS {row['invalid_mock']} · "
            f"too short {row['invalid_too_short']}") in text


def test_ts004_has_no_market_day_this_month():
    row = kpi.kpi_summary("TS004")
    assert (row["tse_market_days"], row["tse_working_days"]) == (0, 8)
    value, text = cards(dashboard("ts004"))["My market days"]
    assert value == "0 of 8" and "0% of working days" in text
    assert f"at least {kpi.today_progress('TS004')['tse_min_visits']} own genuine visits" in text


def test_ts003_market_days_equal_the_engine_row():
    row = kpi.kpi_summary("TS003")
    value, text = cards(dashboard("ts003"))["My market days"]
    assert value == f"{row['tse_market_days']} of {row['tse_working_days']}"
    assert f"{row['tse_market_days'] / row['tse_working_days']:.0%} of working days" in text


@pytest.mark.parametrize("code", ["DS005", "AS003", "GT001"])
def test_market_days_is_not_applicable_to_anyone_but_a_tse(code):
    def script(row):
        from core import ui
        ui.market_days_card(row, 10)

    app = AppTest.from_function(script, args=(kpi.kpi_summary(code),), default_timeout=60).run()
    assert not app.exception
    value, text = cards(app)["My market days"]
    assert value == "Not applicable" and not re.search(r"\d", value)


def test_no_working_day_waits_without_a_number():
    def script(row):
        from core import ui
        ui.market_days_card(row, 10)

    row = {**kpi.kpi_summary("TS003"), "tse_working_days": 0, "tse_market_days": 0}
    app = AppTest.from_function(script, args=(row,), default_timeout=60).run()
    assert cards(app)["My market days"][0] == "Waiting for data"


def test_the_two_cards_are_no_longer_waiting_on_any_dashboard():
    for code in ("gt001", "ts003", "ds005"):
        shown = cards(dashboard(code))
        assert shown["Invalid visits"][0] != "Waiting for data"
        assert shown.get("My market days", ("x",))[0] != "Waiting for data"


# ---------------------------------------------------------------- source lines: off for now (ui.SHOW_SOURCE_LINES)
@pytest.fixture
def lines_on(monkeypatch):
    """Switch the source lines back on, so their wording stays tested while the default is off."""
    monkeypatch.setattr(ui, "SHOW_SOURCE_LINES", True)


@pytest.mark.parametrize("login_name", ["gt001", "ch001", "ch002", "rs003", "as003", "ts003", "ds005"])
def test_no_source_line_shows_while_the_switch_is_off(login_name):
    assert ui.SHOW_SOURCE_LINES is False
    jobs.run_job("0730", "GT001")
    app = dashboard(login_name)
    assert not app.exception and not app.error
    assert cards(app) and not any("Source:" in text for _value, text in cards(app).values())
    assert not any('class="kpi-src"' in h.proto.body for h in app.get("html"))      # no card, table or chart line
    assert charts_on(app) or app.dataframe                                            # the charts and tables are still there


# ---------------------------------------------------------------- a source on every card, table and chart (when on)
def source_names(text: str) -> list:
    """The names written in a card's source line (between 'Source:' and the tier)."""
    line = text.split("Source:", 1)[1].split("·")[0]
    return [w for w in line.split() if w.isupper() and len(w) > 2]


def captions(app: AppTest) -> list:
    """Source lines drawn under tables and charts (not inside a card)."""
    return [unescape(re.sub(r"<[^>]+>", " ", h.proto.body)) for h in app.get("html")
            if 'class="kpi-src"' in h.proto.body and 'class="kpi"' not in h.proto.body]


@pytest.mark.parametrize("login_name", ["gt001", "ch001", "ch002", "rs003", "as003", "ts003", "ds005"])
def test_every_card_table_and_chart_has_a_source_and_only_kpi_views_say_certified(login_name, lines_on):
    jobs.run_job("0730", "GT001")
    app = dashboard(login_name)
    assert not app.exception and not app.error
    for title, (value, text) in cards(app).items():
        if value in ("Waiting for data", "Not applicable"):
            continue                                                    # no figure, so nothing to source
        assert "Source:" in text, title
        names = source_names(text)
        if all(n.startswith("V_KPI_") for n in names):
            assert "Certified rule" in text, title
        else:
            assert "read directly, not a certified KPI" in text and "Certified" not in text, title
    lines = captions(app)
    assert len(lines) >= charts_on(app) + len(app.dataframe)           # one source line per chart and per table
    assert all("Source:" in line for line in lines)


EXPECTED = {"DSRs at target so far": "view V_KPI_TODAY", "Behind the usual pace": "view V_DSR_DAY",
            "Absent or on leave today": "view V_KPI_ATTENDANCE_MTD", "DSR plans pending today": "view V_DSR_DAY",
            "Open escalations with me": "view V_KPI_ESCALATIONS", "Checklist of everyone below me": "view V_TEAM_CHECKLIST",
            "Tasks I assigned": "app table TASKS", "Cluster score": "view V_KPI_SUMMARY", "Invalid visits": "view V_KPI_QUALITY",
            "Sales vs target": "view V_KPI_SALES", "Absent this month": "view V_KPI_ATTENDANCE_MTD"}


def test_ch002_cards_name_their_real_source(lines_on):
    jobs.run_job("0730", "GT001")
    shown = cards(dashboard("ch002"))
    for title, source in EXPECTED.items():
        assert source in " ".join(shown[title][1].split()), title
    assert "held by you" in shown["Open escalations with me"][1]
    assert "today columns" in shown["Absent or on leave today"][1]
    assert "everyone below you" in shown["Checklist of everyone below me"][1] and "Team checklist" not in shown
    assert "30% below" in shown["Behind the usual pace"][1] and "Certified" not in shown["Behind the usual pace"][1]


def test_escalation_chart_and_tables_say_what_they_count(lines_on):
    jobs.run_job("0730", "GT001")
    lines = captions(dashboard("gt001"))
    assert any("V_KPI_ESCALATION_COUNTS" in x and "every escalation they received" in x for x in lines)
    assert any("V_KPI_ESCALATIONS" in x for x in lines) and any("V_KPI_TODAY" in x for x in lines)


def test_dsr_today_cards_are_not_called_certified(lines_on):
    jobs.run_job("0730", "GT001")
    shown = cards(dashboard("ds005"))
    for title, source in (("Pending outlets", "app table DAILY_CHECKLIST"), ("Plan", "table PLAN_HEADER"),
                          ("Open tasks", "app table TASKS"), ("Today's target", "view V_DSR_DAY")):
        text = " ".join(shown[title][1].split())
        assert source in text and "not a certified KPI" in text, title


# ---------------------------------------------------------------- the hero band (leaders): values the page already reads
def hero_text(app: AppTest) -> str:
    body = next((h.proto.body for h in app.get("html") if 'class="hero"' in h.proto.body), "")
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", body)).split())


def test_gt001_hero_shows_the_team_score_target_and_three_small_cards():
    jobs.run_job("0730", "GT001")
    text = hero_text(dashboard("gt001"))
    assert "All clusters score 81.5% above the 66% target" in text and "since the previous day" in text
    assert "Lowest cluster 63.1% Priya Nair (CH002)" in text and "Lowest DSR 16.7% Basava Raj (DS008)" in text
    assert "Invalid visits 6% 64 of 1153 visits" in text


@pytest.mark.parametrize("login_name, label", [("ch002", "Cluster score"), ("rs003", "Region score"), ("as003", "Area score")])
def test_leader_heroes_use_their_own_title(login_name, label):
    jobs.run_job("0730", "GT001")
    assert label.upper() in hero_text(dashboard(login_name)).upper() and "target" in hero_text(dashboard(login_name))


@pytest.mark.parametrize("login_name", ["ts003", "ds005"])
def test_tse_and_dsr_have_no_hero(login_name):
    jobs.run_job("0730", "GT001")
    assert hero_text(dashboard(login_name)) == ""
