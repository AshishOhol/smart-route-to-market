-- A8 / A8b: KPI views for the role-based Dashboard (CONTRACT.md Part 2, 2.7 to 2.18). Schema APP, plain ANSI SQL, no new tables.
-- Row meaning: persona_code = the person whose TEAM the row covers (a DSR's team is only themselves).
-- Scope: JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?  (own row = persona_code = viewer).
-- Every row only aggregates the subtree of its persona_code, so it never shows more than the viewer's own scope.
-- Population: the DSRs in scope. A TSE's own visits appear only as the tse_ columns of V_KPI_SUMMARY.
-- Window: month to date on the demo clock (CONFIG_THRESHOLD.DEMO_NOW), including the partial current day, like ai/summary.py.
-- A8b: the new score_* columns use COMPLETED days only (Option B): a day counts once plan_date is before the demo date,
-- or the demo clock is at or after KPI_DAY_CLOSE_TIME (19:00). The A8 columns (days_target_*, adherence_pct, on_target) are LEGACY and keep the day in progress.
-- Every ratio is NULL when its denominator is 0. Avoid semicolons inside comments (loader/apply_sql.py splits on them).

-- 2.7 V_KPI_SUMMARY: one row per person, month to date (A8 columns) plus the completed-days score (A8b columns)
CREATE OR REPLACE VIEW APP.V_KPI_SUMMARY AS
WITH win AS (
    SELECT CAST(DATE_TRUNC('month', CAST(CAST(c.value AS TIMESTAMP) AS DATE)) AS DATE) AS period_start,
           CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS period_end,
           CAST(CAST(c.value AS TIMESTAMP) AS TIME) >= CAST(COALESCE((SELECT k.value FROM CORE.CONFIG_THRESHOLD k WHERE k.param_name = 'KPI_DAY_CLOSE_TIME'), '19:00') AS TIME) AS day_closed
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
cfg AS (
    SELECT COALESCE((SELECT CAST(c.value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'DSR_MIN_COMPLETION_PCT'), 0.66) AS dsr_target,
           COALESCE((SELECT CAST(c.value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'KPI_TEAM_TARGET_PCT'), 0.8) AS team_target,
           COALESCE((SELECT CAST(c.value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'KPI_SCORE_TARGET_PCT'), 0.66) AS score_target
),
dd AS (
    SELECT d.persona_code, d.plan_date, d.is_working_day, d.planned, d.genuine_visits, d.invalid_visits, d.target_met,
           (d.plan_date < w.period_end OR w.day_closed) AS is_done
    FROM APP.V_DSR_DAY d
    JOIN win w ON d.plan_date >= w.period_start AND d.plan_date <= w.period_end
),
thr AS (
    SELECT MAX(plan_date) AS through_date FROM dd WHERE is_done
),
thr2 AS (
    SELECT MAX(d.plan_date) AS prev_date FROM dd d CROSS JOIN thr t WHERE d.is_done AND d.plan_date < t.through_date
),
dsr AS (
    SELECT persona_code,
           SUM(CASE WHEN is_working_day THEN planned ELSE 0 END) AS planned,
           SUM(CASE WHEN is_working_day THEN genuine_visits ELSE 0 END) AS genuine_visits,
           SUM(CASE WHEN is_working_day AND planned > 0 THEN 1 ELSE 0 END) AS working_days,
           SUM(CASE WHEN target_met THEN 1 ELSE 0 END) AS days_target_met,
           SUM(invalid_visits) AS invalid_visits,
           SUM(CASE WHEN is_done AND is_working_day THEN planned ELSE 0 END) AS planned_done,
           SUM(CASE WHEN is_done AND is_working_day THEN genuine_visits ELSE 0 END) AS genuine_done,
           SUM(CASE WHEN is_done AND is_working_day AND planned > 0 THEN 1 ELSE 0 END) AS days_done,
           SUM(CASE WHEN is_done AND target_met THEN 1 ELSE 0 END) AS met_done,
           SUM(CASE WHEN is_done AND is_working_day AND planned > 0 AND plan_date <= (SELECT prev_date FROM thr2) THEN 1 ELSE 0 END) AS days_prev,
           SUM(CASE WHEN is_done AND target_met AND plan_date <= (SELECT prev_date FROM thr2) THEN 1 ELSE 0 END) AS met_prev
    FROM dd
    GROUP BY persona_code
),
dsr_roll AS (
    SELECT s.viewer_code,
           COUNT(*) AS dsr_count,
           SUM(COALESCE(d.planned, 0)) AS planned,
           SUM(COALESCE(d.genuine_visits, 0)) AS genuine_visits,
           SUM(COALESCE(d.working_days, 0)) AS working_days,
           SUM(COALESCE(d.days_target_met, 0)) AS days_target_met,
           SUM(COALESCE(d.invalid_visits, 0)) AS invalid_visits,
           SUM(COALESCE(d.planned_done, 0)) AS planned_done,
           SUM(COALESCE(d.genuine_done, 0)) AS genuine_done
    FROM APP.V_SCOPE s
    LEFT JOIN dsr d ON d.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code
),
sc_dsr AS (
    SELECT h.persona_code, h.role,
           CASE WHEN d.days_done > 0 THEN CAST(d.met_done AS DOUBLE) / d.days_done END AS score,
           CASE WHEN d.days_prev > 0 THEN CAST(d.met_prev AS DOUBLE) / d.days_prev END AS score_prev,
           CAST(NULL AS INTEGER) AS n_from,
           d.days_done, d.met_done
    FROM CORE.HIERARCHY_MASTER h
    LEFT JOIN dsr d ON d.persona_code = h.persona_code
    WHERE h.role = 'DSR'
),
sc_tse AS (
    SELECT p.persona_code, p.role, AVG(c.score) AS score, AVG(c.score_prev) AS score_prev, CAST(COUNT(c.score) AS INTEGER) AS n_from,
           CAST(NULL AS INTEGER) AS days_done, CAST(NULL AS INTEGER) AS met_done
    FROM CORE.HIERARCHY_MASTER p
    LEFT JOIN CORE.HIERARCHY_MASTER k ON k.reports_to = p.persona_code
    LEFT JOIN sc_dsr c ON c.persona_code = k.persona_code
    WHERE p.role = 'TSE'
    GROUP BY p.persona_code, p.role
),
sc_asm AS (
    SELECT p.persona_code, p.role, AVG(c.score) AS score, AVG(c.score_prev) AS score_prev, CAST(COUNT(c.score) AS INTEGER) AS n_from,
           CAST(NULL AS INTEGER) AS days_done, CAST(NULL AS INTEGER) AS met_done
    FROM CORE.HIERARCHY_MASTER p
    LEFT JOIN CORE.HIERARCHY_MASTER k ON k.reports_to = p.persona_code
    LEFT JOIN sc_tse c ON c.persona_code = k.persona_code
    WHERE p.role = 'ASM'
    GROUP BY p.persona_code, p.role
),
sc_rsm AS (
    SELECT p.persona_code, p.role, AVG(c.score) AS score, AVG(c.score_prev) AS score_prev, CAST(COUNT(c.score) AS INTEGER) AS n_from,
           CAST(NULL AS INTEGER) AS days_done, CAST(NULL AS INTEGER) AS met_done
    FROM CORE.HIERARCHY_MASTER p
    LEFT JOIN CORE.HIERARCHY_MASTER k ON k.reports_to = p.persona_code
    LEFT JOIN sc_asm c ON c.persona_code = k.persona_code
    WHERE p.role = 'RSM'
    GROUP BY p.persona_code, p.role
),
sc_ch AS (
    SELECT p.persona_code, p.role, AVG(c.score) AS score, AVG(c.score_prev) AS score_prev, CAST(COUNT(c.score) AS INTEGER) AS n_from,
           CAST(NULL AS INTEGER) AS days_done, CAST(NULL AS INTEGER) AS met_done
    FROM CORE.HIERARCHY_MASTER p
    LEFT JOIN CORE.HIERARCHY_MASTER k ON k.reports_to = p.persona_code
    LEFT JOIN sc_rsm c ON c.persona_code = k.persona_code
    WHERE p.role = 'CH'
    GROUP BY p.persona_code, p.role
),
sc_gt AS (
    SELECT p.persona_code, p.role, AVG(c.score) AS score, AVG(c.score_prev) AS score_prev, CAST(COUNT(c.score) AS INTEGER) AS n_from,
           CAST(NULL AS INTEGER) AS days_done, CAST(NULL AS INTEGER) AS met_done
    FROM CORE.HIERARCHY_MASTER p
    LEFT JOIN CORE.HIERARCHY_MASTER k ON k.reports_to = p.persona_code
    LEFT JOIN sc_ch c ON c.persona_code = k.persona_code
    WHERE p.role = 'GT'
    GROUP BY p.persona_code, p.role
),
sc AS (
    SELECT * FROM sc_dsr UNION ALL SELECT * FROM sc_tse UNION ALL SELECT * FROM sc_asm
    UNION ALL SELECT * FROM sc_rsm UNION ALL SELECT * FROM sc_ch UNION ALL SELECT * FROM sc_gt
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
           CAST(COALESCE(x.market_days, 0) AS INTEGER) AS tse_market_days,
           q.score, q.score_prev, q.n_from, q.days_done, q.met_done,
           k.score_target,
           (SELECT through_date FROM thr) AS through_date,
           CAST(COALESCE(r.planned_done, 0) AS INTEGER) AS planned_done,
           CAST(COALESCE(r.genuine_done, 0) AS INTEGER) AS genuine_done
    FROM CORE.HIERARCHY_MASTER h
    CROSS JOIN win w
    CROSS JOIN cfg k
    LEFT JOIN dsr_roll r ON r.viewer_code = h.persona_code
    LEFT JOIN tse_roll x ON x.viewer_code = h.persona_code
    LEFT JOIN sc q ON q.persona_code = h.persona_code
)
SELECT persona_code, persona_name, role, reports_to, period_start, period_end, dsr_count,
       planned, genuine_visits,
       CASE WHEN planned > 0 THEN CAST(genuine_visits AS DOUBLE) / planned END AS adherence_pct,
       working_days, days_target_met,
       CASE WHEN working_days > 0 THEN CAST(days_target_met AS DOUBLE) / working_days END AS days_target_pct,
       invalid_visits,
       target_pct,
       CASE WHEN planned > 0 THEN (CAST(genuine_visits AS DOUBLE) / planned) >= target_pct END AS on_target,
       tse_planned, tse_genuine, tse_working_days, tse_market_days,
       score AS score_pct,
       CAST(met_done AS INTEGER) AS score_days_met,
       CAST(days_done AS INTEGER) AS score_days,
       n_from AS score_from,
       through_date AS score_through,
       score_target AS score_target_pct,
       CASE WHEN score IS NOT NULL THEN score >= score_target END AS score_on_target,
       CASE WHEN score IS NOT NULL AND score_prev IS NOT NULL THEN (score - score_prev) * 100 END AS score_trend_pts,
       planned_done, genuine_done,
       CASE WHEN planned_done > 0 THEN CAST(genuine_done AS DOUBLE) / planned_done END AS completion_done_pct
FROM base;

-- 2.8 V_KPI_DAILY: one row per person per date (all dates), for trend charts. A8b adds day_status, target_met, target_visits, is_complete
CREATE OR REPLACE VIEW APP.V_KPI_DAILY AS
WITH clk AS (
    SELECT CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS today,
           CAST(CAST(c.value AS TIMESTAMP) AS TIME) >= CAST(COALESCE((SELECT k.value FROM CORE.CONFIG_THRESHOLD k WHERE k.param_name = 'KPI_DAY_CLOSE_TIME'), '19:00') AS TIME) AS day_closed
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
day_roll AS (
    SELECT s.viewer_code AS persona_code,
           d.plan_date,
           SUM(CASE WHEN d.is_working_day AND d.planned > 0 THEN 1 ELSE 0 END) AS dsrs_working,
           SUM(CASE WHEN d.is_working_day THEN d.planned ELSE 0 END) AS planned,
           SUM(CASE WHEN d.is_working_day THEN d.genuine_visits ELSE 0 END) AS genuine_visits,
           SUM(d.invalid_visits) AS invalid_visits,
           SUM(CASE WHEN d.target_met THEN 1 ELSE 0 END) AS dsrs_on_target,
           SUM(CASE WHEN d.is_working_day THEN d.target ELSE 0 END) AS target_visits,
           MAX(CASE WHEN s.persona_code = s.viewer_code THEN d.day_status END) AS day_status,
           MAX(CASE WHEN s.persona_code = s.viewer_code THEN CASE WHEN d.target_met THEN 1 ELSE 0 END END) AS own_met
    FROM APP.V_SCOPE s
    JOIN APP.V_DSR_DAY d ON d.persona_code = s.persona_code
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code, d.plan_date
)
SELECT r.persona_code, r.plan_date,
       CAST(r.dsrs_working AS INTEGER) AS dsrs_working,
       CAST(r.planned AS INTEGER) AS planned,
       CAST(r.genuine_visits AS INTEGER) AS genuine_visits,
       CAST(r.invalid_visits AS INTEGER) AS invalid_visits,
       CASE WHEN r.planned > 0 THEN CAST(r.genuine_visits AS DOUBLE) / r.planned END AS completion_pct,
       CAST(r.dsrs_on_target AS INTEGER) AS dsrs_on_target,
       r.day_status,
       CASE WHEN r.day_status = 'Present' AND r.planned > 0 THEN r.own_met = 1 END AS target_met,
       CAST(r.target_visits AS INTEGER) AS target_visits,
       (r.plan_date < k.today OR (r.plan_date = k.today AND k.day_closed)) AS is_complete
FROM day_roll r
CROSS JOIN clk k;

-- 2.9 V_KPI_BY_REPORT: V_KPI_SUMMARY rows for ranking charts. Direct reports of a viewer = reports_to = viewer
CREATE OR REPLACE VIEW APP.V_KPI_BY_REPORT AS
SELECT persona_code, persona_name, role, reports_to,
       planned, genuine_visits, adherence_pct, working_days, days_target_met, days_target_pct,
       invalid_visits, target_pct, on_target,
       score_pct, score_days_met, score_days, score_from, score_through, score_target_pct, score_on_target,
       score_trend_pts, planned_done, genuine_done, completion_done_pct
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

-- 2.13 V_KPI_ATTENDANCE (A8b): one row per person per date, DSR and TSE only (ATTENDANCE_LOG has no rows for other roles)
-- Row meaning: persona_code = the person themselves. Scope: JOIN V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?
CREATE OR REPLACE VIEW APP.V_KPI_ATTENDANCE AS
WITH clk AS (
    SELECT CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS today
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
cfg AS (
    SELECT COALESCE((SELECT c.value FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'LATE_START_AFTER'), '10:30') AS late_after
),
lv AS (
    SELECT persona_code, leave_date, MAX(leave_type) AS leave_type
    FROM CORE.LEAVE_LOG
    GROUP BY persona_code, leave_date
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to,
       a.att_date, a.status, a.day_start, a.day_end,
       l.leave_type,
       CASE WHEN a.status = 'Present' AND a.day_start IS NOT NULL
            THEN CAST(a.day_start AS TIME) > CAST(k.late_after AS TIME) END AS late_start,
       (a.att_date = t.today) AS is_today,
       (a.att_date = t.today AND a.status = 'Absent') AS absent_today
FROM CORE.ATTENDANCE_LOG a
JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = a.persona_code
CROSS JOIN clk t
CROSS JOIN cfg k
LEFT JOIN lv l ON l.persona_code = a.persona_code AND l.leave_date = a.att_date AND a.status = 'Leave';

-- 2.14 V_KPI_ATTENDANCE_MTD (A8b): one row per DSR and TSE, month to date up to and including the demo date
CREATE OR REPLACE VIEW APP.V_KPI_ATTENDANCE_MTD AS
WITH win AS (
    SELECT CAST(DATE_TRUNC('month', CAST(CAST(c.value AS TIMESTAMP) AS DATE)) AS DATE) AS period_start,
           CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS period_end
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
agg AS (
    SELECT x.persona_code,
           SUM(CASE WHEN x.status = 'Present' THEN 1 ELSE 0 END) AS present_days,
           SUM(CASE WHEN x.status = 'Absent' THEN 1 ELSE 0 END) AS absent_days,
           SUM(CASE WHEN x.status = 'Leave' THEN 1 ELSE 0 END) AS leave_days,
           SUM(CASE WHEN x.late_start THEN 1 ELSE 0 END) AS late_days,
           MAX(CASE WHEN x.status = 'Absent' THEN x.att_date END) AS last_absent_date,
           MAX(CASE WHEN x.is_today THEN x.status END) AS status_today,
           MAX(CASE WHEN x.is_today THEN x.day_start END) AS day_start_today,
           MAX(CASE WHEN x.is_today THEN x.leave_type END) AS leave_type_today,
           MAX(CASE WHEN x.is_today AND x.late_start THEN 1 ELSE 0 END) AS late_flag_today
    FROM APP.V_KPI_ATTENDANCE x
    JOIN win w ON x.att_date >= w.period_start AND x.att_date <= w.period_end
    GROUP BY x.persona_code
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to, w.period_start, w.period_end,
       CAST(COALESCE(g.present_days, 0) AS INTEGER) AS present_days,
       CAST(COALESCE(g.absent_days, 0) AS INTEGER) AS absent_days,
       CAST(COALESCE(g.leave_days, 0) AS INTEGER) AS leave_days,
       CAST(COALESCE(g.late_days, 0) AS INTEGER) AS late_days,
       g.last_absent_date,
       g.status_today,
       g.day_start_today,
       g.leave_type_today,
       COALESCE(g.status_today = 'Absent', FALSE) AS absent_today,
       COALESCE(g.status_today = 'Leave', FALSE) AS leave_today,
       COALESCE(g.late_flag_today = 1, FALSE) AS late_today
FROM CORE.HIERARCHY_MASTER h
CROSS JOIN win w
LEFT JOIN agg g ON g.persona_code = h.persona_code
WHERE h.role IN ('DSR', 'TSE');

-- 2.15 V_KPI_ESCALATIONS (A8b): one row per escalation. Row meaning: persona_code = the person the escalation is ABOUT (subject_persona)
-- ESCALATION_LOG stores no resolver: status Resolved is set by the engine when the cause is cleared (resolved_at). Never read it as resolved BY a person.
-- Received by a viewer: to_persona = viewer. Held by his reports: to_persona in his direct reports. Forwarded onward by a viewer: from_persona = viewer and step 2.
CREATE OR REPLACE VIEW APP.V_KPI_ESCALATIONS AS
WITH clk AS (
    SELECT CAST(c.value AS TIMESTAMP) AS now_ts
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
)
SELECT e.subject_persona AS persona_code, hs.persona_name,
       e.escalation_id, e.rule_code, e.escalated_at, e.step, e.reason, e.status, e.resolved_at,
       e.from_persona, hf.persona_name AS from_name, hf.role AS from_role,
       e.to_persona, ht.persona_name AS to_name, ht.role AS to_role,
       CASE WHEN e.status = 'Open' THEN DATEDIFF('minute', e.escalated_at, k.now_ts) / 60.0
            WHEN e.resolved_at IS NOT NULL THEN DATEDIFF('minute', e.escalated_at, e.resolved_at) / 60.0 END AS age_hours
FROM APP.ESCALATION_LOG e
JOIN CORE.HIERARCHY_MASTER hs ON hs.persona_code = e.subject_persona
LEFT JOIN CORE.HIERARCHY_MASTER hf ON hf.persona_code = e.from_persona
LEFT JOIN CORE.HIERARCHY_MASTER ht ON ht.persona_code = e.to_persona
CROSS JOIN clk k;

-- 2.16 V_KPI_ESCALATION_COUNTS (A8b): one row per person as the HOLDER (to_persona) of escalations. Counts are all time
CREATE OR REPLACE VIEW APP.V_KPI_ESCALATION_COUNTS AS
WITH recv AS (
    SELECT to_persona AS persona_code,
           COUNT(*) AS received_total,
           SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END) AS received_open,
           SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS received_resolved,
           MAX(CASE WHEN status = 'Open' THEN age_hours END) AS oldest_open_hours
    FROM APP.V_KPI_ESCALATIONS
    GROUP BY to_persona
),
fwd AS (
    SELECT from_persona AS persona_code, COUNT(*) AS forwarded_onward
    FROM APP.V_KPI_ESCALATIONS
    WHERE from_persona <> persona_code
    GROUP BY from_persona
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to,
       CAST(COALESCE(r.received_total, 0) AS INTEGER) AS received_total,
       CAST(COALESCE(r.received_open, 0) AS INTEGER) AS received_open,
       CAST(COALESCE(r.received_resolved, 0) AS INTEGER) AS received_resolved,
       CAST(COALESCE(f.forwarded_onward, 0) AS INTEGER) AS forwarded_onward,
       r.oldest_open_hours
FROM CORE.HIERARCHY_MASTER h
LEFT JOIN recv r ON r.persona_code = h.persona_code
LEFT JOIN fwd f ON f.persona_code = h.persona_code;

-- 2.17 V_KPI_TODAY (A8b): one row per person (the team under them), the demo date. DSR numbers are so far today
CREATE OR REPLACE VIEW APP.V_KPI_TODAY AS
WITH clk AS (
    SELECT CAST(CAST(c.value AS TIMESTAMP) AS DATE) AS today
    FROM CORE.CONFIG_THRESHOLD c
    WHERE c.param_name = 'DEMO_NOW'
),
dsr_roll AS (
    SELECT s.viewer_code,
           COUNT(*) AS dsr_count,
           SUM(CASE WHEN d.is_working_day AND d.planned > 0 THEN 1 ELSE 0 END) AS dsrs_working,
           SUM(CASE WHEN d.day_status = 'Absent' THEN 1 ELSE 0 END) AS dsrs_absent,
           SUM(CASE WHEN d.day_status = 'Leave' THEN 1 ELSE 0 END) AS dsrs_on_leave,
           SUM(CASE WHEN d.is_working_day THEN d.planned ELSE 0 END) AS planned_today,
           SUM(CASE WHEN d.is_working_day THEN d.genuine_visits ELSE 0 END) AS genuine_today,
           SUM(CASE WHEN d.is_working_day THEN d.invalid_visits ELSE 0 END) AS invalid_today,
           SUM(CASE WHEN d.is_working_day THEN d.target ELSE 0 END) AS target_today,
           SUM(CASE WHEN d.is_working_day AND d.target > d.genuine_visits THEN d.target - d.genuine_visits ELSE 0 END) AS remaining_to_target,
           SUM(CASE WHEN d.target_met THEN 1 ELSE 0 END) AS dsrs_on_target,
           SUM(CASE WHEN d.is_working_day AND d.planned > 0 AND d.first_check_in IS NULL THEN 1 ELSE 0 END) AS dsrs_not_checked_in
    FROM APP.V_SCOPE s
    CROSS JOIN clk k
    LEFT JOIN APP.V_DSR_DAY d ON d.persona_code = s.persona_code AND d.plan_date = k.today
    WHERE s.role = 'DSR'
    GROUP BY s.viewer_code
),
tse_roll AS (
    SELECT s.viewer_code,
           COUNT(*) AS tse_count,
           SUM(CASE WHEN t.is_working_day THEN t.planned ELSE 0 END) AS tse_planned_today,
           SUM(CASE WHEN t.is_working_day THEN t.genuine_visits ELSE 0 END) AS tse_genuine_today,
           MAX(t.min_visits) AS tse_min_visits,
           SUM(CASE WHEN t.market_day THEN 1 ELSE 0 END) AS tses_market_day
    FROM APP.V_SCOPE s
    CROSS JOIN clk k
    LEFT JOIN APP.V_TSE_DAY t ON t.persona_code = s.persona_code AND t.plan_date = k.today
    WHERE s.role = 'TSE'
    GROUP BY s.viewer_code
)
SELECT h.persona_code, h.persona_name, h.role, h.reports_to, k.today,
       CAST(COALESCE(r.dsr_count, 0) AS INTEGER) AS dsr_count,
       CAST(COALESCE(r.dsrs_working, 0) AS INTEGER) AS dsrs_working,
       CAST(COALESCE(r.dsrs_absent, 0) AS INTEGER) AS dsrs_absent,
       CAST(COALESCE(r.dsrs_on_leave, 0) AS INTEGER) AS dsrs_on_leave,
       CAST(COALESCE(r.planned_today, 0) AS INTEGER) AS planned_today,
       CAST(COALESCE(r.genuine_today, 0) AS INTEGER) AS genuine_today,
       CAST(COALESCE(r.invalid_today, 0) AS INTEGER) AS invalid_today,
       CAST(COALESCE(r.target_today, 0) AS INTEGER) AS target_today,
       CAST(COALESCE(r.remaining_to_target, 0) AS INTEGER) AS remaining_to_target,
       CASE WHEN COALESCE(r.planned_today, 0) > 0 THEN CAST(r.genuine_today AS DOUBLE) / r.planned_today END AS completion_today,
       CAST(COALESCE(r.dsrs_on_target, 0) AS INTEGER) AS dsrs_on_target,
       CAST(COALESCE(r.dsrs_not_checked_in, 0) AS INTEGER) AS dsrs_not_checked_in,
       CAST(COALESCE(x.tse_count, 0) AS INTEGER) AS tse_count,
       CASE WHEN COALESCE(x.tse_count, 0) > 0 THEN CAST(COALESCE(x.tse_planned_today, 0) AS INTEGER) END AS tse_planned_today,
       CASE WHEN COALESCE(x.tse_count, 0) > 0 THEN CAST(COALESCE(x.tse_genuine_today, 0) AS INTEGER) END AS tse_genuine_today,
       CASE WHEN COALESCE(x.tse_count, 0) > 0 THEN CAST(x.tse_min_visits AS INTEGER) END AS tse_min_visits,
       CASE WHEN COALESCE(x.tse_count, 0) > 0 THEN CAST(COALESCE(x.tses_market_day, 0) AS INTEGER) END AS tses_market_day
FROM CORE.HIERARCHY_MASTER h
CROSS JOIN clk k
LEFT JOIN dsr_roll r ON r.viewer_code = h.persona_code
LEFT JOIN tse_roll x ON x.viewer_code = h.persona_code;

-- 2.19 V_KPI_AREA (A10c): one row per beat, with its owner and weekday. Row meaning: persona_code = the DSR who owns the beat
-- Source: CORE.BEAT_MASTER (locality, area, beat_name, dsr_code, tse_code, weekday_iso). Scope as always (JOIN APP.V_SCOPE on persona_code).
CREATE OR REPLACE VIEW APP.V_KPI_AREA AS
SELECT b.dsr_code AS persona_code,
       d.persona_name AS persona_name,
       d.role AS role,
       d.reports_to AS reports_to,
       b.beat_code,
       b.beat_name,
       b.locality,
       b.area,
       CAST(b.weekday_iso AS INTEGER) AS weekday_iso,
       CASE CAST(b.weekday_iso AS INTEGER) WHEN 1 THEN 'Monday' WHEN 2 THEN 'Tuesday' WHEN 3 THEN 'Wednesday'
            WHEN 4 THEN 'Thursday' WHEN 5 THEN 'Friday' WHEN 6 THEN 'Saturday' WHEN 7 THEN 'Sunday' END AS weekday_name,
       b.tse_code,
       t.persona_name AS tse_name,
       CAST(b.planned_outlet_count AS INTEGER) AS planned_outlets
FROM CORE.BEAT_MASTER b
JOIN CORE.HIERARCHY_MASTER d ON d.persona_code = b.dsr_code
LEFT JOIN CORE.HIERARCHY_MASTER t ON t.persona_code = b.tse_code;

-- 2.21 V_KPI_OUTLETS (A12, NEW): outlets per DSR, beat, type and class (OUTLET_MASTER); persona_code = the DSR who owns them
CREATE OR REPLACE VIEW APP.V_KPI_OUTLETS AS
SELECT o.dsr_code AS persona_code, h.persona_name, 'DSR' AS role, h.reports_to, o.beat_code,
       o.outlet_type, o.outlet_class,
       CAST(COUNT(*) AS INTEGER) AS outlets,
       CAST(SUM(CASE WHEN o.permanently_closed THEN 0 ELSE 1 END) AS INTEGER) AS active_outlets,
       CAST(SUM(CASE WHEN o.permanently_closed THEN 1 ELSE 0 END) AS INTEGER) AS closed_outlets,
       CAST(SUM(CASE WHEN o.permanently_closed THEN 0 ELSE o.monthly_potential END) AS DOUBLE) AS monthly_potential
FROM CORE.OUTLET_MASTER o
JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = o.dsr_code
GROUP BY o.dsr_code, h.persona_name, h.reports_to, o.beat_code, o.outlet_type, o.outlet_class;
