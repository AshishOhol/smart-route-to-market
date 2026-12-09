"""A8b: completed-days score (Option B), roll-up, attendance, escalations, today, pace and engine/kpi.py scoping."""
import shutil

import pytest

from ai import ask
from core import db
from engine import clock, kpi
from engine._util import fetch, fetch_one
from engine.errors import BadInput, NotAllowed, NotFound
from loader import apply_sql

# The Option B table of the A8b plan (score = days at target on completed days, month to date at 12:00 on 10 Dec).
# Managers are the simple average of the scores directly under them. Pinned so a later change cannot move them silently.
SCORE_B = {"GT001": 81.5, "CH001": 100.0, "CH002": 63.1,
           "RS001": 100.0, "AS001": 100.0, "TS001": 100.0, "RS002": 100.0, "AS002": 100.0, "TS002": 100.0,
           "RS003": 67.9, "AS003": 67.9, "TS003": 67.9, "RS004": 58.3, "AS004": 58.3, "TS004": 58.3,
           "DS001": 100.0, "DS002": 100.0, "DS003": 100.0, "DS004": 100.0, "DS005": 85.7, "DS006": 50.0,
           "DS007": 100.0, "DS008": 16.7}
LEGACY = {"GT001": 71.4, "CH002": 55.6, "TS003": 61.5, "DS006": 40.0, "DS008": 14.3}      # A8 days_target_pct, includes today
SCORE_VIEWS = ["V_KPI_SUMMARY", "V_KPI_BY_REPORT"]


@pytest.fixture(scope="module")
def kp(test_db, tmp_path_factory):
    """One private read-only copy of the test database for the whole module."""
    path = tmp_path_factory.mktemp("kpi8b") / "kpi.duckdb"
    db.close()
    shutil.copy(test_db, path)
    original = db.duckdb_path
    db.duckdb_path = lambda: path
    db.close()
    yield path
    db.close()
    db.duckdb_path = original


def summary() -> dict:
    return {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_KPI_SUMMARY")}


def pct(value):
    return None if value is None else round(100 * value, 1)


def add_escalation(esc_id, rule, at, subject, from_p, to_p, step, status="Open", resolved=None):
    """One ESCALATION_LOG row (the table has no resolver column)."""
    db.execute("INSERT INTO APP.ESCALATION_LOG (escalation_id, rule_code, escalated_at, subject_type, subject_id, "
               "subject_persona, from_persona, to_persona, step, reason, status, resolved_at, email_id) "
               "VALUES (?, ?, ?, 'DSR_Day', ?, ?, ?, ?, ?, 'test', ?, ?, NULL)",
               [esc_id, rule, at, f"{subject}|{at[:10]}", subject, from_p, to_p, step, status, resolved])


# ------------------------------------------------------------------ the score (Option B) and the roll-up
def test_the_option_b_table_is_pinned_for_all_23_people(kp):
    got = {code: pct(r["score_pct"]) for code, r in summary().items()}
    assert got == SCORE_B
    for code, legacy in LEGACY.items():                                  # the legacy A8 column keeps the day in progress
        assert pct(summary()[code]["days_target_pct"]) == legacy


@pytest.mark.parametrize("code,expected", [("GT001", 81.5), ("CH002", 63.1), ("TS003", 67.9), ("DS006", 50.0)])
def test_the_dashboard_score_through_the_engine(kp, code, expected):
    assert pct(kpi.kpi_summary("GT001", code)["score_pct"]) == expected
    assert pct(fetch_one("SELECT score_pct FROM APP.V_KPI_BY_REPORT WHERE persona_code = ?", [code])["score_pct"]) == expected \
        if code != "GT001" else True


def test_a_dsr_score_is_days_at_target_over_completed_working_days(kp):
    days = fetch("SELECT persona_code, SUM(CASE WHEN target_met THEN 1 ELSE 0 END) AS met, "
                 "SUM(CASE WHEN is_working_day AND planned > 0 THEN 1 ELSE 0 END) AS wd FROM APP.V_DSR_DAY "
                 "WHERE plan_date >= '2026-12-01' AND plan_date < '2026-12-10' GROUP BY persona_code")
    rows = summary()
    assert len(days) == 8
    for d in days:
        r = rows[d["persona_code"]]
        assert (r["score_days_met"], r["score_days"]) == (d["met"], d["wd"])
        assert r["score_pct"] == pytest.approx(d["met"] / d["wd"]) and r["score_from"] is None
        assert str(r["score_through"])[:10] == "2026-12-09" and r["score_target_pct"] == 0.66


def test_every_manager_is_the_average_of_the_scores_directly_under_them(kp):
    rows = summary()
    for code, r in rows.items():
        if r["role"] == "DSR":
            continue
        below = [x["score_pct"] for x in rows.values() if x["reports_to"] == code and x["score_pct"] is not None]
        assert r["score_pct"] == pytest.approx(sum(below) / len(below)) and r["score_from"] == len(below)
    assert rows["CH002"]["score_pct"] == pytest.approx((rows["RS003"]["score_pct"] + rows["RS004"]["score_pct"]) / 2)
    assert rows["TS003"]["score_pct"] == pytest.approx((rows["DS005"]["score_pct"] + rows["DS006"]["score_pct"]) / 2)
    assert rows["GT001"]["score_pct"] == pytest.approx((rows["CH001"]["score_pct"] + rows["CH002"]["score_pct"]) / 2)


def test_score_on_target_uses_66_for_every_role_and_a8_on_target_is_untouched(kp):
    rows = summary()
    for r in rows.values():
        assert r["score_on_target"] == (r["score_pct"] >= 0.66) and r["score_target_pct"] == 0.66
    assert not rows["CH002"]["score_on_target"] and rows["CH001"]["score_on_target"] and rows["GT001"]["score_on_target"]
    assert rows["TS003"]["target_pct"] == 0.8 and rows["DS005"]["target_pct"] == 0.66            # A8 columns unchanged
    assert rows["TS003"]["on_target"] == (rows["TS003"]["adherence_pct"] >= 0.8)


def test_by_report_has_the_same_score_columns_as_the_summary(kp):
    rows = summary()
    cols = ["score_pct", "score_days_met", "score_days", "score_from", "score_through", "score_target_pct",
            "score_on_target", "score_trend_pts", "planned_done", "genuine_done", "completion_done_pct"]
    for r in fetch("SELECT * FROM APP.V_KPI_BY_REPORT"):
        assert all(r[c] == rows[r["persona_code"]][c] or (r[c] != r[c] and rows[r["persona_code"]][c] != rows[r["persona_code"]][c])
                   for c in cols)
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.V_KPI_BY_REPORT")["n"] == 22


def test_completion_counts_completed_days_only(kp):
    rows = summary()
    done = fetch("SELECT SUM(planned) AS p, SUM(genuine_visits) AS g FROM APP.V_DSR_DAY WHERE is_working_day "
                 "AND plan_date >= '2026-12-01' AND plan_date < '2026-12-10'")[0]
    gt = rows["GT001"]
    assert (gt["planned_done"], gt["genuine_done"]) == (done["p"], done["g"])
    assert gt["completion_done_pct"] == pytest.approx(done["g"] / done["p"]) and pct(gt["completion_done_pct"]) == 81.8
    assert gt["planned_done"] < gt["planned"] and gt["adherence_pct"] == pytest.approx(gt["genuine_visits"] / gt["planned"])


# ------------------------------------------------------------------ Option B boundaries and zero cases
def test_the_day_in_progress_counts_only_from_19_00(fresh_db):
    ds6 = lambda: fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS006'")
    daily = lambda: fetch_one("SELECT is_complete FROM APP.V_KPI_DAILY WHERE persona_code = 'DS006' AND plan_date = '2026-12-10'")
    clock.set_now("2026-12-10 18:59")
    assert (ds6()["score_days_met"], ds6()["score_days"]) == (2, 4) and not daily()["is_complete"]
    clock.set_now("2026-12-10 19:00")
    assert (ds6()["score_days_met"], ds6()["score_days"]) == (2, 5) and pct(ds6()["score_pct"]) == 40.0
    assert str(ds6()["score_through"])[:10] == "2026-12-10" and daily()["is_complete"]
    assert pct(fetch_one("SELECT score_pct FROM APP.V_KPI_SUMMARY WHERE persona_code = 'GT001'")["score_pct"]) != 81.5


def test_the_close_time_is_a_config_cell(fresh_db):
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '12:00' WHERE param_name = 'KPI_DAY_CLOSE_TIME'")
    assert fetch_one("SELECT score_days FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS006'")["score_days"] == 5


def test_no_completed_day_yet_gives_null_scores_and_no_error(fresh_db):
    clock.set_now("2026-12-01 12:00")
    rows = summary()
    assert all(r["score_pct"] is None and r["score_through"] is None and r["score_on_target"] is None for r in rows.values())
    card = kpi.kpi_summary("GT001")
    assert card["score_pct"] is None and card["score_trend"] is None


def test_the_trend_needs_two_completed_days(fresh_db):
    clock.set_now("2026-12-01 19:00")
    assert all(r["score_trend_pts"] is None for r in summary().values())       # only one completed day
    clock.set_now("2026-12-02 19:00")
    assert fetch_one("SELECT score_trend_pts FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS001'")["score_trend_pts"] is not None


def test_the_trend_in_points_and_its_label(kp):
    ds5, ds8, ds6 = (kpi.kpi_summary("GT001", c) for c in ("DS005", "DS008", "DS006"))
    assert ds5["score_trend_pts"] == pytest.approx(2.38, abs=0.01) and ds5["score_trend"] == "flat"
    assert ds8["score_trend_pts"] == pytest.approx(-3.33, abs=0.01) and ds8["score_trend"] == "flat"
    assert ds6["score_trend_pts"] == pytest.approx(0.0) and kpi.kpi_summary("GT001", "CH002")["score_trend"] == "flat"
    assert (kpi._trend(-16.7), kpi._trend(5.0), kpi._trend(5.1), kpi._trend(-5.01), kpi._trend(None)) == \
        ("down", "flat", "up", "down", None)


def test_empty_teams_and_zero_plan_days_do_not_crash(fresh_db):
    db.execute("INSERT INTO CORE.HIERARCHY_MASTER SELECT 'AS099', persona_name, role, reports_to, cluster_code, rsm_code, "
               "asm_code, tse_code, distributor_code, employer, area, email, phone, join_date, status "
               "FROM CORE.HIERARCHY_MASTER WHERE persona_code = 'AS003'")
    empty = fetch_one("SELECT * FROM APP.V_KPI_SUMMARY WHERE persona_code = 'AS099'")
    assert empty["score_pct"] is None and empty["score_from"] == 0 and empty["score_on_target"] is None
    assert empty["score_trend_pts"] is None and empty["completion_done_pct"] is None
    today = fetch_one("SELECT * FROM APP.V_KPI_TODAY WHERE persona_code = 'AS099'")
    assert (today["dsr_count"], today["planned_today"], today["target_today"]) == (0, 0, 0)
    assert today["completion_today"] is None and today["tse_planned_today"] is None
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '2026-12-07 19:00' WHERE param_name = 'DEMO_NOW'")
    ds6 = fetch_one("SELECT * FROM APP.V_KPI_DAILY WHERE persona_code = 'DS006' AND plan_date = '2026-12-07'")
    assert ds6["completion_pct"] is None and ds6["target_met"] is None and ds6["day_status"] == "Absent"


def test_a_dsr_with_no_working_day_has_a_null_score(fresh_db):
    db.execute("UPDATE CORE.ATTENDANCE_LOG SET status = 'Absent', day_start = NULL, day_end = NULL "
               "WHERE persona_code = 'DS007' AND att_date >= '2026-12-01'")
    r = fetch_one("SELECT score_pct, score_days FROM APP.V_KPI_SUMMARY WHERE persona_code = 'DS007'")
    assert r["score_pct"] is None and r["score_days"] in (0, None)
    ts4 = fetch_one("SELECT score_pct, score_from FROM APP.V_KPI_SUMMARY WHERE persona_code = 'TS004'")
    assert ts4["score_from"] == 1 and pct(ts4["score_pct"]) == 16.7                       # the average skips the NULL


# ------------------------------------------------------------------ daily
def test_daily_marks_the_day_in_progress_and_the_met_flag(kp):
    rows = kpi.kpi_daily("GT001", "DS005", "2026-12-01", "2026-12-10")
    by = {r["plan_date"]: r for r in rows}
    legacy = {r["plan_date"][:10]: r for r in fetch("SELECT * FROM APP.V_DSR_DAY WHERE persona_code = 'DS005'")}
    for day, r in by.items():
        v = legacy[day[:10]]
        assert r["target_met"] == v["target_met"] and r["target_visits"] == v["target"] and r["day_status"] == "Present"
        assert r["is_complete"] == (day < "2026-12-10")
    assert by["2026-12-10"]["target_visits"] == 20 and by["2026-12-10"]["genuine_visits"] == 7
    team = kpi.kpi_daily("GT001", "TS003", "2026-12-07", "2026-12-07")[0]
    assert team["target_met"] is None and team["day_status"] is None and team["target_visits"] == 18       # DS006 absent


def test_daily_default_window_and_bad_arguments(kp):
    rows = kpi.kpi_daily("GT001", "GT001")
    assert rows[0]["plan_date"] == "2026-12-01" and rows[-1]["plan_date"] == "2026-12-10"
    with pytest.raises(BadInput):
        kpi.kpi_daily("GT001", "GT001", "10/12/2026")
    with pytest.raises(BadInput):
        kpi.kpi_daily("GT001", "GT001", "2026-12-10", "2026-12-01")


# ------------------------------------------------------------------ scope in engine/kpi.py
def test_by_report_and_scope_per_role(kp):
    assert [r["persona_code"] for r in kpi.kpi_by_report("GT001")] == ["CH002", "CH001"]            # worst score first
    assert sorted(r["persona_code"] for r in kpi.kpi_by_report("CH001")) == ["RS001", "RS002"]
    assert [r["persona_code"] for r in kpi.kpi_by_report("AS003")] == ["TS003"]
    assert [r["persona_code"] for r in kpi.kpi_by_report("TS003")] == ["DS006", "DS005"]
    assert kpi.kpi_by_report("DS005") == []
    assert [r["persona_code"] for r in kpi.kpi_by_report("GT001", "CH002")] == ["RS004", "RS003"]
    assert kpi.kpi_summary("DS005")["persona_code"] == "DS005"


@pytest.mark.parametrize("viewer,other", [("TS003", "DS001"), ("DS005", "TS003"), ("AS003", "AS001"), ("CH001", "CH002"),
                                          ("RS003", "GT001")])
def test_outside_the_team_is_refused_by_every_function(kp, viewer, other):
    for call in (lambda: kpi.kpi_summary(viewer, other), lambda: kpi.kpi_by_report(viewer, other),
                 lambda: kpi.kpi_daily(viewer, other), lambda: kpi.attendance_today(viewer, other),
                 lambda: kpi.attendance_days(viewer, other), lambda: kpi.today_progress(viewer, other),
                 lambda: kpi.today_by_report(viewer, other), lambda: kpi.behind_pace(viewer, None, other)):
        with pytest.raises(NotAllowed):
            call()


def test_unknown_people_and_bad_arguments(kp):
    with pytest.raises(NotFound):
        kpi.kpi_summary("GT001", "XX999")
    with pytest.raises(NotFound):
        kpi.kpi_summary("XX999")
    with pytest.raises(BadInput):
        kpi.escalation_list("GT001", which="everything")
    with pytest.raises(BadInput):
        kpi.escalation_list("GT001", status="Closed")
    with pytest.raises(BadInput):
        kpi.escalation_list("GT001", limit=0)
    with pytest.raises(BadInput):
        kpi.behind_pace("GT001", "25:99")


# ------------------------------------------------------------------ attendance
def test_attendance_counts_reconcile_with_the_attendance_log(kp):
    raw = fetch("SELECT persona_code, status, COUNT(*) AS n FROM CORE.ATTENDANCE_LOG "
                "WHERE att_date >= '2026-12-01' AND att_date <= '2026-12-10' GROUP BY persona_code, status")
    count = {(r["persona_code"], r["status"]): r["n"] for r in raw}
    rows = fetch("SELECT * FROM APP.V_KPI_ATTENDANCE_MTD")
    assert len(rows) == 12 and {r["role"] for r in rows} == {"DSR", "TSE"}
    for r in rows:
        c = r["persona_code"]
        assert (r["present_days"], r["absent_days"], r["leave_days"]) == (
            count.get((c, "Present"), 0), count.get((c, "Absent"), 0), count.get((c, "Leave"), 0))


def test_planted_attendance_stories_show_up(kp):
    by = {r["persona_code"]: r for r in kpi.attendance_today("GT001")}
    assert by["DS006"]["absent_days"] == 3 and by["DS006"]["last_absent_date"] == "2026-12-09"
    assert by["DS002"]["absent_days"] == 1 and by["DS002"]["last_absent_date"] == "2026-12-09"
    assert by["DS008"]["absent_days"] == 1 and by["DS008"]["last_absent_date"] == "2026-12-07"
    assert by["DS004"]["late_days"] == 4 and by["DS004"]["is_late_today"] and by["DS004"]["day_start"][:16] == "2026-12-10 10:47"
    assert by["DS002"]["late_days"] == 1 and by["DS007"]["leave_days"] == 1 and by["TS002"]["leave_days"] == 1
    assert not any(r["absent_today"] or r["leave_today"] for r in by.values())      # nobody is absent on 10 Dec
    days = {d["att_date"]: d for d in kpi.attendance_days("GT001", "DS004")}
    assert [d for d in sorted(days) if days[d]["late_start"]] == ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]
    assert [d["att_date"] for d in kpi.attendance_days("GT001", "DS006") if d["status"] == "Absent"] == \
        ["2026-12-07", "2026-12-08", "2026-12-09"]
    ts2 = {d["att_date"]: d for d in kpi.attendance_days("GT001", "TS002")}["2026-12-04"]
    assert ts2["status"] == "Leave" and ts2["leave_type"] == "Sick" and ts2["day_start"] is not None
    assert {d["att_date"]: d for d in kpi.attendance_days("GT001", "DS007")}["2026-12-04"]["leave_type"] == "Earned"


def test_attendance_is_scoped_and_lists_only_people_below(kp):
    assert [r["persona_code"] for r in kpi.attendance_today("AS003")] == ["TS003", "DS005", "DS006"]
    assert [r["persona_code"] for r in kpi.attendance_today("TS003")] == ["DS005", "DS006"]
    assert kpi.attendance_today("DS005") == []
    assert [r["persona_code"] for r in kpi.attendance_today("AS002", only_issues=True)] == ["DS004"]
    assert kpi.attendance_today("GT001", only_issues=True)[0]["persona_code"] == "DS004"
    assert len(kpi.attendance_today("GT001")) == 12 and len(kpi.attendance_today("CH001")) == 6


def test_absent_and_leave_today_and_the_late_threshold_is_config(fresh_db):
    db.execute("UPDATE CORE.ATTENDANCE_LOG SET status = 'Absent', day_start = NULL, day_end = NULL "
               "WHERE persona_code = 'DS005' AND att_date = '2026-12-10'")
    db.execute("UPDATE CORE.ATTENDANCE_LOG SET status = 'Leave', day_start = NULL, day_end = NULL "
               "WHERE persona_code = 'DS006' AND att_date = '2026-12-10'")
    rows = {r["persona_code"]: r for r in kpi.attendance_today("AS003")}
    assert rows["DS005"]["absent_today"] and rows["DS005"]["today_status"] == "Absent" and rows["DS005"]["absent_days"] == 1
    assert rows["DS006"]["leave_today"] and rows["DS006"]["today_status"] == "Leave"
    assert [r["persona_code"] for r in kpi.attendance_today("AS003", only_issues=True)] == ["DS005", "DS006"]
    assert fetch_one("SELECT absent_today FROM APP.V_KPI_ATTENDANCE WHERE persona_code = 'DS005' AND att_date = '2026-12-10'")["absent_today"]
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '09:00' WHERE param_name = 'LATE_START_AFTER'")
    late = {r["persona_code"]: r["late_days"] for r in kpi.attendance_today("GT001")}
    assert late["DS001"] > 0 and late["DS004"] >= 4


# ------------------------------------------------------------------ escalations
def test_escalation_counts_and_lists_use_only_what_the_log_stores(fresh_db):
    add_escalation("ES900001", "R5", "2026-12-08 19:00", "DS008", "DS008", "TS004", 1, "Resolved", "2026-12-09 11:00")
    add_escalation("ES900002", "R5", "2026-12-09 19:00", "DS008", "DS008", "TS004", 1)
    add_escalation("ES900003", "R3", "2026-12-10 07:30", "DS008", "TS004", "AS004", 2)
    add_escalation("ES900004", "R4", "2026-12-09 11:00", "DS005", "DS005", "TS003", 1, "Resolved", "2026-12-10 09:00")
    counts = {r["persona_code"]: r for r in kpi.escalation_counts("GT001")}
    ts4, as4 = counts["TS004"], counts["AS004"]
    assert (ts4["received_total"], ts4["received_open"], ts4["received_resolved"], ts4["forwarded_onward"]) == (2, 1, 1, 1)
    assert (as4["received_total"], as4["received_open"], as4["forwarded_onward"]) == (1, 1, 0)
    assert ts4["oldest_open_hours"] == pytest.approx(17.0) and as4["oldest_open_hours"] == pytest.approx(4.5)
    assert counts["TS003"]["received_resolved"] == 1 and counts["DS008"]["received_total"] == 0
    assert [e["escalation_id"] for e in kpi.escalation_list("AS004", "received")] == ["ES900003"]
    held = kpi.escalation_list("AS004", "held_by_reports")
    assert [e["escalation_id"] for e in held] == ["ES900002", "ES900001"] and {e["to_persona"] for e in held} == {"TS004"}
    assert [e["escalation_id"] for e in kpi.escalation_list("TS004", "forwarded")] == ["ES900003"]
    assert [e["escalation_id"] for e in kpi.escalation_list("AS004", "held_by_reports", "Open")] == ["ES900002"]
    assert len(kpi.escalation_list("GT001", "held_by_reports", limit=1)) == 0
    assert len(kpi.escalation_list("RS004", "held_by_reports", limit=1)) == 1
    resolved = kpi.escalation_list("AS003", "held_by_reports", "Resolved")
    assert [e["escalation_id"] for e in resolved] == ["ES900004"] and resolved[0]["age_hours"] == pytest.approx(22.0)
    assert not any("resolved_by" in e for e in resolved)                       # the log has no resolver, so neither do we


def test_escalations_are_scoped_to_the_viewers_team(fresh_db):
    add_escalation("ES900001", "R5", "2026-12-09 19:00", "DS008", "DS008", "TS004", 1)
    assert counts_for("TS003") == [] and counts_for("TS004") == ["TS004"]
    assert kpi.escalation_list("TS003", "held_by_reports") == [] and kpi.escalation_list("DS008", "received") == []
    assert [r["persona_code"] for r in kpi.escalation_counts("DS005")] == ["DS005"]
    assert kpi.escalation_list("GT001", "received") == []                      # the GT001 holds nothing here


def counts_for(viewer):
    return [r["persona_code"] for r in kpi.escalation_counts(viewer) if r["received_total"]]


# ------------------------------------------------------------------ today
def test_today_reconciles_with_v_dsr_day_and_v_tse_day(kp):
    rows = {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_KPI_TODAY")}
    dsr = {r["persona_code"]: r for r in fetch("SELECT * FROM APP.V_DSR_DAY WHERE plan_date = '2026-12-10'")}
    scope = fetch("SELECT viewer_code, persona_code FROM APP.V_SCOPE WHERE role = 'DSR'")
    for viewer, row in rows.items():
        mine = [dsr[s["persona_code"]] for s in scope if s["viewer_code"] == viewer]
        assert row["dsr_count"] == len(mine) and row["planned_today"] == sum(d["planned"] for d in mine)
        assert row["genuine_today"] == sum(d["genuine_visits"] for d in mine)
        assert row["target_today"] == sum(d["target"] for d in mine)
        assert row["remaining_to_target"] == sum(max(d["target"] - d["genuine_visits"], 0) for d in mine)
        assert str(row["today"])[:10] == "2026-12-10"
    d5, t3 = rows["DS005"], rows["TS003"]
    assert (d5["planned_today"], d5["genuine_today"], d5["target_today"], d5["remaining_to_target"]) == (29, 7, 20, 13)
    assert d5["completion_today"] == pytest.approx(7 / 29) and d5["tse_count"] == 0 and d5["tse_genuine_today"] is None
    assert (t3["tse_genuine_today"], t3["tse_min_visits"], t3["tses_market_day"]) == (5, 10, 0)
    assert rows["GT001"]["dsr_count"] == 8 and rows["GT001"]["tse_count"] == 4 and rows["GT001"]["dsrs_not_checked_in"] == 0


def test_today_progress_and_by_report(kp):
    ds5 = kpi.today_progress("DS005")
    assert ds5["target_today"] == 20 and ds5["genuine_today"] == 7 and ds5["behind_pace"] is False
    assert ds5["expected_genuine"] == 8.0 and ds5["behind_pace_dsrs"] is None and ds5["as_of"].startswith("2026-12-10 12:00")
    ts3 = kpi.today_progress("TS003")
    assert ts3["tse_genuine_today"] == 5 and ts3["behind_pace"] is None and ts3["behind_pace_dsrs"] == 0
    assert kpi.today_progress("GT001")["behind_pace_dsrs"] == 1
    assert [r["persona_code"] for r in kpi.today_by_report("TS003")] == ["DS005", "DS006"]
    assert {r["persona_code"]: r["behind_pace"] for r in kpi.today_by_report("TS002")} == {"DS003": False, "DS004": True}


# ------------------------------------------------------------------ pace
def test_the_pace_rule(kp):
    assert kpi.expected_genuine(18, "12:00") == pytest.approx(7.2)         # (12:00 - 09:40) / (15:30 - 09:40) = 0.4
    assert kpi.expected_genuine(18, "09:00") == 0 and kpi.expected_genuine(18, "15:30") == 18
    assert kpi.expected_genuine(18, "18:00") == 18                          # after the window: the full target
    assert kpi.is_behind_pace(4, 18, "12:00") and not kpi.is_behind_pace(5.1, 18, "12:00")
    assert not kpi.is_behind_pace(0, 18, "09:30")                           # before the start nobody is behind


def test_behind_pace_at_noon_is_ds004_only_and_follows_the_time_and_config(fresh_db):
    flagged = kpi.behind_pace("GT001")
    assert [r["persona_code"] for r in flagged] == ["DS004"]
    r = flagged[0]
    assert (r["tse_code"], r["target"], r["genuine_visits"], r["expected_genuine"]) == ("TS002", 18, 4, 7.2)
    assert r["first_check_in"][:16] == "2026-12-10 10:52"
    assert kpi.behind_pace("GT001", "09:30") == [] and len(kpi.behind_pace("GT001", "16:00")) == 8
    assert [x["persona_code"] for x in kpi.behind_pace("TS002")] == ["DS004"] and kpi.behind_pace("TS003") == []
    assert kpi.behind_pace("DS004") == []
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '0' WHERE param_name = 'PACE_TOLERANCE'")
    assert [x["persona_code"] for x in kpi.behind_pace("GT001")] == ["DS004", "DS005", "DS006"]
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '0.30' WHERE param_name = 'PACE_TOLERANCE'")
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '18:15' WHERE param_name = 'PACE_END_TIME'")
    assert kpi.behind_pace("GT001") == []                                   # with day_end as the end nobody is flagged at noon


# ------------------------------------------------------------------ planted stories
def test_planted_stories_in_the_score_and_the_market_days(kp):
    rows = summary()
    assert pct(rows["DS006"]["score_pct"]) == 50.0 and pct(rows["DS006"]["days_target_pct"]) == 40.0
    assert pct(rows["DS008"]["score_pct"]) == 16.7 and pct(rows["DS008"]["days_target_pct"]) == 14.3
    assert (rows["TS004"]["tse_market_days"], rows["TS004"]["tse_working_days"]) == (0, 8)
    assert (rows["TS003"]["tse_market_days"], rows["TS001"]["tse_market_days"]) == (6, 6)


# ------------------------------------------------------------------ config, apply_sql, AI schema
def test_new_config_cells_exist_with_the_agreed_values(kp):
    cells = {r["param_name"]: r["value"] for r in fetch("SELECT param_name, value FROM CORE.CONFIG_THRESHOLD")}
    assert {k: cells[k] for k in ("KPI_SCORE_TARGET_PCT", "KPI_DAY_CLOSE_TIME", "KPI_TREND_FLAT_PTS", "PACE_START_TIME",
                                  "PACE_END_TIME", "PACE_TOLERANCE", "KPI_TEAM_TARGET_PCT", "LATE_START_AFTER")} == {
        "KPI_SCORE_TARGET_PCT": "0.66", "KPI_DAY_CLOSE_TIME": "19:00", "KPI_TREND_FLAT_PTS": "5", "PACE_START_TIME": "09:40",
        "PACE_END_TIME": "15:30", "PACE_TOLERANCE": "0.30", "KPI_TEAM_TARGET_PCT": "0.80", "LATE_START_AFTER": "10:30"}


def test_score_target_is_one_config_cell(fresh_db):
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '0.60' WHERE param_name = 'KPI_SCORE_TARGET_PCT'")
    r = fetch_one("SELECT score_target_pct AS t, score_on_target AS o FROM APP.V_KPI_SUMMARY WHERE persona_code = 'CH002'")
    assert r["t"] == 0.6 and r["o"] is True                                    # 63.1% passes a 60% target
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'KPI_SCORE_TARGET_PCT'")
    assert fetch_one("SELECT score_target_pct AS t FROM APP.V_KPI_SUMMARY WHERE persona_code = 'CH002'")["t"] == 0.66


def test_apply_sql_twice_keeps_data_and_adds_nothing_twice(fresh_db):
    db.execute("INSERT INTO APP.ESCALATION_LOG (escalation_id, rule_code, escalated_at, subject_type, subject_id, "
               "subject_persona, from_persona, to_persona, step, reason, status) VALUES ('ES900001', 'R4', '2026-12-10 11:00', "
               "'DSR_Day', 'DS004|2026-12-10', 'DS004', 'DS004', 'TS002', 1, 'x', 'Open')")
    apply_sql.apply_all()
    apply_sql.apply_all()
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG")["n"] == 1
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'PACE_TOLERANCE'")["n"] == 1
    assert clock.now().startswith("2026-12-10 12:00")


def test_the_ai_schema_text_has_the_score_columns_for_two_views_only(kp):
    lines = {line.split("(")[0]: line for line in ask.SCHEMA.splitlines() if line.startswith("V_")}
    for view in ("V_KPI_SUMMARY", "V_KPI_BY_REPORT"):
        assert "score_pct" in lines[view] and "score_on_target" in lines[view] and "score_trend_pts" in lines[view]
        assert "legacy" in lines[view].lower()
    assert "score_pct" not in lines["V_KPI_OPEN"]
    assert ask.VIEWS == ["V_DSR_DAY", "V_TSE_DAY", "V_TEAM_CHECKLIST", "V_SALES_MTD", "V_VISIT_QUALITY", "V_KPI_SUMMARY",
                         "V_KPI_BY_REPORT", "V_KPI_OPEN", "V_KPI_AREA", "V_KPI_QUALITY", "V_KPI_SALES", "V_KPI_TODAY", "V_KPI_DAILY",
                         "V_KPI_ATTENDANCE", "V_KPI_ATTENDANCE_MTD", "V_KPI_ESCALATION_COUNTS", "V_KPI_OUTLETS", "V_SCOPE"]    # A10c V_KPI_AREA, A12 eight more
    ask.validate_sql("SELECT persona_code, score_pct FROM V_KPI_SUMMARY")
    for view in ("V_KPI_ESCALATIONS",):                  # A12: the other four are allowed now (each joined to V_SCOPE)
        with pytest.raises(Exception):
            ask.validate_sql(f"SELECT * FROM {view}")
