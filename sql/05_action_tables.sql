-- A18: the two action tables and the executive settings. Safe to run twice (IF NOT EXISTS / WHERE NOT EXISTS).
-- Keep statements separated by ';' and avoid ';' inside comments or strings (loader/apply_sql.py splits on it).
-- No column has a DEFAULT now() or CURRENT_TIMESTAMP: the engine writes every time from the demo clock (engine/clock.py now()).
-- On Snowflake, PRIMARY KEY / UNIQUE are informational only, so engine code must still insert with WHERE NOT EXISTS.

-- One row per saved action. action_id is the id engine/actions.py top_actions returns ('AC' + 6 digits, derived from
-- as_of, rule and entity), so the id is bound to action_date. task_id is the task assign_action created (always a new one).
CREATE TABLE IF NOT EXISTS APP.ACTION_ITEM (
    action_id       VARCHAR PRIMARY KEY,
    action_date     DATE,
    rule_code       VARCHAR,
    entity_code     VARCHAR,
    title           VARCHAR,
    owner_code      VARCHAR,
    kpi             VARCHAR,
    status          VARCHAR,
    assigned_by     VARCHAR,
    assigned_to     VARCHAR,
    due_at          TIMESTAMP,
    task_id         VARCHAR,
    created_at      TIMESTAMP,
    updated_at      TIMESTAMP,
    completed_at    TIMESTAMP,
    UNIQUE (action_date, rule_code, entity_code)
);

-- One row per comment or status event, on an action or on a task.
-- ref_type: 'Action' or 'Task'. event_type: Comment, Reminder, Accepted, Assigned, Done.
-- related_ref: e.g. the message_id of the nudge that a Reminder sent. event_id: 'AV' + 6 digits.
CREATE TABLE IF NOT EXISTS APP.ACTION_EVENT (
    event_id        VARCHAR PRIMARY KEY,
    ref_type        VARCHAR,
    ref_id          VARCHAR,
    event_type      VARCHAR,
    actor           VARCHAR,
    body            VARCHAR,
    related_ref     VARCHAR,
    created_at      TIMESTAMP,
    UNIQUE (ref_type, ref_id, event_type, actor, created_at)
);

-- Executive settings, only if missing (CONFIG_THRESHOLD has just param_name and value, both text).
-- Values equal the code fallbacks in engine/executive.py, so no figure changes.
-- DEMO VALUE, replace when the manager confirms: FIELD_COST_PER_PERSON_DAY, SALES_REALISATION_RATE,
-- SALES_LOSS_WITHOUT_TSE, INTERVENTION_RECOVERY_PCT (the label lives in engine/executive.py DEMO_NAMES, not in a column).
-- MIN_VISITS_MARKET_DAY_DSR and _TSE are working assumptions, not confirmed (10 each, as MIN_VISITS_MARKET_DAY).
-- ASSISTANT_SQL_FALLBACK: 'on' or 'off' (text). Dormant: nothing reads it until ai/ask.py does.
INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value)
SELECT v.param_name, v.value
FROM (VALUES
    ('MIN_VISITS_MARKET_DAY_DSR',  '10'),
    ('MIN_VISITS_MARKET_DAY_TSE',  '10'),
    ('FIELD_COST_PER_PERSON_DAY',  '2500'),
    ('SALES_REALISATION_RATE',     '0.6'),
    ('SALES_LOSS_WITHOUT_TSE',     '0.10'),
    ('INTERVENTION_RECOVERY_PCT',  '0.5'),
    ('TOP_ACTIONS_N',              '5'),
    ('ASSISTANT_SQL_FALLBACK',     'on')
) AS v (param_name, value)
WHERE NOT EXISTS (SELECT 1 FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = v.param_name);
