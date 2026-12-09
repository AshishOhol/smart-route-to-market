"""A8: KPI views for the Dashboard. Totals reconcile with V_DSR_DAY / V_TSE_DAY, scope, 66% for a DSR, zero-plan safety."""
import shutil

import pytest

from ai import ask
from core import db
from engine import checklist, clock, escalation, tasks
from engine._util import fetch, fetch_one
from engine.errors import AIError
from loader import apply_sql

START, END = "2026-12-01", "2026-12-10"
VIEWS = ["V_KPI_SUMMARY", "V_KPI_DAILY", "V_KPI_BY_REPORT", "V_KPI_SALES", "V_KPI_QUALITY", "V_KPI_OPEN"]
VIEWERS = ["GT001", "CH001", "RS003", "AS003", "TS003", "DS005"]


@pytest.fixture(scope="module")
def kpi(test_db, tmp_path_factory):
    """One private read-only copy of the test database for the whole module."""
    path = tmp_path_factory.mktemp("kpi") / "kpi.duckdb"
    db.close()
    shutil.copy(test_db, path)
    original = db.duckdb_path
    db.duckdb_path = lambda: path
    db.close()
    yield path
    db.close()
    db.duckdb_path = original


def scope_map() -> dict:
    """{viewer: [{persona_code, role}, ...]} straight from V_SCOPE."""
    out = {}
    for r in fetch("SELECT viewer_code, persona_code, role FROM APP.V_SCOPE ORDER BY 1, 2"):
        out.setdefault(r["viewer_code"], []).append(r)
    return out


def summary_rows() -> dict:
    return {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_KPI_SUMMARY")}


def dsr_days(start=START, end=END) -> list:
    return fetch("SELECT * FROM APP.V_DSR_DAY WHERE plan_date >= CAST(? AS DATE) AND plan_date <= CAST(? AS DATE)",
                 [start, end])


def seen(view: str, viewer: str) -> list:
    """What a page gets: the view joined to V_SCOPE for the viewer."""
    return fetch(f"SELECT x.* FROM APP.{view} x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "WHERE s.viewer_code = ? ORDER BY x.persona_code", [viewer])


# ------------------------------------------------------------------ V_SCOPE and reconciliation
def test_v_scope_includes_the_viewers_own_row(kpi):
    people = [r["persona_code"] for r in fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER")]
    own = fetch("SELECT viewer_code FROM APP.V_SCOPE WHERE viewer_code = persona_code AND is_self = TRUE")
    assert sorted(r["viewer_code"] for r in own) == sorted(people) and len(people) == 23


def test_summary_reconciles_with_v_dsr_day_and_v_tse_day_for_every_person(kpi):
    days = dsr_days()
    tdays = fetch("SELECT * FROM APP.V_TSE_DAY WHERE plan_date >= CAST(? AS DATE) AND plan_date <= CAST(? AS DATE)",
                  [START, END])
    rows = summary_rows()
    assert len(rows) == 23
    for viewer, members in scope_map().items():
        dsrs = {m["persona_code"] for m in members if m["role"] == "DSR"}
        tses = {m["persona_code"] for m in members if m["role"] == "TSE"}
        mine = [d for d in days if d["persona_code"] in dsrs]
        work = [d for d in mine if d["is_working_day"]]
        planned, genuine = sum(d["planned"] for d in work), sum(d["genuine_visits"] for d in work)
        wdays = sum(1 for d in work if d["planned"] > 0)
        met = sum(1 for d in mine if d["target_met"])
        t_work = [t for t in tdays if t["persona_code"] in tses and t["is_working_day"]]
        r = rows[viewer]
        assert (r["dsr_count"], r["planned"], r["genuine_visits"], r["working_days"], r["days_target_met"]) == \
               (len(dsrs), planned, genuine, wdays, met), viewer
        assert r["invalid_visits"] == sum(d["invalid_visits"] for d in mine), viewer
        assert r["adherence_pct"] == (pytest.approx(genuine / planned) if planned else None), viewer
        assert r["days_target_pct"] == (pytest.approx(met / wdays) if wdays else None), viewer
        assert (r["tse_planned"], r["tse_genuine"], r["tse_working_days"], r["tse_market_days"]) == (
            sum(t["planned"] for t in t_work), sum(t["genuine_visits"] for t in t_work), len(t_work),
            sum(1 for t in tdays if t["persona_code"] in tses and t["market_day"])), viewer
        assert (r["period_start"], r["period_end"]) == (START, END)


def test_the_month_to_date_window_includes_todays_partial_day(kpi):
    today_planned = sum(d["planned"] for d in dsr_days(END, END) if d["is_working_day"])
    assert today_planned > 0
    upto_yesterday = sum(d["planned"] for d in dsr_days(START, "2026-12-09") if d["is_working_day"])
    assert summary_rows()["GT001"]["planned"] == upto_yesterday + today_planned


def test_a_leader_equals_the_sum_of_its_direct_reports(kpi):
    rows = summary_rows()
    by_boss = {}
    for r in fetch("SELECT * FROM APP.V_KPI_BY_REPORT"):
        by_boss.setdefault(r["reports_to"], []).append(r)
    assert set(by_boss) == {p for p, r in rows.items() if r["role"] != "DSR"}
    for boss, kids in by_boss.items():
        for col in ("planned", "genuine_visits", "working_days", "days_target_met", "invalid_visits"):
            assert rows[boss][col] == sum(k[col] for k in kids), (boss, col)


def test_daily_reconciles_with_v_dsr_day_and_with_the_summary(kpi):
    days = fetch("SELECT * FROM APP.V_DSR_DAY")
    for viewer, members in scope_map().items():
        dsrs = {m["persona_code"] for m in members if m["role"] == "DSR"}
        exp = {}
        for d in days:
            if d["persona_code"] in dsrs:
                e = exp.setdefault(d["plan_date"], [0, 0, 0, 0, 0])
                if d["is_working_day"]:
                    e[0] += d["planned"]
                    e[1] += d["genuine_visits"]
                    e[2] += 1 if d["planned"] > 0 else 0
                e[3] += d["invalid_visits"]
                e[4] += 1 if d["target_met"] else 0
        got = {r["plan_date"]: r for r in fetch("SELECT * FROM APP.V_KPI_DAILY WHERE persona_code = ?", [viewer])}
        assert set(got) == set(exp), viewer
        for day, (planned, genuine, working, invalid, on_target) in exp.items():
            r = got[day]
            assert (r["planned"], r["genuine_visits"], r["dsrs_working"], r["invalid_visits"], r["dsrs_on_target"]) == \
                   (planned, genuine, working, invalid, on_target), (viewer, day)
            assert r["completion_pct"] == (pytest.approx(genuine / planned) if planned else None)
    mtd = fetch_one("SELECT SUM(planned) AS p, SUM(genuine_visits) AS g FROM APP.V_KPI_DAILY WHERE persona_code = 'GT001' "
                    "AND plan_date >= CAST(? AS DATE) AND plan_date <= CAST(? AS DATE)", [START, END])
    assert (mtd["p"], mtd["g"]) == (summary_rows()["GT001"]["planned"], summary_rows()["GT001"]["genuine_visits"])


def test_sales_reconciles_with_v_sales_mtd(kpi):
    sales = fetch("SELECT * FROM APP.V_SALES_MTD")
    for viewer, members in scope_map().items():
        dsrs = {m["persona_code"] for m in members if m["role"] == "DSR"}
        months = {}
        for s in sales:
            if s["persona_code"] in dsrs:
                m = months.setdefault(s["month_start"], [0, 0, 0, 0])
                m[0] += s["invoiced_value"]
                m[1] += s["target_value"]
                m[2] += s["bills"]
                m[3] += s["billed_outlets"]
        got = {r["month_start"]: r for r in fetch("SELECT * FROM APP.V_KPI_SALES WHERE persona_code = ?", [viewer])}
        assert set(got) == set(months), viewer
        for month, (inv, tgt, bills, outlets) in months.items():
            r = got[month]
            assert r["invoiced_value"] == pytest.approx(inv) and r["target_value"] == pytest.approx(tgt)
            assert (r["bills"], r["billed_outlets"]) == (bills, outlets)
            assert r["achievement_pct"] == (pytest.approx(inv / tgt) if tgt else None)
            assert r["is_current_month"] is (month == "2026-12-01")


def test_quality_reconciles_with_v_visit_quality_and_the_summary(kpi):
    q = fetch("SELECT * FROM APP.V_VISIT_QUALITY WHERE role = 'DSR' AND visit_date >= CAST(? AS DATE) "
              "AND visit_date <= CAST(? AS DATE)", [START, END])
    rows = {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_KPI_QUALITY")}
    for viewer, members in scope_map().items():
        dsrs = {m["persona_code"] for m in members if m["role"] == "DSR"}
        mine = [r for r in q if r["persona_code"] in dsrs]
        r = rows[viewer]
        for col in ("visits", "genuine", "invalid", "invalid_geofence", "invalid_mock", "invalid_too_short"):
            assert r[col] == sum(x[col] for x in mine), (viewer, col)
        assert r["invalid_pct"] == (pytest.approx(r["invalid"] / r["visits"]) if r["visits"] else None)
    assert rows["GT001"]["invalid"] == summary_rows()["GT001"]["invalid_visits"] == 64
    assert rows["GT001"]["invalid_mock"] == 3


# ------------------------------------------------------------------ targets and scope
def test_a_dsr_sees_only_their_own_row_with_the_66_percent_target(kpi):
    for view in VIEWS:
        assert {r["persona_code"] for r in seen(view, "DS005")} == {"DS005"}, view
    own = seen("V_KPI_SUMMARY", "DS005")[0]
    d = [x for x in dsr_days() if x["persona_code"] == "DS005" and x["is_working_day"]]
    assert own["target_pct"] == 0.66 and own["dsr_count"] == 1
    assert own["adherence_pct"] == pytest.approx(sum(x["genuine_visits"] for x in d) / sum(x["planned"] for x in d))
    assert own["on_target"] is (own["adherence_pct"] >= 0.66)
    assert own["tse_planned"] == 0


def test_other_roles_use_the_team_target_and_on_target_follows_it(kpi):
    for r in summary_rows().values():
        assert r["target_pct"] == (0.66 if r["role"] == "DSR" else 0.8), r["persona_code"]
        assert r["on_target"] is (None if not r["planned"] else r["adherence_pct"] >= r["target_pct"])
    assert summary_rows()["GT001"]["on_target"] is False and summary_rows()["DS007"]["on_target"] is True


@pytest.mark.parametrize("viewer", VIEWERS)
def test_each_role_sees_only_its_scope(kpi, viewer):
    scope = {m["persona_code"] for m in scope_map()[viewer]}
    for view in VIEWS:
        ids = {r["persona_code"] for r in seen(view, viewer)}
        assert ids <= scope, (view, ids - scope)
    for view in ("V_KPI_SUMMARY", "V_KPI_QUALITY", "V_KPI_OPEN"):
        assert {r["persona_code"] for r in seen(view, viewer)} == scope
    assert {r["persona_code"] for r in seen("V_KPI_BY_REPORT", viewer)} == scope - {"GT001"}
    # a manager cannot reach a sibling's team: AS003's scope has no AS004 / TS004 / DS007
    if viewer == "AS003":
        assert not {"AS004", "TS004", "DS007", "DS008"} & {r["persona_code"] for r in seen("V_KPI_SUMMARY", viewer)}


def test_direct_reports_are_found_with_reports_to(kpi):
    def reports(viewer):
        return sorted(r["persona_code"] for r in seen("V_KPI_BY_REPORT", viewer) if r["reports_to"] == viewer)
    assert reports("GT001") == ["CH001", "CH002"]
    assert reports("TS003") == ["DS005", "DS006"]
    assert reports("DS005") == []


# ------------------------------------------------------------------ open items
def test_open_items_count_the_team_and_drop_when_done(fresh_db):
    checklist.build("2026-12-10")
    t1 = tasks.create_task("TS003", "DS005", "Do the thing", "2026-12-10 18:00")
    tasks.create_task("AS003", "DS006", "Another", "2026-12-10 18:00")
    escalation.raise_escalation("R4", "DSR_Day", "DS005|2026-12-10", "DS005", "DS005", "TS003", 1, "late", "Notification")
    rows = {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_KPI_OPEN")}
    assert [rows[p]["pending_plans"] for p in ("DS005", "TS003", "AS003", "GT001", "DS006")] == [1, 1, 1, 1, 0]
    assert [rows[p]["open_tasks"] for p in ("DS005", "DS006", "TS003", "GT001", "DS007")] == [1, 1, 2, 2, 0]
    assert [rows[p]["open_escalations"] for p in ("DS005", "TS003", "GT001", "DS006")] == [1, 1, 1, 0]
    for viewer, members in scope_map().items():
        ids = [m["persona_code"] for m in members]
        marks = ", ".join("?" for _ in ids)
        n = fetch_one("SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE status = 'Open' AND checklist_date = "
                      f"CAST('2026-12-10' AS DATE) AND persona_code IN ({marks})", ids)["n"]
        assert rows[viewer]["unchecked_items"] == n, viewer
    assert rows["GT001"]["unchecked_items"] > 0
    tasks.update_task(t1["task_id"], "DS005", "done")
    assert fetch_one("SELECT open_tasks AS n FROM APP.V_KPI_OPEN WHERE persona_code = 'GT001'")["n"] == 1


# ------------------------------------------------------------------ zero cases
def test_zero_plan_days_and_empty_teams_do_not_crash(fresh_db):
    db.execute("DELETE FROM CORE.JOURNEY_PLAN WHERE persona_code = 'DS005' AND plan_date >= '2026-12-01'")
    r = fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS005'")
    assert r["planned"] == 0 and r["working_days"] == 0 and r["adherence_pct"] is None and r["on_target"] is None
    assert r["days_target_pct"] is None
    assert all(x["completion_pct"] is None for x in
               fetch("SELECT completion_pct FROM APP.V_KPI_DAILY WHERE persona_code = 'DS005' AND plan_date >= '2026-12-01'"))
    ts = fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'TS003'")
    assert ts["planned"] > 0 and ts["adherence_pct"] is not None                       # DS006 still counts
    db.execute("INSERT INTO CORE.HIERARCHY_MASTER SELECT 'AS099', persona_name, role, reports_to, cluster_code, rsm_code, "
               "asm_code, tse_code, distributor_code, employer, area, email, phone, join_date, status "
               "FROM CORE.HIERARCHY_MASTER WHERE persona_code = 'AS003'")
    empty = fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'AS099'")
    assert (empty["dsr_count"], empty["planned"], empty["working_days"]) == (0, 0, 0)
    assert empty["adherence_pct"] is None and empty["days_target_pct"] is None and empty["on_target"] is None
    assert fetch_one("SELECT * FROM APP.V_KPI_QUALITY WHERE persona_code = 'AS099'")["invalid_pct"] is None
    assert fetch_one("SELECT * FROM APP.V_KPI_OPEN WHERE persona_code = 'AS099'")["open_tasks"] == 0
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.V_KPI_SALES WHERE persona_code = 'AS099'")["n"] == 0
    assert fetch_one("SELECT adherence_pct AS a FROM APP.V_KPI_BY_REPORT WHERE persona_code = 'AS099'")["a"] is None


def test_zero_sales_target_gives_no_achievement_not_an_error(fresh_db):
    db.execute("UPDATE CORE.TARGETS SET target_value = 0 WHERE persona_code = 'DS005' AND target_month = '2026-12-01'")
    one = fetch_one("SELECT achievement_pct AS a FROM APP.V_KPI_SALES WHERE persona_code = 'DS005' AND is_current_month")
    assert one["a"] is None
    team = fetch_one("SELECT achievement_pct AS a FROM APP.V_KPI_SALES WHERE persona_code = 'TS003' AND is_current_month")
    assert team["a"] is not None


# ------------------------------------------------------------------ config, clock, apply_sql
def test_team_target_is_one_config_cell(fresh_db):
    assert fetch_one("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'KPI_TEAM_TARGET_PCT'")["value"] == "0.80"
    gt = lambda: fetch_one("SELECT target_pct AS t, on_target AS o FROM APP.V_KPI_SUMMARY WHERE persona_code = 'GT001'")
    assert gt() == {"t": 0.8, "o": False}
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '0.70' WHERE param_name = 'KPI_TEAM_TARGET_PCT'")
    assert gt() == {"t": 0.7, "o": True}
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'KPI_TEAM_TARGET_PCT'")
    assert gt()["t"] == 0.8                                                           # built-in fallback
    assert fetch_one("SELECT target_pct AS t FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS005'")["t"] == 0.66


def test_window_follows_the_demo_clock(fresh_db):
    clock.set_now("2026-12-04 10:00:00")
    r = fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'GT001'")
    assert (r["period_start"], r["period_end"]) == ("2026-12-01", "2026-12-04")
    assert r["planned"] == sum(d["planned"] for d in dsr_days(START, "2026-12-04") if d["is_working_day"])


def test_apply_sql_alone_adds_the_views_and_keeps_app_data_and_the_clock(fresh_db):
    tasks.create_task("TS003", "DS005", "Keep me", "2026-12-10 18:00")
    clock.set_now("2026-12-10 15:00:00")
    for view in VIEWS:
        db.execute(f"DROP VIEW APP.{view}")
    first = apply_sql.apply_all()
    assert apply_sql.apply_all() == first                                              # safe to run twice
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.TASKS")["n"] == 1
    assert clock.now() == "2026-12-10 15:00:00"
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'KPI_TEAM_TARGET_PCT'")["n"] == 1
    for view in VIEWS:
        assert fetch_one(f"SELECT COUNT(*) AS n FROM APP.{view}")["n"] > 0


# ------------------------------------------------------------------ AI whitelist
def test_ai_whitelist_has_the_three_summary_views_only(kpi):
    for view in ("V_KPI_SUMMARY", "V_KPI_BY_REPORT", "V_KPI_OPEN"):
        assert ask.validate_sql(f"SELECT persona_code FROM {view}").endswith("LIMIT 200")
    for view in ("V_KPI_DAILY", "V_KPI_SALES", "V_KPI_QUALITY"):                       # A12: allowed now, each joined to V_SCOPE (tests/test_a12.py)
        assert ask.validate_sql(f"SELECT persona_code FROM {view}").endswith("LIMIT 200")
    for view in ("V_KPI_ESCALATIONS",):                                               # still not allowed: it names people outside the team
        with pytest.raises(ask.SqlRejected, match="not one of the allowed views"):
            ask.validate_sql(f"SELECT persona_code FROM {view}")
    assert "V_KPI_SUMMARY" in ask.SCHEMA and "V_KPI_OPEN" in ask.SCHEMA


@pytest.mark.parametrize("view", ["V_KPI_SUMMARY", "V_KPI_BY_REPORT", "V_KPI_OPEN"])
def test_ai_queries_on_kpi_views_are_scoped_to_the_viewer(kpi, view):
    for viewer, expected in (("DS005", {"DS005"}), ("TS003", {"TS003", "DS005", "DS006"})):
        clean = ask.validate_sql(f"SELECT persona_code FROM {view} ORDER BY persona_code")
        scoped, params = ask.scope_sql(clean, viewer)
        got = {r["persona_code"] for r in ask._run(scoped, params)}
        assert got == expected - ({"GT001"} if view == "V_KPI_BY_REPORT" else set())
        assert ask.unwrap_sql(ask.shown_sql(scoped, viewer)) == clean                  # the CHAT_LOG cache still parses it
