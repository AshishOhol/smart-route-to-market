# Smart RTM POC: data model

Three views of the same data: what the business talks about (section 1), what is in the database (section 2) and how it links (section 3).
Sources read: `sql/02_app_tables.sql`, `sql/03_views.sql`, `sql/04_kpi_views.sql`, `CONTRACT.md`, `loader/build_duckdb.py`, the `data/*.csv` files (headers and a read-only data check; the database file was not opened), `ai/ask.py` lines 12-43 and 204-221, `ai/intents_more.py` lines 213 and 242-247, `core/auth.py`, `engine/accounts.py`, `tests/test_views.py` lines 51-61.

Evidence labels used on every link:

- **JOIN IN VIEW (file:line)**: a view in `sql/` joins the two tables on these columns.
- **VERIFIED BY DATA**: no join in any view, but in the CSVs every child value exists in the parent (0 orphans).
- **BY NAME ONLY**: the column name suggests the link; nothing joins it and no data check was run.

Mapped to the two-tag rule: **JOIN IN VIEW** and **VERIFIED BY DATA** count as **VERIFIED**. **BY NAME ONLY** and every **PROPOSED** type tag count as **UNKNOWN**: nothing in the code or docs decides them.
Revised on the ashish-docs branch: the AI view count was corrected (section 0 and 2.4), and sections 2.6 (foreign keys declared), 2.7 (joins that exist only inside views) and 2.8 (the hierarchy) were added.

---

## 0. Checks of what was reported

| Report | Result |
|---|---|
| No foreign keys declared anywhere | **Correct.** No `FOREIGN KEY` or `REFERENCES` in `sql/` or `loader/`. |
| CORE tables have no constraints | **Correct by code.** `loader/build_duckdb.py:69` makes each table with `CREATE TABLE ... AS SELECT * FROM read_csv(...)`, which declares no key. (The `.duckdb` file itself was not opened.) |
| The 10 APP tables have primary keys | **Correct.** All 10 in `sql/02_app_tables.sql` have `PRIMARY KEY`; 4 also have a `UNIQUE` (DAILY_CHECKLIST, PLAN_APPROVAL_LOG, ESCALATION_LOG, AI_SUMMARY). |
| The AI may read 18 views | **Out of date: the code now allows 17 of the 19 views.** `ai/ask.py:12-14` lists 17. `V_KPI_OUTLETS` was taken off the SQL writer; the comment at `ai/ask.py:14` says the `outlet_counts` intent reads it (`ai/intents_more.py:213`). `V_KPI_ESCALATIONS` is deliberately not allowed (CONTRACT.md line 608: it carries names of people outside the team). CONTRACT.md line 608 still says 18 including V_KPI_OUTLETS. 6 views are in `03_views.sql`, 13 in `04_kpi_views.sql`. |
| V_SCOPE is a recursive view over HIERARCHY_MASTER | **Correct.** `sql/03_views.sql:6-21`, `WITH RECURSIVE tree`, joined on `reports_to`. |

Two documentation notes, not data problems:
`CONTRACT.md` line 272 still says the AI may use only 3 KPI views (superseded by the A12 addendum at line 608, which says 18).
`CLAUDE.md` mentions `docs/features_and_data_dictionary.md` and `docs/app_generated_data.md`; neither file exists in `docs/`, so column meanings below come from the CSV headers and the SQL only.

---

## 1. Conceptual business model

What the business talks about. No keys.

| Business entity | What it is | Business fields |
|---|---|---|
| **Person** | One of the 23 people: Head of GT, Cluster Heads, RSMs, ASMs, TSEs, DSRs | name, role, who they report to, cluster / RSM / ASM / TSE above them, distributor (DSRs), area, email, phone, join date, status |
| **Login** | A person's way into the app | login name, password (hashed), role, home page |
| **Distributor** | One of 4 distributors serving the area | name, TSE, area, onboard date, active |
| **Beat** | A route covered by one DSR on one weekday (40 beats) | name, locality, area, DSR, TSE, distributor, weekday, centre point, planned outlet count |
| **Outlet** | A shop (1,000) | name, type, class (A, B, C), beat, DSR, TSE, ASM, RSM, cluster, distributor, route order, location, address, pincode, monthly potential, status, closed or not, onboard date |
| **Outlet census** | The wider list of shops in the area (1,400), some matched to our outlets | area, nearest beat, type, estimated potential, location, matched outlet |
| **Product (SKU)** | A product we sell (30) | name, brand, category, pack size, MRP, trade price, must-sell flag |
| **Calendar day** | Each day of the data window | day name, weekend, holiday, working day, week, month |
| **Day plan** | One person's plan for one day | date, person, role, beat, outlet counts (total, beat, carried over), status (Pending, Approved, Rejected ...), who must approve, who approved and when |
| **Planned outlet visit** | One outlet in a day plan | date, person, beat, outlet, sequence, source, carried-over-from beat, priority score, status (Open, Visited, Missed, Awaiting approval, Removed), miss reason, joint visit |
| **Visit** | A check-in at an outlet | date, person, outlet, beat, check-in and check-out time, duration, GPS point, distance from outlet, mock-GPS flag, outcome, no-order reason, genuine or not, invalid reason, joint visit |
| **Attendance day** | A person's day (Present, Absent, Leave) | date, status, day start and end, start location, hours worked |
| **Leave** | An approved or applied leave | person, date, type, applied on, approved by, status |
| **Order line** | One product line of an order taken on a visit | order, date, time, outlet, DSR, distributor, product, quantity, price, value |
| **Invoice line** | One product line of an invoice (also invoices raised outside the app) | invoice, date, distributor, outlet, DSR, order, product, ordered and invoiced quantity, price, value, source |
| **Target** | A monthly goal for a person | month, person, role, value, billed outlets, bills |
| **Distributor claim** | A scheme claim by a distributor | month, distributor, DSR, scheme, eligible and claimed value, submitted on, status |
| **Dropped carry-over** | An outlet that was carried over and then dropped | close date, DSR, outlet, reason |
| **Move-day suggestion** | A suggestion to move an outlet to another beat or weekday | outlet, DSR, current and suggested beat and day, reason, status |
| **Setting** | A tunable number (100 m, 3 min, 66%, cap 30 ...) | name, value |
| **Checklist item** | One thing a person must do today | date, person, type, title, outlet, sequence, carried over, due time, status (Open, Done, Flagged, Skipped, Missed), note |
| **Plan decision** | Each approve, edit or reject of a day plan | plan, date, DSR, action, by whom, when, note |
| **Task** | Work assigned to someone below | title, description, from, to, created, due, status, snoozed until, completed, escalated to and when |
| **Notification** | A bell item | person, time, type, title, body, what it refers to, read or not |
| **Message** | A chat message, nudge or reply | thread, type, sender, recipient, text, @mentions, time, acknowledged, emailed |
| **Escalation rule** | When something moves up (R1-R6) | trigger, after how many hours, escalate to, channel, active |
| **Escalation** | One case that moved up | rule, time, what it is about, who it concerns, from, to, step, reason, status, resolved at |
| **Email record** | Each email the app tried to send | time, what triggered it, intended and actual recipient, subject, body, status, error |
| **AI summary** | The cached executive summary | person, date, bullets, numbers used, provider, time |
| **AI question** | One question asked in the AI page | person, time, question, answer, SQL, source, rows, status, error |

---

## 2. Technical model

Tags are **PROPOSED** (Fact / Dimension / Log / Config) unless the SQL decides: views are View because the SQL says `CREATE VIEW`.
Primary key: for APP tables the SQL declares it; for CORE tables "none declared; key by data check" means the CSV was tested and the column(s) shown are unique and never empty (rows = distinct values).

### 2.1 CORE tables (20, loaded from CSV)

| Table | Purpose | Primary key | Links (evidence in section 3) | Tag |
|---|---|---|---|---|
| CALENDAR | One row per day, 122 days | none declared; key by data check: `cal_date` (122 of 122) | referenced by date in views | Dimension |
| HIERARCHY_MASTER | The 23 people and who reports to whom | none declared; key by data check: `persona_code` (23 of 23) | self (`reports_to`, `tse_code`, `asm_code`, `rsm_code`); `distributor_code` | Dimension |
| DISTRIBUTOR_MASTER | 4 distributors | none declared; key by data check: `distributor_code` (4 of 4) | `tse_code` to HIERARCHY_MASTER | Dimension |
| BEAT_MASTER | 40 beats | none declared; key by data check: `beat_code` (40 of 40) | `dsr_code`, `tse_code`, `distributor_code` | Dimension |
| OUTLET_MASTER | 1,000 outlets | none declared; key by data check: `outlet_code` (1,000 of 1,000) | `beat_code`, `dsr_code`, `tse_code`, `distributor_code` | Dimension |
| SKU_MASTER | 30 products | none declared; key by data check: `sku_code` (30 of 30) | none (referenced by sku) | Dimension |
| OUTLET_UNIVERSE | 1,400 census shops | none declared; key by data check: `census_id` (1,400 of 1,400) | `matched_outlet_code` (400 empty), `nearest_beat_code` | Dimension |
| USER_ACCOUNT | Logins (bcrypt) | none declared; key by data check: `persona_code` (23 of 23); `login_name` is also unique | `persona_code`; `scope_code` (see 2.4) | Config |
| CONFIG_THRESHOLD | Settings by name (35 rows in the CSV, more seeded by `02_app_tables.sql`) | none declared; key by data check: `param_name` (35 of 35) | read by name in views, e.g. `'DSR_MIN_COMPLETION_PCT'` | Config |
| LEAVE_LOG | Leave days | none declared; key by data check: `leave_id` (20 of 20) | `persona_code` | Log |
| ATTENDANCE_LOG | Person-day status; `close_day` updates it | none declared; key by data check: `attendance_id` (816 of 816); `(persona_code, att_date)` is also unique | `persona_code`, `att_date` | Fact |
| PLAN_HEADER | One plan per person per day; status changes on approve or reject | none declared; key by data check: `plan_header_id` (807 of 807); `(persona_code, plan_date)` is also unique | `persona_code`, `beat_code` | Fact |
| JOURNEY_PLAN | Planned outlets of a plan | none declared; key by data check: `plan_id` (17,289 of 17,289) | `plan_header_id`, `persona_code`, `beat_code`, `outlet_code`, `visit_id` | Fact |
| VISIT_LOG | Visits with geotag and genuine flag | none declared; key by data check: `visit_id` (14,071 of 14,071) | `plan_id`, `persona_code`, `outlet_code`, `beat_code` | Fact |
| ORDER_LINE | Order lines | none declared; key by data check: `order_line_id` (29,893 of 29,893). `order_id` is NOT unique (7,890 orders, so an order is many lines) | `visit_id`, `outlet_code`, `dsr_code`, `distributor_code`, `sku_code` | Fact |
| INVOICE_LINE | Invoice lines | none declared; key by data check: `invoice_line_id` (30,426 of 30,426). `invoice_id` is NOT unique (8,043 invoices) | `order_id` (686 empty: all of them `source = Outside app`), `outlet_code`, `dsr_code`, `distributor_code`, `sku_code` | Fact |
| TARGETS | Monthly goals: 32 DSR rows and 16 TSE rows, 4 months | none declared; key by data check: `(target_month, persona_code)` (48 of 48) | `persona_code`, `target_month` | **Open call** (Config or Fact) |
| DISTRIBUTOR_CLAIM | Scheme claims | none declared; key by data check: `claim_id` (24 of 24) | `distributor_code`, `dsr_code` | Fact |
| CARRY_DROPPED | Dropped carry-overs | none declared; key by data check: `(close_date, dsr_code, outlet_code)` (2,222 of 2,222) | `dsr_code`, `outlet_code` | Log |
| MOVE_DAY_SUGGESTION | Beat or day move suggestions | none declared; key by data check: `suggestion_id` (6 of 6) | `outlet_code`, `dsr_code` | Log |

Not read by any view: DISTRIBUTOR_MASTER, SKU_MASTER, OUTLET_UNIVERSE, USER_ACCOUNT, DISTRIBUTOR_CLAIM, CARRY_DROPPED, MOVE_DAY_SUGGESTION (searched `sql/03_views.sql` and `sql/04_kpi_views.sql`).

### 2.2 APP tables (10, created by `sql/02_app_tables.sql`)

| Table | Purpose | Primary key (declared) | Links (evidence in section 3) | Tag |
|---|---|---|---|---|
| DAILY_CHECKLIST | Checklist items, built at 07:30, ticked live | `checklist_id`; also `UNIQUE (checklist_date, persona_code, item_type, ref_id)` | `persona_code`; `ref_id` depends on `item_type` | **Open call** (Fact or Log) |
| PLAN_APPROVAL_LOG | Approve / edit / reject history | `approval_id`; also `UNIQUE (plan_header_id, action, acted_by, acted_at)` | `plan_header_id`, `dsr_code`, `acted_by` | Log |
| TASKS | Assigned tasks | `task_id` | `assigned_by`, `assigned_to`, `escalated_to` | **Open call** (Fact or Log) |
| NOTIFICATIONS | Bell items | `notification_id` | `persona_code`; `ref_type` + `ref_id` | Log |
| MESSAGES | Chat, nudges, replies | `message_id` | `sender`, `recipient`, `thread_id`, `email_id` | Log |
| ESCALATION_RULE | R1-R6 seed rows | `rule_code` | none | Config |
| ESCALATION_LOG | Escalations; status and `resolved_at` are updated | `escalation_id`; also `UNIQUE (rule_code, subject_type, subject_id, step)` | `rule_code`, `subject_persona`, `from_persona`, `to_persona`, `email_id`; `subject_type` + `subject_id` | **Open call** (Log or Fact) |
| EMAIL_LOG | Every email attempt | `email_id` | `intended_to_persona`; trigger_type + trigger_ref | Log |
| AI_SUMMARY | Cached executive summary | `summary_id`; also `UNIQUE (persona_code, summary_date)` | `persona_code` | Log |
| CHAT_LOG | AI questions asked | `chat_id` | `persona_code` | Log |

Note: the SQL file says that on Snowflake `PRIMARY KEY` and `UNIQUE` are informational only (not enforced), so engine code inserts with `WHERE NOT EXISTS`.

### 2.2b Action tables (2, created by `sql/05_action_tables.sql`, added 15 Dec 2026)
| Table | Grain | Columns | Key |
|---|---|---|---|
| ACTION_ITEM | one row per saved action | action_id, action_date, rule_code, entity_code, title, owner_code, kpi, status, assigned_by, assigned_to, due_at, task_id, created_at, updated_at, completed_at | PRIMARY KEY action_id; UNIQUE (action_date, rule_code, entity_code) |
| ACTION_EVENT | one row per comment or event on an action or a task | event_id, ref_type, ref_id, event_type, actor, body, related_ref, created_at | PRIMARY KEY event_id; UNIQUE (ref_type, ref_id, event_type, actor, created_at) |

Both are empty until the save functions exist. `action_id` is the id `engine/actions.py: top_actions` returns. No column has a default clock: times come from the demo clock (`engine/clock.py: now()`). The ER image `docs/images/data_model_er_app.png` is **stale** for these two tables (not redrawn). `python -m loader.reset_actions` empties them (see README section 9).

### 2.3 Views (19, tag View decided by the SQL)

| View | Defined at | One row per | Reads from |
|---|---|---|---|
| V_SCOPE | `03_views.sql:6` | viewer and each person in their team (self included) | HIERARCHY_MASTER (recursive) |
| V_DSR_DAY | `03_views.sql:24` | DSR per day | PLAN_HEADER, ATTENDANCE_LOG, JOURNEY_PLAN, VISIT_LOG, HIERARCHY_MASTER, CONFIG_THRESHOLD |
| V_TSE_DAY | `03_views.sql:91` | TSE per day | same tables, TSE rows |
| V_TEAM_CHECKLIST | `03_views.sql:139` | person per day | DAILY_CHECKLIST, HIERARCHY_MASTER |
| V_SALES_MTD | `03_views.sql:155` | DSR per month | ORDER_LINE, INVOICE_LINE, CALENDAR, TARGETS |
| V_VISIT_QUALITY | `03_views.sql:189` | person per day | VISIT_LOG |
| V_KPI_SUMMARY | `04_kpi_views.sql:12` | person (their whole team), month to date | V_DSR_DAY, V_TSE_DAY, V_SCOPE, HIERARCHY_MASTER, CONFIG_THRESHOLD |
| V_KPI_DAILY | `04_kpi_views.sql:196` | person per day | V_DSR_DAY, V_SCOPE, CONFIG_THRESHOLD |
| V_KPI_BY_REPORT | `04_kpi_views.sql:234` | person (for ranking direct reports) | V_KPI_SUMMARY |
| V_KPI_SALES | `04_kpi_views.sql:244` | person per month | V_SALES_MTD, V_SCOPE, HIERARCHY_MASTER |
| V_KPI_QUALITY | `04_kpi_views.sql:278` | person, this month | V_VISIT_QUALITY, V_SCOPE, HIERARCHY_MASTER |
| V_KPI_OPEN | `04_kpi_views.sql:318` | person (their team), now | ESCALATION_LOG, PLAN_HEADER, TASKS, DAILY_CHECKLIST, V_SCOPE |
| V_KPI_ATTENDANCE | `04_kpi_views.sql:355` | DSR or TSE per date | ATTENDANCE_LOG, LEAVE_LOG, HIERARCHY_MASTER |
| V_KPI_ATTENDANCE_MTD | `04_kpi_views.sql:383` | DSR or TSE, this month | V_KPI_ATTENDANCE |
| V_KPI_ESCALATIONS | `04_kpi_views.sql:425` | escalation | ESCALATION_LOG, HIERARCHY_MASTER (not allowed for the AI) |
| V_KPI_ESCALATION_COUNTS | `04_kpi_views.sql:444` | person as holder of escalations | V_KPI_ESCALATIONS |
| V_KPI_TODAY | `04_kpi_views.sql:471` | person (their team), today | V_DSR_DAY, V_TSE_DAY, V_SCOPE |
| V_KPI_AREA | `04_kpi_views.sql:534` | beat | BEAT_MASTER, HIERARCHY_MASTER |
| V_KPI_OUTLETS | `04_kpi_views.sql:554` | DSR, beat, type and class | OUTLET_MASTER, HIERARCHY_MASTER |

### 2.4 How the logged-in person becomes `viewer_code`, and the scope rule

1. `engine/accounts.py:13` finds the account by `login_name` in USER_ACCOUNT and checks the bcrypt hash; it returns the `persona_code` stored on that row.
2. `core/auth.py:42-48` keeps that `persona_code` in the session user, and `require_login` copies it to `st.session_state["persona_code"]` (`core/auth.py:83`).
3. Every page and engine function passes that code as `viewer_code`. `engine/accounts.py:29-37` reads `V_SCOPE ... WHERE viewer_code = ?`; the KPI functions join `V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?` (the pattern documented at `04_kpi_views.sql:3`).
4. **`USER_ACCOUNT.scope_code` is not read by anything in the app.** The only place it appears in code is the generator (`generator/masters.py:162`), and in the CSV it equals `persona_code` on all 23 rows. The scope really comes from `HIERARCHY_MASTER.reports_to` through V_SCOPE.

**Scope rule:** `V_SCOPE(viewer_code, persona_code, ...)` has one row for every person at or below the viewer, including the viewer (`is_self`). A view row belongs to the viewer if its `persona_code` is one of those people.

**The 17 views the AI's SQL writer may read** (`ai/ask.py:12-14`): V_DSR_DAY, V_TSE_DAY, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_OPEN, V_KPI_AREA, V_KPI_QUALITY, V_KPI_SALES, V_KPI_TODAY, V_KPI_DAILY, V_KPI_ATTENDANCE, V_KPI_ATTENDANCE_MTD, V_KPI_ESCALATION_COUNTS, V_SCOPE. Not allowed: V_KPI_ESCALATIONS, V_KPI_OUTLETS (read only by the `outlet_counts` intent with its own V_SCOPE join, `ai/intents_more.py:213`), and every table (CORE and APP).

**How the AI is held to the scope** (`ai/ask.py:204-221`): each allowed view named in the generated SQL is replaced by a CTE of the same name, `SELECT x.* FROM APP.<view> x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?`, with the viewer passed as a parameter; V_SCOPE itself is replaced by `SELECT * FROM APP.V_SCOPE WHERE viewer_code = ?`. A query that names no view is rejected, and the row limit is 200 (`ai/ask.py:15`).

### 2.5 Open calls

| Table | The question | Leaning |
|---|---|---|
| TARGETS | A monthly goal per person: Config (set by management, rarely changes) or Fact (a measured plan number)? Only DSR rows are used by a view (`03_views.sql:186`); the 16 TSE rows are not read by any view. | Config |
| DAILY_CHECKLIST | One row per item per day, with `status` changed in place (Open to Done / Missed). A Log (history) or a Fact (current state)? | Fact (state) |
| TASKS | Rows are updated (status, snooze, escalation). Log or Fact? | Fact (state) |
| ESCALATION_LOG | Named a log, but `status` and `resolved_at` are updated in place (`04_kpi_views.sql:423` says so). Log or Fact? | Log in name, Fact in behaviour |

### 2.6 Foreign keys declared in the SQL

**None.** There is no `FOREIGN KEY` or `REFERENCES` in `sql/` or `loader/` (VERIFIED: grep). The CORE tables are made with `CREATE TABLE CORE.<table> AS <read_csv>` and have no keys at all (VERIFIED `loader/build_duckdb.py:69`). The APP tables declare only primary keys and UNIQUE constraints (VERIFIED `sql/02_app_tables.sql:11-145`). Every link in this document is therefore a join in a view (2.7), a data check (section 4) or a name match. None of them is enforced by the database.

### 2.7 Joins that exist only inside views

These are the only places where the SQL itself joins two tables. Engine code also joins tables in its own queries; that is not listed here. All lines are VERIFIED at the line given.

| View | Join | Line |
|---|---|---|
| V_SCOPE | HIERARCHY_MASTER child `reports_to` = parent `persona_code` (recursive) | `03_views.sql:12` |
| V_SCOPE | tree `persona_code` = HIERARCHY_MASTER `persona_code` | `03_views.sql:21` |
| V_DSR_DAY | day spine = PLAN_HEADER (`persona_code`, `plan_date`) UNION ATTENDANCE_LOG (`persona_code`, `att_date`), role DSR | `03_views.sql:25-29` |
| V_DSR_DAY | spine to HIERARCHY_MASTER on `persona_code` | `03_views.sql:62` |
| V_DSR_DAY | spine to PLAN_HEADER on `persona_code` + `plan_date` + role DSR | `03_views.sql:63` |
| V_DSR_DAY | spine to ATTENDANCE_LOG on `persona_code` + `att_date = plan_date` | `03_views.sql:64` |
| V_DSR_DAY | spine to JOURNEY_PLAN counts on `persona_code` + `plan_date` (**not** on `plan_header_id`) | `03_views.sql:30-35, 65` |
| V_DSR_DAY | spine to VISIT_LOG counts on `persona_code` + `visit_date = plan_date` (**not** on `plan_id`) | `03_views.sql:36-45, 66` |
| V_TSE_DAY | the same five joins for role TSE | `03_views.sql:92-124` |
| V_TEAM_CHECKLIST | DAILY_CHECKLIST to HIERARCHY_MASTER on `persona_code` | `03_views.sql:151` |
| V_SALES_MTD | ORDER_LINE `order_date` = CALENDAR `cal_date` | `03_views.sql:159` |
| V_SALES_MTD | INVOICE_LINE `invoice_date` = CALENDAR `cal_date` | `03_views.sql:169` |
| V_SALES_MTD | TARGETS `persona_code` + `target_month` = order and invoice totals by `dsr_code` + `month_start` | `03_views.sql:183-185` |
| V_KPI_SUMMARY | V_DSR_DAY and V_TSE_DAY to the month window | `04_kpi_views.sql:29, 134` |
| V_KPI_SUMMARY | V_SCOPE to per-DSR and per-TSE totals on `persona_code` (team roll-up) | `04_kpi_views.sql:63-64, 143-144` |
| V_KPI_SUMMARY | HIERARCHY_MASTER parent to child on `reports_to` (score roll-up, five levels) | `04_kpi_views.sql:82, 91, 100, 109, 118` |
| V_KPI_SUMMARY | HIERARCHY_MASTER to the roll-ups on `viewer_code = persona_code` | `04_kpi_views.sql:170-172` |
| V_KPI_DAILY | V_SCOPE to V_DSR_DAY on `persona_code` | `04_kpi_views.sql:214-215` |
| V_KPI_SALES | V_SCOPE to V_SALES_MTD on `persona_code`; HIERARCHY_MASTER on `viewer_code` | `04_kpi_views.sql:259-260, 274` |
| V_KPI_QUALITY | V_VISIT_QUALITY to the window; V_SCOPE to the per-DSR totals; HIERARCHY_MASTER to the roll-up | `04_kpi_views.sql:290-291, 300-301, 313-315` |
| V_KPI_OPEN | ESCALATION_LOG `subject_persona`, PLAN_HEADER `persona_code`, TASKS `assigned_to`, DAILY_CHECKLIST `persona_code` (today) to V_SCOPE `persona_code`; HIERARCHY_MASTER to V_SCOPE `viewer_code` | `04_kpi_views.sql:324-350` |
| V_KPI_ATTENDANCE | ATTENDANCE_LOG to HIERARCHY_MASTER on `persona_code` | `04_kpi_views.sql:377` |
| V_KPI_ATTENDANCE | ATTENDANCE_LOG to LEAVE_LOG (one row per person and date) on `persona_code` + `leave_date = att_date`, only when status is Leave | `04_kpi_views.sql:364-368, 380` |
| V_KPI_ATTENDANCE_MTD | V_KPI_ATTENDANCE to the window; HIERARCHY_MASTER to the totals | `04_kpi_views.sql:401-402, 417-419` |
| V_KPI_ESCALATIONS | ESCALATION_LOG to HIERARCHY_MASTER three times: `subject_persona`, `from_persona`, `to_persona` | `04_kpi_views.sql:438-440` |
| V_KPI_ESCALATION_COUNTS | HIERARCHY_MASTER to counts by `to_persona` and by `from_persona` | `04_kpi_views.sql:467-468` |
| V_KPI_TODAY | V_SCOPE to V_DSR_DAY and V_TSE_DAY on `persona_code` + today | `04_kpi_views.sql:492, 505` |
| V_KPI_AREA | BEAT_MASTER `dsr_code` and `tse_code` to HIERARCHY_MASTER | `04_kpi_views.sql:550-551` |
| V_KPI_OUTLETS | OUTLET_MASTER `dsr_code` to HIERARCHY_MASTER | `04_kpi_views.sql:562` |
| (all) | CONFIG_THRESHOLD is read by `param_name` string (e.g. `DEMO_NOW`), never joined on a key | e.g. `04_kpi_views.sql:18` |

**Links no view uses** (VERIFIED by reading both view files): JOURNEY_PLAN to PLAN_HEADER on `plan_header_id`, VISIT_LOG to JOURNEY_PLAN on `plan_id` / `visit_id`, ORDER_LINE to VISIT_LOG on `visit_id`, INVOICE_LINE to ORDER_LINE on `order_id`, anything to SKU_MASTER, DISTRIBUTOR_MASTER, OUTLET_UNIVERSE, USER_ACCOUNT, DISTRIBUTOR_CLAIM, CARRY_DROPPED or MOVE_DAY_SUGGESTION, and PLAN_APPROVAL_LOG, NOTIFICATIONS, MESSAGES, EMAIL_LOG, AI_SUMMARY, CHAT_LOG, ESCALATION_RULE. The views match plans and visits to a day by person and date, not by id.

### 2.8 The hierarchy: reports_to, role and V_SCOPE

| Item | Fact | Evidence |
|---|---|---|
| Roles | `HIERARCHY_MASTER.role` takes one of six values: GT 1, CH 2, RSM 4, ASM 4, TSE 4, DSR 8 (23 people) | VERIFIED (data/hierarchy_master.csv, read-only count) |
| Reporting line | `reports_to` = the persona code of the manager; empty only for GT001 | VERIFIED (data/hierarchy_master.csv) |
| Shape | GT001 has CH001 and CH002. Each CH has 2 RSMs. Each RSM has exactly 1 ASM (AS00n under RS00n). Each ASM has 1 TSE (TS00n). Each TSE has 2 DSRs (TS001: DS001, DS002; TS002: DS003, DS004; TS003: DS005, DS006; TS004: DS007, DS008) | VERIFIED (data/hierarchy_master.csv) |
| Shortcut columns | `cluster_code` (CL001 or CL002, on every row), `rsm_code`, `asm_code`, `tse_code` repeat the chain above a person. A person's own role column holds their own code (for example TS001 has `tse_code` = TS001). `distributor_code` is filled for DSRs only | VERIFIED (data/hierarchy_master.csv) |
| Which column the views use | Only `reports_to` drives scope and roll-ups. V_DSR_DAY copies `tse_code` and `asm_code` out, and V_TSE_DAY copies `asm_code` out, but neither joins on them. `cluster_code` is read only by an AI intent | VERIFIED (03_views.sql:12, 49-50, 114; 04_kpi_views.sql:82-118; ai/intents_more.py:242-247) |
| V_SCOPE | One row per (viewer, person at or below the viewer), self included (`is_self`), with name, role and reports_to. Sizes: GT001 23, CH 11 each, RSM 5, ASM 4, TSE 3, DSR 1; 101 rows in all | VERIFIED (03_views.sql:6-21; tests/test_views.py:51-61) |
| Role in the app | The logged-in role decides the pages (`core/auth.py:11-20`) and the Dashboard section (`pages/8_Dashboard.py:542-543`). The data a page shows is decided only by V_SCOPE on the viewer's `persona_code` | VERIFIED |
| Score roll-up | A DSR's score is their own; every other role's score is the average of the scores of the people with `reports_to` = them | VERIFIED (04_kpi_views.sql:68-122) |

---

## 3. ER diagrams

Parent on the left of `||--o{`: one parent to many children. A single quoted label names the column and the evidence.
The CSV data check found **0 orphans in every link tested** (list in section 4). CONFIG_THRESHOLD has no drawn link: views read it by `param_name` string.

### 3.1 Core business tables

```mermaid
erDiagram
    HIERARCHY_MASTER ||--o{ HIERARCHY_MASTER : "reports_to - JOIN IN VIEW (03_views.sql:12)"
    HIERARCHY_MASTER ||--o{ BEAT_MASTER : "dsr_code, tse_code - JOIN IN VIEW (04_kpi_views.sql:550-551)"
    HIERARCHY_MASTER ||--o{ OUTLET_MASTER : "dsr_code - JOIN IN VIEW (04_kpi_views.sql:562)"
    HIERARCHY_MASTER ||--o{ ATTENDANCE_LOG : "persona_code - JOIN IN VIEW (04_kpi_views.sql:377)"
    HIERARCHY_MASTER ||--o{ PLAN_HEADER : "persona_code - JOIN IN VIEW (03_views.sql:62)"
    HIERARCHY_MASTER ||--o{ JOURNEY_PLAN : "persona_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ VISIT_LOG : "persona_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ ORDER_LINE : "dsr_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ INVOICE_LINE : "dsr_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ LEAVE_LOG : "persona_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ TARGETS : "persona_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ DISTRIBUTOR_CLAIM : "dsr_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ CARRY_DROPPED : "dsr_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ MOVE_DAY_SUGGESTION : "dsr_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--|| USER_ACCOUNT : "persona_code - VERIFIED BY DATA"
    HIERARCHY_MASTER ||--o{ DISTRIBUTOR_MASTER : "tse_code - VERIFIED BY DATA"
    DISTRIBUTOR_MASTER ||--o{ BEAT_MASTER : "distributor_code - VERIFIED BY DATA"
    DISTRIBUTOR_MASTER ||--o{ OUTLET_MASTER : "distributor_code - VERIFIED BY DATA"
    DISTRIBUTOR_MASTER ||--o{ ORDER_LINE : "distributor_code - VERIFIED BY DATA"
    DISTRIBUTOR_MASTER ||--o{ INVOICE_LINE : "distributor_code - VERIFIED BY DATA"
    DISTRIBUTOR_MASTER ||--o{ DISTRIBUTOR_CLAIM : "distributor_code - VERIFIED BY DATA"
    BEAT_MASTER ||--o{ OUTLET_MASTER : "beat_code - VERIFIED BY DATA"
    BEAT_MASTER ||--o{ PLAN_HEADER : "beat_code - VERIFIED BY DATA"
    BEAT_MASTER ||--o{ JOURNEY_PLAN : "beat_code - VERIFIED BY DATA"
    BEAT_MASTER ||--o{ VISIT_LOG : "beat_code - VERIFIED BY DATA"
    BEAT_MASTER ||--o{ OUTLET_UNIVERSE : "nearest_beat_code - VERIFIED BY DATA"
    OUTLET_UNIVERSE |o--o| OUTLET_MASTER : "matched_outlet_code (400 empty) - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ JOURNEY_PLAN : "outlet_code - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ VISIT_LOG : "outlet_code - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ ORDER_LINE : "outlet_code - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ INVOICE_LINE : "outlet_code - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ CARRY_DROPPED : "outlet_code - VERIFIED BY DATA"
    OUTLET_MASTER ||--o{ MOVE_DAY_SUGGESTION : "outlet_code - VERIFIED BY DATA"
    PLAN_HEADER ||--o{ JOURNEY_PLAN : "plan_header_id - VERIFIED BY DATA"
    JOURNEY_PLAN |o--o| VISIT_LOG : "plan_id and visit_id (264 visits have no plan_id) - VERIFIED BY DATA"
    VISIT_LOG ||--o{ ORDER_LINE : "visit_id - VERIFIED BY DATA"
    ORDER_LINE ||--o{ INVOICE_LINE : "order_id, a group of lines, not a row (686 invoice lines have none) - VERIFIED BY DATA"
    SKU_MASTER ||--o{ ORDER_LINE : "sku_code - VERIFIED BY DATA"
    SKU_MASTER ||--o{ INVOICE_LINE : "sku_code - VERIFIED BY DATA"
    CALENDAR ||--o{ ORDER_LINE : "order_date = cal_date - JOIN IN VIEW (03_views.sql:159)"
    CALENDAR ||--o{ INVOICE_LINE : "invoice_date = cal_date - JOIN IN VIEW (03_views.sql:169)"
    CALENDAR ||--o{ TARGETS : "target_month = month_start - JOIN IN VIEW (03_views.sql:184-185)"
    CALENDAR ||--o{ ATTENDANCE_LOG : "att_date - VERIFIED BY DATA"
    CALENDAR ||--o{ VISIT_LOG : "visit_date - VERIFIED BY DATA"
    ATTENDANCE_LOG |o--o| LEAVE_LOG : "persona_code + date - JOIN IN VIEW (04_kpi_views.sql:380)"

    HIERARCHY_MASTER {
        string persona_code
        string role
        string reports_to
    }
    BEAT_MASTER {
        string beat_code
        string dsr_code
        string tse_code
    }
    OUTLET_MASTER {
        string outlet_code
        string beat_code
        string dsr_code
    }
    PLAN_HEADER {
        string plan_header_id
        date plan_date
        string persona_code
    }
    JOURNEY_PLAN {
        string plan_id
        string plan_header_id
        string visit_id
    }
    VISIT_LOG {
        string visit_id
        string plan_id
        string outlet_code
    }
    ORDER_LINE {
        string order_line_id
        string order_id
        string visit_id
    }
    INVOICE_LINE {
        string invoice_line_id
        string invoice_id
        string order_id
    }
```

### 3.2 App and workflow tables

Every link from an APP table is **BY NAME ONLY** unless a view joins it: the data check covered the CSVs, not the APP tables. The `ref_id` / `subject_id` / `trigger_ref` columns point at different tables depending on a type column, so they are not drawn.

```mermaid
erDiagram
    HIERARCHY_MASTER ||--o{ DAILY_CHECKLIST : "persona_code - JOIN IN VIEW (03_views.sql:151)"
    HIERARCHY_MASTER ||--o{ ESCALATION_LOG : "subject_persona, from_persona, to_persona - JOIN IN VIEW (04_kpi_views.sql:438-440)"
    HIERARCHY_MASTER ||--o{ TASKS : "assigned_to - JOIN IN VIEW via V_SCOPE (04_kpi_views.sql:331,349)"
    HIERARCHY_MASTER ||--o{ TASKS : "assigned_by, escalated_to - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ NOTIFICATIONS : "persona_code - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ MESSAGES : "sender, recipient - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ AI_SUMMARY : "persona_code - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ CHAT_LOG : "persona_code - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ EMAIL_LOG : "intended_to_persona - BY NAME ONLY"
    HIERARCHY_MASTER ||--o{ PLAN_APPROVAL_LOG : "dsr_code, acted_by - BY NAME ONLY"
    PLAN_HEADER ||--o{ PLAN_APPROVAL_LOG : "plan_header_id - BY NAME ONLY"
    ESCALATION_RULE ||--o{ ESCALATION_LOG : "rule_code - BY NAME ONLY"
    EMAIL_LOG ||--o{ MESSAGES : "email_id - BY NAME ONLY"
    EMAIL_LOG ||--o{ ESCALATION_LOG : "email_id - BY NAME ONLY"

    DAILY_CHECKLIST {
        string checklist_id PK
        date checklist_date
        string persona_code
        string item_type
        string ref_id
    }
    PLAN_APPROVAL_LOG {
        string approval_id PK
        string plan_header_id
        string action
    }
    TASKS {
        string task_id PK
        string assigned_by
        string assigned_to
        string status
    }
    NOTIFICATIONS {
        string notification_id PK
        string persona_code
        string ref_type
        string ref_id
    }
    MESSAGES {
        string message_id PK
        string thread_id
        string sender
        string recipient
        string email_id
    }
    ESCALATION_RULE {
        string rule_code PK
        string trigger_event
    }
    ESCALATION_LOG {
        string escalation_id PK
        string rule_code
        string subject_persona
        string to_persona
        string status
    }
    EMAIL_LOG {
        string email_id PK
        string trigger_type
        string status
    }
    AI_SUMMARY {
        string summary_id PK
        string persona_code
        date summary_date
    }
    CHAT_LOG {
        string chat_id PK
        string persona_code
        string status
    }
```

### 3.3 KPI views (what reads what)

Here an arrow is "is built from"; each label gives the line where the view reads the other one. All views also use V_SCOPE for the viewer filter, and the base tables are listed in section 2.3.

```mermaid
erDiagram
    V_DSR_DAY ||--o{ V_KPI_SUMMARY : "JOIN IN VIEW (04_kpi_views.sql:28)"
    V_TSE_DAY ||--o{ V_KPI_SUMMARY : "JOIN IN VIEW (04_kpi_views.sql:133)"
    V_KPI_SUMMARY ||--o{ V_KPI_BY_REPORT : "JOIN IN VIEW (04_kpi_views.sql:240)"
    V_DSR_DAY ||--o{ V_KPI_DAILY : "JOIN IN VIEW (04_kpi_views.sql:215)"
    V_DSR_DAY ||--o{ V_KPI_TODAY : "JOIN IN VIEW (04_kpi_views.sql:492)"
    V_TSE_DAY ||--o{ V_KPI_TODAY : "JOIN IN VIEW (04_kpi_views.sql:505)"
    V_SALES_MTD ||--o{ V_KPI_SALES : "JOIN IN VIEW (04_kpi_views.sql:260)"
    V_VISIT_QUALITY ||--o{ V_KPI_QUALITY : "JOIN IN VIEW (04_kpi_views.sql:290)"
    V_KPI_ATTENDANCE ||--o{ V_KPI_ATTENDANCE_MTD : "JOIN IN VIEW (04_kpi_views.sql:401)"
    V_KPI_ESCALATIONS ||--o{ V_KPI_ESCALATION_COUNTS : "JOIN IN VIEW (04_kpi_views.sql:451,456)"
    V_SCOPE ||--o{ V_KPI_OPEN : "JOIN IN VIEW (04_kpi_views.sql:346)"
```

V_TEAM_CHECKLIST, V_KPI_AREA and V_KPI_OUTLETS read tables only, no other view.

---

## 4. Data check (CSV files, read-only)

Every key column listed in 2.1 is unique and has no empty values (rows = distinct). Orphan counts of the links tested (child values that do not exist in the parent):

| Link | Non-empty child values | Empty | Orphans |
|---|---:|---:|---:|
| journey_plan.plan_header_id -> plan_header | 17,289 | 0 | 0 |
| visit.plan_id -> journey_plan.plan_id | 13,807 | 264 | 0 |
| journey_plan.visit_id -> visit.visit_id | 13,807 | 3,482 | 0 |
| order_line.visit_id -> visit | 29,893 | 0 | 0 |
| invoice_line.order_id -> order_line.order_id | 29,740 | 686 | 0 |
| outlet_code (order_line, invoice_line, visit, journey_plan, carry_dropped, move_day_suggestion) -> outlet_master | all | 0 | 0 in each |
| beat_code (outlet_master, journey_plan, visit, plan_header) -> beat_master | all | 0 | 0 in each |
| sku_code (order_line, invoice_line) -> sku_master | all | 0 | 0 in each |
| distributor_code (order_line, invoice_line, outlet_master, beat_master, claim, hierarchy_master) -> distributor_master | all non-empty | hierarchy_master: 15 (not a DSR) | 0 in each |
| persona / dsr / tse codes (order_line, invoice_line, visit, journey_plan, plan_header, attendance, leave, targets, user_account, beat_master, outlet_master, distributor_master, claim, carry_dropped, move_day_suggestion) -> hierarchy_master | all non-empty | 0 | 0 in each |
| user_account.scope_code -> hierarchy_master | 23 | 0 | 0 (and equals persona_code on every row) |
| hierarchy_master reports_to / tse_code / asm_code / rsm_code -> hierarchy_master | 22 / 12 / 16 / 20 | 1 / 11 / 7 / 3 | 0 |
| outlet_universe.matched_outlet_code -> outlet_master | 1,000 | 400 | 0 |
| outlet_universe.nearest_beat_code -> beat_master | 1,400 | 0 | 0 |
| date columns (attendance, visit, order_line, invoice_line) and targets.target_month -> calendar | all | 0 | 0 |

Two readings that matter for modelling:

- `order_id` and `invoice_id` repeat across lines, so there is no order table and no invoice table: an order or an invoice exists only as a repeated id on its lines. The link `invoice_line.order_id -> order_line.order_id` is a group-to-group link.
- `journey_plan.visit_id` and `visit.plan_id` point at each other. All 686 invoice lines with no `order_id` have `source = Outside app`.

---

## 5. Limits

No key is declared in CORE, so every key above is "unique in today's CSV", not a rule the database enforces; a rebuild with different data could break it silently, and on Snowflake even the APP keys are informational only. Snowflake was not tested for this document (nothing here was run against it). The Fact / Dimension / Log / Config tags are proposals for discussion, not decisions, and the four open calls in 2.5 are still open. The APP tables were not checked against data (the database file was not opened), so every APP link is BY NAME ONLY.

---

## 6. UNKNOWN

1. What the 264 visits with no `plan_id` are (unplanned visits? not stated in the files I read).
2. Which table `DAILY_CHECKLIST.ref_id`, `NOTIFICATIONS.ref_id`, `ESCALATION_LOG.subject_id` and `EMAIL_LOG.trigger_ref` point at for each value of their type column (`item_type`, `ref_type`, `subject_type`, `trigger_type`), and the full list of those values.
3. Whether the APP tables' links hold in the data (not checked).
4. What `USER_ACCOUNT.scope_code` is for: nothing reads it, and it equals `persona_code` on every row.
5. The meaning of columns documented only in the two missing dictionary files (`docs/features_and_data_dictionary.md`, `docs/app_generated_data.md`); I used header names and SQL only.
6. Whether R1-R6 values and the TSE market-day rule are final (CONTRACT.md line 4: awaiting manager confirmation).
7. Behaviour on Snowflake.
8. Whether the TSE rows of TARGETS (16) are meant to be used (no view reads them).
9. The type of each table (Fact, Dimension, Log, Config). The SQL decides only "View". The table types in 2.1 and 2.2 are proposals, and the four in 2.5 are open calls.
10. Whether CONTRACT.md line 608 (18 AI views) or the code (17, `ai/ask.py:12-14`) is the intended state.
