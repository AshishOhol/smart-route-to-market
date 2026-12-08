-- A8: KPI views for the role-based Dashboard (CONTRACT.md Part 2, 2.7 to 2.12). Schema APP, plain ANSI SQL, no new tables.
-- Row meaning: persona_code = the person whose TEAM the row covers (a DSR's team is only themselves).
-- Scope: JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?  (own row = persona_code = viewer).
-- Every row only aggregates the subtree of its persona_code, so it never shows more than the viewer's own scope.
-- Population: the DSRs in scope. A TSE's own visits appear only as the tse_ columns of V_KPI_SUMMARY.
-- Window: month to date on the demo clock (CONFIG_THRESHOLD.DEMO_NOW), including the partial current day, like ai/summary.py.
-- Every ratio is NULL when its denominator is 0. Avoid semicolons inside comments (loader/apply_sql.py splits on them).

-- 2.7 V_KPI_SUMMARY: one row per person, month to date
CREATE OR REPLACE VIEW APP.V_KPI_SUMMARY AS
WITH win AS (
    SELECT CAST(DATE_TRUNC('month', CAST(CAST(c.value AS TIMESTAMP) AS DATE)) AS DATE) AS period_start,
           CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS period_end
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
cfg AS (
    SELECT COALESCE((SELECT CAST(c.value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'DSR_MIN_COMPLETION_PCT'), 0.66) AS dsr_target,
           COALESCE((SELECT CAST(c.value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'KPI_TEAM_TARGET_PCT'), 0.8) AS team_target
),
dsr AS (
    SELECT d.persona_code,
           SUM(CASE WHEN d.is_working_day THEN d.planned ELSE 0 END) AS planned,
           SUM(CASE WHEN d.is_working_day THEN d.genuine_visits ELSE 0 END) AS genuine_visits,
           SUM(CASE WHEN d.is_working_day AND d.planned > 0 THEN 1 ELSE 0 END) AS working_days,
           SUM(CASE WHEN d.target_met THEN 1 ELSE 0 END) AS days_target_met,
           SUM(d.invalid_visits) AS invalid_visits
    FROM APP.V_DSR_DAY d
    JOIN win w ON d.plan_date >= w.period_start AND d.plan_date <= w.period_end
    GROUP BY d.persona_code
),
dsr_roll AS (
    SELECT s.viewer_code,
           COUNT(*) AS dsr_count,
           SUM(COALESCE(d.planned, 0)) AS planned,
           SUM(COALESCE(d.genuine_visits, 0)) AS genuine_visits,
           SUM(COALESCE(d.working_days, 0)) AS working_days,
           SUM(COALESCE(d.days_target_met, 0)) AS days_target_met,
           SUM(COALESCE(d.invalid_visits, 0)) AS invalid_visits
    FROM APP.V_SCOPE s
    LEFT JOIN dsr d ON d.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code
),
tse AS (
    SELECT t.persona_code,
           SUM(CASE WHEN t.is_working_day THEN t.planned ELSE 0 END) AS planned,
           SUM(CASE WHEN t.is_working_day THEN t.genuine_visits ELSE 0 END) AS genuine_visits,
           SUM(CASE WHEN t.is_working_day THEN 1 ELSE 0 END) AS working_days,
           SUM(CASE WHEN t.market_day THEN 1 ELSE 0 END) AS market_days
    FROM APP.V_TSE_DAY t
    JOIN win w ON t.plan_date >= w.period_start AND t.plan_date <= w.period_end
    GROUP BY t.persona_code
),
tse_roll AS (
    SELECT s.viewer_code,
           SUM(COALESCE(t.planned, 0)) AS planned,
           SUM(COALESCE(t.genuine_visits, 0)) AS genuine_visits,
           SUM(COALESCE(t.working_days, 0)) AS working_days,
           SUM(COALESCE(t.market_days, 0)) AS market_days
    FROM APP.V_SCOPE s
    LEFT JOIN tse t ON t.persona_code = s.persona_code
    WHERE s.role = 'TSE'
    GROUP BY s.viewer_code
),
base AS (
    SELECT h.persona_code, h.persona_name, h.role, h.reports_to,
           w.period_start, w.period_end,
           CAST(COALESCE(r.dsr_count, 0) AS INTEGER) AS dsr_count,
           CAST(COALESCE(r.planned, 0) AS INTEGER) AS planned,
           CAST(COALESCE(r.genuine_visits, 0) AS INTEGER) AS genuine_visits,
           CAST(COALESCE(r.working_days, 0) AS INTEGER) AS working_days,
           CAST(COALESCE(r.days_target_met, 0) AS INTEGER) AS days_target_met,
           CAST(COALESCE(r.invalid_visits, 0) AS INTEGER) AS invalid_visits,
           CASE WHEN h.role = 'DSR' THEN k.dsr_target ELSE k.team_target END AS target_pct,
           CAST(COALESCE(x.planned, 0) AS INTEGER) AS tse_planned,
           CAST(COALESCE(x.genuine_visits, 0) AS INTEGER) AS tse_genuine,
           CAST(COALESCE(x.working_days, 0) AS INTEGER) AS tse_working_days,
           CAST(COALESCE(x.market_days, 0) AS INTEGER) AS tse_market_days
    FROM CORE.HIERARCHY_MASTER h
    CROSS JOIN win w
    CROSS JOIN cfg k
    LEFT JOIN dsr_roll r ON r.viewer_code = h.persona_code
    LEFT JOIN tse_roll x ON x.viewer_code = h.persona_code
)
SELECT persona_code, persona_name, role, reports_to, period_start, period_end, dsr_count,
       planned, genuine_visits,
       CASE WHEN planned > 0 THEN CAST(genuine_visits AS DOUBLE) / planned END AS adherence_pct,
       working_days, days_target_met,
       CASE WHEN working_days > 0 THEN CAST(days_target_met AS DOUBLE) / working_days END AS days_target_pct,
       invalid_visits,
       target_pct,
       CASE WHEN planned > 0 THEN (CAST(genuine_visits AS DOUBLE) / planned) >= target_pct END AS on_target,
       tse_planned, tse_genuine, tse_working_days, tse_market_days
FROM base;

-- 2.8 V_KPI_DAILY: one row per person per date (all dates), for trend charts
CREATE OR REPLACE VIEW APP.V_KPI_DAILY AS
WITH day_roll AS (
    SELECT s.viewer_code AS persona_code,
           d.plan_date,
           SUM(CASE WHEN d.is_working_day AND d.planned > 0 THEN 1 ELSE 0 END) AS dsrs_working,
           SUM(CASE WHEN d.is_working_day THEN d.planned ELSE 0 END) AS planned,
           SUM(CASE WHEN d.is_working_day THEN d.genuine_visits ELSE 0 END) AS genuine_visits,
           SUM(d.invalid_visits) AS invalid_visits,
           SUM(CASE WHEN d.target_met THEN 1 ELSE 0 END) AS dsrs_on_target
    FROM APP.V_SCOPE s
    JOIN APP.V_DSR_DAY d ON d.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code, d.plan_date
)
SELECT persona_code, plan_date,
       CAST(dsrs_working AS INTEGER) AS dsrs_working,
       CAST(planned AS INTEGER) AS planned,
       CAST(genuine_visits AS INTEGER) AS genuine_visits,
       CAST(invalid_visits AS INTEGER) AS invalid_visits,
       CASE WHEN planned > 0 THEN CAST(genuine_visits AS DOUBLE) / planned END AS completion_pct,
       CAST(dsrs_on_target AS INTEGER) AS dsrs_on_target
FROM day_roll;

-- 2.9 V_KPI_BY_REPORT: V_KPI_SUMMARY rows for ranking charts. Direct reports of a viewer = reports_to = viewer
CREATE OR REPLACE VIEW APP.V_KPI_BY_REPORT AS
SELECT persona_code, persona_name, role, reports_to,
       planned, genuine_visits, adherence_pct, working_days, days_target_met, days_target_pct,
       invalid_visits, target_pct, on_target
FROM APP.V_KPI_SUMMARY
WHERE reports_to IS NOT NULL;

-- 2.10 V_KPI_SALES: one row per person per month (sum over the DSRs in scope, from V_SALES_MTD)
CREATE OR REPLACE VIEW APP.V_KPI_SALES AS
WITH win AS (
    SELECT CAST(DATE_TRUNC('month', CAST(CAST(c.value AS TIMESTAMP) AS DATE)) AS DATE) AS period_start
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
roll AS (
    SELECT s.viewer_code, m.month_start,
           SUM(m.ordered_value) AS ordered_value,
           SUM(m.invoiced_value) AS invoiced_value,
           SUM(m.target_value) AS target_value,
           SUM(m.bills) AS bills,
           SUM(m.target_bills) AS target_bills,
           SUM(m.billed_outlets) AS billed_outlets,
           SUM(m.target_billed_outlets) AS target_billed_outlets
    FROM APP.V_SCOPE s
    JOIN APP.V_SALES_MTD m ON m.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code, m.month_start
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to,
       r.month_start,
       COALESCE(r.month_start = w.period_start, FALSE) AS is_current_month,
       r.ordered_value, r.invoiced_value, r.target_value,
       CASE WHEN r.target_value > 0 THEN r.invoiced_value / r.target_value END AS achievement_pct,
       CAST(r.bills AS INTEGER) AS bills,
       CAST(r.target_bills AS INTEGER) AS target_bills,
       CAST(r.billed_outlets AS INTEGER) AS billed_outlets,
       CAST(r.target_billed_outlets AS INTEGER) AS target_billed_outlets
FROM roll r
JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = r.viewer_code
CROSS JOIN win w;

-- 2.11 V_KPI_QUALITY: visit quality of the DSRs in scope, month to date
CREATE OR REPLACE VIEW APP.V_KPI_QUALITY AS
WITH win AS (
    SELECT CAST(DATE_TRUNC('month', CAST(CAST(c.value AS TIMESTAMP) AS DATE)) AS DATE) AS period_start,
           CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS period_end
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
person AS (
    SELECT q.persona_code,
           SUM(q.visits) AS visits, SUM(q.genuine) AS genuine, SUM(q.invalid) AS invalid,
           SUM(q.invalid_geofence) AS invalid_geofence, SUM(q.invalid_mock) AS invalid_mock,
           SUM(q.invalid_too_short) AS invalid_too_short
    FROM APP.V_VISIT_QUALITY q
    JOIN win w ON q.visit_date >= w.period_start AND q.visit_date <= w.period_end
    WHERE q.role = 'DSR'
    GROUP BY q.persona_code
),
roll AS (
    SELECT s.viewer_code,
           SUM(COALESCE(p.visits, 0)) AS visits, SUM(COALESCE(p.genuine, 0)) AS genuine,
           SUM(COALESCE(p.invalid, 0)) AS invalid, SUM(COALESCE(p.invalid_geofence, 0)) AS invalid_geofence,
           SUM(COALESCE(p.invalid_mock, 0)) AS invalid_mock, SUM(COALESCE(p.invalid_too_short, 0)) AS invalid_too_short
    FROM APP.V_SCOPE s
    LEFT JOIN person p ON p.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to, w.period_start, w.period_end,
       CAST(COALESCE(r.visits, 0) AS INTEGER) AS visits,
       CAST(COALESCE(r.genuine, 0) AS INTEGER) AS genuine,
       CAST(COALESCE(r.invalid, 0) AS INTEGER) AS invalid,
       CASE WHEN COALESCE(r.visits, 0) > 0 THEN CAST(r.invalid AS DOUBLE) / r.visits END AS invalid_pct,
       CAST(COALESCE(r.invalid_geofence, 0) AS INTEGER) AS invalid_geofence,
       CAST(COALESCE(r.invalid_mock, 0) AS INTEGER) AS invalid_mock,
       CAST(COALESCE(r.invalid_too_short, 0) AS INTEGER) AS invalid_too_short
FROM CORE.HIERARCHY_MASTER h
CROSS JOIN win w
LEFT JOIN roll r ON r.viewer_code = h.persona_code;

-- 2.12 V_KPI_OPEN: open items of the people in scope, as of now (demo clock)
CREATE OR REPLACE VIEW APP.V_KPI_OPEN AS
WITH today AS (
    SELECT CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS d
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
esc AS (
    SELECT subject_persona AS persona_code, COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE status = 'Open' GROUP BY subject_persona
),
pend AS (
    SELECT persona_code, COUNT(*) AS n FROM CORE.PLAN_HEADER WHERE plan_status = 'Pending' GROUP BY persona_code
),
tsk AS (
    SELECT assigned_to AS persona_code, COUNT(*) AS n FROM APP.TASKS WHERE status <> 'Done' GROUP BY assigned_to
),
chk AS (
    SELECT c.persona_code, COUNT(*) AS n
    FROM APP.DAILY_CHECKLIST c
    JOIN today t ON c.checklist_date = t.d
    WHERE c.status = 'Open'
    GROUP BY c.persona_code
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to,
       CAST(SUM(COALESCE(e.n, 0)) AS INTEGER) AS open_escalations,
       CAST(SUM(COALESCE(p.n, 0)) AS INTEGER) AS pending_plans,
       CAST(SUM(COALESCE(k.n, 0)) AS INTEGER) AS open_tasks,
       CAST(SUM(COALESCE(i.n, 0)) AS INTEGER) AS unchecked_items
FROM CORE.HIERARCHY_MASTER h
JOIN APP.V_SCOPE s ON s.viewer_code = h.persona_code
LEFT JOIN esc  e ON e.persona_code = s.persona_code
LEFT JOIN pend p ON p.persona_code = s.persona_code
LEFT JOIN tsk  k ON k.persona_code = s.persona_code
LEFT JOIN chk  i ON i.persona_code = s.persona_code
GROUP BY h.persona_code, h.persona_name, h.role, h.reports_to;
