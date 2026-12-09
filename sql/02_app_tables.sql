-- A2: the 10 APP tables (CONTRACT.md Part 1) + seeds. Safe to run twice.
-- Keep statements separated by ';' and avoid ';' inside comments or strings (loader/apply_sql.py splits on it).
--
-- New CORE values (no DDL needed, the columns are plain VARCHAR; CONTRACT Decision 2):
--   CORE.PLAN_HEADER.plan_status    : 'Rejected'
--   CORE.JOURNEY_PLAN.visit_status  : 'Removed'
--   CORE.JOURNEY_PLAN.source        : 'Approver add'
-- Note: on Snowflake, PRIMARY KEY / UNIQUE are informational only (not enforced), so engine code
-- must still insert with WHERE NOT EXISTS.

CREATE TABLE IF NOT EXISTS APP.DAILY_CHECKLIST (
    checklist_id    VARCHAR PRIMARY KEY,
    checklist_date  DATE,
    persona_code    VARCHAR,
    item_type       VARCHAR,
    ref_id          VARCHAR,
    title           VARCHAR,
    outlet_code     VARCHAR,
    plan_seq        INTEGER,
    is_carry_over   BOOLEAN,
    due_at          TIMESTAMP,
    status          VARCHAR,
    status_note     VARCHAR,
    updated_at      TIMESTAMP,
    UNIQUE (checklist_date, persona_code, item_type, ref_id)
);

CREATE TABLE IF NOT EXISTS APP.PLAN_APPROVAL_LOG (
    approval_id     VARCHAR PRIMARY KEY,
    plan_header_id  VARCHAR,
    plan_date       DATE,
    dsr_code        VARCHAR,
    action          VARCHAR,
    acted_by        VARCHAR,
    acted_at        TIMESTAMP,
    note            VARCHAR,
    UNIQUE (plan_header_id, action, acted_by, acted_at)
);

CREATE TABLE IF NOT EXISTS APP.TASKS (
    task_id         VARCHAR PRIMARY KEY,
    title           VARCHAR,
    description     VARCHAR,
    assigned_by     VARCHAR,
    assigned_to     VARCHAR,
    created_at      TIMESTAMP,
    due_at          TIMESTAMP,
    status          VARCHAR,
    snoozed_until   TIMESTAMP,
    completed_at    TIMESTAMP,
    escalated_to    VARCHAR,
    escalated_at    TIMESTAMP,
    updated_at      TIMESTAMP
);

CREATE TABLE IF NOT EXISTS APP.NOTIFICATIONS (
    notification_id VARCHAR PRIMARY KEY,
    persona_code    VARCHAR,
    created_at      TIMESTAMP,
    notif_type      VARCHAR,
    title           VARCHAR,
    body            VARCHAR,
    ref_type        VARCHAR,
    ref_id          VARCHAR,
    is_read         BOOLEAN,
    read_at         TIMESTAMP
);

CREATE TABLE IF NOT EXISTS APP.MESSAGES (
    message_id       VARCHAR PRIMARY KEY,
    thread_id        VARCHAR,
    msg_type         VARCHAR,
    sender           VARCHAR,
    recipient        VARCHAR,
    body             VARCHAR,
    mentions         VARCHAR,
    created_at       TIMESTAMP,
    acknowledged_at  TIMESTAMP,
    sent_as_email    BOOLEAN,
    email_id         VARCHAR
);

CREATE TABLE IF NOT EXISTS APP.ESCALATION_RULE (
    rule_code       VARCHAR PRIMARY KEY,
    trigger_event   VARCHAR,
    after_hours     DOUBLE,
    escalate_to     VARCHAR,
    channel         VARCHAR,
    is_active       BOOLEAN
);

CREATE TABLE IF NOT EXISTS APP.ESCALATION_LOG (
    escalation_id    VARCHAR PRIMARY KEY,
    rule_code        VARCHAR,
    escalated_at     TIMESTAMP,
    subject_type     VARCHAR,
    subject_id       VARCHAR,
    subject_persona  VARCHAR,
    from_persona     VARCHAR,
    to_persona       VARCHAR,
    step             INTEGER,
    reason           VARCHAR,
    status           VARCHAR,
    resolved_at      TIMESTAMP,
    email_id         VARCHAR,
    UNIQUE (rule_code, subject_type, subject_id, step)
);

CREATE TABLE IF NOT EXISTS APP.EMAIL_LOG (
    email_id             VARCHAR PRIMARY KEY,
    created_at           TIMESTAMP,
    trigger_type         VARCHAR,
    trigger_ref          VARCHAR,
    intended_to_persona  VARCHAR,
    intended_to_email    VARCHAR,
    routed_to_email      VARCHAR,
    subject              VARCHAR,
    body                 VARCHAR,
    status               VARCHAR,
    error                VARCHAR
);

CREATE TABLE IF NOT EXISTS APP.AI_SUMMARY (
    summary_id      VARCHAR PRIMARY KEY,
    persona_code    VARCHAR,
    summary_date    DATE,
    bullets         VARCHAR,
    numbers         VARCHAR,
    provider        VARCHAR,
    generated_at    TIMESTAMP,
    UNIQUE (persona_code, summary_date)
);

CREATE TABLE IF NOT EXISTS APP.CHAT_LOG (
    chat_id         VARCHAR PRIMARY KEY,
    persona_code    VARCHAR,
    asked_at        TIMESTAMP,
    question        VARCHAR,
    answer          VARCHAR,
    sql_text        VARCHAR,
    source          VARCHAR,
    row_count       INTEGER,
    status          VARCHAR,
    error           VARCHAR
);

-- Seed ESCALATION_RULE R1-R6 (CONTRACT 1.6, proposed values, awaiting manager confirmation)
INSERT INTO APP.ESCALATION_RULE (rule_code, trigger_event, after_hours, escalate_to, channel, is_active)
SELECT v.rule_code, v.trigger_event, v.after_hours, v.escalate_to, v.channel, v.is_active
FROM (VALUES
    ('R1', 'TASK_OVERDUE',        0,  'MANAGER',      'Email',        TRUE),
    ('R2', 'NUDGE_UNREAD',        24, 'ONE_UP',       'Email',        TRUE),
    ('R3', 'ESCALATION_OPEN',     48, 'NEXT_UP',      'Email',        TRUE),
    ('R4', 'DSR_NOT_CHECKED_IN',  0,  'TSE',          'Notification', TRUE),
    ('R5', 'DSR_BELOW_TARGET',    24, 'TSE_THEN_ASM', 'Email',        TRUE),
    ('R6', 'PLAN_NOT_APPROVED',   0,  'ASM',          'Email',        TRUE)
) AS v (rule_code, trigger_event, after_hours, escalate_to, channel, is_active)
WHERE NOT EXISTS (SELECT 1 FROM APP.ESCALATION_RULE r WHERE r.rule_code = v.rule_code);

-- New CONFIG_THRESHOLD keys (CONTRACT 1.11), only if missing
INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value)
SELECT v.param_name, v.value
FROM (VALUES
    ('DSR_MIN_COMPLETION_PCT',  '0.66'),
    ('INVALID_VISITS_ESCALATE', '2'),
    ('DEMO_NOW',                '2026-12-10 12:00'),
    ('KPI_TEAM_TARGET_PCT',     '0.80'),
    ('KPI_SCORE_TARGET_PCT',    '0.66'),
    ('KPI_DAY_CLOSE_TIME',      '19:00'),
    ('KPI_TREND_FLAT_PTS',      '5'),
    ('PACE_START_TIME',         '09:40'),
    ('PACE_END_TIME',           '15:30'),
    ('PACE_TOLERANCE',          '0.30'),
    ('INVALID_PCT_ALERT',       '0.05'),
    ('ABSENT_DAYS_ALERT',       '2'),
    ('UNCHECKED_ITEMS_ALERT',   '3'),
    ('PLAN_PENDING_ALERT_HOURS', '12')
) AS v (param_name, value)
WHERE NOT EXISTS (SELECT 1 FROM CORE.CONFIG_THRESHOLD c WHERE c.param_name = v.param_name);
