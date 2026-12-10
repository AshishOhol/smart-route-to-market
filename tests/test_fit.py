"""ai/fit.py: the fit check for model-written SQL. Pure text checks, no database, no model."""
import pytest

from ai import fit

# ---- correct answers: the check must NOT flag any of these -------------------------------------------------------
GOOD = [
    ("Who was late this month?",
     "SELECT x.persona_code, x.persona_name, x.late_days AS late_starts FROM V_KPI_ATTENDANCE_MTD x WHERE x.late_days > 0 ORDER BY x.late_days DESC"),
    ("Which DSRs had the most invalid visits in December?",
     "SELECT persona_code, SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY WHERE role = 'DSR' AND visit_date >= DATE '2026-12-01' "
     "GROUP BY persona_code ORDER BY 2 DESC"),
    ("Who sold the most this month?",
     "SELECT x.persona_code, n.persona_name, x.invoiced_value FROM V_KPI_SALES x JOIN V_SCOPE n ON n.persona_code = x.persona_code "
     "WHERE x.is_current_month ORDER BY x.invoiced_value DESC"),
    ("What is the score of each person under me?",
     "SELECT persona_code, persona_name, score_pct FROM V_KPI_BY_REPORT"),
    ("Who is above the score target?",
     "SELECT persona_code, persona_name, score_pct, score_on_target FROM V_KPI_SUMMARY WHERE score_on_target = TRUE"),
    ("How many outlets were missed last week?",
     "SELECT SUM(planned - genuine_visits) AS missed_outlets FROM V_DSR_DAY WHERE is_working_day = TRUE AND plan_date >= DATE '2026-11-30' "
     "AND plan_date <= DATE '2026-12-06'"),
    ("How many absent days did DS005 have?",
     "SELECT absent_days FROM V_KPI_ATTENDANCE_MTD WHERE persona_code = 'DS005'"),
    ("Who is absent today?",
     "SELECT persona_code, persona_name FROM V_KPI_ATTENDANCE WHERE absent_today = TRUE"),
    ("What percent of visits were invalid?",
     "SELECT ROUND(100.0 * SUM(invalid) / NULLIF(SUM(visits), 0)) AS invalid_pct FROM V_VISIT_QUALITY"),
    ("Which area had the most missed outlets?",
     "SELECT a.area, SUM(x.planned) AS planned, SUM(x.genuine_visits) AS genuine, SUM(x.planned - x.genuine_visits) AS missed "
     "FROM V_DSR_DAY x JOIN V_KPI_AREA a ON a.persona_code = x.persona_code AND a.beat_code = x.beat_code "
     "WHERE x.is_working_day = TRUE GROUP BY a.area ORDER BY missed DESC"),
    ("Which TSEs had a market day yesterday?",
     "SELECT persona_code FROM V_TSE_DAY WHERE market_day = TRUE AND plan_date = DATE '2026-12-09'"),
    ("How many escalations are open?",
     "SELECT SUM(received_open) AS open_escalations FROM V_KPI_ESCALATION_COUNTS"),
    ("Who has open tasks?",
     "SELECT persona_code, persona_name, open_tasks FROM V_KPI_OPEN WHERE open_tasks > 0"),
    ("Which DSR has the most leave days?",
     "WITH t AS (SELECT persona_code, SUM(leave_days) AS leave_days FROM V_KPI_ATTENDANCE_MTD GROUP BY persona_code) "
     "SELECT t.persona_code, n.persona_name, t.leave_days FROM t JOIN V_SCOPE n ON n.persona_code = t.persona_code ORDER BY t.leave_days DESC"),
    ("Which day had the most invalid visits?",
     "SELECT visit_date, SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY GROUP BY visit_date ORDER BY invalid_visits DESC"),
    ("Which beat does DS005 cover on Monday?",
     "SELECT beat_code, beat_name, area FROM V_KPI_AREA WHERE persona_code = 'DS005' AND weekday_iso = 1"),
    ("What is the checklist completion of my team today?",
     "SELECT persona_code, completion_pct FROM V_TEAM_CHECKLIST WHERE checklist_date = DATE '2026-12-10'"),
    ("How many visits did the team make today?",
     "SELECT genuine_today FROM V_KPI_TODAY WHERE persona_code = 'AS003'"),
]


@pytest.mark.parametrize("question, sql", GOOD, ids=[q for q, _ in GOOD])
def test_correct_answers_are_not_flagged(question, sql):
    result = fit.check(question, sql)
    assert result.ok, result.problems
    assert result.tier == "model"


# ---- fit problems: the check must flag these -----------------------------------------------------------------------
BAD = [
    ("Who was late this month?", "SELECT persona_code, SUM(invalid) AS invalid FROM V_VISIT_QUALITY GROUP BY persona_code", "late"),
    ("Which DSR sold the most this month?", "SELECT SUM(invoiced_value) AS invoiced_value FROM V_KPI_SALES", "no person column"),
    ("What is my team's score?", "SELECT adherence_pct FROM V_KPI_SUMMARY WHERE persona_code = 'AS003'", "older target columns"),
    ("How many outlets were missed last week?", "SELECT SUM(planned) AS planned FROM V_DSR_DAY WHERE is_working_day", "missed outlets"),
    ("How many outlets were missed last week?", "SELECT SUM(planned - genuine_visits) AS missed FROM V_DSR_DAY", "missed outlets"),
    ("What is the invalid rate of the team?", "SELECT SUM(invalid) AS invalid FROM V_VISIT_QUALITY", "percentage or rate"),
    ("Which area is worst on invalid visits?", "SELECT SUM(invalid) AS invalid FROM V_VISIT_QUALITY", "area or beat"),
    ("Which day had the most invalid visits?", "SELECT SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY", "date column"),
    ("Who has open tasks?", "SELECT SUM(pending_plans) AS n FROM V_KPI_OPEN", "open_tasks"),
    ("Who is absent today?", "SELECT COUNT(*) AS n FROM V_KPI_ATTENDANCE WHERE absent_today", "no person column"),
]


@pytest.mark.parametrize("question, sql, word", BAD, ids=[f"{q[:28]}|{w}" for q, _, w in BAD])
def test_misfits_are_flagged(question, sql, word):
    result = fit.check(question, sql)
    assert not result.ok
    assert any(word in p for p in result.problems), result.problems
    assert result.tier == "model"


# ---- what it cannot catch (stated plainly; these pass on purpose) -----------------------------------------------------
def test_wrong_date_window_passes():
    q, sql = "How many invalid visits last week?", "SELECT SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY WHERE visit_date >= DATE '2026-09-01'"
    assert fit.check(q, sql).ok                                    # window is wrong (since September), not detectable


def test_wrong_person_filter_passes():
    q, sql = "How many invalid visits did DS008 have?", "SELECT SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY WHERE persona_code = 'DS001'"
    assert fit.check(q, sql).ok


def test_wrong_grain_and_double_count_pass():
    q = "Who has the most invalid visits?"
    sql = "SELECT persona_code, invalid_visits FROM V_KPI_SUMMARY ORDER BY invalid_visits DESC"       # leader roll-up rows mixed with DSRs
    assert fit.check(q, sql).ok


def test_tier_never_becomes_certified():
    assert fit.check("Who was late?", GOOD[0][1]).tier == "model"
    assert "not certified" in fit.LIMITS and "wrong filter" in fit.LIMITS


# ---- the outer SELECT reader ------------------------------------------------------------------------------------------------
def test_outer_columns_alias_prefix_and_literal_comma():
    sql = "SELECT x.persona_code, 'a,b' AS tag, SUM(x.planned) AS planned_total, COALESCE(x.target, 0) FROM V_DSR_DAY x"
    assert fit.outer_columns(sql)[:3] == ["persona_code", "tag", "planned_total"]


def test_outer_columns_cte_takes_the_main_select():
    sql = "WITH t AS (SELECT persona_code, x FROM V_DSR_DAY) SELECT t.persona_code AS who, t.x FROM t"
    assert fit.outer_columns(sql) == ["who", "x"]


def test_select_star_cannot_be_judged_so_it_is_not_flagged_for_the_person_rule():
    assert fit.outer_columns("SELECT * FROM V_KPI_OPEN") is None
    assert fit.check("Who has open tasks?", "SELECT * FROM V_KPI_OPEN WHERE open_tasks > 0").ok


def test_check_result_reads_columns_from_rows():
    rows = [{"persona_code": "DS008", "invalid_visits": 41}]
    assert fit.check_result("Who has the most invalid visits?", "SELECT 1 AS invalid_visits FROM V_VISIT_QUALITY", rows).ok
    assert not fit.check_result("Who has the most invalid visits?", "SELECT 1 AS invalid_visits FROM V_VISIT_QUALITY", [{"invalid_visits": 41}]).ok


# ---- double counting: SUM / COUNT / AVG over a team view that has a row for every level ---------------------------------
ROLLUP_BAD = [
    ("What are the total sales this month?", "SELECT SUM(invoiced_value) AS total_sales FROM V_KPI_SALES WHERE is_current_month = TRUE", "V_KPI_SALES"),
    ("How many genuine visits has the team made?", "SELECT SUM(genuine_visits) AS genuine_visits FROM V_KPI_SUMMARY", "V_KPI_SUMMARY"),
    ("How many invalid visits are there in total?", "SELECT SUM(invalid) AS invalid_visits FROM V_KPI_QUALITY", "V_KPI_QUALITY"),
    ("How many outlets are planned today?", "SELECT SUM(planned_today) AS planned FROM V_KPI_TODAY", "V_KPI_TODAY"),
    ("How many outlets were planned on 9 Dec?", "SELECT SUM(planned) AS planned FROM V_KPI_DAILY WHERE plan_date = DATE '2026-12-09'", "V_KPI_DAILY"),
    ("What is the average score?", "SELECT ROUND(AVG(score_pct) * 100) AS avg_score FROM V_KPI_BY_REPORT", "V_KPI_BY_REPORT"),
    ("How many DSRs are there?", "SELECT SUM(dsr_count) AS dsrs FROM V_KPI_SUMMARY", "V_KPI_SUMMARY"),
    ("Total sales per month?", "SELECT month_start, SUM(invoiced_value) AS sales FROM V_KPI_SALES GROUP BY month_start", "V_KPI_SALES"),
    ("Total sales this month?", "SELECT SUM(x.invoiced_value) AS sales FROM V_KPI_SALES x JOIN V_SCOPE n ON n.persona_code = x.persona_code", "V_KPI_SALES"),
    ("Total sales this month?", "SELECT SUM(t.v) AS sales FROM (SELECT invoiced_value AS v FROM V_KPI_SALES) t", "V_KPI_SALES"),
]


@pytest.mark.parametrize("question, sql, view", ROLLUP_BAD, ids=[f"{v}|{q[:25]}" for q, _, v in ROLLUP_BAD])
def test_summing_a_rollup_view_is_flagged(question, sql, view):
    problems = fit.rollup_problems(sql)
    assert problems and view in problems[0] and "several times" in problems[0]
    result = fit.check(question, sql)
    assert not result.ok and any("several times" in p for p in result.problems) and result.tier == "model"


ROLLUP_GOOD = [
    ("Total sales this month?", "SELECT SUM(invoiced_value) AS sales FROM V_KPI_SALES WHERE is_current_month = TRUE AND role = 'DSR'"),
    ("Total sales this month?", "SELECT SUM(x.invoiced_value) AS sales FROM V_KPI_SALES x WHERE x.is_current_month AND x.role IN ('DSR')"),
    ("Total sales this month?", "SELECT SUM(invoiced_value) AS sales FROM V_SALES_MTD WHERE month_start = DATE '2026-12-01'"),
    ("What are the team's sales this month?", "SELECT invoiced_value FROM V_KPI_SALES WHERE persona_code = 'AS003' AND is_current_month = TRUE"),
    ("What are my sales per month?", "SELECT month_start, SUM(invoiced_value) AS sales FROM V_KPI_SALES WHERE persona_code = 'GT001' GROUP BY month_start"),
    ("Who sold the most per person?", "SELECT persona_code, persona_name, SUM(invoiced_value) AS sales FROM V_KPI_SALES GROUP BY persona_code, persona_name ORDER BY sales DESC"),
    ("Total sales by role?", "SELECT role, SUM(invoiced_value) AS sales FROM V_KPI_SALES GROUP BY role"),
    ("How many visits did the DSRs plan today?", "SELECT SUM(planned_today) AS planned FROM V_KPI_TODAY WHERE persona_code IN (SELECT persona_code FROM V_SCOPE WHERE role = 'DSR')"),
    ("How many genuine visits did the ASMs' teams make?", "SELECT SUM(genuine_visits) AS genuine_visits FROM V_KPI_SUMMARY x JOIN V_SCOPE n ON n.persona_code = x.persona_code WHERE n.role = 'ASM'"),
    ("Planned outlets on 9 Dec?", "SELECT SUM(planned) AS planned FROM V_DSR_DAY WHERE plan_date = DATE '2026-12-09' AND is_working_day = TRUE"),
    ("Highest score?", "SELECT MAX(score_pct) AS best_score FROM V_KPI_SUMMARY WHERE role = 'DSR'"),
    ("What is the team's score?", "SELECT score_pct FROM V_KPI_BY_REPORT WHERE reports_to = 'AS003'"),
    ("How many people report to me?", "SELECT COUNT(*) AS n FROM V_SCOPE WHERE role = 'DSR'"),
    ("Total invalid visits of the direct reports?", "SELECT SUM(invalid) AS invalid_visits FROM V_KPI_QUALITY WHERE reports_to = 'AS003'"),
]


@pytest.mark.parametrize("question, sql", ROLLUP_GOOD, ids=[f"{i}|{q[:30]}" for i, (q, _) in enumerate(ROLLUP_GOOD)])
def test_filtered_or_grained_rollup_reads_are_not_flagged(question, sql):
    assert fit.rollup_problems(sql) == []
    assert not any("several times" in p for p in fit.check(question, sql).problems)


def test_a_join_is_not_a_filter():
    sql = "SELECT SUM(x.invoiced_value) AS s FROM V_KPI_SALES x JOIN V_SCOPE n ON n.persona_code = x.persona_code AND n.role = x.role"
    assert fit.rollup_problems(sql)                        # persona_code = x.persona_code / role = x.role compare columns, not a literal


def test_limits_text_names_the_example():
    assert "24,235,748" in fit.LIMITS and "4,039,291" in fit.LIMITS


# ---- V_KPI_OPEN: a roll-up where "role = 'DSR'" is NOT the fix (leaders hold items of their own) ---------------------------
def test_v_kpi_open_summed_is_flagged_even_with_a_dsr_filter():
    assert fit.rollup_problems("SELECT SUM(open_tasks) AS n FROM V_KPI_OPEN")
    wrong_fix = "SELECT SUM(open_tasks) AS n FROM V_KPI_OPEN WHERE role = 'DSR'"           # 5, not the true 9
    problems = fit.rollup_problems(wrong_fix)
    assert problems and "V_KPI_OPEN" in problems[0] and "leader's own row" in problems[0]
    assert fit.rollup_problems("SELECT SUM(x.open_tasks) AS n FROM V_KPI_OPEN x WHERE x.persona_code IN (SELECT persona_code FROM V_SCOPE WHERE role = 'DSR')")


@pytest.mark.parametrize("sql", [
    "SELECT open_tasks FROM V_KPI_OPEN WHERE persona_code = 'GT001'",
    "SELECT persona_code, SUM(open_tasks) AS open_tasks FROM V_KPI_OPEN GROUP BY persona_code",
    "SELECT SUM(open_tasks) AS n FROM V_KPI_OPEN WHERE reports_to = 'AS003'",
    "SELECT persona_code, persona_name, open_tasks FROM V_KPI_OPEN WHERE open_tasks > 0 ORDER BY open_tasks DESC",
    "SELECT role, SUM(open_tasks) AS n FROM V_KPI_OPEN GROUP BY role",
])
def test_v_kpi_open_single_row_or_grouped_reads_are_not_flagged(sql):
    assert fit.rollup_problems(sql) == []


# ---- views that hold independent rows (audit in docs/ai_logic.md section 10): summing them is right, never flagged ----------
INDEPENDENT = [
    "SELECT SUM(planned) AS n FROM V_DSR_DAY", "SELECT SUM(genuine_visits) AS n FROM V_TSE_DAY", "SELECT SUM(items_total) AS n FROM V_TEAM_CHECKLIST",
    "SELECT SUM(invoiced_value) AS n FROM V_SALES_MTD", "SELECT SUM(visits) AS n FROM V_VISIT_QUALITY", "SELECT SUM(planned_outlets) AS n FROM V_KPI_AREA",
    "SELECT COUNT(*) AS n FROM V_KPI_ATTENDANCE", "SELECT SUM(late_days) AS n FROM V_KPI_ATTENDANCE_MTD",
    "SELECT SUM(received_total) AS n FROM V_KPI_ESCALATION_COUNTS", "SELECT COUNT(*) AS n FROM V_SCOPE",
]


@pytest.mark.parametrize("sql", INDEPENDENT, ids=[s.split(" FROM ")[1] for s in INDEPENDENT])
def test_independent_views_are_never_flagged(sql):
    assert fit.rollup_problems(sql) == []


def test_every_flagged_view_is_in_the_audit():
    assert set(fit.ROLLUP_VIEWS) == {"V_KPI_SALES", "V_KPI_SUMMARY", "V_KPI_BY_REPORT", "V_KPI_QUALITY", "V_KPI_TODAY", "V_KPI_DAILY", "V_KPI_OPEN"}
    assert fit.NO_ROLE_FIX <= set(fit.ROLLUP_VIEWS)
