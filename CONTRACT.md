# CONTRACT.md – Smart RTM POC (Lane A ↔ Lane B)

**Change control.** Lane A (Veeru) writes this file; Lane B (Ashish) and Lane A both approve changes. Nobody edits it alone: ask the user, agree, then change it and tell the other lane. Names below (tables, columns, functions, parameters, return keys) are exact. Lane B builds `core/mock.py` by copying the examples in Part 3.
Status: v1.0 – approved by Veeru (Lane A) on 2026-12-04; awaiting Ashish (Lane B) to acknowledge. Escalation rules R1–R6 are still awaiting manager confirmation.

**Conventions**
- Database: DuckDB `data/srtm.duckdb`, schemas `CORE` (20 CSV tables + CONFIG_THRESHOLD) and `APP` (10 tables below). Snowflake later, same names.
- All times are IST, naive (no timezone). "Now" = demo clock (`engine.clock.now()`), never the laptop clock. Start: 2026-12-10 12:00.
- Timestamps cross the function boundary as strings `'YYYY-MM-DD HH:MM:SS'`, dates as `'YYYY-MM-DD'`, booleans as true/false, missing = null.
- New IDs = prefix + next number, zero-padded (like the CSVs). Prefixes: CK checklist, AP approval log, TK task, NT notification, MS message, ES escalation log, EM email, SM summary, CQ chat log. Width 6 digits (e.g. `TK000001`).
- Every function that returns "many" returns `list[dict]`; "one" returns `dict`. Pages never run SQL on the CORE tables directly; reads go through the views joined to `V_SCOPE`.
- Errors (all in `engine/errors.py`, base class `ContractError(message)`): `NotFound`, `NotAllowed` (outside scope / wrong role), `PlanLocked` (check-in while plan Pending), `InvalidState` (e.g. task already Done), `BadInput` (missing/invalid parameter), `AIError` (LLM or SQL failed; message is user-safe). Pages show `st.error(str(e))`.

---

## Part 1 – APP tables (schema APP)

`PK` = primary key. "Unique" keys are what make jobs safe to run twice.

### 1.1 DAILY_CHECKLIST – one row per person per day per item
| Column | Type | Notes |
|---|---|---|
| checklist_id | VARCHAR PK | CK000001 |
| checklist_date | DATE | |
| persona_code | VARCHAR | owner (HIERARCHY_MASTER) |
| item_type | VARCHAR | Visit \| Task \| Approval |
| ref_id | VARCHAR | Visit → JOURNEY_PLAN.plan_id; Task → TASKS.task_id; Approval → PLAN_HEADER.plan_header_id |
| title | VARCHAR | e.g. outlet name, task title |
| outlet_code | VARCHAR | Visit items only |
| plan_seq | INTEGER | order on screen (Visit items) |
| is_carry_over | BOOLEAN | true if JOURNEY_PLAN.source='Carry-over' |
| due_at | TIMESTAMP | Task items only |
| status | VARCHAR | **Open \| Done \| Flagged \| Skipped \| Missed** |
| status_note | VARCHAR | Flagged reason, skip reason |
| updated_at | TIMESTAMP | |
Unique: (checklist_date, persona_code, item_type, ref_id). Meaning: Done = genuine visit / task done / plan actioned; Flagged = visit recorded but not genuine; Skipped = DSR/TSE skipped with a reason; Missed = still Open at 19:00 (set by close).

### 1.2 PLAN_APPROVAL_LOG – history of every plan decision
| Column | Type | Notes |
|---|---|---|
| approval_id | VARCHAR PK | AP000001 |
| plan_header_id | VARCHAR | PLAN_HEADER |
| plan_date | DATE | |
| dsr_code | VARCHAR | |
| action | VARCHAR | **Submitted \| Approved \| Edited \| Rejected \| Escalated** |
| acted_by | VARCHAR | persona or `SYSTEM` |
| acted_at | TIMESTAMP | |
| note | VARCHAR | reject note, edit summary (`removed=OL..; added=OL..`) |
Unique: (plan_header_id, action, acted_by, acted_at).

### 1.3 TASKS
| Column | Type | Notes |
|---|---|---|
| task_id | VARCHAR PK | TK000001 |
| title | VARCHAR | |
| description | VARCHAR | optional |
| assigned_by | VARCHAR | manager (persona) |
| assigned_to | VARCHAR | strictly below assigned_by in V_SCOPE |
| created_at | TIMESTAMP | |
| due_at | TIMESTAMP | |
| status | VARCHAR | **Open \| Done \| Snoozed \| Escalated** |
| snoozed_until | TIMESTAMP | set when Snoozed (due_at + hours); R1 ignores until then |
| completed_at | TIMESTAMP | |
| escalated_to | VARCHAR | current holder of the escalation (null if never) |
| escalated_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 1.4 NOTIFICATIONS – the bell
| Column | Type | Notes |
|---|---|---|
| notification_id | VARCHAR PK | NT000001 |
| persona_code | VARCHAR | recipient |
| created_at | TIMESTAMP | |
| notif_type | VARCHAR | **Nudge \| Task \| Escalation \| Mention \| Plan \| System** |
| title | VARCHAR | one line |
| body | VARCHAR | |
| ref_type | VARCHAR | Message \| Task \| Plan \| Escalation \| Visit (what the click opens) |
| ref_id | VARCHAR | id of that object |
| is_read | BOOLEAN | |
| read_at | TIMESTAMP | |

### 1.5 MESSAGES – chat and nudges
| Column | Type | Notes |
|---|---|---|
| message_id | VARCHAR PK | MS000001 |
| thread_id | VARCHAR | 1:1 → `DM:<A>\|<B>` (the two persona codes sorted, e.g. `DM:DS005\|TS003`); group → `GRP:ROLE:<role>`, `GRP:TSE:<tse>`, `GRP:ASM:<asm>` (A3e, computed, see 3.6); legacy `TEAM:<manager>` (manager + direct reports) is an alias of the TSE/ASM groups or, for RSM/CH/GT001, still its own thread |
| msg_type | VARCHAR | **Chat \| Nudge** |
| sender | VARCHAR | persona or `SYSTEM` (system nudges) |
| recipient | VARCHAR | Nudge and DM: the other person; group / TEAM thread: null |
| body | VARCHAR | |
| mentions | VARCHAR | comma list of persona codes tagged with `@CODE` in body, e.g. `TS003,AS003` |
| created_at | TIMESTAMP | |
| acknowledged_at | TIMESTAMP | Nudge only; set when the recipient acknowledges or reads its notification (R2 reads this) |
| sent_as_email | BOOLEAN | |
| email_id | VARCHAR | EMAIL_LOG.email_id if emailed |

### 1.6 ESCALATION_RULE – configurable rules (seeded R1–R6)
| Column | Type | Notes |
|---|---|---|
| rule_code | VARCHAR PK | R1…R6 |
| trigger_event | VARCHAR | TASK_OVERDUE \| NUDGE_UNREAD \| ESCALATION_OPEN \| DSR_NOT_CHECKED_IN \| DSR_BELOW_TARGET \| PLAN_NOT_APPROVED |
| after_hours | DOUBLE | delay before the rule fires (see seed) |
| escalate_to | VARCHAR | MANAGER \| ONE_UP \| NEXT_UP \| TSE \| ASM \| TSE_THEN_ASM |
| channel | VARCHAR | **Email \| Notification** (Notification = no email) |
| is_active | BOOLEAN | |

**R1–R6 are proposed and awaiting manager confirmation; every value is configurable here, nothing is hard-coded.**
| rule_code | trigger_event | after_hours | escalate_to | channel | meaning |
|---|---|---|---|---|---|
| R1 | TASK_OVERDUE | 0 | MANAGER | Email | task Open and past due_at → assignee's manager |
| R2 | NUDGE_UNREAD | 24 | ONE_UP | Email | nudge not acknowledged 24 h → recipient's manager |
| R3 | ESCALATION_OPEN | 48 | NEXT_UP | Email | escalated item still open 48 h → next level up; stops at GT001 |
| R4 | DSR_NOT_CHECKED_IN | 0 | TSE | Notification | no check-in by 11:00 (CONFIG `DSR_IN_MARKET_BY`) → TSE |
| R5 | DSR_BELOW_TARGET | 24 | TSE_THEN_ASM | Email | day < 66% of plan, or ≥ 2 invalid visits → TSE; ASM after_hours later if unresolved |
| R6 | PLAN_NOT_APPROVED | 0 | ASM | Email | next-day plan still Pending at 07:30 → ASM |

### 1.7 ESCALATION_LOG – what the engine did
| Column | Type | Notes |
|---|---|---|
| escalation_id | VARCHAR PK | ES000001 |
| rule_code | VARCHAR | R1…R6 or `MANUAL` |
| escalated_at | TIMESTAMP | |
| subject_type | VARCHAR | Task \| Nudge \| Plan \| DSR_Day \| Escalation |
| subject_id | VARCHAR | task_id / message_id / plan_header_id / `<DSR>\|<date>` / prior escalation_id |
| subject_persona | VARCHAR | the person the issue is about |
| from_persona | VARCHAR | previous holder |
| to_persona | VARCHAR | new holder |
| step | INTEGER | 1 first escalation; 2 for R5→ASM and each R3 hop |
| reason | VARCHAR | human-readable |
| status | VARCHAR | Open \| Resolved |
| resolved_at | TIMESTAMP | |
| email_id | VARCHAR | null for notification-only rules (R4) |
Unique: (rule_code, subject_type, subject_id, step). A second run of a job hits this key and does nothing.
Each row also writes NOTIFICATIONS (type Escalation) for **both** `subject_persona` and `to_persona`, plus an EMAIL_LOG row when the rule's channel is Email.

### 1.8 EMAIL_LOG – every email (demo emails are fake)
| Column | Type | Notes |
|---|---|---|
| email_id | VARCHAR PK | EM000001 |
| created_at | TIMESTAMP | |
| trigger_type | VARCHAR | Escalation \| Chat \| Nudge \| Task |
| trigger_ref | VARCHAR | escalation_id / message_id … |
| intended_to_persona | VARCHAR | who it is meant for |
| intended_to_email | VARCHAR | from HIERARCHY_MASTER.email |
| routed_to_email | VARCHAR | actual inbox = secrets `EMAIL_ROUTE_TO` |
| subject | VARCHAR | |
| body | VARCHAR | |
| status | VARCHAR | **Sent \| Skipped \| Failed** (Skipped = SMTP not configured) |
| error | VARCHAR | detail when Failed |
Every email goes to the one test inbox in `EMAIL_ROUTE_TO` (Gmail SMTP); the intended recipient is only logged. Real addresses are never used.

### 1.9 AI_SUMMARY – cached executive summaries
| Column | Type | Notes |
|---|---|---|
| summary_id | VARCHAR PK | SM000001 |
| persona_code | VARCHAR | leader the summary is for |
| summary_date | DATE | demo date |
| bullets | VARCHAR | JSON list of 3–5 strings |
| numbers | VARCHAR | JSON of the input numbers the bullets were checked against |
| provider | VARCHAR | groq \| gemini \| ollama \| cortex \| seed \| template (A7c: labelled fallback, no AI) |
| generated_at | TIMESTAMP | |
Unique: (persona_code, summary_date) – latest wins on refresh.

### 1.10 CHAT_LOG – AI questions
| Column | Type | Notes |
|---|---|---|
| chat_id | VARCHAR PK | CQ000001 |
| persona_code | VARCHAR | asker |
| asked_at | TIMESTAMP | |
| question | VARCHAR | |
| answer | VARCHAR | |
| sql_text | VARCHAR | SQL actually run (null for rule questions) |
| source | VARCHAR | sql \| rag:<policy file> \| null (A9: a rule question the rule book cannot answer, "Not in the rule book") |
| row_count | INTEGER | |
| status | VARCHAR | OK \| Error |
| error | VARCHAR | |

### 1.11 Writes into CORE (decision 3)
- **VISIT_LOG** – check-in inserts a row (new `visit_id` VS+7 digits like the CSV); check-out fills check_out, duration_min, outcome, no_order_reason, is_genuine, invalid_reason.
- **JOURNEY_PLAN** – visit_status: Open → `Visited` (genuine, with visit_id) or `Missed` with miss_reason `Invalid visit - <reason>` / the skip reason (same convention as the CSV). `Awaiting approval` → Open on approve. Edits add rows with source `Approver add` (new value) and remove rows by setting visit_status `Removed` (new value).
- **PLAN_HEADER** – plan_status Pending → `Approved` (approved_by, approved_at); reject → `Rejected` (new value). total_outlets / carry_outlets recomputed on edit.
- **ATTENDANCE_LOG** – close_day fills day_end and hours_worked.
- **CONFIG_THRESHOLD** – new keys (A2): `DSR_MIN_COMPLETION_PCT=0.66`, `INVALID_VISITS_ESCALATE=2` (R5), `KPI_TEAM_TARGET_PCT=0.80` (A8: Dashboard target for every role except DSR), `DEMO_NOW=2026-12-10 12:00` (the live demo clock, updated by advance_day/run_job). **A8b NEW keys** (insert-if-missing): `KPI_SCORE_TARGET_PCT=0.66` (target of the score for every role), `KPI_DAY_CLOSE_TIME=19:00` (from this clock time a day counts as completed), `KPI_TREND_FLAT_PTS=5` (a score change within +/- 5 points is "flat"), `PACE_START_TIME=09:40`, `PACE_END_TIME=15:30`, `PACE_TOLERANCE=0.30` (behind-pace rule, 3.11); `LATE_START_AFTER=10:30` already existed and is now read by V_KPI_ATTENDANCE. `EMAIL_ROUTE_TO` currently exists there as a placeholder; the real value is read from secrets.
- **A11 NEW keys, proposed, pending manager** (insert-if-missing in sql/02; used by the message drafts, code defaults apply until `loader.apply_sql` has run): `INVALID_PCT_ALERT=0.05` (invalid visits / visits this month above this is raised in a draft), `ABSENT_DAYS_ALERT=2` (absent days), `UNCHECKED_ITEMS_ALERT=3` (items left Missed on the last completed day), `PLAN_PENDING_ALERT_HOURS=12` (next-day plan waiting for approval). Late start = `LATE_START_AFTER` with at least 1 late day.

---

## Part 2 – Views (read-only; all have `persona_code` so they join V_SCOPE)

Usage: `SELECT … FROM V_DSR_DAY d JOIN V_SCOPE s ON s.persona_code = d.persona_code WHERE s.viewer_code = ?`

### 2.1 V_SCOPE – who a viewer may see
| Column | Meaning |
|---|---|
| viewer_code | the logged-in persona |
| persona_code | a person inside the viewer's scope, **including the viewer's own code** |
| persona_name, role, reports_to | from HIERARCHY_MASTER |
| is_self | true when persona_code = viewer_code |
Rows: GT001 → 23; CH001/CH002 → 11 each; RS00n → 5 (self, AS, TS, 2 DSRs); AS00n → 4; TS00n → 3; DS00n → 1. 101 rows in total. Example: AS003 → AS003, TS003, DS005, DS006.

### 2.2 V_DSR_DAY – one row per DSR per plan day
| Column | Meaning |
|---|---|
| persona_code, plan_date, tse_code, asm_code, beat_code | |
| plan_header_id, plan_status | Auto \| Approved \| Pending \| Rejected |
| day_status | Present \| Leave \| Absent (ATTENDANCE_LOG) |
| is_working_day | day_status = Present (leave/absent excluded from % rules) |
| planned | JOURNEY_PLAN rows for the day, not `Removed` |
| visited | VISIT_LOG rows that day |
| genuine_visits | VISIT_LOG.is_genuine = true |
| invalid_visits | VISIT_LOG.is_genuine = false (this is what R5 counts) |
| completion_pct | genuine_visits / planned (null if not a working day) |
| target_pct | CONFIG `DSR_MIN_COMPLETION_PCT` (0.66) |
| target_met | completion_pct >= target_pct (null if not a working day) |
| target | CEIL(target_pct × planned), i.e. CEIL(0.66 × planned outlets); `planned` includes carry-overs: 25 → 17, 30 → 20, 29 → 20 |
| first_check_in | earliest VISIT_LOG.check_in that day (null if none; R4 reads this) |

### 2.3 V_TSE_DAY – one row per TSE per plan day
| Column | Meaning |
|---|---|
| persona_code, plan_date, asm_code | |
| day_status, is_working_day | as above |
| planned | own JOURNEY_PLAN rows (role TSE) |
| genuine_visits, invalid_visits | own VISIT_LOG rows |
| min_visits | CONFIG `MIN_VISITS_MARKET_DAY` (10) |
| market_day | is_working_day AND genuine_visits >= min_visits |
Period rule (separate from the day): market days ÷ working days ≥ CONFIG `MIN_MARKET_DAY_PCT` (0.66); leaders compute it as `SUM(market_day)/COUNT(*) WHERE is_working_day`.

### 2.4 V_TEAM_CHECKLIST – checklist completion per person per day
| Column | Meaning |
|---|---|
| persona_code, role, checklist_date | |
| items_total, items_done, items_open, items_flagged, items_skipped, items_missed | counts by DAILY_CHECKLIST.status |
| completion_pct | items_done / items_total |

### 2.5 V_SALES_MTD – per DSR per month
| Column | Meaning |
|---|---|
| persona_code (DSR), month_start | |
| ordered_value | SUM(ORDER_LINE.line_value) |
| invoiced_value | SUM(INVOICE_LINE.line_value) |
| bills, billed_outlets | distinct invoice_id, distinct outlet_code |
| lines_per_bill | invoice lines ÷ bills |
| target_value, target_bills, target_billed_outlets | TARGETS |
| achievement_pct | invoiced_value / target_value |
Month in progress is month-to-date because the data stops at 10 Dec 12:00.

### 2.6 V_VISIT_QUALITY – per person per day
| Column | Meaning |
|---|---|
| persona_code, role, visit_date | |
| visits, genuine, invalid, invalid_pct | |
| invalid_geofence, invalid_too_short, invalid_mock | counts by reason (one visit can have two reasons, so they may add to more than `invalid`) |
| avg_duration_min | |

### 2.7 – 2.12 KPI views for the Dashboard (A8, NEW) [sql/04_kpi_views.sql]
Read-only, no new tables. **Row meaning: `persona_code` is the person whose TEAM the row covers** (a DSR's team is only themselves). Scope them like every other view: `SELECT x.* FROM V_KPI_SUMMARY x JOIN V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?`. The viewer's own row is `persona_code = viewer` (V_SCOPE always contains the viewer), a direct report is a row with `reports_to = viewer`. A row only aggregates the subtree of its `persona_code`, so a viewer never sees more than their own scope. A DSR sees exactly one row, their own.
- **Who counts:** adherence, target days, quality and sales cover the **DSRs in scope**. A TSE's own visits are only in the `tse_*` columns of V_KPI_SUMMARY.
- **Window (V_KPI_SUMMARY, V_KPI_QUALITY): month to date on the demo clock** (`CONFIG_THRESHOLD.DEMO_NOW`, never the laptop clock), **including the partial current day**, the same window as `ai_summary` (`plan_date` from the 1st of the month up to and including today). At 10 Dec 12:00 the 10 Dec plan counts in full as planned while only the morning's visits are done. V_KPI_DAILY has all dates (pick any window), V_KPI_SALES all months (`is_current_month` marks the demo month).
- Ratios are fractions (0.66 = 66%) and are NULL when the denominator is 0 (zero-plan days, empty teams, zero sales target), so charts must handle null. Leave and absent days are excluded from planned, genuine and the target-day counts. Carry-overs count, Removed rows do not (same `planned` as V_DSR_DAY).
- **LEGACY (A8b):** `days_target_met`, `days_target_pct`, `working_days`, `adherence_pct`, `on_target` and `target_pct` include the day in progress (the A8 window above) and stay unchanged. **A page must show the score from `score_pct`, not `days_target_pct`.** `score_pct` counts COMPLETED days only (Option B): a day counts once its `plan_date` is before the demo date, or the demo clock is at or after `KPI_DAY_CLOSE_TIME` (19:00). **Moving the demo clock to 19:00 or later (or to a new day) changes `score_pct`, `score_days`, `score_trend_pts`, `completion_done_pct` and `planned_done` / `genuine_done`**, because the day just finished starts to count. Today is shown separately by V_KPI_TODAY.

| View | One row per | Columns |
|---|---|---|
| **V_KPI_SUMMARY** (2.7) | person, month to date | persona_code, persona_name, role, reports_to, period_start, period_end, dsr_count, **planned**, **genuine_visits**, **adherence_pct** (genuine / planned), working_days (DSR days worked with a plan), days_target_met, days_target_pct, invalid_visits, **target_pct**, **on_target** (adherence_pct >= target_pct, NULL if nothing planned), tse_planned, tse_genuine, tse_working_days, tse_market_days (own visits of the TSEs in scope, same as V_TSE_DAY) |
| **V_KPI_DAILY** (2.8) | person × date | persona_code, plan_date, dsrs_working, planned, genuine_visits, invalid_visits, completion_pct, dsrs_on_target |
| **V_KPI_BY_REPORT** (2.9) | person (not GT) | persona_code, persona_name, role, reports_to, planned, genuine_visits, adherence_pct, working_days, days_target_met, days_target_pct, invalid_visits, target_pct, on_target. Same numbers as V_KPI_SUMMARY; for ranking bars use `reports_to = viewer` |
| **V_KPI_SALES** (2.10) | person × month | persona_code, persona_name, role, reports_to, month_start, is_current_month, ordered_value, invoiced_value, target_value, achievement_pct (invoiced / target), bills, target_bills, billed_outlets, target_billed_outlets (sums over the DSRs in scope) |
| **V_KPI_QUALITY** (2.11) | person, month to date | persona_code, persona_name, role, reports_to, period_start, period_end, visits, genuine, invalid, invalid_pct, invalid_geofence, invalid_mock, invalid_too_short (reasons can overlap) |
| **V_KPI_OPEN** (2.12) | person, now | persona_code, persona_name, role, reports_to, open_escalations (subject in scope, status Open), pending_plans (plan Pending), open_tasks (assigned to someone in scope, not Done), unchecked_items (today's checklist items still Open) |

**Targets:** `target_pct` is the existing `DSR_MIN_COMPLETION_PCT` (0.66) on a DSR's own row and the new **`KPI_TEAM_TARGET_PCT` (0.80, one cell in CONFIG_THRESHOLD)** on every other role's row (built-in fallback 0.80 if the key is missing). `invalid_visits` in V_KPI_SUMMARY comes from V_DSR_DAY, V_KPI_QUALITY's `invalid` from V_VISIT_QUALITY (equal on the current data, they could differ only for a visit on a day with no plan and no attendance row). **Cost** (GT001, DuckDB, 30 runs): SUMMARY 44 ms, BY_REPORT 39 ms, DAILY 24 ms, SALES 22 ms, QUALITY 16 ms, OPEN 13 ms, all six 155 ms. V_KPI_BY_REPORT recomputes V_KPI_SUMMARY, so a page that already loaded SUMMARY can derive the ranking from it (`reports_to = viewer`) and skip that query. **AI text-to-SQL** may use V_KPI_SUMMARY, V_KPI_BY_REPORT and V_KPI_OPEN (same V_SCOPE wrapping, safe because of the row meaning above); DAILY, SALES and QUALITY are not offered to the model (they overlap V_DSR_DAY, V_SALES_MTD, V_VISIT_QUALITY). **Superseded:** since A12 the model is offered DAILY, SALES and QUALITY too; the current list is 17 views (`ai.ask.VIEWS`, see 3.10 addendum A12).

### 2.7b – 2.8b Columns ADDED in A8b (nothing above is changed or BREAKING)
All appended at the end of the view, so every A8 query and test keeps working.

| View | New columns |
|---|---|
| **V_KPI_SUMMARY** and **V_KPI_BY_REPORT** | **score_pct** (DSR: `score_days_met / score_days`; any other role: the simple average of the `score_pct` of the people directly under them, NULLs skipped, NULL if none), score_days_met and score_days (DSR rows only, completed working days), score_from (how many direct reports were averaged, NULL on a DSR), score_through (the latest completed plan date counted), score_target_pct (`KPI_SCORE_TARGET_PCT`, 0.66 for every role), score_on_target (`score_pct >= score_target_pct`, NULL without a score), score_trend_pts (score through the latest completed date minus the score through the one before, in points, same roll-up for managers, NULL with fewer than two completed dates), planned_done, genuine_done, completion_done_pct (genuine / planned on completed days, pooled over the DSRs in scope) |
| **V_KPI_DAILY** | day_status (DSR rows: Present / Absent / Leave, else NULL), target_met (DSR rows, working days), target_visits (sum of CEIL(0.66 x planned) over the working DSRs of the team, the DSR's own target on a DSR row), is_complete (the day counts as completed, False for the day in progress) |

### 2.13 – 2.17 More KPI views (A8b, NEW) [sql/04_kpi_views.sql]
Scope exactly like A8 (`JOIN V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?`). Ratios are fractions, NULL on a zero denominator.

| View | One row per | Row meaning of `persona_code` | Columns |
|---|---|---|---|
| **V_KPI_ATTENDANCE** (2.13) | person × date, DSR and TSE only | the person | persona_code, persona_name, role, reports_to, att_date, status (Present / Absent / Leave), day_start, day_end, leave_type (LEAVE_LOG, only on Leave days), late_start (Present and day_start later than `LATE_START_AFTER`, else NULL), is_today, absent_today. ATTENDANCE_LOG has **no rows for ASM, RSM, CH and GT**, and Absent rows carry no reason |
| **V_KPI_ATTENDANCE_MTD** (2.14) | DSR and TSE, month to date up to and including the demo date | the person | persona_code, persona_name, role, reports_to, period_start, period_end, present_days, absent_days, leave_days, late_days, last_absent_date, status_today, day_start_today, leave_type_today, absent_today, leave_today, late_today |
| **V_KPI_ESCALATIONS** (2.15) | escalation | the person the escalation is ABOUT (`subject_persona`) | persona_code, persona_name, escalation_id, rule_code, escalated_at, step, reason, status (Open / Resolved), resolved_at, from_persona, from_name, from_role, to_persona, to_name, to_role, age_hours (Open: hours since escalated_at on the demo clock, Resolved: escalated_at to resolved_at) |
| **V_KPI_ESCALATION_COUNTS** (2.16) | person as the holder (`to_persona`), all time | the holder | persona_code, persona_name, role, reports_to, received_total, received_open, received_resolved, forwarded_onward (escalations the person passed on: `from_persona` = the person and not the subject), oldest_open_hours |
| **V_KPI_TODAY** (2.17) | person (their team), the demo date | the person whose team the row covers | persona_code, persona_name, role, reports_to, today, dsr_count, dsrs_working, dsrs_absent, dsrs_on_leave, planned_today, genuine_today, invalid_today, target_today (sum of CEIL(0.66 x planned) over the working DSRs), remaining_to_target (sum of max(target - genuine, 0)), completion_today, dsrs_on_target (so far), dsrs_not_checked_in (working, no check-in yet), tse_count, tse_planned_today, tse_genuine_today, tse_min_visits (`MIN_VISITS_MARKET_DAY`, 10), tses_market_day. The `tse_*` columns are NULL when no TSE is in the team (a DSR row); on a TSE row they are that TSE's own visits |

**ESCALATION_LOG stores no resolver.** `status = Resolved` and `resolved_at` are set by the engine when the cause is cleared (task Done, plan no longer Pending, nudge acknowledged, DSR-day issue read by the holder). The views therefore only offer "received", "held by", "resolved while held by" and "forwarded onward", never "resolved by". **Cost** (GT001 / DS005, DuckDB, 30 runs, median ms): SUMMARY 79 / 56, BY_REPORT 67 / 62, DAILY 19 / 20, ATTENDANCE 9 / 9, ATTENDANCE_MTD 12 / 12, ESCALATIONS 8 / 8, ESCALATION_COUNTS 12 / 12, TODAY 32 / 32; SUMMARY is slower than in A8 (44 ms) because it also rolls the score up the hierarchy. Not offered to the AI text-to-SQL: only V_KPI_SUMMARY, V_KPI_BY_REPORT and V_KPI_OPEN, and the first two show the score columns in the schema text.

### 2.19 V_KPI_AREA (A10c, NEW) [sql/04_kpi_views.sql]
One row per beat (40 rows), from `CORE.BEAT_MASTER`. Row meaning of `persona_code` = the DSR who owns the beat. Scope exactly like the other views (`JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?`), so a TSE sees the beats of their DSRs, a DSR only their own, the Head of GT all 40.

| Column | Meaning |
|---|---|
| persona_code, persona_name, role, reports_to | the DSR who owns the beat (role is always DSR), and their TSE as `reports_to` |
| beat_code, beat_name | e.g. BT022, "BTM 1st Stage Beat" |
| locality, area | place names (locality "BTM 1st Stage", area "Jayanagar") |
| weekday_iso, weekday_name | 1 to 5 and Monday to Friday: the day the DSR works that beat |
| tse_code, tse_name | the TSE above the DSR |
| planned_outlets | outlets planned on the beat (25) |

`ai/ask.py` lists it in `VIEWS` and in the schema given to the model, so text-to-SQL can use it. Run `loader.apply_sql` to create it (the live `srtm.duckdb` needs this and the other `V_KPI_*` views).

---

## Part 3 – Functions the pages call

Module in brackets. `persona_code`/`viewer_code` is the logged-in person (from session). Anyone below = V_SCOPE minus self.
Main example persona: **DS005 Mahesh Rao** (DSR, reports to TS003 Kiran Naik, ASM AS003 Arjun Singh), beat BT024, plan **PH000800** for 2026-12-10, status **Pending**, approver TS003; carry-overs OL000572, OL000570, OL000569, OL000571 (from BT023, plan rows JP0017133–JP0017136).

### 3.1 Login and scope [engine/accounts.py]
**`check_login(login_name: str, password: str) -> dict`** – bcrypt against USER_ACCOUNT. Raises `NotAllowed("Wrong login or password")` (same message for both).
```
check_login("ds005", "Demo@123") ->
{"persona_code": "DS005", "persona_name": "Mahesh Rao", "role": "DSR", "reports_to": "TS003",
 "asm_code": "AS003", "tse_code": "TS003", "area": "Jayanagar", "email": "ds005@srtm-demo.local",
 "home_page": "My Day"}          # DSR/TSE -> "My Day"; GT/CH/RSM/ASM -> "Team"
```
**`scope(viewer_code) -> list[dict]`** – V_SCOPE rows, self first. Unknown code → `NotFound`.
```
scope("AS003") -> [{"persona_code":"AS003","persona_name":"Arjun Singh","role":"ASM","reports_to":"RS003","is_self":true},
                   {"persona_code":"TS003","persona_name":"Kiran Naik","role":"TSE","reports_to":"AS003","is_self":false},
                   {"persona_code":"DS005",...}, {"persona_code":"DS006",...}]
```
**`chat_contacts(viewer_code) -> list[dict]`** – people the viewer may chat with: their manager, their direct reports, everyone in their own scope (below them), **peers** (same `reports_to` as the viewer, `relation: "peer"` — *proposed per PROJECT_BRIEF §4 "manager, team and peers", please confirm*), **and anyone who sent them a nudge** (`relation: "nudge_sender"`, so a DSR can reply to an ASM or RSM who nudged them; `SYSTEM` nudges add nobody). `send_message` to a DM uses the same list, so peers can chat. Nobody else.
```
chat_contacts("TS003") -> [{"persona_code":"AS003","persona_name":"Arjun Singh","role":"ASM","relation":"manager"},
                           {"persona_code":"DS005","persona_name":"Mahesh Rao","role":"DSR","relation":"direct_report"},
                           {"persona_code":"DS006","persona_name":"Ganesh Nayak","role":"DSR","relation":"direct_report"}]
chat_contacts("DS005") -> [{"persona_code":"TS003","persona_name":"Kiran Naik","role":"TSE","relation":"manager"}]
```

### 3.2 Demo clock [engine/clock.py]
**`now() -> str`** `'2026-12-10 12:00:00'`. **`today() -> str`** `'2026-12-10'`.
**`advance_day() -> dict`** – moves the clock to 07:00 of the next working day (CALENDAR.is_working_day); runs no job. Head of GT only is enforced by the page.
```
advance_day() -> {"previous": "2026-12-10 12:00:00", "now": "2026-12-11 07:00:00"}
```

### 3.3 My day and visits [engine/visits.py]
**`my_day(persona_code, date=None, viewer_code=None) -> dict`** – checklist and progress. `date` defaults to today. If `viewer_code` is given it must have `persona_code` in scope, else `NotAllowed` (drill-down from Team).
```
my_day("DS005") ->
{"persona_code":"DS005","date":"2026-12-10","role":"DSR",
 "plan":{"plan_header_id":"PH000800","status":"Pending","approver":"TS003","locked":true,
         "lock_message":"Waiting for TSE approval"},
 "progress":{"planned":29,"genuine":7,"completion_pct":0.24,"target_pct":0.66,"target":20,
             "target_met":false,"is_working_day":true},       # TSE: {"genuine":5,"min_visits":10,"market_day":false}
 "items":[{"checklist_id":"CK000001","item_type":"Visit","ref_id":"JP0017133","outlet_code":"OL000572",
           "title":"Srinivasa Kirana Banashankari 2nd Stage","plan_seq":1,"is_carry_over":true,
           "status":"Open","status_note":null}, ... ]}
```
**A3f (NEW) `my_day`:** `open_visit_id` now also finds a visit left open on an **earlier day** (after `advance_day`), and `open_visit_date` (NEW, the visit's own date, null when none) tells which day it belongs to. Show it with that date and let the person check it out; `check_out(visit_id, ...)` works on it. For a drill-down on a past `date` only that day's open visit is reported.

**A3b additions to `my_day`:** `open_visit_id` (the person's checked-in, not-checked-out visit today, else null), `day_closed` (true once `close_day` has run for that day), `attendance` (`{status, day_start, day_end, hours_worked}` from ATTENDANCE_LOG for that day, or null), and `outlet_class` (A/B/C) on every item with an outlet. Helper functions: **`open_visit_id(persona_code, date=None) -> str|None`**, **`day_closed(persona_code, date=None) -> bool`**, **`no_order_reasons(role="DSR") -> list[str]`** (A3d: the "No order" reasons recorded in VISIT_LOG for that role. DSR: Competitor scheme, Credit limit issue, Owner not available, Price concern, Stock sufficient. TSE: `TSE review call` only, never offered to a DSR. Other roles: empty list). **A3d: `open_visit(persona_code, date=None) -> {"visit_id", "outlet_code", "distance_m"} | None`** – the person's visit with check_out NULL; `open_visit_id` reads from it. **A3f (BREAKING for `date=None`):** with no date it returns the latest open visit **on or before today** (so one left open overnight is found) and the dict has a new key `visit_date`; with a date it still means that day only. `check_in` now refuses (`InvalidState("Already checked in - check out first")`) while the person has any open visit, not only today's.

Items are built at 07:30 (job) and ordered carry-overs first, then plan_seq. If the checklist for that day does not exist yet, the function returns it empty with `"built": false`. (Counts in the example are the real VISIT_LOG values for DS005 on 10 Dec: 7 genuine visits.)

**`check_in(persona_code, outlet_code, mode="at_outlet", lat=None, lon=None, mock_gps=False) -> dict`**
- `mode="at_outlet"`: position = outlet coordinates + a random 20–40 m offset. `mode="away_300m"`: outlet + 300 m. If `lat`/`lon` are given (later, real GPS) they override `mode`.
- Inserts VISIT_LOG (check_in = clock now, check_out null), computes distance, sets the checklist item to **Flagged** at once when distance > CONFIG `GEOFENCE_M` or mock GPS.
- Raises `PlanLocked` if the person's plan for today is Pending; `NotFound` if the outlet is not in today's plan; `InvalidState` if already checked in and not checked out.
```
check_in("DS005", "OL000584", "away_300m") ->
{"visit_id":"VS0014072","outlet_code":"OL000584","check_in":"2026-12-10 12:00:00",
 "distance_m":300.0,"within_geofence":false,"status":"Flagged","reason":"outside geo-fence (300 m)"}
```
**`check_out(visit_id, outcome, no_order_reason=None, demo_minutes=None, *, caller_code) -> dict`** – **BREAKING (A3b): `caller_code` is a required keyword-only argument.** Only the visit's owner, or the owner's TSE (`reports_to`) for a DSR visit, may check out; anyone else gets `NotAllowed`. After `close_day` for that person and day → `InvalidState("The day is closed")`. `outcome` ∈ Order \| No order \| Shop closed. Fills VISIT_LOG, runs `validate_visit`, updates JOURNEY_PLAN and the checklist (Done or Flagged). `No order` needs `no_order_reason` (else `BadInput`). **`demo_minutes`**: because the demo clock does not tick, the page passes the time spent (e.g. 5); check_out = check_in + demo_minutes. Without it, duration = now − check_in (usually 0 → "too short"). `Shop closed` counts as a recorded outcome; twice on the same weekday feeds MOVE_DAY_SUGGESTION.
```
check_out("VS0014073", "Order", demo_minutes=5) ->
{"visit_id":"VS0014073","duration_min":5.0,"is_genuine":true,"invalid_reason":null,"status":"Done",
 "progress":{"planned":29,"genuine":8,"completion_pct":0.28,"target":20,"target_met":false}}
```
**`validate_visit(distance_m, duration_min, mock_gps, outcome) -> dict`** – pure rule check, thresholds from CONFIG (`GEOFENCE_M` 100, `MIN_VISIT_MIN` 3). Genuine = distance ≤ 100 AND duration ≥ 3 AND not mock AND outcome recorded. Reason text matches the CSV format.
```
validate_visit(300.0, 5.0, False, "Order") ->
{"is_genuine":false,"reasons":["outside geo-fence (300 m)"],"invalid_reason":"outside geo-fence (300 m)"}
```
**`skip_outlet(persona_code, plan_id, reason) -> dict`** – **raises `PlanLocked` while the person's plan for today is Pending** (A3b, same lock as check-in). Checklist item → Skipped; JOURNEY_PLAN → Missed with that reason. `reason` ∈ Shop closed \| Owner not available \| Ran out of time, plus Office / review work for TSE only. All four values appear in the generated data; none is invented. Skipped counts as not genuine.
```
skip_outlet("DS005", "JP0017146", "Shop closed") ->
{"checklist_id":"CK000007","outlet_code":"OL000585","status":"Skipped","status_note":"Shop closed"}
```
**`close_day(persona_code) -> dict`** – open items → Missed; fills ATTENDANCE_LOG.day_end/hours_worked; returns the day result. **Raises `InvalidState("Check out of your open visit first")` while the person has a visit that is not checked out, from today or an earlier day** (A3b, A3f). **A3f (NEW): if the person has no ATTENDANCE_LOG row for that day, one is created** (status Present, day_start = first check-in that day or NULL, day_end = now, hours_worked when day_start exists), so `day_closed` is true afterwards (e.g. 11 Dec after `advance_day`). People who already have a row behave as before. **A3f (BREAKING): the 19:00 job no longer skips people with an open visit and no longer returns `not_closed`.** It first force-closes every open visit (today or earlier) as "outcome not recorded": `check_out = now`, `duration_min`, `is_genuine = false`, `invalid_reason = "outcome not recorded"`, JOURNEY_PLAN row Missed with `"Invalid visit - outcome not recorded"`, checklist item Flagged; then it closes every day. The result has `force_closed` (NEW: list of persona codes that had a visit force-closed).
```
close_day("DS005") -> {"date":"2026-12-10","marked_missed":17,"planned":29,"genuine":7,
                       "completion_pct":0.24,"target_met":false}
```

### 3.4 Plans [engine/plans.py]
Who may act: the plan's `needs_approval_from` TSE; the TSE's ASM once rule R6 has escalated it. Others → `NotAllowed`. Non-Pending plan → `InvalidState`.
**`pending_plans(viewer_code) -> list[dict]`** – Pending plans in scope that the viewer can act on, outlets included.
```
pending_plans("TS003") -> [{"plan_header_id":"PH000800","plan_date":"2026-12-10","dsr_code":"DS005","dsr_name":"Mahesh Rao",
  "beat_code":"BT024","total_outlets":29,"carry_outlets":4,"needs_approval_from":"TS003","escalated_to":null,
  "outlets":[{"plan_id":"JP0017133","outlet_code":"OL000572","outlet_name":"Srinivasa Kirana Banashankari 2nd Stage",
              "outlet_class":"C","plan_seq":1,"source":"Carry-over","carry_from_beat":"BT023","priority_score":5.14}, ...]}]
```
**`plan_detail(plan_header_id, viewer_code) -> dict`** (A3b) – read-only view for anyone in scope of the plan's DSR (the DSR, TSE, ASM and above); others `NotAllowed`. `{"plan_header_id","plan_date","dsr_code","dsr_name","beat_code","status","total_outlets","carry_outlets","needs_approval_from","escalated_to","outlets":[...]}` where each outlet has the same keys as in `pending_plans` (`source`, `carry_from_beat`, `priority_score`, `outlet_class`, `visit_status` ...).
**`addable_outlets(plan_header_id, viewer_code) -> list[dict]`** (A3b) – outlets the approver may add: the DSR's own outlets, not permanently closed, not already in the plan. `[{"outlet_code","outlet_name","outlet_class","beat_code"}, ...]`. Viewer must be above the DSR (not the DSR, not out of scope) else `NotAllowed`.
**`approve_plan(plan_header_id, approver_code, note=None) -> dict`** – status Approved, rows `Awaiting approval` → Open, log row, notification to the DSR, checklist unlocked.
```
approve_plan("PH000800","TS003") -> {"plan_header_id":"PH000800","status":"Approved","approved_by":"TS003","approved_at":"2026-12-10 12:00:00"}
```
**`edit_plan(plan_header_id, approver_code, remove=[], add=[], order=None, note=None) -> dict`** – `remove`/`add` are outlet codes, `order` an optional full list of outlet codes; **an edit also approves** (action Edited). Cap = CONFIG `REPLAN_CAP` (30) else `BadInput`. **An added outlet must belong to that DSR (`OUTLET_MASTER.dsr_code`), else `BadInput`** (A3b). After any edit `plan_seq` is renumbered 1..n (in `order` if given) and, when the day's checklist is already built, the Visit items of removed outlets are deleted, items for added outlets are created and every item's `plan_seq` is copied from the plan.
```
edit_plan("PH000800","TS003", remove=["OL000571"]) -> {"plan_header_id":"PH000800","status":"Approved","total_outlets":28,"action":"Edited"}
```
**`reject_plan(plan_header_id, approver_code, note) -> dict`** – `note` required. Carry-overs are removed, the plan falls back to the original beat, status Rejected, DSR can check in on the beat.
```
reject_plan("PH000800","TS003","Too far for one day") -> {"plan_header_id":"PH000800","status":"Rejected","total_outlets":25}
```

### 3.5 Tasks [engine/tasks.py]
**`create_task(assigned_by, assigned_to, title, due_at, description=None) -> dict`** – assignee must be strictly below `assigned_by` (else `NotAllowed`); creates notification (type Task) and a checklist item for the due day.
```
create_task("TS003","DS005","Visit the 4 carry-over outlets first","2026-12-10 17:00:00") ->
{"task_id":"TK000001","status":"Open","assigned_by":"TS003","assigned_to":"DS005","due_at":"2026-12-10 17:00:00","escalated_to":null}
```
**`list_tasks(persona_code, view="assigned_to_me", status=None) -> list[dict]`** – `view` ∈ assigned_to_me \| assigned_by_me \| escalated_to_me. Rows have all TASKS columns plus `assigned_to_name`, `assigned_by_name`, `is_overdue`.
**`update_task(task_id, actor_code, action, hours=None) -> dict`** – `action` ∈ done \| snooze. Snooze needs `hours` (> 0): `snoozed_until = max(now, due_at) + hours`. Actor must be assignee, assigner or current escalated_to. Done task → `InvalidState`.
```
update_task("TK000001","DS005","snooze", hours=2) -> {"task_id":"TK000001","status":"Snoozed","snoozed_until":"2026-12-10 19:00:00"}
```
**`escalate_task(task_id, actor_code, note=None) -> dict`** – manual; goes one level up via `reports_to` of the current holder (`escalated_to`, else assignee). Writes ESCALATION_LOG (rule_code MANUAL), notifications for both, and an email. At GT001 → `InvalidState("Already at the top")`.
```
escalate_task("TK000001","DS005") -> {"task_id":"TK000001","status":"Escalated","escalated_to":"TS003","escalation_id":"ES000001"}
```

### 3.6 Nudges, messages, email [engine/messages.py]
**`send_nudge(sender_code, recipient_code, body) -> dict`** – recipient strictly below sender (else `NotAllowed`); `sender_code` may be `SYSTEM` (engine only). Creates MESSAGES (Nudge) + notification (Nudge). Unacknowledged for after_hours of R2 → escalation.
```
send_nudge("TS003","DS005","Please start with the carry-over outlets") ->
{"message_id":"MS000001","thread_id":"DM:DS005|TS003","msg_type":"Nudge","sender":"TS003","recipient":"DS005","acknowledged_at":null}
```
**`acknowledge_nudge(message_id, persona_code) -> dict`** – recipient only. Marking the nudge's notification read does the same.
**`chat_groups(viewer_code) -> list[dict]`** – **NEW (A3e).** Groups the viewer belongs to, computed from HIERARCHY_MASTER (no table): `[{"thread_id","name","kind","members":[{"persona_code","persona_name","role"}]}]`. `kind` ∈ `role` \| `tse_team` \| `asm_area`. Only members can see, read and send.
| thread_id | name | members |
|---|---|---|
| `GRP:ROLE:CH` / `RSM` / `ASM` / `TSE` / `DSR` | Cluster Heads / RSMs / ASMs / TSEs / DSRs | everyone with that role (4 / 4 / 4 / 8); `GRP:ROLE:CH` = GT001 + CH001 + CH002 (3) |
| `GRP:TSE:<TSE>` | `TSE team - TS003 (Kiran Naik)` | the TSE + their DSRs |
| `GRP:ASM:<ASM>` | `ASM area - AS003 (Arjun Singh)` | the ASM + their TSE + that TSE's DSRs |
GT001 is in `GRP:ROLE:CH` only, no other group. **Aliases:** `TEAM:<TSE>` = `GRP:TSE:<TSE>` and `TEAM:<ASM>` = `GRP:ASM:<ASM>`; the old id is still accepted by every function and its stored messages show in the group; new messages are stored under the `GRP:` id. `TEAM:<RSM|CH|GT001>` have no group and keep working as before (legacy manager threads).
```
chat_groups("DS005") -> [{"thread_id":"GRP:ROLE:DSR","name":"DSRs","kind":"role","members":[...8]},
  {"thread_id":"GRP:TSE:TS003","name":"TSE team - TS003 (Kiran Naik)","kind":"tse_team",
   "members":[{"persona_code":"TS003","persona_name":"Kiran Naik","role":"TSE"},{"persona_code":"DS005",...},{"persona_code":"DS006",...}]},
  {"thread_id":"GRP:ASM:AS003","name":"ASM area - AS003 (Arjun Singh)","kind":"asm_area","members":[AS003, TS003, DS005, DS006]}]
```
**`chat_threads(viewer_code) -> list[dict]`** – the viewer's groups, legacy TEAM threads and DMs with messages, newest first. **BREAKING (A3e):** the TSE team / ASM area threads are listed under their `GRP:` id (not `TEAM:<TSE|ASM>`); each item also has `kind` (`dm` \| `team` \| a group kind) and group `title` = the group name.
```
chat_threads("DS005") -> [{"thread_id":"GRP:TSE:TS003","title":"TSE team - TS003 (Kiran Naik)","kind":"tse_team","members":["TS003","DS005","DS006"],
                            "member_names":{"TS003":"Kiran Naik","DS005":"Mahesh Rao","DS006":"Ganesh Nayak"},
                            "last_message":"@DS005 please call OL000578","last_at":"2026-12-09 16:10:00","unread_mentions":1}, ...]
```
**`thread_members(thread_id, viewer_code) -> list[dict]`** (A3b) – `[{"persona_code","persona_name","role"}, ...]`. Not a member → `NotAllowed`.
**`mention_candidates(thread_id, prefix, viewer_code=None) -> list[dict]`** – **NEW (A3e).** Members whose code, full name or any word of the name starts with `prefix` (case ignored, a leading `@` ignored, empty = all), same item shape as `thread_members`. Pass `viewer_code` to enforce membership (`NotAllowed`).
```
mention_candidates("GRP:TSE:TS003", "ki") -> [{"persona_code":"TS003","persona_name":"Kiran Naik","role":"TSE"}]  # "Kiran"; DS005 "Mahesh Rao" does not match
```
**`list_messages(thread_id, viewer_code, limit=None, since_hours=None) -> list[dict]`** – **BREAKING (A3e):** `limit` now defaults to all (was 100). Full history, oldest first, all MESSAGES columns + `sender_name`, **`type`** and **`reply_to`** (NEW). `type` ∈ `Nudge` \| `Reply` \| `Chat`: a Reply is a chat message by the nudged person after a nudge to them (until the next nudge to them), `reply_to` = that nudge's `message_id` (else null). `limit` keeps the newest N, `since_hours` the last N demo hours (`engine.clock.now()`); `limit` < 1 or negative `since_hours` → `BadInput`. Nothing is ever deleted: messages and nudges are returned after a new login and after the clock moves on. Not a member → `NotAllowed`.
**`send_message(sender_code, thread_id, body, send_as_email=False, mentions=None) -> dict`** – members only. **Mentions (A3e):** `@CODE` (e.g. `@DS005`) and `@FirstName` (case ignored, only when it matches exactly one member; otherwise plain text) are parsed from the body; the optional `mentions` list of codes is merged in (backward compatible). An unknown or non-member code → `BadInput`. Each mentioned person other than the sender gets one notification (type Mention), so their `unread_count` rises by one. `mentions` in the result lists the mentioned persona codes (also stored comma-separated). **Nudge reply (A3e):** a reply sent in the 1:1 thread of a nudge (`DM:<A>|<B>`) sets `acknowledged_at` on the nudges sent to the sender and returns their ids in `acknowledged_nudges`; the nudge notification is marked read separately (`mark_read`, or `acknowledge_nudge`). `send_as_email=True` adds an EMAIL_LOG row for the other member(s) (routed to `EMAIL_ROUTE_TO`) and sets `sent_as_email`. `thread_id` in the result is the id the message was stored under (the `GRP:` id for an alias).
```
send_message("TS003","GRP:TSE:TS003","@DS005 please call OL000578 today", send_as_email=True) ->
{"message_id":"MS000002","thread_id":"GRP:TSE:TS003","mentions":["DS005"],"sent_as_email":true,"email_id":"EM000001",
 "email_status":"Sent","acknowledged_nudges":[]}          # email_status "Skipped" when SMTP is not configured
```

### 3.7 Notifications [engine/notifications.py]
**`list_notifications(persona_code, unread_only=False, limit=50) -> list[dict]`** – newest first, all NOTIFICATIONS columns.
**`unread_count(persona_code) -> int`** – polled every 20 s by the bell.
**`mark_read(persona_code, notification_ids=None) -> int`** – None = all; returns number changed. Other people's ids are ignored.
```
list_notifications("DS005", unread_only=True) -> [{"notification_id":"NT000004","persona_code":"DS005","created_at":"2026-12-10 11:00:00",
 "notif_type":"Escalation","title":"Not checked in by 11:00","body":"TS003 has been told.","ref_type":"Escalation","ref_id":"ES000002",
 "is_read":false,"read_at":null}]
unread_count("DS005") -> 1        mark_read("DS005") -> 1
```

### 3.8 Team [engine/team.py]
**`team_table(viewer_code, date=None) -> list[dict]`** – one row per person below the viewer for the day (from V_DSR_DAY / V_TSE_DAY / V_TEAM_CHECKLIST / V_VISIT_QUALITY). Nulls where a column does not apply to the role.
```
team_table("AS003", "2026-12-10") ->
[{"persona_code":"TS003","persona_name":"Kiran Naik","role":"TSE","day_status":"Present","checklist_pct":0.42,
  "planned":12,"genuine_visits":5,"completion_pct":null,"target_met":null,"market_day":false,"invalid_visits":0,"plan_status":"Auto","open_tasks":0,"open_escalations":0},
 {"persona_code":"DS005","persona_name":"Mahesh Rao","role":"DSR","day_status":"Present","checklist_pct":0.24,
  "planned":29,"genuine_visits":7,"completion_pct":0.24,"target_met":false,"market_day":null,"invalid_visits":0,"plan_status":"Pending","open_tasks":1,"open_escalations":0}, ...]
```
`open_escalations` (A3b) = Open ESCALATION_LOG rows whose `subject_persona` is that person. Drill-down = `my_day(persona, date, viewer_code)`.

### 3.9 Jobs [engine/jobs.py]
**`run_job(job, viewer_code) -> dict`** – `job` ∈ `'0730'` \| `'1100'` \| `'1900'`; only GT001 (else `NotAllowed`). Sets the clock forward to that time of the current day if earlier (never backwards), then runs. **Idempotent**: unique keys (1.1, 1.7) mean a second run creates nothing new.
- `0730`: build today's checklists; rule R6; notify approvers of Pending plans.
- `1100`: rule R4.
- `1900`: R5 for today; close all open items → Missed; re-plan tomorrow with `engine/replan.py` (cap 30, 2 km), write PLAN_HEADER/JOURNEY_PLAN/CARRY_DROPPED, log `Submitted`, notify TSE when Pending.
- Every job also sweeps R1, R2, R3 and the R5 second step (ASM).
```
run_job("0730","GT001") -> {"job":"0730","ran_at":"2026-12-10 12:00:00","checklist_items_created":293,
  "escalations_created":1,"emails":{"Sent":1,"Skipped":0,"Failed":0},"notifications_created":3,"duplicates_skipped":0,"force_closed":[]}
run_job("0730","GT001") again -> same shape with all "created" values 0 and "duplicates_skipped": 1 (or more)
```
Example data: at 07:30 on 11 Dec, if PH000800 is still Pending, R6 gives one ESCALATION_LOG row (subject PH000800, TS003 → AS003), notifications for TS003 and AS003, one EMAIL_LOG row.

### 3.10 AI [ai/]
**`ai_summary(viewer_code, refresh=False) -> dict`** [ai/summary.py] – leader roles only (GT, CH, RSM, ASM; others `NotAllowed`). Returns the cached AI_SUMMARY for (viewer, today) unless `refresh`. **A7c (BREAKING):** bullets are rejected unless every number belongs where it is used (`guard.unknown_pairs`): a bullet naming a DSR or TSE may use only that person's numbers plus `team` and the top-level numbers, a bullet naming nobody only `team` and top-level; a code that is not a key of `numbers["dsrs"]` / `["tses"]` (including leader codes) is rejected. One retry, told which pairs were wrong. **It no longer raises `AIError` when the text is rejected twice or the LLM is down:** it returns a labelled template summary built from `numbers`, saved in AI_SUMMARY with provider `template`. A saved real summary is never replaced by a template one; `refresh=True` asks the AI again (if that fails and a real summary is saved, that summary is returned with a `notice`).
**A10 (BREAKING for the content of `bullets` and `numbers`; the return keys are unchanged):** the numbers come from `engine/kpi.py` (`kpi_summary`, `kpi_by_report`, `kpi_people`, `behind_pace`), so they equal the dashboard: the score is `score_pct` (completed days only, a manager = the average of the scores directly under them), shown in percent with one decimal. `numbers` now has `period`, `score_through`, `score_target_pct`, `team`, `reports` (direct reports, managers included), `dsrs`, `tses`; **removed:** `dsr_target_pct`, `team.dsr_target_days_pct`, `dsr_target_met_days`, `dsr_working_days` and the per-DSR `target_days_pct` (the legacy pooled number that included today). **Code writes every fact bullet** (3 to 5: score, lowest direct report, lowest DSR, visit quality, open items, behind the usual pace) and the number guard still checks them; **the model writes only up to 3 action lines** (no digit, no code, no name or unknown capitalised word, else the line is dropped; none left = the labelled template with the facts only). `bullets` = fact bullets followed by the action lines.
**`ai_summary_cached(viewer_code) -> dict | None`** [ai/summary.py] (A10, NEW) – the saved summary for (viewer, demo day) in the same shape as `ai_summary`, or `None`. Never calls the LLM, so a page can draw it at once. Leaders only (`NotAllowed` otherwise).
```
ai_summary("GT001") -> {"bullets":[
  "Team score 81.5% of days at target, above the 66% target (average of the scores directly under you), about flat (0.1 points) since the previous day.",
  "Lowest score directly under you: CH002 (Priya Nair) at 63.1%.", "Lowest DSR: DS008 (Basava Raj) at 16.7%, 1 of 6 days at target.",
  "64 of 1154 visits were invalid (6%), 3 of them on mock GPS; most at DS008 (Basava Raj): 41 of 144 (28%).",
  "Open items: plans pending approval 1, open escalations 8.", "Coach the lowest scoring DSRs first."],
  "numbers":{"period":"2026-12-01 to 2026-12-10","score_through":"2026-12-09","score_target_pct":66.0,
    "team":{"score_pct":81.5,"completion_done_pct":81.8,"score_trend_pts":-0.1,"visits":1154,"invalid_visits":64,"plans_pending":1,"open_escalations":8},
    "reports":{"CH002":{"name":"Priya Nair","role":"CH","score_pct":63.1},"CH001":{"score_pct":100.0}},
    "dsrs":{"DS008":{"score_pct":16.7,"score_days_met":1,"score_days":6,"invalid_pct":28,"mock_gps_visits":3},"DS006":{"score_pct":50.0,"score_days_met":2,"score_days":4}},"tses":{}},
  "generated_at":"2026-12-10 12:00:00","cached":true,"fallback":false,"notice":null}
```
`numbers` also has `period`, `dsr_target_pct`, `team` and `tses`. **A7c (NEW) keys `fallback` (bool) and `notice` (str or null):** `fallback` is true for the template summary, with `notice` = "Auto-generated from data, AI summary unavailable."; `notice` is also set when a refresh failed and the saved summary is shown. The page shows the notice and keeps the numbers table visible. Other errors (`NotAllowed`, `NotFound`) still raise.
**`ai_ask(viewer_code, question) -> dict`** [ai/ask.py] – router: numbers → text-to-SQL on the views only (the six of Part 2.1–2.6 plus, A8, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_OPEN; A8b: the schema text of the first two shows the `score_*` columns and calls the A8 ones legacy), wrapped with V_SCOPE for the viewer, read-only, `LIMIT 200`; rules → RAG over `docs/policies/*.md`. Logs every call to CHAT_LOG. LLM or SQL failure → `AIError`.
**A10 (NEW):** (1) an **intent table** (`ai/intents.py`, 26 plain-language intents such as "how is my team doing", "who missed their target this week", "who was absent", "who is behind", "what should I do today") answers with no LLM and no SQL from `engine/kpi.py` or an allowed view joined to V_SCOPE: same numbers as the dashboard; `source` = `intent:<name>`, `sql` = null. Questions that name a person code, a date, a month, a number, a beat/product or a past window ("last week") are left to SQL; definition questions ("what is ...", "why is my ...") to the rule book. (2) Order: intent table, then by wording: rule -> rule book, data -> SQL, **vague -> SQL, then the rule book**. The model may answer `NOT_DATA`: nothing wrong is shown. (3) **Nothing found** returns `answer` = "I could not find an answer to that in the rule book, the standard team questions or your team's data. Try one of these:", `source` null and **`suggestions`** (NEW key, up to 4 questions for the asker's role, each answered by an intent); the old bare "Not in the rule book" text is no longer returned by `ai_ask` (`ai/rag.py` `answer` is unchanged). (4) **A query the database rejects is retried once with the database message; every failed query is logged** in CHAT_LOG (`status` Error, `sql_text` the SQL, `error` "<ExceptionType>: <message>") one row per attempt. A final failure raises `AIError` with a clean message and an attribute `suggestions`; no raw exception text reaches a page. `ai_ask` still raises `AIError` when the LLM is down.
**A10c (NEW / changed):** `ai_ask` answers these without the model and before any cached answer (a vetted answer beats an older CHAT_LOG one): (1) **Future leave**: a leave or absence question about tomorrow or a later day (tomorrow, next week, "15 Dec", "2026-12-20", "who will be absent") gets `source = "intent:future_leave"` and "There is no future leave data: leave and absence are only recorded up to the demo date (10 Dec 2026), so I can't say who will be on leave or absent on a later day. Ask about today or a day that has passed." plus `suggestions`; never today's list. A rule question ("can I take leave tomorrow") is not affected. (2) **New intent `leave_ranking`** (28 intents with `person`, `area`, `compare`): "who took the most / fewest leaves", "who was absent the most", "biggest absentee", "most late starts", also the plural "leaves"; answers from `kpi.attendance_counts`, lists every person tied, for this month and for the whole window since the data starts when that answer differs; table columns `<leave_days|absent_days|late_days|days_off>_this_month` and `_since_start`. It is checked before `best` / `worst`, so "highest number of leaves" no longer returns scores (`intents.FIRST`). (3) **`sales` is answered from sales numbers**: "which DSR sold the most", "top seller", "revenue" rank by invoiced value ("Highest invoiced value this month: DS007 (Venkat Swamy) 698,368; ..."), "orders" by order value, and only "achievement / target / %" by percent of target; "which region / team / cluster sold the least" ranks the asker's direct reports. CHANGED: the table now has persona_code, persona_name, role, invoiced_value, ordered_value, target_value, achievement_pct (whole percent), bills, sorted by the ranked number; the text no longer says "Sales achievement ... highest". (4) **New `compare`** (`intents.compare_match(question, viewer)` -> `('found', [codes])`, `('ambiguous', [codes])`, `('missing', None)` or None; `intents.compare_answer(viewer, codes)`): two to four named people (codes or names) side by side: score, visit completion, invoiced value, sales against target, absent / leave / late days, invalid visits; table rows `{measure, <code>: value, ...}`. An outside code gives "I can't find that person in your team.". (5) **One person, one fact** (`intents.person_fact_match`, `person_fact_answer`, source `intent:person_fact`): "how many leaves has Venkat taken", "how many leaves have I taken", "was I late this month", "how much have I sold this month" answer with this month and the whole window. (6) **New `area`** (`intents.area_answer(question, viewer)` -> answer dict, `{'missing': 'area'|'person'}` or None; reads `kpi.area_rows` = V_KPI_AREA through V_SCOPE): "who is covering BTM Layout", "who handles Jayanagar", "which area does DS005 cover", "which beat am I on tomorrow" (today / tomorrow / weekday words pick the day), "list all beats in my team". An area that is not in the asker's team, and an unknown area, both give **"I can't find that area in your team."** plus `suggestions` (`source` null). (7) **`kpi.py`**: new `attendance_counts(viewer, whole_window=False, persona_codes=None)`, `sales_by_person(viewer, who='dsr'|'reports'|'all')`, `area_rows(viewer)`. (8) **Suggestions follow the nearest topic**: `suggest.weighted(question)` counts topic words (generic nouns such as "person" count a third), close spellings fold to the lexicon word ("leavs", "absnt"), a new `area` topic, new phrase cues (who covers / working in, how close, how many minutes); `suggest.examples(cand, viewer, role)` builds the per-asker questions for `person`, `area` and `compare`. The role list is only used when nothing in the question scores. (9) `answer_from_rows` labels `count_star()` as "count". (10) Internal: `ask._known` (vetted paths), `ask._route_answer` (rule book / SQL), `_answer` = both; `ai_ask` tries `_known`, then `_cached`, then `_route_answer`.
**A10b (NEW / changed):** (1) **`suggestions` are relevant to what was typed** (`ai/suggest.py`: `suggest(question, role, viewer, limit=4) -> list[str]`, `suggest_detailed(...) -> list[{text, name, topic, score}]`): the 27 intents and 7 rule-book questions are ranked by shared words and synonyms (topic lexicon, trigger phrases, doc line, example questions) for the asker's role; a DSR is offered no team question; nothing scoring falls back to the role list. The same list comes with the no-answer text and as `AIError.suggestions`. Every suggestion answers: an intent answers it for that asker, a rule-book question is answered by the rule book's fast path (confident, with its file, no LLM call). (2) **New intent `person`** ("why is DS008 low", "how is DS006 doing", "what about Ganesh"): `intents.person_match(question, viewer)` -> `('found', code)`, `('ambiguous', [codes])`, `('missing', None)` or None; `intents.person_answer(viewer, code, question)` answers from `kpi_summary` (score, days at target, trend, completion), absent and late days, invalid visits, behind pace and open escalations held; no reasons (the data has none). A code outside the asker's team and an unknown name both give **"I can't find that person in your team."** plus suggestions (`source` null). (3) **A DSR can ask about their own absence, leave and late starts** (`absent`, `leave`, `late` no longer need a team). (4) **The rule book is not shown** for a question that starts with how many / who / which / list unless the passage is confident and its own title words appear in the question; "how many outlets do we have" gets the no-answer text plus "The data I can read has no count of outlets in the territory, only outlets planned and outlets billed." (5) **`answer_from_rows`**: a table of people with a number is answered as "Lowest 3 by score pct: DS008 (Basava Raj) 16.7; ... 8 rows in all." with the order label told truthfully (Lowest / Highest / First, never "Top" for ascending rows) and checked by the number guard; one row: "DS008 (Basava Raj): score pct 16.7."
**A9 (BREAKING for callers that print `source`):** `source` is **null** when the rule book has no confident answer; `answer` is then "Not in the rule book." plus a pointer to `docs/policies/glossary.md`, `docs/policies/roles.md` and a hint to ask it as a data question (`ai.rag.NOT_FOUND`). Otherwise `source` is `rag:<file>` of the text that is shown (never a file that was only searched). **LLM calls for a rule question are now 0 or 1:** one clear passage is shown as it is with no LLM call; the LLM is called once only when a second confident passage of another file is almost as good, to combine them, and its text is used only if it cites one of those files and adds no number that is not in the passages (else the best passage is shown). The router (`ai.ask.classify`) calls the LLM only when the rule words and data words weigh the same; policy wording (what is / what does … mean / who approves / how long / what happens / who gets …) is a rule question, counts, lists, "who missed / was absent" and names of people or dates are data. Backends of `ai.rag.search(question, k=3, backend="auto")`: `auto` (MiniLM when installed, else keywords), `keywords` (synonyms, a minimum coverage score of 0.60), `embeddings` (cosine, minimum 0.50); each hit has `score`, `rank`, `method`, `confident`; chunks with no match are never returned. New policy files: `glossary.md`, `roles.md`.
```
ai_ask("AS003","How many outlets did DS005 not visit on 3 Dec?") ->
{"answer":"DS005 did not visit 13 planned outlets on 3 Dec.","table":[{"persona_code":"DS005","not_visited":13}],
 "sql":"SELECT ... FROM V_DSR_DAY d JOIN V_SCOPE s ON ... WHERE s.viewer_code='AS003' ... LIMIT 200","source":"sql"}
ai_ask("GT001","What is the geo-fence rule?") ->
{"answer":"A visit must be within 100 m of the outlet ...","table":[],"sql":null,"source":"rag:docs/policies/geofence.md"}
```

### 3.11 KPI for the dashboards [engine/kpi.py] (A8b, NEW)
Pages never read the KPI views directly: every function below takes `viewer_code` first and joins V_SCOPE. A person outside the viewer's team raises `NotAllowed`, an unknown code `NotFound`, a bad argument `BadInput`. Rows are plain dicts, dates are text, ratios are fractions with `None` on a zero denominator. "Today" is the demo clock. **The score is `score_pct` (completed days only); see the LEGACY note in Part 2.**

```python
kpi_summary(viewer_code, persona_code=None) -> dict
# score card of one person (default: the viewer): persona_code, persona_name, role, reports_to, score_pct, score_days_met,
# score_days, score_from, score_through, score_target_pct, score_on_target, score_trend_pts, score_trend ("up"|"down"|"flat"|None),
# planned_done, genuine_done, completion_done_pct, invalid_visits, dsr_count, period_start,
# tse_working_days, tse_market_days   <- (A12, NEW) the TSE's own working days and market days this month; None on every row that is not a TSE
# example: kpi_summary("TS003") -> tse_working_days 8, tse_market_days 6; kpi_summary("DS005") -> both None. Same two keys on kpi_by_report and kpi_people rows.
kpi_by_report(viewer_code, persona_code=None) -> list[dict]      # direct reports of persona_code, same keys, worst score first
kpi_people(viewer_code, role=None) -> list[dict]                 # (A10, NEW) everyone below the viewer (not the viewer), same keys, optional role CH|RSM|ASM|TSE|DSR, worst score first
kpi_quality(viewer_code, persona_code=None, role=None) -> list[dict]      # (A12, NEW) invalid visits this month, source V_KPI_QUALITY
# one row per person in the viewer's team (the viewer included; a DSR gets only their own row), worst invalid_pct first; optional one person or one role (GT|CH|RSM|ASM|TSE|DSR).
# keys: persona_code, persona_name, role, visits, invalid, invalid_pct (fraction, None without visits), invalid_geofence, invalid_mock, invalid_too_short
# a row of a leader or TSE covers the DSR visits of that person's team. A visit can fail on more than one rule, so the three reasons can add up to MORE than `invalid`.
# example: kpi_quality("TS004", "DS008") -> [{persona_code: "DS008", persona_name: "Basava Raj", role: "DSR", visits: 144, invalid: 41, invalid_pct: 0.2847,
#          invalid_geofence: 36, invalid_mock: 3, invalid_too_short: 5}]   (36 + 3 + 5 = 44: three visits have two reasons)
# NotAllowed for a person outside the team, NotFound for an unknown code, BadInput for a bad role
kpi_daily(viewer_code, persona_code=None, start=None, end=None) -> list[dict]
# per date (default: this month up to the demo date): plan_date, dsrs_working, planned, genuine_visits, invalid_visits,
# completion_pct, dsrs_on_target, day_status, target_met, target_visits, is_complete
attendance_today(viewer_code, persona_code=None, only_issues=False) -> list[dict]
# DSRs and TSEs below persona_code: persona_code, persona_name, role, reports_to, today_status, day_start, is_late_today,
# absent_today, leave_today, leave_type, present_days, absent_days, leave_days, late_days (month to date), last_absent_date
attendance_days(viewer_code, persona_code, start=None, end=None) -> list[dict]   # att_date, status, day_start, day_end, late_start, leave_type, is_today
escalation_counts(viewer_code) -> list[dict]       # per holder in the team: received_total/open/resolved, forwarded_onward, oldest_open_hours
escalation_list(viewer_code, which="received", status=None, limit=None) -> list[dict]
# which: "received" (to the viewer) | "held_by_reports" (to a direct report) | "forwarded" (passed on by the viewer); status: "Open" | "Resolved" | None
today_progress(viewer_code, persona_code=None, at=None) -> dict
# the V_KPI_TODAY row + as_of, expected_genuine and behind_pace (DSR rows, else None), behind_pace_dsrs (team rows, else None)
today_by_report(viewer_code, persona_code=None, at=None) -> list[dict]
behind_pace(viewer_code, at=None, persona_code=None) -> list[dict]
# DSRs below persona_code behind the usual pace at `at` ("HH:MM", default: the demo clock): persona_code, persona_name, tse_code,
# planned, target, genuine_visits, expected_genuine, first_check_in, as_of
expected_genuine(target, at) -> float ; is_behind_pace(genuine, target, at) -> bool       # the pure pace rule
```
- **Trend:** `score_trend_pts` is the change in points since the previous completed date; `score_trend` is "flat" inside +/- `KPI_TREND_FLAT_PTS`. A person who did not work the latest day shows no change.
- **Behind pace:** `expected = target x clamp((at - PACE_START_TIME) / (PACE_END_TIME - PACE_START_TIME), 0, 1)`, behind when `genuine < expected x (1 - PACE_TOLERANCE)`. Values come from the data: median first visit 09:47, median day start 09:41, median last visit 15:25 (the end of day marker, median 18:15, is after the last visit). It is a "behind the usual pace" signal, not a forecast: at 12:00 on 10 Dec it flags DS004 only.
- **Escalations:** "Resolved" means the cause was cleared, not who did it (the log stores no resolver).

---

## Decisions confirmed (2026-12-04)
1. CONFIG_THRESHOLD gets `DSR_MIN_COMPLETION_PCT=0.66`, `INVALID_VISITS_ESCALATE=2`, `DEMO_NOW=2026-12-10 12:00`.
2. New CORE values: PLAN_HEADER `Rejected`; JOURNEY_PLAN `Removed`; JOURNEY_PLAN source `Approver add`.
3. `demo_minutes` on check_out (the demo clock does not move; lets the demo show a 5-minute or a too-short visit).
4. Edit = edit + approve; reject = fall back to the original beat plan.
5. Skip reasons come from the data. chat_contacts = manager, direct reports, own scope.
6. The plan lock applies to new check-ins only; existing visits stay visible.
7. V_SCOPE includes the viewer's own code (AS003 → 4 rows). R4 is notification-only: no EMAIL_LOG row (accepted exception). `EMAIL_ROUTE_TO` comes from secrets, not CONFIG_THRESHOLD.

### 2.20 Message drafts, replies and email of a message (A11, NEW) [engine/drafts.py, ai/polish.py, engine/messages.py, ai/guard.py]

Drafts are never sent by themselves; the person edits and presses send. Drafting writes nothing.

- **`engine.drafts.suggest_draft(sender_code, recipient_code, context, nudge_id=None, escalation_id=None) -> {text, rule_id, kind, facts, recipient_code, thread_id}`**: `context` is `chat`, `nudge`, `nudge_reply` or `escalation_reply`; `kind` is `shortfall`, `ok` or `reply`; the text is never empty. Rules: D1_SHORTFALL_SCORE, D2_ABSENCE, D3_LATE, D4_INVALID, D5_PLAN_PENDING, D6_UNCHECKED, D7_BEHIND_PACE (any of them gives a shortfall draft), D0_OK (on target: a short thank-you), D8_NEUTRAL (a draft to a manager or a peer, no performance facts), R1_NUDGE_REPLY / R1_NUDGE_FOLLOWUP (nudge thread, either person), R2_ESC_HOLDER / R2_ESC_SUBJECT (escalation thread). Down-the-line drafts need the recipient in the sender's V_SCOPE (`NotAllowed` otherwise); a nudge goes down only.
- **`ai.polish.polish_draft(text, facts, sender_code) -> {text, polished, provider}`**: one LLM call, only on a button press, 15 s total budget. The rewrite is used only if it adds no number (`guard.unknown_numbers`), no name or person code (`guard.unknown_names`) and is at most twice as long; otherwise or on any failure the rule text comes back with `polished: False`.
- **`ai.guard.unknown_names(text, source, universe=()) -> list`**: capitalised words and person codes in `text` that are in neither `source` nor the allowed name universe.
- **`engine.messages.reply_to_nudge(sender_code, nudge_id, body)`** and **`reply_to_escalation(sender_code, escalation_id, body)`**: post into the same 1:1 thread and return what `send_message` returns (`message_id`, `thread_id`, `text`, `recipient_code`, ...). A reply to a nudge also sets `acknowledged_at` on the nudges sent to the replier. Only the two people of the nudge, or the holder (`to_persona`) and the subject (`subject_persona`, else `from_persona`) of the escalation, may reply (`NotAllowed`).
- **`engine.messages.escalation_pair(escalation_id) -> {holder, subject, thread_id, rule_code, status, reason}`**, **`dm_thread(a, b) -> 'DM:<A>|<B>'`** (codes sorted) and **`thread_of_notification(persona_code, notification_id) -> {thread_id, ref_type, ref_id}`** (thread_id is None for notifications that are not about a message or escalation; someone else's notification is refused; `ref_type` and `ref_id` are unchanged).
- **`engine.messages.email_message(sender_code, message_id) -> {email_id, status, error}`**: emails an existing nudge, chat or reply message to its recipient through `emailer.send_email` with trigger type `Message` and the message id as trigger ref (idempotent: a repeat returns the same email). Only the sender of the message, only in a 1:1 thread, never SYSTEM, only to someone in their `chat_contacts` (`NotAllowed`, `BadInput`, `NotFound`). Skipped / Failed / `EMAIL_ROUTE_TO` behave as in `emailer`. Sets `sent_as_email` and `email_id` on the message.
- **Changed results (extra keys only):** `send_nudge` and `send_message` also return `text` and `recipient_code`; `send_nudge` returns `thread_id` (already did). `accounts.chat_contacts` also lists the other person of an open escalation (relation `escalation`).


### 2.21 V_KPI_OUTLETS (A12, NEW) [sql/04_kpi_views.sql]
Outlets per DSR, beat, type and class, from `CORE.OUTLET_MASTER`. `persona_code` = the DSR who owns the outlets, so the V_SCOPE join gives every viewer exactly their team's outlets. Columns: persona_code, persona_name, role (always DSR), reports_to, beat_code, outlet_type, outlet_class (A, B, C), outlets, active_outlets, closed_outlets (`permanently_closed`), monthly_potential (active outlets only). 458 rows, SUM(outlets) = 1,000, closed = 4 (all on BT034). Run `loader.apply_sql` to create it.

### 3.10 addendum: A12 questions (NEW)
- **Allowed views in text-to-SQL** (`ai.ask.VIEWS`, now 17): the 10 before (V_DSR_DAY, V_TSE_DAY, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_OPEN, V_KPI_AREA, V_SCOPE), plus V_KPI_QUALITY, V_KPI_SALES, V_KPI_TODAY, V_KPI_DAILY, V_KPI_ATTENDANCE, V_KPI_ATTENDANCE_MTD and V_KPI_ESCALATION_COUNTS. V_KPI_OUTLETS was in this list in A12 and was taken off the SQL writer in A15: only the `outlet_counts` intent reads it. Each is shadowed by `SELECT x.* FROM APP.<view> x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?`, so a DSR, a TSE or any other viewer only sees their team. `V_KPI_ESCALATIONS` is NOT allowed (it carries the names of the person who raised the escalation, who can be outside the team). The SQL prompt now says what "last week", a cluster, a regional manager and an area manager are and to show every tied person.
- **12 new intents** (42 in `intents.INTENTS`, source `intent:<name>`): `headline` (how are things / any issues / what should I know / give me an update: score, today so far and what needs attention), `attention` (who needs attention: people below the viewer with their reasons; a DSR gets the headline), `overdue_tasks`, `tasks_by_me`, `escalations_resolved`, `oldest_escalation`, `invalid_by_reason`, `invalid_ranking`, `outlet_counts` (V_KPI_OUTLETS), `my_manager`, `plan_tomorrow` (honest "No plan has been created for tomorrow yet" when none exists), `outlets_left`. Also: the person fact `plan` ("is DS005's plan approved", "is my plan approved": latest plan and its status), `top N / N worst` with every tie at the cut shown (performers = DSRs), role words (a cluster is a CH, a regional manager an RSM, an area manager an ASM; "my cluster" for that cluster's head is the team answer; a level at or above the asker says "There are no <level> under you"), "show me ..." no longer means the asker.
- **Windows** (`intents_more.windowed(question, viewer)`, sources `intent:absent_window`, `leave_window`, `late_window`, `missed_outlets`): "last week" = the Monday to Sunday before this week, "this week", "yesterday", for absence, leave, late starts and missed outlets (completed working days only).
- **Honest no-data** (`intents_more.no_data(question)`, source `no_data`): live location, another year, product or SKU sales, distributor sales and claims, invoices raised outside the app, class-wise last visit, the reason for an absence.
- **Typos** (`intents_more.fix_typos`): words one slip away from a domain word are corrected for matching only (names, codes and real words stay); the stored question is the typed one.
- **App guide** (`docs/policies/guide-*.md`, 12 files): how-to, where-is and what-does-X-mean questions about the app go to the guide first (`ask._guide_answer`, `rag.answer(question, only="guide-")`), the answer cites the file; no confident hit continues to the rule book and the data paths. `rag.search` and `rag.answer` take `only=<file prefix>`.

### 3.10 addendum: A16 provenance and tiers (NEW, additive: no existing key changes) [engine/verify.py, ai/summary.py, ai/ask.py]
Goal: every number the AI shows can be traced to its rows and says how far it can be trusted. Nothing here changes data, scope or the existing keys.

**Tiers** (`source.tier`): `certified` = a fixed rule (an intent or a summary fact): the code path is deterministic and the figure was re-computed by `engine/verify.py` (see `reconciled`); `model` = model-written SQL: scope-checked (V_SCOPE shadows) and number-checked, NOT certified; `guide` = document text from `docs/policies/` (no figures are checked). **One addition to the proposal:** `rule` = a fixed-rule intent whose figures have no re-computation yet; it is never called certified. The list of those is in NOTES.md and tests/test_verify.py (`UNVERIFIED`).

**source** (one per table or fact group, `id` = "S1", "S2", ... unique inside one result):
```
{"id":"S1","tier":"certified","path":"rule"|"sql"|"guide",
 "view":"V_KPI_BY_REPORT" | null,                        # the main view the rows came from (null for guide)
 "base_tables":["CORE.VISIT_LOG", ...],                  # the CORE / APP tables the view sits on, read from sql/*.sql by engine.verify.view_tables (follows views built on views); path sql: the views named in the query are found with ask._tokens (ask.sql_views), never guessed; guide: []
 "logic":"one plain sentence",                           # what the figure is and how it is counted
 "sql":"SELECT ... LIMIT 200" | null,                   # only path sql: the FULL validated query (with its LIMIT), without the V_SCOPE shadows; never trimmed here (trimming for display is the page's job)
 "guide_file":"docs/policies/geofence.md" | null,        # only path guide
 "checked":true,                                         # scope + number guard passed (true for every returned source)
 "reconciled":"independent"|"re-derivation"|"none"|"not_verified"|"mismatch",
 "columns":["persona_code","score_pct",...],             # columns of rows
 "row_key":"persona_code",                               # column whose value names a row (other keys: "metric", "beat_code", "plan_date")
 "rows":[{...}, ...]}                                    # ONLY the rows used (max 6), values as shown
```
- `reconciled`: `independent` = re-computed by `engine/verify.py` from CORE tables with its own SQL written from the rules (docs/policies, CONFIG_THRESHOLD), not from the V_* view logic; `re-derivation` = re-computed with the same logic from CORE (a different query, not an independent definition: the label says so); `none` = no re-computation exists for any figure of this source; `not_verified` = the checker itself failed (the figure is still shown, the failure is logged); `mismatch` = the checker disagrees (the source is kept and logged; since A18 the pointer / highlight is kept too, with `status` "mismatch", see below). A source with mixed cells carries the weakest of its cells.
- Matching is by `row_key` value plus `col` only. Never by text.

**ai_summary** returns its existing keys plus **`sources`** (list of source, path `rule`, tier `certified`) and **`pointers`**: `[{"bullet":<index in bullets>,"text":"81.5%","source_id":"S1","cells":[{"row":"GT001","col":"score_pct","verified":"independent"}]}]`. `verified` per cell is `independent`, `re-derivation` or `not_verified` (the kind of re-computation that ran, or the checker failed); since A18 a pointer whose cell does not match is kept with `status` "mismatch" and one line is logged (before A18 it was withheld). `sources` and `pointers` are saved inside the `AI_SUMMARY.numbers` JSON (keys `_sources`, `_pointers`; no schema change; they are removed from `numbers` before the number guard and before the result is returned). A cached row without them returns `sources: []`, `pointers: []`.

**ai_ask** returns its existing keys plus **`sources`** (list; one for the table, one for the guide text; empty for no-answer / future-leave / small talk) and **`highlights`**: `[{"text":"DS008 (Basava Raj) 71","source_id":"S1","cells":[{"row":"DS008","col":"missed","verified":"independent"}]}]`, one per figure sentence that can be tied to cells (a table row's numeric columns). Tier by `source`: `intent:<name>` -> `certified` (or `rule` when no figure is reconciled), `sql` -> `model`, `rag:<file>` -> `guide`.

**Where the code differs from the first proposal:** (1) `reconciled` is a five-value text, not a boolean; (2) cells carry `verified`; (3) the extra tier `rule`; (4) `row` in a cell is the row-key value ("DS008"), never a position; (5) for team totals the row key is the viewer's code (`row_key` `persona_code`); (6) path `sql` has no independent re-computation, so `reconciled` is `none` and `tier` `model`.

**More detail fixed by the code:** (a) a table keyed by more than one column (missed_target: person and day) has `row_key` "persona_code|plan_date" and cell `row` "DS008|2026-12-03"; the compare table is keyed by `measure` and its `col` is the person code; the head-count table (`team_size`) by `role`. (b) `rows` of a source hold the rows that carry a highlight / pointer (max 6), else the first 6; values are as shown to the user (a score in percent, 81.5). (c) A `highlight.text` is the part of the answer sentence that names the row (or the whole answer for a one-row table). (d) Intent answers that state no figure of the data (`intent:future_leave`, `no_data`), no-answer and rule-book misses have `sources: []`; a model query has a source but no highlights. (e) Checker API [engine/verify.py]: `Facts()` (one read of the raw tables on the demo clock), `check(facts, code, metric, shown, **ctx) -> {status ok|mismatch|error, kind independent|re-derivation, expected}`, `verify_table(facts, intent, rows, viewer, window=None)`, `verify_compare(facts, rows)`, `reconciled_label(cells)`, `view_tables(view)`, and the registries `METRICS`, `INTENT_FIGURES`, `UNVERIFIED` (intents whose figures are not re-computed, each with its reason).

### 3.10 addendum: A18 status on pointers and highlights, fit check on model SQL (NEW, additive) [ai/summary.py, ai/ask.py, ai/fit.py]
- **`status`** on every `pointers[]` entry (ai_summary) and every `highlights[]` entry (ai_ask): `ok` = the figure was re-computed by `engine/verify.py` and agrees; `mismatch` = it disagrees: the pointer / highlight is **kept visible** with this status (no longer withheld), the bullet and answer text are unchanged, one line is logged and the source's `reconciled` is `mismatch` as before; `not_verified` = the checker itself failed, or the figure was not re-computed, or the highlight belongs to model-written SQL (never reconciled). A pointer or highlight with cells of mixed results carries the weakest (`mismatch` > `not_verified` > `ok`). Cell `verified` keeps its A16 meaning (the kind of re-computation, or `not_verified`); `status` says whether it agreed.
- A cached AI_SUMMARY row saved before A18 has pointers without `status`: they are read as `ok` (any cell `verified` = `not_verified` reads as `not_verified`). Such rows never hold a mismatch pointer (it was withheld then).
- Model-SQL answers still have no highlights ((d) above); the `not_verified` rule for them applies to any that are added later.
- **Fit check on model SQL** (`ai.ask._data_answer`, also on a replay from the CHAT_LOG cache): after the model query is validated, scoped and run, `fit.check_result(question, sql, rows)` runs. A flagged query is logged to CHAT_LOG (status Error, error `FitCheck: ...`) and sent back to the model ONCE with the fit message (same question-path time slices). A repaired query that passes is answered as usual; one that is still flagged is logged (`FitCheck after retry: ...`) and the answer is `ask.NOT_RELIABLE` ("I could not answer this reliably: ...") with `suggestions`, `table` [], `sql` null, `source` null (so `sources` [] and `highlights` []): the flagged figure is never shown. A cached answer that the fit check flags is not replayed.
- Model-SQL results (and the NOT_RELIABLE reply) also carry **`tier`** `"model"` and **`fit`** `{"ok": bool, "problems": [text], "topics": [name], "retried": bool}`. A pass never raises the tier: model SQL stays "model, not certified".
- The SQL prompt carries the roll-up note `ask.ROLLUP_NOTE` (never SUM / COUNT / AVG over the rows of V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_SALES, V_KPI_TODAY, V_KPI_DAILY, V_KPI_OPEN; take the leader's row, or `role = 'DSR'` except on V_KPI_OPEN). The certified-metrics layer (`ai/metrics.py`) is not called by `ai_ask`.
- `source.sql` is the full validated query (with its LIMIT, without the V_SCOPE shadows); a page may trim it for display.

**`kpi.kpi_children(viewer_code, person_code=None) -> list`** [engine/kpi.py] (A16, NEW): the direct reports of `person_code` (default the viewer), one level down, worst score first and no-score last; a leaf DSR returns `[]`. Row fields: `persona_code`, `name`, `role`, `level` (Head of GT, Cluster Head, Regional Sales Manager, Area Sales Manager, Territory Sales Executive, DSR), `score_pct` (a fraction or `None`, the same number `kpi_summary` gives), `target_pct` (0.66, KPI_SCORE_TARGET_PCT), `on_target` (True / False / None), `has_children`, `path` (breadcrumb from the viewer to `person_code`: list of `{persona_code, name, role, level}`). Errors: `NotFound` (unknown code), `NotAllowed` (a person outside the viewer's V_SCOPE chain). Reconciled by `engine.verify.verify_children(facts, viewer, person, rows)`: people listed, order, level names, `has_children`, `target_pct`, breadcrumb, and every score (`re-derivation`: same score definition, recomputed from CORE).

---

### 3.12 Executive screen for Head of GT and Cluster Heads [engine/executive.py, engine/actions.py] (NEW, proposed, additive)
**Change control for this section.** Ashish (Lane B) approved additions to CONTRACT.md on 14 Dec 2026: additions only, no edits to existing lines. Nothing above this line was changed. Status: **proposed signatures, not yet implemented**; Lane B builds the GT and CH screens against the stand-in examples below (copy them into `core/mock.py`). Every example is **"stand-in, not computed"**: synthetic values consistent with the audit of 1-9 Dec 2026 (`docs/poc_assessment.md` sections 7-13) and the team's working assumptions (`docs/working_assumptions.md`, not confirmed by the manager). Pages never read tables or views; they call only the functions below.

**Rules for every function in this section**
- **Viewer.** `viewer_code` is `GT` or `CH` role only; any other role raises `NotAllowed`, an unknown code `NotFound`. Scope = V_SCOPE of the viewer: GT sees all 23 people, a CH only their cluster (figures, actions and tasks of other clusters are never returned). Exception: `comment_task` and `accept_task` take an `actor_code` because the assignee (any role) uses them.
- **Reporting date and period.** `as_of` ('YYYY-MM-DD', default the demo date `engine.clock.today()`) is the reporting day and is treated as still open. Period = 1st of that month up to the last COMPLETED working day before `as_of` (today: 2026-12-01 to 2026-12-09, 7 working days). A bad date raises `BadInput`. Ratios are fractions (0.226 = 22.6 %), `None` on a zero denominator. Differences between two shares are **percentage points** (`change_pts`, 1 decimal), never %. Rupees are whole numbers, unit `"INR"`.
- **Where numbers come from.** Deterministic Python or SQL over DSR-level and person-level rows only. Never SUM over the roll-up rows of the leader levels (the double-counting trap, `docs/ai_logic.md` section 10). Every figure is recomputable by `engine/verify.py`.
- **Text.** `why`, `so_what`, `now_what` are filled from those numbers by **templates**. A model may only reword them and the reworded text must pass the existing number guard (`ai/guard.py: unknown_pairs`); otherwise the template text is returned (`text_source` "template" or "model"). Action `chips` are fixed templates and are never reworded by a model; their numbers are checked with the same guard (`ai/guard.py`) against the numbers of that action's own evidence and `expected_impact`, plus the one computed number named in the pts chip (section C). A string that quotes an ESTIMATE figure carries the word ESTIMATE next to it. Card 3 writes sales at risk as a risk, never a loss (no fall in billing is observed yet). Card 4 uses no good or bad wording for visits not in plan. Cards 1 and 5 are never joined by a causal sentence.
- **FACT or ESTIMATE.** Counts and days are `FACT`. Any rupee figure built from the DEMO settings (`FIELD_COST_PER_PERSON_DAY`, `SALES_REALISATION_RATE`, `SALES_LOSS_WITHOUT_TSE`, `INTERVENTION_RECOVERY_PCT`) and every projection is `ESTIMATE`: it carries `"label": "ESTIMATE"` and a plain-words `"method"`. A FACT has `label` and `method` null.
- **Market day.** A person-day is a market day when the person was present and made at least `MIN_VISITS_MARKET_DAY_DSR` (DSR) or `MIN_VISITS_MARKET_DAY_TSE` (TSE) genuine visits (both 10 today). Field people = DSR + TSE (12).
- **Forecast** covers the current month-end only. There is no next-month figure.
- **Return values never contain** table names, view names or SQL. The company name is never used.
- **IDs.** New prefixes (proposed): `AC` action, `AV` action event (6 digits, like the others). Storage is new APP tables; their columns are not part of this sheet.

**Shared shape "figure"** (used by A, by the cards and by `expected_impact`):
`{"key": str, "value": number, "unit": "INR"|"person-days"|"visits"|"outlets"|"share"|"points", "kind": "FACT"|"ESTIMATE", "label": "ESTIMATE"|null, "method": str|null, "caption": str}`

---

#### A. Six impact figures [engine/executive.py]
**`impact_figures(viewer_code, as_of=None) -> list[dict]`** – always 6 rows in this order. Each row is a figure plus `parts` (list of figures that explain it, may be empty), `period_start`, `period_end` (dates).
| key | value, unit | kind | how it is computed (words) |
|---|---|---|---|
| `field_cost_no_market_work` | INR | ESTIMATE | present-not-market person-days x `FIELD_COST_PER_PERSON_DAY`; leave days excluded; part: the day count (FACT) |
| `field_cost_forecast` | INR | ESTIMATE | days to date / completed working days x working days in the month x cost per day; rate held; month-end only |
| `market_days_lost` | person-days | FACT | absent or leave + present-not-market, on completed working days; parts: the two |
| `outlet_visits_not_made` | visits | FACT | DSR: planned - genuine; TSE: planned - visited in plan; parts: DSR, TSE |
| `outlets_no_tse_in_market` | outlets | FACT | outlets whose TSE had 0 market days in the period; part: their monthly potential (INR, FACT) |
| `secondary_sales_at_risk` | INR | ESTIMATE | potential of those outlets x `SALES_REALISATION_RATE` x `SALES_LOSS_WITHOUT_TSE`; a risk per month, not a loss |
Errors: `NotFound` (unknown viewer), `NotAllowed` (not GT or CH), `BadInput` (as_of).
```
# stand-in, not computed: impact_figures("GT001") ->
[{"key":"field_cost_no_market_work","value":25000,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 present-not-market person-days x 2,500 per person-day (DEMO value); leave days not counted","caption":"Paid days with no market work, 1-9 Dec","parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"TS004 7, TS001 1, TS002 1, TS003 1"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 days / 7 completed working days x 22 working days in Dec x 2,500 (DEMO value); rate held; December only","caption":"Month-end if the rate holds","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"9 absent or leave + 10 present, not in market","parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":"Planned visits not made","parts":[{"key":"dsr_visits_not_made","value":229,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""},{"key":"tse_visits_not_made","value":102,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlets_no_tse_in_market","value":250,"unit":"outlets","kind":"FACT","label":null,"method":null,"caption":"Outlets whose TSE had no market day this month","parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT","label":null,"method":null,"caption":"Potential per month of those outlets"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"2,742,740 potential x 0.6 realisation x 0.10 share lost without a TSE (DEMO values); per month","caption":"A risk, not a loss: billing in these patches has not fallen so far","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"}]
```

#### B. Five cards [engine/executive.py]
**`cards(viewer_code, as_of=None) -> list[dict]`** – always 5 rows in this order. Keys: `id`, `headline` (title text), `headline_value` (number), `headline_unit`, `change_pts` (number or null; card 1 only), `kind`, `label`, `method` (of the headline value), `parts` (list of figures), `why`, `so_what`, `now_what` (strings), `text_source` ("template"|"model"), `detail` (list of 1-8 rows `{"name": str, "value": number or str, "unit": str, "kind": "FACT"|"ESTIMATE"}`; the rows the Detail button shows; a row of kind ESTIMATE is shown with the word ESTIMATE; `name`, not `label`, because `label` already means the ESTIMATE tag), `assumptions` (list of setting names used), `period_start`, `period_end`.
| id | headline_value | kind | assumptions |
|---|---|---|---|
| `not_working_share` | share of person-days not working (fraction) | FACT | MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE, TARGET_NOT_WORKING_PCT, CLUSTER_NOT_WORKING_MAX, NOT_WORKING_TREND_PTS |
| `field_cost` | field cost with no market work (INR) | ESTIMATE | FIELD_COST_PER_PERSON_DAY, MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE |
| `no_tse_outlets` | outlets with no TSE in market (count) | FACT (part sales at risk: ESTIMATE) | MIN_VISITS_MARKET_DAY_TSE, SALES_REALISATION_RATE, SALES_LOSS_WITHOUT_TSE |
| `mjp_adherence` | adherence, visits in plan / planned, DSR + TSE together (fraction) | FACT | ADHERENCE_MIN |
| `month_end_forecast` | baseline month-end billing (INR) | ESTIMATE | INTERVENTION_RECOVERY_PCT |
With no TSE-less patch, the card has no parts and one detail row (card 3, `no_tse_outlets`: `parts` is `[]`, `detail` is the single row "Outlets with no TSE in market" = 0).
Parts per card: 1 = absent_or_leave_days, present_not_market_days, market_days_lost; 2 = present_not_market_days (FACT), field_cost_forecast (ESTIMATE); 3 = monthly_potential, a_class_outlets, outlets_reached (FACT), secondary_sales_at_risk (ESTIMATE); 4 = dsr_adherence, tse_adherence, tse_visits_in_plan, tse_visits_not_in_plan, tse_genuine_visits, outlet_visits_not_made (FACT); 5 = baseline_with_open_day (ESTIMATE), target (FACT), attainment (ESTIMATE), intervention (ESTIMATE). Card 5 intervention = baseline + days lost x the person's patch's average daily billing per completed working day x `INTERVENTION_RECOVERY_PCT`; worded "could reach about", never "will". Card 4 quotes only period counts; any all-time count must say "all time".
`parts` and `detail` differ in one way: `parts` = the figures behind the headline; `detail` = the rows the Detail button shows (there is no separate Detail function). Card 4 headline stays the combined DSR + TSE adherence (79.2%); its `detail` shows DSR and TSE adherence separately with the counts.
Errors: as A.
**Card `status` (added 14 Dec 2026, optional key, additive).** Every card carries one more key, `status`, listed **last** (after `period_end`): `"green"`, `"amber"`, `"red"` or `null`. The screen colours the big value and the caption from it; `null` or a missing key means neutral. Each card's status is made by the **same comparison, on the same unrounded numbers**, that writes its `why` / `so_what` text (one helper per card, read by both the text and the status), so the colour and the words cannot disagree. It is `null` on every card when the month has no completed working day.
| card | status rule (the text's own comparison) |
|---|---|
| `not_working_share` | **red**: the share is above `TARGET_NOT_WORKING_PCT` (15%; the text says "above the 15% target"). **amber**: the share is within target but a cluster is above `CLUSTER_NOT_WORKING_MAX` (20%) or the rise on last month is above `NOT_WORKING_TREND_PTS` (5 points). **green**: none of the three is breached. If the viewer has no previous-month figure, the rise cannot be computed and the trend test is skipped, as the text skips it. A CH sees one cluster, so the share and the cluster share are the same number. |
| `field_cost` | always `null`: the text makes no comparison with a target or limit. |
| `no_tse_outlets` | **green**: 0 outlets with no TSE in market (the text says no action is needed). **amber**: 1 or more. Never red: the card words the figure as a risk, not a loss. |
| `mjp_adherence` | **green**: neither DSR nor TSE adherence is under `ADHERENCE_MIN` (70%). **amber**: one of the two is under. **red**: both are under. Status follows the per-role comparison (DSR and TSE each against `ADHERENCE_MIN`), not the headline value against 70%; for GT001 the headline is 79.2% and the status is amber because the TSE figure is 69.6%. Visits not in plan play no part. |
| `month_end_forecast` | **green**: the run-rate baseline is above the target (the text says "above the target"). **amber**: otherwise. No red: there is no severity threshold. |
The amber/red split on cards 3, 4 and 5 is our choice, the text only makes a yes/no comparison; to confirm with the manager. The `cards(` JSON example above is the stand-in sheet and is not changed; it has no `status` key, which a screen treats as neutral. `docs/samples/cards_CH002.json` is the real output and carries `status`.
```
# stand-in, not computed: cards("GT001") -> (parts shortened to {key,value,unit,kind} here; the real rows carry the full figure shape)
[{"id":"not_working_share","headline":"Share of people not working","headline_value":0.2262,"headline_unit":"share","change_pts":7.2,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT"},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT"}],
  "detail":[{"name":"Not working, Dec (1-9 Dec)","value":0.2262,"unit":"share","kind":"FACT"},{"name":"Not working, Nov","value":0.154,"unit":"share","kind":"FACT"},{"name":"Not working, CL002, Dec","value":0.31,"unit":"share","kind":"FACT"},{"name":"Not working, CL001, Dec","value":0.143,"unit":"share","kind":"FACT"},{"name":"Absent or leave","value":9,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"Market days lost","value":19,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market: TS004","value":7,"unit":"person-days","kind":"FACT"}],
  "why":"22.6% of person-days in Dec (1-9 Dec) were not working, up 7.2 points on Nov (15.4%). CL002 is at 31.0% and CL001 at 14.3%. 9 person-days were absent or leave and 10 were present but not in the market.",
  "so_what":"19 market days were lost. The share is above the 15% target; CL002 is above the 20% cluster limit; the rise of 7.2 points is above the 5-point limit.",
  "now_what":"Start with TS004 (7 of the 10 present-not-market days) and DS006 (3 absent days): AS004 and TS003 to follow up this week.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE","TARGET_NOT_WORKING_PCT","CLUSTER_NOT_WORKING_MAX","NOT_WORKING_TREND_PTS"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"field_cost","headline":"Field cost with no market work","headline_value":25000,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"10 person-days x 2,500 (DEMO value)",
  "parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"of which TS004","value":7,"unit":"person-days","kind":"FACT"},{"name":"TS004 working days without a market day","value":13,"unit":"days","kind":"FACT"},{"name":"TS004 plan lines Office / review work since 17 Nov","value":156,"unit":"lines","kind":"FACT"},{"name":"Cost per person-day (DEMO value)","value":2500,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost so far","value":25000,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost by end of December, rate held","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "why":"10 person-days were paid but not in the market (TS004 7, TS001 1, TS002 1, TS003 1). TS004 has had no market day for 13 working days; the plan shows 'Office / review work' on 156 lines since 17 Nov.",
  "so_what":"ESTIMATE: 25,000 so far this month at the demo cost of 2,500 per person-day, and 78,571 by the end of December if the rate holds.",
  "now_what":"AS004 to review with TS004 why the days are office work and report by 14 Dec.",
  "text_source":"template","assumptions":["FIELD_COST_PER_PERSON_DAY","MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"no_tse_outlets","headline":"Outlets with no TSE in market","headline_value":250,"headline_unit":"outlets","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT"},{"key":"a_class_outlets","value":40,"unit":"outlets","kind":"FACT"},{"key":"outlets_reached","value":16,"unit":"outlets","kind":"FACT"},{"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT"},{"name":"Monthly potential of those outlets","value":2742740,"unit":"INR","kind":"FACT"},{"name":"A-class outlets","value":40,"unit":"outlets","kind":"FACT"},{"name":"Outlets reached by a TSE visit, 1-10 Dec","value":16,"unit":"outlets","kind":"FACT"},{"name":"TS004 market days, 1-9 Dec","value":"0 of 7","unit":"days","kind":"FACT"},{"name":"Invoiced in the patch, 1-9 Dec","value":1087732,"unit":"INR","kind":"FACT"},{"name":"Outlets billed in the patch, 1-9 Dec","value":163,"unit":"outlets","kind":"FACT"},{"name":"Secondary sales at risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "why":"All 250 outlets belong to TS004, who had 0 market days of 7. A TSE visit reached 16 of the 250 in 1-10 Dec (includes today's open day); 40 are A-class.",
  "so_what":"Their potential is 2,742,740 a month. Sales at risk: 164,564 (ESTIMATE). This is a risk, not a loss: billing in this patch has not fallen so far (1,087,732 invoiced in 1-9 Dec).",
  "now_what":"Cover the 40 A-class outlets first: AS004, or a neighbouring TSE through the ASM, by 14 Dec.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_TSE","SALES_REALISATION_RATE","SALES_LOSS_WITHOUT_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"mjp_adherence","headline":"MJP adherence: in plan and not in plan","headline_value":0.7923,"headline_unit":"share","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"dsr_adherence","value":0.8180,"unit":"share","kind":"FACT"},{"key":"tse_adherence","value":0.6964,"unit":"share","kind":"FACT"},{"key":"tse_visits_in_plan","value":234,"unit":"visits","kind":"FACT"},{"key":"tse_visits_not_in_plan","value":30,"unit":"visits","kind":"FACT"},{"key":"tse_genuine_visits","value":264,"unit":"visits","kind":"FACT"},{"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT"}],
  "detail":[{"name":"DSR adherence","value":0.818,"unit":"share","kind":"FACT"},{"name":"TSE adherence","value":0.6964,"unit":"share","kind":"FACT"},{"name":"TSE visits in plan","value":234,"unit":"visits","kind":"FACT"},{"name":"TSE visits not in plan","value":30,"unit":"visits","kind":"FACT"},{"name":"Genuine TSE visits, 1-9 Dec","value":264,"unit":"visits","kind":"FACT"},{"name":"Visits not made","value":331,"unit":"visits","kind":"FACT"},{"name":"Visits not made: DSR","value":229,"unit":"visits","kind":"FACT"},{"name":"Visits not made: TSE","value":102,"unit":"visits","kind":"FACT"}],
  "why":"1,263 of 1,594 planned visits were made in plan (79.2%): DSR 81.8%, TSE 69.6%. TS004 made 15 of 84 (17.9%); the other TSEs 83.3%, 84.5% and 92.9%. Of 264 genuine TSE visits, 234 were in plan and 30 were not in plan.",
  "so_what":"331 planned visits were not made (DSR 229, TSE 102). TSE adherence is 0.4 points under the 70% minimum.",
  "now_what":"Fix TS004's plan: 156 lines are office work. The 30 visits not in plan are shown as a count only.",
  "text_source":"template","assumptions":["ADHERENCE_MIN"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"month_end_forecast","headline":"Month-end forecast: baseline, target, intervention","headline_value":11611462,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"3,694,556 invoiced / 7 completed working days x 22 working days in Dec; December only",
  "parts":[{"key":"baseline_with_open_day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"key":"target","value":12048600,"unit":"INR","kind":"FACT"},{"key":"attainment","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"key":"intervention","value":12155328,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Baseline month-end billing (7 completed days)","value":11611462,"unit":"INR","kind":"ESTIMATE"},{"name":"Baseline counting the open day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"name":"Target","value":12048600,"unit":"INR","kind":"FACT"},{"name":"Attainment of target","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"name":"Gap to target","value":437138,"unit":"INR","kind":"ESTIMATE"},{"name":"Intervention: could reach about","value":12155328,"unit":"INR","kind":"ESTIMATE"},{"name":"Invoiced, 1-9 Dec","value":3694556,"unit":"INR","kind":"FACT"},{"name":"Completed working days","value":7,"unit":"days","kind":"FACT"}],
  "why":"At the pace of the 7 completed working days, December billing reaches about 11,611,462 against a target of 12,048,600 (96.4%). Counting the open day it would be about 11,108,809 (92.2%).",
  "so_what":"ESTIMATE: the gap to target is about 437,138. The month may not behave like its first 7 days.",
  "now_what":"ESTIMATE: if the lost days of TS004's patch are half recovered, the month could reach about 12,155,328.",
  "text_source":"template","assumptions":["INTERVENTION_RECOVERY_PCT"],"period_start":"2026-12-01","period_end":"2026-12-09"}]
```
**Real output, not a stand-in.** `docs/samples/cards_CH002.json` is the real return value of `cards("CH002", as_of="2026-12-10")` for 1-9 Dec 2026, written by the function on the database built from the CSV files (not hand-written). It shows the shape and the numbers of a Cluster Head screen (CL002 only); use it for the CH screen instead of the Head of GT stand-in above.

#### C. Top 5 next best actions [engine/actions.py]
**`top_actions(viewer_code, as_of=None, limit=None) -> list[dict]`** – ranked, best first; `limit` default = `TOP_ACTIONS_N` (5), `BadInput` if < 1. Scope: a CH sees only actions about their cluster. Safe to call twice (unique per date, rule and entity; no duplicates). Keys:
`rank` (int), `action_id` (str `AC000001`), `title`, `problem`, `evidence` (short text, numbers only from the data), `action`, `owner_code`, `owner_name`, `priority` (1-5, from rank), `due_date` ('YYYY-MM-DD'), `expected_impact` (a figure: value, unit, kind, label, method, caption), `kpi` (a card `id`), `status` ("Open"|"Assigned"|"Done"|"Dismissed"), plus `task_id` (null until assigned), `chips` (list of at most 3 `{"text": str, "kind": "FACT"|"ESTIMATE"}`, see below) and `assignable` (bool: owner is strictly below the viewer; false shows "for <owner>" and no Assign button; added so Lane B needs no hierarchy logic).
Rank = fixed weights over impact, severity, urgency, recoverability, number affected, feasibility, evidence confidence (weights are settings, not confirmed); ties: due date, then action_id. The suggested owner is the `reports_to` of the affected person, moved one up when that person is the subject of a higher-ranked action.
**Chips.** `chips` is a list of at most 3 `{"text": str, "kind": "FACT"|"ESTIMATE"}`. A chip is a fixed template filled only from numbers that are already in that action's own `evidence` and `expected_impact`; no other number is used, except the one computed number named in the formula of the "pts" chip below. An ESTIMATE chip has `kind` "ESTIMATE" and its text starts with "ESTIMATE: "; a FACT chip has `kind` "FACT". Percentages are printed with one decimal from the unrounded ratio. Order: "Biggest gap" first when it applies, then the rule's own chips in the order of the table, cut to 3. No chip is written by a model.
- **Biggest gap** (FACT, text exactly "Biggest gap"): this candidate has the largest `breach_ratio` of the day's candidates (ties: person code). It is not used for the card-3 patch action, which has no breach ratio.
- **Pts chip** (ESTIMATE, only for `NO_MARKET_DAY_STREAK`): "ESTIMATE: -X.X pts if half recover" is the change in the not-working share (card 1, the viewer's scope, same period) if `INTERVENTION_RECOVERY_PCT` of this person's present-not-market days recover: X.X = (present-not-market days of the person x `INTERVENTION_RECOVERY_PCT`) / (all field person-days in scope in the period) x 100, one decimal. Both counts are stated in that action's evidence. The word "half" is used when the setting is 0.5, else the percentage ("30%"). Example: TS004, 7 x 0.5 / 84 x 100 = 4.2, so "ESTIMATE: -4.2 pts if half recover".
- **Per rule code** (the numbers in braces are the signal's own numbers or settings, which the evidence also states):

| rule code | chip 1 | chip 2 | chip 3 |
|---|---|---|---|
| `NO_MARKET_DAY_STREAK` | FACT "{streak_days} working days with no market day" | pts chip (above) | |
| `ABSENT_DAYS` | FACT "{absent_days} absent days" | FACT "{longest_run} days in a row" (only when {longest_run} is 2 or more) | |
| `RUNRATE_GAP` | ESTIMATE "ESTIMATE: run rate {gap}% under target" | FACT "{completed_days} of {month_days} working days done" | |
| `OUTSIDE_APP_RATE` | FACT "{share}% billed outside the app" | FACT "limit {OUTSIDE_APP_RATE}%" | |
| `ADHERENCE_FLOOR` | FACT "{visited} of {planned} planned visits made" | FACT "{adherence}% against a {ADHERENCE_MIN}% minimum" | |
| `INVALID_SHARE` | FACT "{invalid} of {visits} visits invalid" | FACT "{share}% against a {INVALID_PCT_ALERT}% limit" | |
| `INVALID_DAY` | FACT "{invalid_visits} invalid visits in one day" | FACT "escalates at {INVALID_VISITS_ESCALATE}" | |
| `NO_TSE_PATCH` (the card-3 patch action) | FACT "{a_class_outlets} A-class outlets" | FACT "{outlets_reached} of {outlets} outlets reached" | ESTIMATE "ESTIMATE: {expected_impact value} a month at risk" |

The number guard (`ai/guard.py: unknown_numbers`) is run in tests on every chip text against the numbers of that action's evidence and `expected_impact` plus the computed number of the pts chip; a chip with any other number fails.
Errors: as A; `BadInput` (limit).
```
# stand-in, not computed: top_actions("GT001") -> (rank 3-5 omitted, same shape)
[{"rank":1,"action_id":"AC000001","title":"Meet TS004 about the office-work days","problem":"TS004 had 0 market days of 7 and is present every day.","evidence":"0 of 7 market days; 13 working days with no market day; 7 present-not-market days of 84 person-days; 4 genuine visits on 9 Dec; 156 plan lines 'Office / review work' since 17 Nov","action":"AS004 meets TS004, agrees a plan back into the market and reports back.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":1,"due_date":"2026-12-14",
  "expected_impact":{"key":"field_cost_no_market_work","value":17500,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"7 present-not-market person-days x 2,500 (DEMO value)","caption":"Cost of TS004's days so far"},"kpi":"not_working_share","status":"Open","task_id":null,
  "chips":[{"text":"Biggest gap","kind":"FACT"},{"text":"13 working days with no market day","kind":"FACT"},{"text":"ESTIMATE: -4.2 pts if half recover","kind":"ESTIMATE"}],"assignable":true},
 {"rank":2,"action_id":"AC000002","title":"Cover TS004's 40 A-class outlets this week","problem":"250 outlets have no TSE in market; 40 are A-class.","evidence":"250 outlets, potential 2,742,740 a month; A-class 40, potential 1,066,401; 16 of 250 reached","action":"AS004, or a neighbouring TSE through the ASM, visits the 40 A-class outlets first.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":2,"due_date":"2026-12-11",
  "expected_impact":{"key":"secondary_sales_at_risk","value":63984,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"1,066,401 A-class potential x 0.6 x 0.10 (DEMO values), per month","caption":"Sales at risk on the A-class outlets"},"kpi":"no_tse_outlets","status":"Open","task_id":null,
  "chips":[{"text":"40 A-class outlets","kind":"FACT"},{"text":"16 of 250 outlets reached","kind":"FACT"},{"text":"ESTIMATE: 63,984 a month at risk","kind":"ESTIMATE"}],"assignable":true}]
```
**`assign_action(viewer_code, action_id, assigned_to=None, due_at=None, note=None) -> dict`** – `assigned_to` default = the action's `owner_code`; `due_at` ('YYYY-MM-DD HH:MM:SS') default = `due_date` 17:00:00. Calls `engine.tasks.create_task(viewer_code, assigned_to, title=<action title>, due_at, description=<problem + action + note>)`, stores the returned `task_id`, sets status "Assigned". Returns `{"action_id","status":"Assigned","task_id","assigned_to","assigned_to_name","due_at"}`.
Errors: `NotFound` (unknown action_id or person), `NotAllowed` (viewer not GT or CH; action outside the viewer's scope; assignee not strictly below the viewer: the error of `create_task` is passed on), `InvalidState` (action already Assigned, Done or Dismissed), `BadInput` (due_at format).
```
# stand-in, not computed: assign_action("CH002","AC000001") ->
{"action_id":"AC000001","status":"Assigned","task_id":"TK000007","assigned_to":"AS004","assigned_to_name":"Meena Krishnan","due_at":"2026-12-14 17:00:00"}
```
**`comment_action(viewer_code, action_id, body) -> dict`** – writes an action event of type Comment. Returns `{"action_id","event_id":"AV000001","by":viewer_code,"at","body"}`. Errors: `NotFound`, `NotAllowed` (not GT or CH; outside scope), `BadInput` (empty body).
```
# stand-in, not computed: comment_action("CH002","AC000001","Please include the A-class list") ->
{"action_id":"AC000001","event_id":"AV000001","by":"CH002","at":"2026-12-10 12:05:00","body":"Please include the A-class list"}
```
**`action_comments(viewer_code, action_id) -> list[dict]`** – the comments on one action, oldest first; comments only (not reminders or other events). Each row is `{"event_id","by","by_name","at","body"}`; `event_id` is the id that `comment_action` returned when the comment was written. Returns `[]` when there are no comments. Errors: `NotFound` (unknown action), `NotAllowed` (viewer not GT or CH; action outside the viewer's scope). Reads `APP.ACTION_EVENT`.
```
# stand-in, not computed: action_comments("CH002","AC000001") ->
[{"event_id":"AV000001","by":"CH002","by_name":"Priya Nair","at":"2026-12-10 12:05:00","body":"Please include the A-class list"}]
```
**`mark_action_done(viewer_code, action_id) -> dict`** – if the action has a task that is not yet Done, calls `engine.tasks.update_task(task_id, viewer_code, "done")`; if the task is already Done, or there is no task, only the action is set. Returns `{"action_id","status":"Done","task_id": str|null,"done_at"}`. Errors: `NotFound`, `NotAllowed` (not GT or CH; outside scope), `InvalidState` (action already Done or Dismissed).
```
# stand-in, not computed: mark_action_done("CH002","AC000001") ->
{"action_id":"AC000001","status":"Done","task_id":"TK000007","done_at":"2026-12-11 16:40:00"}
```

**Saving rules (added 15 Dec 2026, additive; the examples above are unchanged).**
- **`assigned_to=None` means "the suggested owner"** (the action's `owner_code`), and only when that owner is strictly below the viewer. If the suggested owner is the viewer or is not strictly below the viewer, `assign_action` raises `BadInput("choose an assignee: the suggested owner <code> is not below you")` and falls back to nobody.
- **No self-assignment.** An assignee who is not strictly below the viewer (the viewer, a peer, someone above) raises `NotAllowed` (the rule of `create_task`).
- **Write scope.** `assign_action` and `mark_action_done` need the viewer to be the action's owner or above the owner (owner in the viewer's V_SCOPE), else `NotAllowed`. `comment_action` and `action_comments` need the viewer to see the action: it is in the viewer's list, or the saved action's owner is in the viewer's scope, or the viewer is its assigner or assignee.
- **Lookup.** A saved action is found by `action_id` alone (any date). An id that was never saved and is not in today's full candidate list (not only the visible Top 5) raises `NotFound`; ids belong to one day.
- **Two viewers.** The first to assign wins; the other then sees status "Assigned" and a second `assign_action` raises `InvalidState`.
- **One transaction.** `assign_action` (action row, new task with its notification and checklist item, link, status, Assigned event), `mark_action_done` and `remind_task` are each written in one database transaction: all of it or none.
- **`top_actions` after saving.** Saved actions are matched on (rule code, entity code), ignoring the date; the latest saved row (updated_at, then created_at) decides. Done and Dismissed actions are dropped before the limit, so the next-ranked action moves up and `rank` / `priority` are renumbered from 1. A saved Assigned action keeps its place on later days too (under the new day's id; assigning it again raises `InvalidState`, and Done or a comment acts on the stored row); its `status` is "Assigned", its `task_id` is the saved task, and the row carries three extra keys after `assignable`: `assigned_to`, `assigned_to_name`, `due_at` ('YYYY-MM-DD HH:MM:SS'). Rows that are not Assigned keep exactly the keys of the example above.
- **`mark_action_done`** closes the task as the assignee, assigner or holder when the viewer is one of them, otherwise as the assigner (the viewer is recorded on the Done event).
- **Reminder window.** `remind_task` allows one reminder per task per `ACTION_REMINDER_HOURS` (read with `config_value`, code fallback 24; there is no row in `CONFIG_THRESHOLD`). It is measured on the demo clock.

**`assignable_people(viewer_code, action_id) -> list[dict]`** – read-only. Who the viewer may assign the action to: everyone strictly below the viewer in V_SCOPE. Keys `code`, `name`, `role`, `suggested`. The suggested owner (the action's `owner_code`) is first with `suggested` true when it is strictly below the viewer; otherwise `suggested` is false for everyone (the screen then shows no Assign button, only "for <name>" with Done and Comment). Errors: `NotFound` (unknown viewer, or the action is not in today's candidates and not saved), `NotAllowed` (the viewer is not the action's owner or above).
```
assignable_people("GT001","AC495394") -> [{"code":"CH001","name":"...","role":"CH","suggested":true}, {"code":"CH002","name":"...","role":"CH","suggested":false}, ...]
assignable_people("CH001","AC495394") -> [{"code":"RSM1",...,"suggested":false}, ...]     # the owner is CH001 himself or herself
```

**Task helpers `accepted_task_ids` and `latest_comments` (added 15 Dec 2026, additive; public).** The screen calls them as `engine.action_store.accepted_task_ids(...)` and `engine.action_store.latest_comments(...)` (`engine.actions` imports the module but does not re-export these two). `engine.tasks.list_tasks` is unchanged and does not carry them. Each fact below is tagged VERIFIED (read in the code, with file:line) or UNKNOWN (not checked).
- **Signatures and layout.**
  - `accepted_task_ids(task_ids: list[str]) -> set[str]`. VERIFIED `engine/action_store.py:101`. Layout: `accepted_task_ids(["<task id>", "<task id>"]) -> {"<task id>"}` (only the ids that were accepted).
  - `latest_comments(task_ids: list[str]) -> dict[str, dict]`. VERIFIED `engine/action_store.py:89`. Layout: `latest_comments(["<task id>"]) -> {"<task id>": {"text": "<comment>", "author": "<persona code>", "author_name": "<name>", "at": "YYYY-MM-DD HH:MM:SS"}}`; the inner dict is the `latest_comment` of `assigned_tasks` (VERIFIED `engine/actions.py:597`). A task with no comment is not a key (use `.get(task_id)`, which gives `None`).
  - Pass a list (a tuple or set also works). A generator must not be passed: the code walks the ids twice (VERIFIED by reading `engine/action_store.py:93` and `96`, `105` and `107`; not run).
- **What is read, and how "latest" and "accepted" are decided.**
  - Both read `APP.ACTION_EVENT` rows with `ref_type = 'Task'` (VERIFIED `engine/action_store.py:95-96`, `106`). Events on an action (`ref_type = 'Action'`) are not read.
  - `latest_comments` reads `event_type = 'Comment'`, joined to `CORE.HIERARCHY_MASTER` on `actor` for `author_name` (an inner join), ordered by `created_at` then `event_id` ascending; the last row per task wins, so **latest = the highest `created_at`, ties by the highest `event_id`** (VERIFIED `engine/action_store.py:94-98`). A comment by any actor counts (the assignee, the assigner or the holder: `comment_task` allows those three, VERIFIED `engine/action_store.py:136-141`).
  - `accepted_task_ids` reads `event_type = 'Accepted'`; **a task is accepted when at least one Accepted event exists for it** (VERIFIED `engine/action_store.py:106-108`). The actor is not checked when reading; `accept_task` only lets the assignee write one (VERIFIED `engine/action_store.py:147-148`).
  - "Accepted" is a display status, not a stored one: `engine.actions.display_status(task, accepted)` returns "Accepted" for a stored Open task whose id is in the set; Snoozed, Escalated and Done win (VERIFIED `engine/actions.py:570-573`). `list_tasks` does not apply it (VERIFIED: `engine/tasks.py` has no Accepted), so a screen that shows a TSE's tasks applies `display_status` itself.
- **Scope. Neither function takes a viewer and neither checks V_SCOPE** (VERIFIED: the signatures above, no scope query in `engine/action_store.py:89-108`). An id that does not exist or has no event is simply absent from the result; no error is raised. **The caller must pass only task ids the viewer can already see**, for example the ids returned by `list_tasks(...)` for that person or by `assigned_tasks`. `assigned_tasks` does this (the ids come from `list_tasks(viewer, "assigned_by_me")` filtered to people below the viewer, VERIFIED `engine/actions.py:595-597`). An id outside the viewer's team would return that task's comment text, author and time.
- **Empty and batch cases.**
  - An empty list returns `{}` / `set()` and runs no query (VERIFIED `engine/action_store.py:91-92`, `103-104`). Ids with no matching event are absent from the result.
  - A call with many ids runs **one query** (an `IN (?, ...)` list with one bound parameter per id), not one per id (VERIFIED `engine/action_store.py:93-96`, `105-107`). UNKNOWN: the largest number of ids one call can take (a limit on bound parameters, on DuckDB or on Snowflake); not tested. Duplicate ids are harmless.
- **Which writes create what these read, so the screen knows to refresh.**
  - `comment_task(task_id, actor_code, body)` writes one Comment event with `ref_type = 'Task'` (VERIFIED `engine/action_store.py:136-141`, event written at line 140 through `add_event`, line 63). After it, `latest_comments` returns that comment.
  - `accept_task(task_id, actor_code)` writes one Accepted event (VERIFIED `engine/action_store.py:144-154`, event written at line 153). A second accept writes nothing (VERIFIED line 151-152). After it, `accepted_task_ids` contains the task.
  - Refresh the screen's cached task list after either call. `update_task` (done, snooze), `escalate_task`, `remind_task` and `comment_action` write no Task Comment or Accepted event, so they do not change what these two functions return.

#### D. Tasks you assigned [engine/actions.py]
**`assigned_tasks(viewer_code, status=None, as_of=None) -> list[dict]`** – tasks the viewer assigned (built on `engine.tasks.list_tasks(viewer, "assigned_by_me")`), in scope, ordered by `due_at`. `status` filter ∈ Open \| Accepted \| Snoozed \| Escalated \| Done (else `BadInput`). Keys: `task_id`, `title`, `assigned_to` (code), `assigned_to_name`, `due_at`, `status`, `latest_comment` (`{"text","author","author_name","at"}` or null), `is_overdue` (bool; same rule as `list_tasks`).
**"Accepted"** is a display status: the stored `TASKS.status` keeps its four values (Part 1.3 and escalation rule R1 are unchanged); a task shows Accepted when its stored status is Open and the assignee has accepted it (`accept_task`). Snoozed, Escalated and Done win over Accepted.
**`remind_task(task_id, actor_code) -> dict`** – sends a nudge to the assignee through `engine.messages.send_nudge` and records a Reminder event. Actor must be the assigner. Returns `{"task_id","reminded":<assignee code>,"message_id","at"}`. Errors: `NotFound`, `NotAllowed` (actor is not the assigner), `InvalidState` (task Done, or a reminder was already sent in the last 24 h).
**`comment_task(task_id, actor_code, body) -> dict`** – the way comments are added; actor must be the assignee, assigner or current holder (same rule as `update_task`). Returns `{"task_id","event_id","by","at","body"}`. Errors: `NotFound`, `NotAllowed`, `BadInput` (empty body).
**`accept_task(task_id, actor_code) -> dict`** – the assignee accepts. Returns `{"task_id","status":"Accepted","at"}`. Errors: `NotFound`, `NotAllowed` (actor is not the assignee), `InvalidState` (task Done).
```
# stand-in, not computed: assigned_tasks("CH002") ->
[{"task_id":"TK000007","title":"Meet TS004 about the office-work days","assigned_to":"AS004","assigned_to_name":"Meena Krishnan","due_at":"2026-12-14 17:00:00","status":"Accepted","latest_comment":{"text":"Meeting set for Friday","author":"AS004","author_name":"Meena Krishnan","at":"2026-12-10 14:20:00"},"is_overdue":false},
 {"task_id":"TK000004","title":"Confirm DS006 leave record","assigned_to":"AS003","assigned_to_name":"Arjun Singh","due_at":"2026-12-09 17:00:00","status":"Open","latest_comment":null,"is_overdue":true}]
remind_task("CH002","TK000004") -> {"task_id":"TK000004","reminded":"AS003","message_id":"MS000112","at":"2026-12-10 12:10:00"}
comment_task("AS004","TK000007","Meeting set for Friday") -> {"task_id":"TK000007","event_id":"AV000002","by":"AS004","at":"2026-12-10 14:20:00","body":"Meeting set for Friday"}
accept_task("AS004","TK000007") -> {"task_id":"TK000007","status":"Accepted","at":"2026-12-10 14:15:00"}
```

#### E. Method and assumptions [engine/executive.py]
**`method_and_assumptions(viewer_code) -> dict`** – `{"text": str, "settings": list[dict]}`. `text` states in words the market-day rule, field people, completed days, forecast method (current month only), the FACT / ESTIMATE rule and that rupee values are DEMO. Each setting: `{"name","value","is_demo","note"}`; `is_demo` is true for the four rupee settings (note: "DEMO VALUE, replace when the manager confirms"), false otherwise. Settings listed: MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE, TARGET_NOT_WORKING_PCT, CLUSTER_NOT_WORKING_MAX, NOT_WORKING_TREND_PTS, ADHERENCE_MIN, TOP_ACTIONS_N, FIELD_COST_PER_PERSON_DAY, SALES_REALISATION_RATE, SALES_LOSS_WITHOUT_TSE, INTERVENTION_RECOVERY_PCT. Errors: `NotFound`, `NotAllowed`.
```
# stand-in, not computed: method_and_assumptions("GT001") -> (text and 4 of 11 settings shown)
{"text":"A person-day is a market day when the person was present and made 10 or more genuine visits (same number for DSR and TSE). Field people are DSRs and TSEs. Figures cover completed working days of the month. The month-end forecast is the pace of those days x the month's working days; it covers this month only. Counts and days are facts. Rupee figures use demo values and are labelled ESTIMATE.",
 "settings":[{"name":"MIN_VISITS_MARKET_DAY_DSR","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"MIN_VISITS_MARKET_DAY_TSE","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"FIELD_COST_PER_PERSON_DAY","value":2500,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"},
             {"name":"INTERVENTION_RECOVERY_PCT","value":0.5,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"}]}
```

#### Open items: not decided here, need the manager or Ashish
1. **Setting names.** `MIN_VISITS_MARKET_DAY_DSR`, `MIN_VISITS_MARKET_DAY_TSE`, `TOP_ACTIONS_N` and the four rupee settings are proposed new `CONFIG_THRESHOLD` rows (not yet created). Manager: confirm the market-day rule for DSRs and TSEs and the four demo values. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
2. **Card 4 headline.** Decided 14 Dec 2026 (Ashish): combined adherence stays as the headline; DSR and TSE shown separately in detail. Earlier question: combined DSR + TSE adherence (79.2%) is my choice; the audit gives only the DSR and TSE shares. Ashish or the manager: combined, or TSE only?
3. **Card 5 intervention.** The audit's formula (days lost x the patch's average daily billing (1,087,732 / 7 = 155,390) x recovery %) counts days already lost; whether lost days can still be recovered, and whose days (TS004's patch, or everyone's), is not defined. The stand-in value (TS004: 7 days x 155,390 a day x 0.5 = 543,866 added to the baseline) is illustrative only. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
4. **Sales at risk.** The audit also mentions a "share of the month without cover"; the signature uses only realisation x share lost. Confirm. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
5. **Accepted.** Shown as a derived display status, not a stored value (to leave R1 and V_KPI_OPEN untouched). Confirm, or approve a change to Part 1.3.
6. **Reminder limit.** One reminder per task per 24 h is the audit's proposal, not confirmed.
7. **Top 5 build trigger.** `top_actions` creates the day's actions on first call (idempotent). Alternative: build it in the 07:30 job. Confirm.
8. **Default task due time** for `assign_action` (due_date at 17:00:00) is my choice.
9. **Detail page.** Decided 14 Dec 2026 (Ashish): a `detail` list on each card, no separate function.
10. **Ranking weights** (audit section 9) are not confirmed.
11. **Card 1 sentence** names TS004 and DS006 from the data; whether names or codes alone are shown to leaders is a screen decision for Ashish.
12. Chips and action_comments added 14 Dec 2026 at Ashish's request.

13. **Action tables and settings (added 15 Dec 2026, Lane A, additive).** `sql/05_action_tables.sql` (in `loader/apply_sql.py` FILES) adds `APP.ACTION_ITEM` and `APP.ACTION_EVENT` for `assign_action`, `comment_action`, `action_comments`, `mark_action_done`, `remind_task`, `comment_task` and `accept_task`; none of those functions is built yet. `ACTION_ITEM`: `action_id` (PK, the `top_actions` id), `action_date`, `rule_code`, `entity_code` (UNIQUE together), `title`, `owner_code`, `kpi`, `status` (Open, Assigned, Done, Dismissed), `assigned_by`, `assigned_to`, `due_at`, `task_id` (the task `assign_action` created), `created_at`, `updated_at`, `completed_at`. `ACTION_EVENT`: `event_id` ('AV' + 6 digits), `ref_type` ('Action' or 'Task'), `ref_id`, `event_type` (Comment, Reminder, Accepted, Assigned, Done), `actor`, `body`, `related_ref` (e.g. the nudge's `message_id`), `created_at`; UNIQUE (`ref_type`, `ref_id`, `event_type`, `actor`, `created_at`). Times are written from `engine/clock.py: now()` (the demo clock), never a column default; due times come from the as_of date. Scope check of an action: its `owner_code` (and `assigned_to` once set) must be in the viewer's V_SCOPE. `assign_action` always creates a new task and never links an existing one. Settings rows inserted if missing (values equal the code fallbacks): `MIN_VISITS_MARKET_DAY_DSR` 10, `MIN_VISITS_MARKET_DAY_TSE` 10, `FIELD_COST_PER_PERSON_DAY` 2500, `SALES_REALISATION_RATE` 0.6, `SALES_LOSS_WITHOUT_TSE` 0.10, `INTERVENTION_RECOVERY_PCT` 0.5 (the four rupee ones are DEMO VALUES, replace when the manager confirms), `TOP_ACTIONS_N` 5, `ASSISTANT_SQL_FALLBACK` 'on' (dormant: nothing reads it until `ai/ask.py` does). `CONFIG_THRESHOLD.value` is text, so the DEMO label stays in code (`engine/executive.py` DEMO_NAMES).

### 3.13 Role KPI strips for CH, RSM, ASM, TSE and DSR [engine/role_kpis.py] (NEW, proposed, additive)
**Status: implemented (15 Dec 2026) in `engine/role_kpis.py`, tests in `tests/test_role_kpis.py`; see "G. As built" at the end of this section.** Lane B builds the screens against the stand-in examples below, which are still invented. Every example is **"stand-in, not computed"**: invented values that follow the rules of this section and the real names of `data/hierarchy_master.csv`; none was produced by a function. Additions only: no existing line of `CONTRACT.md` was edited. GT and CH also use the executive blocks A to E of section 3.12 (impact figures, cards, top actions, tasks, method); this section does not redefine them. Pages never read tables or views; they call only the functions below.

**Rules for every function in this section**
- **Viewer and target.** `viewer_code` is any person. `persona_code` (default: the viewer) is the person the strip is about. The target must be the viewer or below the viewer in `APP.V_SCOPE` (scope always through V_SCOPE, never the person's own cluster field); otherwise `NotAllowed`; an unknown code `NotFound`; a target whose role does not fit the function `BadInput`. (This differs from 3.12, where the viewer must be GT or CH.)
- **One call for the screen.** `role_kpis(viewer_code, persona_code=None, as_of=None)` picks the function by the target's role (DSR, TSE, ASM, RSM, CH). A GT target raises `BadInput`: GT uses the cards of 3.12.
- **Reporting date.** `as_of` follows 3.12 (default the demo date; the day is open; `period_end` is the last completed working day). Because the `V_KPI_*` views read the demo clock, any other `as_of` raises `BadInput` until those views take a date (listed under "needs new SQL"). Each KPI states its own window in `caption`: the `V_KPI_*` figures run from the 1st to the demo date (the score and the completion use completed days only), the sales and plan figures to the last completed working day, "today" to the demo date.
- **KPI entry** (`kpis` holds exactly the entries named for the role, in order): `{"key": str, "label": str, "value": number or null, "unit": "visits"|"share"|"days"|"INR"|"outlets"|"people"|"points", "kind": "FACT"|"ESTIMATE", "change_pts": number or null, "status": "green"|"amber"|"red"|null, "caption": str}`. Here `label` is the name shown on the screen (it is **not** the ESTIMATE tag of the figure shape in 3.12: an ESTIMATE has `kind` "ESTIMATE" and a caption that starts with "ESTIMATE: " and states the method). Ratios are fractions (0.5714 = 57.1 %), `None` on a zero denominator; a difference of two shares is in points, 1 decimal. Rupees are whole numbers.
- **Status** has the same convention as the cards of 3.12: `null` or a missing key means neutral, and the colour comes from the same comparison, on the same unrounded numbers, as the number it colours. A value that is `None` gets status `null`. "Day not closed" means the demo clock is before `KPI_DAY_CLOSE_TIME` (19:00): a "today" KPI that has not reached its target is **amber** while the day is open and **red** after the close. The amber/red choices marked (our choice) are not in the existing settings and are to confirm with the manager.
- **Return envelope** (all five functions): `{"role": str, "persona_code": str, "persona_name": str, "as_of": "YYYY-MM-DD", "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD" or null, "kpis": list, "lowest": entry or null, "highest": entry or null}`. `lowest` and `highest` are filled for ASM and RSM only (null for DSR, TSE, CH). When the month has no completed working day, the KPIs that need one return `value` null and `status` null.
- **Caption window (rule for every KPI, added 15 Dec 2026).** The `V_KPI_*` figures include the open day; the `executive` feeders stop at the last completed working day. Every KPI caption must say which window it uses, for example "to 9 Dec" (completed days) or "today, day open" (open day), so that two KPIs on one strip never disagree by a day without saying why.
- **Sources** (existing only): the views `V_KPI_SUMMARY`, `V_KPI_TODAY`, `V_KPI_QUALITY`, `V_KPI_ATTENDANCE` and `V_KPI_SALES` through the functions of 3.11 (`kpi_summary`, `today_progress`, `kpi_quality`, `attendance_counts`, `kpi_people`, `behind_pace`), and the feeders of `engine/executive.py` (`plan_rows`, `dsr_sales_rows`, the card builders). A function of this section never sums the roll-up rows of two leader levels (the double-counting trap of 3.12).

```python
dsr_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role DSR
tse_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role TSE
asm_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role ASM
rsm_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role RSM
ch_kpi_strip(viewer_code, persona_code=None, as_of=None) -> dict      # target role CH (the viewer is that CH or the GT)
role_kpis(viewer_code, persona_code=None, as_of=None) -> dict         # picks one of the five by the target's role
# Errors: NotFound (unknown code), NotAllowed (target outside the viewer's V_SCOPE), BadInput (wrong role, bad or non-demo as_of)
```

---

#### A. DSR: `dsr_kpis` (6 KPIs, the DSR's own numbers)
| key | label, unit | source | status rule (existing settings) |
|---|---|---|---|
| `visits_today` | Genuine visits today, visits | `today_progress` (V_KPI_TODAY): `genuine_today`; caption has planned and target | Green when `genuine_today` is at or above `target_today` (`DSR_MIN_COMPLETION_PCT` 0.66 of the plan). Day open and not met: **red** when `behind_pace` (the pace rule: `PACE_START_TIME`, `PACE_END_TIME`, `PACE_TOLERANCE`), else **amber**. Day closed and not met: red. `null` when the DSR is absent, on leave, or has no plan today. |
| `month_score` | Days on target this month, share | `kpi_summary`: `score_pct`; `change_pts` = `score_trend_pts` | Green when `score_on_target` (score at or above `KPI_SCORE_TARGET_PCT` 0.66), else red. `null` without a score. |
| `month_completion` | Visits made against plan, share | `kpi_summary`: `completion_done_pct` (completed days) | Green at or above `DSR_MIN_COMPLETION_PCT`, else red. |
| `invalid_visits` | Invalid visits, share | `kpi_quality`: `invalid_pct` | Green below `INVALID_PCT_ALERT` (0.05), red at or above (the INVALID_SHARE rule). `null` without visits. |
| `absent_days` | Absent days this month, days | `attendance_counts`: `absent_days`; caption adds `leave_days` and `late_days` (`LATE_START_AFTER`) | Red when `absent_days` reaches `ABSENT_DAYS_ALERT` (2, the ABSENT_DAYS rule), else green. |
| `month_end_billing` | Month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows`: invoiced / completed working days x working days in the month, against `target_value` | Green when the pace reaches the target (the text rule of card 5: "above the target"), else amber. No red (as card 5). |

```
# stand-in, not computed: dsr_kpis("DS008") -> (as_of 2026-12-10, before 19:00; 4 of 25 planned is behind the pace at 12:00)
{"role":"DSR","persona_code":"DS008","persona_name":"Basava Raj","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"visits_today","label":"Genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"red","caption":"of 25 planned, target 17; behind the usual pace at 12:00"},
 {"key":"month_score","label":"Days on target this month","value":0.5714,"unit":"share","kind":"FACT","change_pts":-9.5,"status":"red","caption":"4 of 7 completed days at or above the daily target; target 66%"},
 {"key":"month_completion","label":"Visits made against plan","value":0.5723,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"95 of 166 planned visits, 1-9 Dec; target 66%"},
 {"key":"invalid_visits","label":"Invalid visits","value":0.2847,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"41 of 144 visits: 36 outside geo-fence, 3 mock GPS, 5 too short; limit 5%"},
 {"key":"absent_days","label":"Absent days this month","value":1,"unit":"days","kind":"FACT","change_pts":null,"status":"green","caption":"0 leave days, 2 late starts; alert at 2 absent days"},
 {"key":"month_end_billing","label":"Month-end billing at this pace","value":1760000,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 560,000 invoiced in 7 working days x 22 working days; target 1,800,000 (97.8%)"}],
 "lowest":null,"highest":null}
```

#### B. TSE: `tse_kpis` (6 KPIs: the TSE's own market work, then the team of DSRs)
| key | label, unit | source | status rule |
|---|---|---|---|
| `market_days` | Market days this month, days | `kpi_summary`: `tse_market_days` of `tse_working_days` (a market day is `MIN_VISITS_MARKET_DAY_TSE` genuine visits) | Green when market days / working days is at or above `MIN_MARKET_DAY_PCT` (0.66), else red. `null` with no working day. (The setting is in `CONFIG_THRESHOLD`; no code reads it yet.) |
| `own_visits_today` | Own genuine visits today, visits | `today_progress`: `tse_genuine_today` against `tse_min_visits` | Green at or above `tse_min_visits`; below it: amber while the day is open, red after the close (our choice). |
| `plan_adherence` | Visits made in plan, share | `executive.plan_rows` (the TSE's own row: visited / planned, as card 4) | Green at or above `ADHERENCE_MIN` (0.70), else red. |
| `team_on_target_today` | DSRs on target today, share | `today_progress`: `dsrs_on_target` / `dsrs_working` | Green at or above `KPI_TEAM_TARGET_PCT` (0.80); below it: amber while the day is open, red after the close (our choice). |
| `team_score` | Team days on target, share | `kpi_summary`: `score_pct` of the TSE row (plain average of the DSRs' scores); `change_pts` = `score_trend_pts` | Green when `score_on_target` (`KPI_SCORE_TARGET_PCT`), else red. |
| `team_month_end_billing` | Team month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows` of the TSE's DSRs, summed (DSR level, never a roll-up row) | As `month_end_billing` of the DSR: green when the pace reaches the target, else amber. |

```
# stand-in, not computed: tse_kpis("TS004") -> (the real data has TS004 with no market day, so most statuses are red)
{"role":"TSE","persona_code":"TS004","persona_name":"Lakshmi Bhat","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"market_days","label":"Market days this month","value":0,"unit":"days","kind":"FACT","change_pts":null,"status":"red","caption":"of 7 working days; a market day is 10 or more genuine visits; 66% of working days needed"},
 {"key":"own_visits_today","label":"Own genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"amber","caption":"of the 10 that make a market day; the day is not closed"},
 {"key":"plan_adherence","label":"Visits made in plan","value":0.1786,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"15 of 84 planned visits, 1-9 Dec; minimum 70%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of DS007 0.7143 and DS008 0.5714; target 66%"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":null,"highest":null}
```

#### C. ASM and RSM: `asm_kpis`, `rsm_kpis` (the same 6 KPIs, for the team below the person)
The team is everyone below the person in V_SCOPE (an ASM: their TSEs and DSRs; an RSM: their ASMs, TSEs and DSRs). The figures come from the person's own row of each view (that row already covers the person's whole subtree) and are never summed over two levels. In the demo data each RSM has one ASM, so an RSM's figures equal that ASM's.
| key | label, unit | source | status rule |
|---|---|---|---|
| `team_on_target_today` | DSRs on target today, share | `today_progress`: `dsrs_on_target` / `dsrs_working` | As the TSE: `KPI_TEAM_TARGET_PCT` (0.80); below it amber while the day is open, red after the close (our choice). |
| `team_score` | Team days on target, share | `kpi_summary`: `score_pct`; `change_pts` = `score_trend_pts` | Green when `score_on_target`, else red. |
| `team_completion` | Visits made against plan, share | `kpi_summary`: `completion_done_pct` (completed days) | Green at or above `DSR_MIN_COMPLETION_PCT`, else red. |
| `team_invalid_visits` | Invalid visits, share | `kpi_quality` row of the person | Green below `INVALID_PCT_ALERT`, red at or above. |
| `team_absent_today` | DSRs absent or on leave today, people | `today_progress`: `dsrs_absent` + `dsrs_on_leave` | `null`: no setting says how many is too many. |
| `team_month_end_billing` | Team month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows` of the DSRs below, summed | As the DSR: green when the pace reaches the target, else amber. |

**`lowest` and `highest`** (main KPI = `month_score`): among the **DSRs** below the person who have a score, the lowest and the highest `score_pct`; ties go to the lower `persona_code`; fewer than two scored DSRs: both fields hold the one DSR, none: null. Entry: `{"persona_code","persona_name","role","reports_to","value","unit":"share","status","caption"}` with the status of `month_score`. (DSRs, not direct reports: an RSM has one ASM in the demo data, so a direct-report ranking would show one person. Open choice, see the end.)

```
# stand-in, not computed: asm_kpis("AS004") -> (rsm_kpis("RS004") has the same six KPIs and the same lowest and highest in the demo data, only role and person change)
{"role":"ASM","persona_code":"AS004","persona_name":"Meena Krishnan","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of the DSRs' scores; target 66%"},
 {"key":"team_completion","label":"Visits made against plan","value":0.7725,"unit":"share","kind":"FACT","change_pts":null,"status":"green","caption":"275 of 356 planned visits, 1-9 Dec; target 66%"},
 {"key":"team_invalid_visits","label":"Invalid visits","value":0.1549,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"44 of 284 visits; limit 5%"},
 {"key":"team_absent_today","label":"DSRs absent or on leave today","value":1,"unit":"people","kind":"FACT","change_pts":null,"status":null,"caption":"1 absent, 0 on leave, of 2 DSRs"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":{"persona_code":"DS008","persona_name":"Basava Raj","role":"DSR","reports_to":"TS004","value":0.5714,"unit":"share","status":"red","caption":"4 of 7 completed days at or above the daily target"},
 "highest":{"persona_code":"DS007","persona_name":"Venkat Swamy","role":"DSR","reports_to":"TS004","value":0.7143,"unit":"share","status":"green","caption":"5 of 7 completed days at or above the daily target"}}
```

#### D. CH: `ch_kpi_strip` (a cluster strip of 6 KPIs)
The first four KPIs are the headline figures of cards 1, 5, 3 and 4 of section 3.12 for the same CH: the function **calls the card builders and copies their value, `change_pts` and `status`**, so the strip and the card always agree. `viewer_code` must be the CH or the GT; scope is the CH's cluster through V_SCOPE (a CH never sees the other cluster).
| key | label, unit | source | status rule |
|---|---|---|---|
| `not_working_share` | People not working, share | card `not_working_share`; `change_pts` from the card | The card's status (red above `TARGET_NOT_WORKING_PCT`; amber for a cluster above `CLUSTER_NOT_WORKING_MAX` or a rise above `NOT_WORKING_TREND_PTS`; else green). |
| `mjp_adherence` | Visits made in plan, share | card `mjp_adherence` | The card's status (per role against `ADHERENCE_MIN`; the headline is not compared). |
| `month_end_attainment` | Month-end billing against target, share, **ESTIMATE** | card `month_end_forecast`: attainment (baseline / target) | The card's status (green when the baseline is above the target, else amber). |
| `no_tse_outlets` | Outlets with no TSE in market, outlets | card `no_tse_outlets` | The card's status (green at 0, amber above 0). |
| `team_score` | Cluster days on target, share | `kpi_summary` of the CH; `change_pts` = `score_trend_pts` | Green when `score_on_target`, else red. |
| `team_on_target_today` | DSRs on target today, share | `today_progress` of the CH | As the TSE: `KPI_TEAM_TARGET_PCT`; below it amber while the day is open, red after the close (our choice). |

```
# stand-in, not computed: ch_kpi_strip("CH002") -> (the first four values and statuses are those of docs/samples/cards_CH002.json; the last two are invented)
{"role":"CH","persona_code":"CH002","persona_name":"Priya Nair","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"not_working_share","label":"People not working","value":0.3095,"unit":"share","kind":"FACT","change_pts":10.1,"status":"red","caption":"CL002, 1-9 Dec: 13 market days lost of 42 person-days; target 15%, cluster limit 20%, rise limit 5 points"},
 {"key":"mjp_adherence","label":"Visits made in plan","value":0.7126,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"558 of 783 planned visits: DSR 75.6%, TSE 55.4%; minimum 70%"},
 {"key":"month_end_attainment","label":"Month-end billing against target","value":1.0549,"unit":"share","kind":"ESTIMATE","change_pts":null,"status":"green","caption":"ESTIMATE: baseline 5,592,165 against a target of 5,300,900"},
 {"key":"no_tse_outlets","label":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT","change_pts":null,"status":"amber","caption":"the outlets of TS004, who had 0 market days of 7"},
 {"key":"team_score","label":"Cluster days on target","value":0.625,"unit":"share","kind":"FACT","change_pts":-1.8,"status":"red","caption":"average of the RSMs' scores; target 66%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.75,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"3 of 4 DSRs; team target 80%; the day is not closed"}],
 "lowest":null,"highest":null}
```

#### E. Needs new SQL (not computable today, so not in any list above)
1. **A date for the `V_KPI_*` views.** They read the demo clock, so `as_of` other than the demo date is refused. New SQL: the views (or a parameterised copy) take a date.
2. **`change_pts` for most KPIs.** Only `month_score` (`score_trend_pts`) and `not_working_share` (previous month, card 1) have a change. A change for visits today, completion, invalid share, absences and billing needs a previous-day or previous-period figure (the per-date view `V_KPI_DAILY` may supply some; not checked); until then `change_pts` is `null`.
3. **Strike rate or productive visits** (visits that ended with an order), and **lines per bill / average order value**: `VISIT_LOG` and `ORDER_LINE` hold the data; no view or function reads it for a KPI.
4. **Outlets visited at least once this month** against all outlets (coverage) for a DSR, TSE or team: only the card 3 patch has "outlets reached".
5. **Distributor claim KPIs:** `DISTRIBUTOR_CLAIM` has no view.
6. **Beat-level adherence** (which beats were skipped): `V_KPI_AREA` lists beats and planned outlets only.

#### F. Open items and what could not be proved
1. Nothing in this section was run: the examples are not computed, and I did not prove that the sources can produce every value (for example that `today_progress` gives `dsrs_on_target` over `dsrs_working` for an ASM as one row; the view columns say it does).
2. **Mixed windows.** The `V_KPI_*` figures include the open day (the score and completion do not); the `executive` feeders stop at the last completed working day. Each caption must say which, or two KPIs on one strip can disagree by a day.
3. **`MIN_MARKET_DAY_PCT`** (0.66) is in `CONFIG_THRESHOLD` but no code reads it; `tse_kpis` would be its first reader.
4. **Amber/red choices** marked "(our choice)" (the open-day amber, and green/amber only for billing, as card 5) are not in the existing settings; to confirm with the manager. If a red is wanted for billing, `RUNRATE_GAP` (0.10, the existing top-action rule) is the setting to reuse, but then the CH strip would differ from card 5.
5. **Lowest and highest** are DSRs of the team (above). The choice of direct reports instead, or of both TSEs and DSRs, is open.
6. **Demo data shape.** Each RSM has one ASM, each ASM one TSE, each TSE two DSRs, so ASM and RSM strips are equal and a "lowest and highest" has two people.
7. `role_kpis` and the module name `engine/role_kpis.py` are my proposal.
8. **Every amber or red that no existing setting backs is "our choice, to confirm with the manager"** (as for cards 3, 4 and 5 of 3.12): amber while the day is open and red after it closes (`visits_today`, `own_visits_today`, `team_on_target_today` and the same rule on the CH strip), and green or amber only, with no red, for the month-end billing KPIs. Green and red that come from a named setting (`DSR_MIN_COMPLETION_PCT`, `KPI_SCORE_TARGET_PCT`, `INVALID_PCT_ALERT`, `ADHERENCE_MIN`, `KPI_TEAM_TARGET_PCT`, `MIN_MARKET_DAY_PCT`) are not in question.
9. **Decided 15 Dec 2026 (team lead): lowest and highest are the team's DSRs.** An RSM has one ASM in the demo data, so the ASM and RSM strips are equal. This settles the open question in item 5 (direct reports, or TSEs and DSRs, are not used).
10. **`MIN_MARKET_DAY_PCT` (0.66)** is in `CONFIG_THRESHOLD` but no code reads it today; `tse_kpis` (`market_days`) would be its first reader. It is separate from `MIN_VISITS_MARKET_DAY_TSE` (10 genuine visits make a market day).

#### G. As built (added 15 Dec 2026; additions only, the text above is unchanged except the status line)
- **Where.** `engine/role_kpis.py`: `dsr_kpis`, `tse_kpis`, `asm_kpis`, `rsm_kpis`, `ch_kpi_strip`, `role_kpis`, with the signatures and errors above. The shared formula of the month-end run rate is `engine/executive.py: month_end_pace(rows, done, month_days) -> (invoiced, target, run)`, used by card 5 and by the strips (the card output did not change).
- **Not GT/CH-only.** The strips for DSR, TSE, ASM and RSM never call `viewer_row`, `context`, `cards`, `build_cards` or `top_actions` (those stay GT and CH only, unchanged). They read `engine/kpi.py` and the plain feeders `plan_rows`, `dsr_sales_rows` and `period_for`. The scope check is V_SCOPE of the viewer; the feeders are then read with the target as the scope person (the target is inside the viewer's scope, so its V_SCOPE is a subset). Only `ch_kpi_strip` calls `build_cards`, and only when the viewer is the Head of GT or a Cluster Head.
- **Source of each KPI.** DSR: `visits_today` = `today_progress`; `month_score`, `month_completion` = `kpi_summary`; `invalid_visits` = `kpi_quality`; `absent_days` = `attendance_counts`; `month_end_billing` = `dsr_sales_rows` + `month_end_pace`. TSE: `market_days` = `kpi_summary` (`tse_market_days` of `tse_working_days`); `own_visits_today` and `team_on_target_today` = `today_progress`; `plan_adherence` = `plan_rows` (the TSE's own row); `team_score` = `kpi_summary`; `team_month_end_billing` = `dsr_sales_rows` of the DSRs below + `month_end_pace`. ASM and RSM: the person's own row of `today_progress`, `kpi_summary`, `kpi_quality`, plus `dsr_sales_rows`; `lowest` and `highest` = `kpi_people(person, "DSR")`. CH: `not_working_share`, `mjp_adherence`, `no_tse_outlets` copy the headline value, `change_pts` and `status` of cards 1, 4 and 3; **`month_end_attainment` copies the part `attainment` of card 5 (`month_end_forecast`), with that card's status (its headline is the run rate in rupees, not the share)**; `team_score` = `kpi_summary`; `team_on_target_today` = `today_progress`.
- **Windows come from the data.** Completed-day captions use `period_for` (`period_end`) or `score_through`; open-day captions say "1 Dec to 10 Dec, day open" (or "day closed" after `KPI_DAY_CLOSE_TIME`) and "today, day open". The dates are built from the data, never typed. `market_days` and `absent_days` and `invalid_visits` include the open day (the views do); the score, completion, plan adherence and billing use completed days.
- **Unavailable KPIs.** The key stays in the list with `value` null, `status` null and a caption that says why, for example "no completed working day yet", "no plan today (absent, on leave or not a working day)", "no sales target this month". No value is ever invented. `change_pts` is null except `month_score`, `team_score` and `not_working_share` (1 decimal).
- **Lowest and highest.** The DSRs below the person that have a score, sorted by (`score_pct`, `persona_code`); `lowest` is the first, `highest` the last. They are the same person only when exactly one DSR is scored; none scored gives null for both.
- **Our choice, to confirm with the manager** (as marked in item 8 of F; each has a `# our choice` comment in the code): amber while the day is open and red after `KPI_DAY_CLOSE_TIME` for `visits_today` (red earlier when behind the pace), `own_visits_today` and `team_on_target_today` (also on the CH strip); billing is green or amber only (green only above the target, as card 5); `team_absent_today` has status null.
- **Settings read.** `MIN_MARKET_DAY_PCT` is now read by `tse_kpis` through `config_value` with the fallback 0.66 (it was unread before, see F item 3). The other thresholds are read the same way with their seeded values as fallbacks.
- **Checked on the demo data (10 Dec 12:00).** `today_progress` for AS004 and RS004 gives `dsrs_on_target` 0 over `dsrs_working` 2, as one row each, as this section assumes; the ASM and RSM strips are equal.

### 3.14 Assistant fixed functions and the six-part answer [ai/functions.py, ai/ask.py] (NEW, proposed, additive)
**Status: the six functions of A are implemented in `ai/functions.py` and routed from `ai_ask`. The six-part answer (B, C, D) is built for all six: `sales_performance`, `attendance_summary`, `billing_conversion`, `cluster_performance` and `outlet_coverage` give it for why-questions, and `recommended_actions` gives it on its plain question patterns (it has no why route). A plain question to the other five still gets plain facts with source "function:<name>", tier "rule" and no `parts` key. `billing_conversion` has no recommended action and no owner for any role. `sales_variance_drivers` is not built.** Additions only: sections 3.12 and 3.13 are not touched. Lane B (Ashish) builds the panel against the shapes below; the layout example in G is **"layout only, not real figures"**. The first function (`sales_performance`) is pushed first; the others follow in the order of A.

**Scope of the build (agreed with Ashish).** In this order: `sales_performance`, `cluster_performance`, `attendance_summary`, `outlet_coverage`, `recommended_actions`, `billing_conversion`. `beat_adherence` is dropped (not computable yet: no view lists a beat's visits). `sales_variance_drivers` is a stretch item, built only if everything above is done and tested; it is not promised and has no shape here. Every function reads existing `engine/` functions only (no new SQL) and only the viewer's V_SCOPE.

---

#### A. The fixed functions (shared signature and return)
```python
sales_performance(viewer_code, entity=None, as_of=None) -> dict
cluster_performance(viewer_code, entity=None, as_of=None) -> dict
attendance_summary(viewer_code, entity=None, as_of=None) -> dict
outlet_coverage(viewer_code, entity=None, as_of=None) -> dict
recommended_actions(viewer_code, entity=None, as_of=None) -> dict
billing_conversion(viewer_code, entity=None, as_of=None) -> dict
```
- **Arguments.** `viewer_code` is any person. `entity` is a person code (default: the viewer); it must be the viewer or below the viewer in `APP.V_SCOPE`. `as_of` is `None` or the demo date ('YYYY-MM-DD'); any other date raises `BadInput`, because the KPI views read the demo clock.
- **Errors.** `NotFound` (unknown viewer or entity), `NotAllowed` (entity outside the viewer's V_SCOPE), `BadInput` (as_of is not the demo date, or has the wrong format; for `recommended_actions` an entity other than the viewer).
- **Return, the same keys for every function (exact):**

| key | type | meaning |
|---|---|---|
| `function` | str | the function name, e.g. "sales_performance" |
| `title` | str | a short heading for the answer |
| `window` | str | the period the figures cover, written from the data, e.g. "1 Dec to 9 Dec" or "1 Dec to 10 Dec, day open"; never a fixed date in code |
| `facts` | dict | every figure the answer may state: `{name: number or str or null}`. Shares are fractions (0.5714 = 57.1 %), rupees are whole numbers. Nothing outside `facts` may appear as a number in any text built from this result |
| `rows` | list[dict] | the table behind the answer (may be empty) |
| `unavailable` | list[str] | what the question asked for that cannot be answered today, one plain sentence each; `[]` when nothing is missing |

- **What `facts` and `rows` hold per function** (keys are fixed as listed; later versions may add keys, never remove or rename):
  - `sales_performance`: reads `kpi.sales_by_person`. `facts`: `invoiced_value`, `ordered_value`, `target_value`, `achievement_pct`, `bills`, `billed_outlets` (this month, for the entity's team). `rows`: one per person below (the DSRs, or the direct reports for a leader): `persona_code`, `persona_name`, `role`, `invoiced_value`, `ordered_value`, `target_value`, `achievement_pct`, `bills`. `unavailable`: a comparison with the previous month ("I can show this month only").
  - `cluster_performance`: reads `kpi.kpi_by_report` and `kpi.sales_by_person(…, "reports")`. `facts`: `reports`, `invoiced_value`, `target_value`, `achievement_pct`, `score_pct`. `rows`: one per direct report: `persona_code`, `persona_name`, `role`, `invoiced_value`, `target_value`, `achievement_pct`, `score_pct`. With nobody below to compare: `rows` is `[]` and `unavailable` says so.
  - `attendance_summary`: reads `kpi.attendance_counts` and `kpi.today_progress`. `facts`: `absent_days`, `leave_days`, `late_days` (this month, whole team), `dsrs_absent_today`, `dsrs_on_leave_today`, `dsrs_working_today`. `rows`: one per person with a record: `persona_code`, `persona_name`, `role`, `absent_days`, `leave_days`, `late_days`. `unavailable`: leave after the demo date (not in the data).
  - `outlet_coverage`: reads `executive.outlet_rows` and `executive.outlets_reached`. **Coverage = outlets reached / outlets owned (to confirm with the manager).** `facts`: `outlets_owned`, `outlets_reached`, `outlets_not_reached`, `coverage` (fraction, null when no outlet). `rows`: one per TSE in scope: `persona_code`, `persona_name`, `outlets_owned`, `outlets_reached`, `coverage`. `unavailable`: which beats were skipped (no beat-level view).
  - `recommended_actions`: reads `actions.top_actions` (and `assignable_people`). `facts`: `count`. `rows`: the viewer's Top actions: `rank`, `action_id`, `title`, `owner_code`, `owner_name`, `due_date`, `kpi`, `status`. Leaders only: for RSM, ASM, TSE and DSR `rows` is `[]` and `unavailable` says "Recommended actions are shown to the Head of GT and Cluster Heads".
  - `billing_conversion`: reads `kpi.sales_by_person` and `executive.invoice_source_rows`. **Billing conversion = invoiced / ordered (to confirm with the manager).** `facts`: `ordered_value`, `invoiced_value`, `conversion` (fraction, null when nothing is ordered), `billed_outlets`, `target_billed_outlets`, `outside_app_share`. `rows`: one per person below: `persona_code`, `persona_name`, `role`, `ordered_value`, `invoiced_value`, `conversion`. `unavailable`: how long ordered value has waited for an invoice (no view).
- **How a question reaches them.** The question router calls `ai/functions.py` (a keyword table, as the intents) after the how-to guide, definition, named-person, compare and area checks and before the intent table. A question none of them matches goes on as today.

---

#### B. The six-part result of `ask.ai_ask` for a why-question
`ai_ask(viewer_code, question)` keeps its signature and its errors. The existing keys stay with their meaning: `answer` (str), `table` (list[dict], the `rows` of the function), `sql` (null for a function), `source` (str), `sources`, `highlights`. For a why-question answered by a function:
- `source` is `"function:<name>"` of the main function (for example "function:sales_performance").
- **`parts` is a new key (dict) with exactly these six keys, always present:**

| key | type | content |
|---|---|---|
| `what_happened` | str | what the figures say, in one or two sentences, from `facts` |
| `why` | list of `{"link": str, "tag": "observed" or "plausible", "text": str}` | the chain from the outcome to its cause, one entry per link. `link` is one of "outcome", "driver", "issue", "entities", "checked". `observed` = a counted figure; `plausible` = an inference from timing or from another figure (never stated as a fact). `[]` is not used: see D |
| `business_impact` | `{"text": str, "label": "ESTIMATE" or null}` or null | what it costs; `label` is "ESTIMATE" when the figure is an estimate (a card ESTIMATE figure), null when it is a counted gap. null when no figure exists |
| `recommended_action` | str or null | the top action for the entity (its `action` text) when one exists |
| `owner` | str or null | "Name (CODE)" of the action's owner, the nearest manager of the affected entity (a suggestion the leader confirms) |
| `evidence` | list of `{"figure": str, "value": number or str or null, "source": str, "window": str}` | every figure used in any part. `figure` is the key in `facts`; `source` is "function:<name>" of the function the figure came from, or "kpi.kpi_summary" / "kpi.kpi_quality" (the KPI figures the reduced chain and the why-chain read), or "kpi.attendance_counts", "actions.top_actions", "executive.card_facts(month_end_forecast)" or "executive.card_facts(no_tse_outlets)"; `window` as in A |

- **`answer`** is the six parts joined as plain text, in this order, one heading per line: "What happened: …", "Why: …" (one entry per line, each starting "- "), "Business impact: …" (starts "ESTIMATE: " when the label is set), "Recommended action: …", "Owner: …", "Evidence: …" (each item as "figure value (window)"). A part that is null is left out. An old panel that shows only `answer` therefore still shows something useful.
- **Number guard.** Every number in the text of every part is checked against `facts` of the functions used (`ai/guard.py`). A part that fails is set to null; the other parts and the evidence stay.
- **Text is made by templates in code; no model is called on the question path.** (A reworded Why or Recommended action, if added later, is only by a button and goes through the same guard.)
- **`banner` (str) is present only on the model-written-SQL stage**, with exactly the text `Not certified: written by the AI model`. On every other stage the key is absent (not null). The existing `tier` value "model" and the source labels stay as they are.
- A why-question that no function can take is not answered by a guess: it gets the no-answer text with suggested questions, as today.

---

#### C. The reduced chain for RSM, ASM and TSE (and a DSR asking about themselves)
The cards, `top_actions` and `context` of 3.12 are for the Head of GT and Cluster Heads only (`viewer_row` is not relaxed). For an RSM, an ASM, a TSE (and a DSR about themselves) the answer is built from `engine/kpi.py` only (`kpi_summary`, `today_progress`, `kpi_quality`, `attendance_counts`, `sales_by_person`):
- `what_happened`: filled; it **starts with the sentence** "This is a reduced chain: it uses your team's KPI figures only (a DSR asking about themselves sees "it uses your own KPI figures only" instead; RSM, ASM and TSE see "your team's"); recommended actions and the executive cards are for the Head of GT and Cluster Heads."
- `why`: filled with the observed links the KPI figures allow (absent days, invalid share, completion), or the "cannot establish" entry of D.
- `business_impact`: filled only with the counted gap to target in rupees (label null); never an ESTIMATE (the ESTIMATE figures come from the cards).
- `recommended_action`: null. `owner`: null.
- `evidence`: filled.
- A GT or CH viewer always gets the full chain (cards, signals and the top action).

**Per function (what the chain reads).** Every number passes the guard; a part that fails is left out.
- `recommended_actions` (on its plain patterns): a GT or CH viewer gets the rank-1 action explained from the engine's own `problem` and `evidence` text, its `expected_impact` (ESTIMATE only when the engine marks it so), its `action` and its owner. Each engine text is kept only if every number in it is backed by a figure of the row; a text the guard rejects is left out and the title and action stay. Other roles get the reduced chain: the sentence that actions are not shown at their level, then their KPI figures.
- `billing_conversion` (invoiced / ordered, to confirm with the manager): above 1 the answer starts with the fixed sentence "Invoiced is higher than ordered this month. This is not an error: the definition of billing conversion is still to be confirmed with the manager."; at or below 1 the business impact is the counted rupees ordered but not invoiced. `recommended_action` and `owner` are null for every role. The outside-app share is shown to the Head of GT and Cluster Heads only, as a counted share and not as a cause.
- `cluster_performance`: the direct reports furthest from target, then the completion, absence and invalid-visit links of the one furthest. The Head of GT and Cluster Heads get the month-end ESTIMATE and the top action; others get the counted gap. A DSR has nobody below, so the answer is the D case.
- `outlet_coverage` (reached / owned, to confirm with the manager): the TSEs with the lowest coverage, then the lowest one's market days against working days and its absent days; "fewer market days means fewer visits" is tagged "plausible". The Head of GT and Cluster Heads get the card 3 ESTIMATE (a different group of outlets from the coverage figure) when outlets have no TSE in market; otherwise the impact is the counted outlets not reached. A DSR has no TSE outlets, so the answer is the D case.

---

#### D. When the data cannot establish a cause
If none of the linked figures explains the outcome, the answer does not guess:
- `why` holds exactly one entry: `{"link": "checked", "tag": "observed", "text": "The data shows what happened but not why: …"}`. The text **begins with the exact sentence** "The data shows what happened but not why" and then lists what was checked, for example "I checked absences, invalid visits and plan adherence for these people and none explains it."
- `what_happened` and `evidence` are filled. `business_impact` is filled when a figure exists, else null. `recommended_action` and `owner` are filled only for a GT or CH viewer when `top_actions` has an action for the entity, else null.

---

#### E. The model-written SQL stage and `ASSISTANT_SQL_FALLBACK`
- The setting is read with `config_value("ASSISTANT_SQL_FALLBACK", "on")`; the text is trimmed and compared in lower case. **"off" skips the model-written SQL stage for every question. Any value other than "on" or "off" counts as "on"** (and is logged). **When the setting is "off", no stored model-SQL answer is served from the cache for any question** (cached rule-book answers are still served).
- **The stage is also skipped for every why-question, whatever the setting.** A stored model-written answer in the cache is not served to a why-question either.
- When the stage is skipped the answer is the no-answer text with the suggested questions.
- When the stage runs, its result carries the `banner` of B and its tier stays "model".

#### F. Stage order
1. **Fixed functions** (A). 2. **Intents** (the existing fixed-rule answers, no model). 3. **Cache** of earlier answers. 4. **Rule book** (RAG over `docs/policies/*.md`). 5. **Model-written SQL**, last, and only under E. Stages 1 and 2 never call a model. The existing vetted answers (how-to guide, definitions, named person, compare, area, future leave) keep their place ahead of stage 1.

---

#### G. Layout only, not real figures
Only the shape: the placeholders in angle brackets stand for text or numbers that the code fills from `facts`; this object is not in `docs/samples`.
```
{"answer": "<the six parts as plain text>", "table": ["<rows of the function>"], "sql": null, "source": "function:<name>",
 "parts": {
   "what_happened": "<text>",
   "why": [{"link": "outcome", "tag": "observed", "text": "<text>"},
           {"link": "driver", "tag": "observed", "text": "<text>"},
           {"link": "issue", "tag": "plausible", "text": "<text>"}],
   "business_impact": {"text": "<text>", "label": "ESTIMATE"},
   "recommended_action": "<text>",
   "owner": "<Name> (<CODE>)",
   "evidence": [{"figure": "<facts key>", "value": "<number>", "source": "function:<name>", "window": "<window text>"}]}}
```
The model-written SQL stage adds one key and has no `parts`: `{"answer": "<text>", "table": [...], "sql": "<sql>", "source": "sql", "tier": "model", "banner": "Not certified: written by the AI model"}`.

### 3.15 Executive report [engine/report.py] (NEW, proposed, additive)

**`executive_report(viewer_code, as_of=None) -> dict`** – read-only. One dict for the Head of GT and Cluster Heads, built only from existing functions (nothing is recomputed). The page side builds the file (PDF or HTML) and the Download button from it.

- **Viewer and scope.** `NotFound` for an unknown code, `NotAllowed` unless the role is GT or CH (checked first, through `engine.executive.viewer_row`). A CH sees only their cluster, because every function used reads through `V_SCOPE`.
- **`as_of`.** `None` means the demo date (`engine.clock.today()`). Any other date than the demo date, or text that is not 'YYYY-MM-DD', raises `BadInput`. The date is resolved once and passed to all four functions, so the figures in one report cannot disagree.
- **Nothing new is invented.** Wording, `kind` (FACT or ESTIMATE) and `label` are exactly what the functions return. Only `title`, `viewer`, `demo_note` and the `title` of each impact figure are written by this function.
- **Early month.** With no completed working day the report still returns: figures `None` or 0, `period_end` null, `top_actions` `[]`.
- **demo_note.** Always present. The demo_note comes out when the manager confirms the rupee values.
- **Top actions.** Default limit, the `TOP_ACTIONS_N` setting (not a fixed 5).

Keys (layout only; `<...>` is the value the named function returns):
```
{"title": "Smart RTM executive report",
 "viewer": {"persona_code": "GT001", "persona_name": "<name>", "role": "GT", "cluster_code": "<code or null>"},   # viewer_row
 "as_of": "YYYY-MM-DD", "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD" or null,
 "impact_figures": [ {"title": "<fixed title>", <the keys of impact_figures() row>} ],                          # 6 rows, in order
 "cards": [ <cards() row> ],                                                                                     # 5 rows, in order
 "top_actions": [ <top_actions() row> ],                                                                         # TOP_ACTIONS_N rows, [] before the first completed day
 "method_and_assumptions": {"text": "<text>", "settings": [ <rows> ]},                                           # method_and_assumptions()
 "demo_note": "Rupee estimates use demo values that the manager has not confirmed."}
```
Impact figure titles (fixed, same as the page): `field_cost_no_market_work` "Field cost, no market work"; `field_cost_forecast` "Field cost, month-end"; `market_days_lost` "Market days lost"; `outlet_visits_not_made` "Outlet visits not made"; `outlets_no_tse_in_market` "Outlets with no TSE in market"; `secondary_sales_at_risk` "Secondary sales at risk".

Real output, not a stand-in: `docs/samples/report_GT001.json` is the return value of `executive_report("GT001", "2026-12-10")` on the database built from the CSV files; a test compares it with the function.


### 3.16 Beat map data [engine/beat_map.py] (NEW, additive)
**Status: implemented (Lane A), tests in `tests/test_beat_map.py`; real return value in `docs/samples/beat_map_DS001.json`.** Full text: `docs/beat_map_signatures.md`. No existing function or line is changed.

```python
beat_map(viewer_code: str, person_code: str | None = None) -> dict    # engine/beat_map.py
```

**What it returns.** The plan lines of the demo date (`clock.today()`, 2026-12-10 in the demo) grouped into beats, each outlet with `latitude`, `longitude` and a status. There is no `as_of` parameter and no other day. Read-only: it writes nothing.

**Who may ask for whom.** `person_code` (default the viewer) must be the viewer or below the viewer in `APP.V_SCOPE`, checked through `kpi._person`; every plan line is also joined to `V_SCOPE` for the viewer. Errors: `BadInput` (viewer code missing or blank), `NotFound` (unknown person), `NotAllowed` (person not in the viewer's team).

**Whose beats.**
- A DSR or a TSE as `person_code`: their own plan lines only (a TSE does not get the DSRs below).
- A manager (ASM, RSM, CH, GT): the beats of every DSR and TSE below them. Each beat appears once. A TSE's joint lines on a beat that a DSR in the result also plans are left out (the DSR's list is the beat; on 10 Dec every TSE beat is one of its DSR's). A TSE beat that no DSR in the result plans is listed under the TSE.
- Lines with `visit_status = 'Removed'` are left out. A person with no plan today gets `beats: []` and all counts 0.
- Carry-overs are listed under the plan's beat, with `source = "Carry-over"` and `carry_from_beat`.

**Status** (from the plan line, the way `engine/visits.py` writes it): `visited` = `Visited`; `invalid` = `Missed` with a `miss_reason` that starts with `Invalid visit`; `missed` = any other `Missed`; `pending` = `Open` or `Awaiting approval`. Any other `visit_status` raises `InvalidState`.

**Return value**
```json
{"role": "DSR", "persona_code": "DS001", "persona_name": "...", "as_of": "2026-12-10",
 "counts": {"visited": 0, "missed": 0, "invalid": 0, "pending": 0, "outlets": 0, "without_location": 0},
 "beats": [{"beat_code": "BT004", "beat_name": "...", "locality": "...", "area": "...", "centre_lat": 13.03, "centre_lon": 77.58,
            "owner_code": "DS001", "owner_name": "...", "owner_role": "DSR",
            "counts": {"visited": 0, "missed": 0, "invalid": 0, "pending": 0, "outlets": 0, "without_location": 0},
            "outlets": [{"outlet_code": "OL000076", "outlet_name": "...", "outlet_class": "B", "latitude": 13.03, "longitude": 77.58,
                         "status": "visited", "miss_reason": null, "source": "Beat", "carry_from_beat": null,
                         "plan_seq": 1, "permanently_closed": false}]}]}
```
- `visited + missed + invalid + pending = outlets`, per beat and in total; the top-level counts are the sums of the beats.
- Order: beats by `owner_code`, then `beat_code`; outlets by `plan_seq`, then `outlet_code`.
- Coordinates come from `OUTLET_MASTER.latitude` and `longitude`. If an outlet has none they stay `null` and the outlet is counted in `without_location`; nothing is invented. In the data all 1,000 outlets have coordinates.
- `permanently_closed` is returned as a flag, the outlet is not hidden.
- `owner_role` is an addition to the keys asked for.

**Cost.** About 5 small reads for scope and the person, and one read of the plan lines joined to `HIERARCHY_MASTER`, `OUTLET_MASTER` and `BEAT_MASTER`. For the Head of GT on 10 Dec: 8 beats and 215 outlets (the 8 DSRs' lines), not 1,000 outlets, because only the people working that day have plan lines.

**Open items (not confirmed by the manager)**
1. `pending` for `Open` and `Awaiting approval` was decided by Ashish. After the 19:00 close the job turns them into `Missed` (`Not visited`), so the map changes after the job.
2. Visits with no plan line (264 in the data) are not on the map.
3. On 10 Dec no outlet is `invalid` for DS001; `invalid` is covered in the tests by the engine rule and by `V_VISIT_QUALITY`.
