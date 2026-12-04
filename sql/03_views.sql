-- A2: the 6 read-only views (CONTRACT.md Part 2), schema APP, plain ANSI SQL.
-- Every view has persona_code so pages join V_SCOPE:  ... JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?
-- Avoid ';' inside comments (loader/apply_sql.py splits on it).

-- 2.1 V_SCOPE: who a viewer may see (self + everyone below)
CREATE OR REPLACE VIEW APP.V_SCOPE AS
WITH RECURSIVE tree (viewer_code, persona_code) AS (
    SELECT h.persona_code, h.persona_code FROM CORE.HIERARCHY_MASTER h
    UNION ALL
    SELECT t.viewer_code, h.persona_code
    FROM tree t
    JOIN CORE.HIERARCHY_MASTER h ON h.reports_to = t.persona_code
)
SELECT t.viewer_code,
       t.persona_code,
       h.persona_name,
       h.role,
       h.reports_to,
       (t.viewer_code = t.persona_code) AS is_self
FROM tree t
JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = t.persona_code;

-- 2.2 V_DSR_DAY: one row per DSR per plan day. Day spine = plan headers + attendance rows.
CREATE OR REPLACE VIEW APP.V_DSR_DAY AS
WITH spine AS (
    SELECT persona_code, plan_date FROM CORE.PLAN_HEADER WHERE role = 'DSR'
    UNION
    SELECT persona_code, att_date FROM CORE.ATTENDANCE_LOG WHERE role = 'DSR'
),
planned AS (
    SELECT persona_code, plan_date, COUNT(*) AS planned
    FROM CORE.JOURNEY_PLAN
    WHERE role = 'DSR' AND visit_status <> 'Removed'
    GROUP BY persona_code, plan_date
),
visits AS (
    SELECT persona_code, visit_date,
           COUNT(*) AS visited,
           CAST(SUM(CASE WHEN is_genuine = TRUE  THEN 1 ELSE 0 END) AS INTEGER) AS genuine_visits,
           CAST(SUM(CASE WHEN is_genuine = FALSE THEN 1 ELSE 0 END) AS INTEGER) AS invalid_visits,
           MIN(check_in) AS first_check_in
    FROM CORE.VISIT_LOG
    WHERE role = 'DSR'
    GROUP BY persona_code, visit_date
),
base AS (
    SELECT sp.persona_code,
           sp.plan_date,
           h.tse_code,
           h.asm_code,
           ph.beat_code,
           ph.plan_header_id,
           ph.plan_status,
           a.status AS day_status,
           COALESCE(pl.planned, 0)        AS planned,
           COALESCE(v.visited, 0)         AS visited,
           COALESCE(v.genuine_visits, 0)  AS genuine_visits,
           COALESCE(v.invalid_visits, 0)  AS invalid_visits,
           CAST((SELECT c.value FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'DSR_MIN_COMPLETION_PCT') AS DOUBLE) AS target_pct,
           v.first_check_in
    FROM spine sp
    JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = sp.persona_code
    LEFT JOIN CORE.PLAN_HEADER ph ON ph.persona_code = sp.persona_code AND ph.plan_date = sp.plan_date AND ph.role = 'DSR'
    LEFT JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = sp.persona_code AND a.att_date = sp.plan_date
    LEFT JOIN planned pl ON pl.persona_code = sp.persona_code AND pl.plan_date = sp.plan_date
    LEFT JOIN visits v ON v.persona_code = sp.persona_code AND v.visit_date = sp.plan_date
)
SELECT persona_code,
       plan_date,
       tse_code,
       asm_code,
       beat_code,
       plan_header_id,
       plan_status,
       day_status,
       (day_status = 'Present') AS is_working_day,
       planned,
       visited,
       genuine_visits,
       invalid_visits,
       CASE WHEN day_status = 'Present' AND planned > 0
            THEN CAST(genuine_visits AS DOUBLE) / planned END AS completion_pct,
       target_pct,
       CASE WHEN day_status = 'Present' AND planned > 0
            THEN (CAST(genuine_visits AS DOUBLE) / planned) >= target_pct END AS target_met,
       CAST(CEIL(target_pct * planned) AS INTEGER) AS target,
       first_check_in
FROM base;

-- 2.3 V_TSE_DAY: one row per TSE per plan day (own visits). Market day = working day with enough genuine visits.
CREATE OR REPLACE VIEW APP.V_TSE_DAY AS
WITH spine AS (
    SELECT persona_code, plan_date FROM CORE.PLAN_HEADER WHERE role = 'TSE'
    UNION
    SELECT persona_code, att_date FROM CORE.ATTENDANCE_LOG WHERE role = 'TSE'
),
planned AS (
    SELECT persona_code, plan_date, COUNT(*) AS planned
    FROM CORE.JOURNEY_PLAN
    WHERE role = 'TSE' AND visit_status <> 'Removed'
    GROUP BY persona_code, plan_date
),
visits AS (
    SELECT persona_code, visit_date,
           CAST(SUM(CASE WHEN is_genuine = TRUE  THEN 1 ELSE 0 END) AS INTEGER) AS genuine_visits,
           CAST(SUM(CASE WHEN is_genuine = FALSE THEN 1 ELSE 0 END) AS INTEGER) AS invalid_visits
    FROM CORE.VISIT_LOG
    WHERE role = 'TSE'
    GROUP BY persona_code, visit_date
),
base AS (
    SELECT sp.persona_code,
           sp.plan_date,
           h.asm_code,
           a.status AS day_status,
           COALESCE(pl.planned, 0)        AS planned,
           COALESCE(v.genuine_visits, 0)  AS genuine_visits,
           COALESCE(v.invalid_visits, 0)  AS invalid_visits,
           CAST((SELECT c.value FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = 'MIN_VISITS_MARKET_DAY') AS INTEGER) AS min_visits
    FROM spine sp
    JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = sp.persona_code
    LEFT JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = sp.persona_code AND a.att_date = sp.plan_date
    LEFT JOIN planned pl ON pl.persona_code = sp.persona_code AND pl.plan_date = sp.plan_date
    LEFT JOIN visits v ON v.persona_code = sp.persona_code AND v.visit_date = sp.plan_date
)
SELECT persona_code,
       plan_date,
       asm_code,
       day_status,
       (day_status = 'Present') AS is_working_day,
       planned,
       genuine_visits,
       invalid_visits,
       min_visits,
       COALESCE(day_status = 'Present' AND genuine_visits >= min_visits, FALSE) AS market_day
FROM base;

-- 2.4 V_TEAM_CHECKLIST: checklist completion per person per day
CREATE OR REPLACE VIEW APP.V_TEAM_CHECKLIST AS
SELECT c.persona_code,
       h.role,
       c.checklist_date,
       COUNT(*) AS items_total,
       CAST(SUM(CASE WHEN c.status = 'Done'    THEN 1 ELSE 0 END) AS INTEGER) AS items_done,
       CAST(SUM(CASE WHEN c.status = 'Open'    THEN 1 ELSE 0 END) AS INTEGER) AS items_open,
       CAST(SUM(CASE WHEN c.status = 'Flagged' THEN 1 ELSE 0 END) AS INTEGER) AS items_flagged,
       CAST(SUM(CASE WHEN c.status = 'Skipped' THEN 1 ELSE 0 END) AS INTEGER) AS items_skipped,
       CAST(SUM(CASE WHEN c.status = 'Missed'  THEN 1 ELSE 0 END) AS INTEGER) AS items_missed,
       CAST(SUM(CASE WHEN c.status = 'Done' THEN 1 ELSE 0 END) AS DOUBLE) / COUNT(*) AS completion_pct
FROM APP.DAILY_CHECKLIST c
JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = c.persona_code
GROUP BY c.persona_code, h.role, c.checklist_date;

-- 2.5 V_SALES_MTD: per DSR per month (month in progress = month to date)
CREATE OR REPLACE VIEW APP.V_SALES_MTD AS
WITH ordered AS (
    SELECT o.dsr_code AS persona_code, cal.month_start, SUM(o.line_value) AS ordered_value
    FROM CORE.ORDER_LINE o
    JOIN CORE.CALENDAR cal ON cal.cal_date = o.order_date
    GROUP BY o.dsr_code, cal.month_start
),
invoiced AS (
    SELECT i.dsr_code AS persona_code, cal.month_start,
           SUM(i.line_value) AS invoiced_value,
           COUNT(DISTINCT i.invoice_id) AS bills,
           COUNT(DISTINCT i.outlet_code) AS billed_outlets,
           COUNT(*) AS invoice_lines
    FROM CORE.INVOICE_LINE i
    JOIN CORE.CALENDAR cal ON cal.cal_date = i.invoice_date
    GROUP BY i.dsr_code, cal.month_start
)
SELECT t.persona_code,
       t.target_month AS month_start,
       COALESCE(o.ordered_value, 0)  AS ordered_value,
       COALESCE(i.invoiced_value, 0) AS invoiced_value,
       COALESCE(i.bills, 0)          AS bills,
       COALESCE(i.billed_outlets, 0) AS billed_outlets,
       CASE WHEN COALESCE(i.bills, 0) > 0 THEN CAST(i.invoice_lines AS DOUBLE) / i.bills END AS lines_per_bill,
       t.target_value,
       t.target_bills,
       t.target_billed_outlets,
       CASE WHEN t.target_value > 0 THEN COALESCE(i.invoiced_value, 0) / t.target_value END AS achievement_pct
FROM CORE.TARGETS t
LEFT JOIN ordered  o ON o.persona_code = t.persona_code AND o.month_start = t.target_month
LEFT JOIN invoiced i ON i.persona_code = t.persona_code AND i.month_start = t.target_month
WHERE t.role = 'DSR';

-- 2.6 V_VISIT_QUALITY: per person per day (DSR and TSE visits)
CREATE OR REPLACE VIEW APP.V_VISIT_QUALITY AS
SELECT persona_code,
       role,
       visit_date,
       COUNT(*) AS visits,
       CAST(SUM(CASE WHEN is_genuine = TRUE  THEN 1 ELSE 0 END) AS INTEGER) AS genuine,
       CAST(SUM(CASE WHEN is_genuine = FALSE THEN 1 ELSE 0 END) AS INTEGER) AS invalid,
       CAST(SUM(CASE WHEN is_genuine = FALSE THEN 1 ELSE 0 END) AS DOUBLE) / COUNT(*) AS invalid_pct,
       CAST(SUM(CASE WHEN invalid_reason LIKE '%geo-fence%' THEN 1 ELSE 0 END) AS INTEGER) AS invalid_geofence,
       CAST(SUM(CASE WHEN invalid_reason LIKE '%too short%' THEN 1 ELSE 0 END) AS INTEGER) AS invalid_too_short,
       CAST(SUM(CASE WHEN invalid_reason LIKE '%mock%'      THEN 1 ELSE 0 END) AS INTEGER) AS invalid_mock,
       AVG(duration_min) AS avg_duration_min
FROM CORE.VISIT_LOG
GROUP BY persona_code, role, visit_date;
