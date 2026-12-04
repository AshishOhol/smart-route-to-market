# NOTES – what is built

## A1 – CONTRACT.md (Lane A, 2026-12-04)
**Built:** `CONTRACT.md` v1.0 – the 10 APP tables (columns, types, keys, allowed values), the 6 views (V_SCOPE, V_DSR_DAY incl. `target = CEIL(0.66 × planned)`, V_TSE_DAY, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY), and every engine/ai function the pages call, with a JSON-style example each (main example: DS005's Pending 10 Dec plan PH000800, approver TS003).
**Checked:** a script compared the contract with the CSVs: every OL/JP/PH code and every referenced CORE column exists; the three new CONFIG keys are not yet in `config_threshold.csv` (A2 adds them).
**How to use:** Lane B copies the Part 3 examples into `core/mock.py`; Lane A builds A2 (db + tables + views) and A3 (engine) to these names.

**Decisions recorded in CONTRACT.md**
- New CONFIG_THRESHOLD keys (A2): `DSR_MIN_COMPLETION_PCT=0.66`, `INVALID_VISITS_ESCALATE=2`, `DEMO_NOW=2026-12-10 12:00`.
- New CORE values: PLAN_HEADER `Rejected`; JOURNEY_PLAN `Removed`, source `Approver add`.
- `check_out(..., demo_minutes=)` because the demo clock does not move.
- Edit = edit + approve; reject = fall back to the original beat plan.
- Skip reasons (from the data): Shop closed, Owner not available, Ran out of time; Office / review work for TSE only.
- chat_contacts = manager, direct reports, own scope (no peers).
- Plan lock applies to new check-ins only; DS005's 7 existing visits on 10 Dec stay visible.
- R4 is notification-only (no EMAIL_LOG row) – accepted exception to "every escalation writes an email".
- `EMAIL_ROUTE_TO` comes from secrets; the placeholder row in `config_threshold.csv` is not used.

**Correction to `docs/LANE_A_VEERU.md` (A2 "Done when"):** V_SCOPE for AS003 returns **4 rows** (AS003, TS003, DS005, DS006) because scope includes the viewer's own code – not "TS003, DS005, DS006 only". (Lane file not edited; it is a shared doc – update it when convenient.)

**Left / open**
- Ashish has not yet acknowledged CONTRACT.md. R1–R6 still await manager confirmation (values are configurable).
- A0 (`loader/build_duckdb.py`, `tests/test_build_duckdb.py`, `data/srtm.duckdb`) were not visible in this working tree when A1 was written; not redone.
- `docs/features_and_data_dictionary.md` and `docs/app_generated_data.md` are not in the repo; APP columns were derived from the brief, decisions and CSV conventions.
- Next: A2 – `core/db.py`, `sql/02_app_tables.sql`, `sql/03_views.sql`, seed ESCALATION_RULE R1–R6 and the 3 CONFIG keys.

## A0 + A2 – database, APP tables, views (Lane A, 2026-12-04)
**Built**
- `loader/build_duckdb.py` (A0): 20 CSVs → `data/srtm.duckdb` schema CORE (names per brief §6, typed, blank = NULL, `phone` kept text). Counts each CSV with Python's `csv` module and raises `BuildError` on any mismatch (builds to a temp file, replaces only on success). Creates empty schema APP.
- `core/db.py`: `query(sql, params) -> DataFrame` (lower-case columns), `execute`, `write_df(df, "SCHEMA.TABLE", mode="append"|"replace")`, `get_mode()`, `close()`. `DB_MODE` from `st.secrets`, then env var. `?` parameters on both back ends. Snowflake imports lazily (connector + `cryptography` only when `DB_MODE=snowflake`); auth = password, or private key, or token, whichever is filled; connects with `schema=schema_app`.
- `sql/02_app_tables.sql`: 10 APP tables (`IF NOT EXISTS`), seeds R1–R6 and CONFIG keys `DSR_MIN_COMPLETION_PCT`, `INVALID_VISITS_ESCALATE`, `DEMO_NOW` (only if missing). New CORE values (`Rejected`, `Removed`, `Approver add`) need no DDL (listed in a comment).
- `sql/03_views.sql`: 6 views in schema APP. `loader/apply_sql.py` runs both files through `core.db`.
- `requirements-snowflake.txt` (optional, not in `requirements.txt`).
- Tests (27, `pytest -q` green): `tests/test_build_duckdb.py`, `test_db.py`, `test_views.py`; `conftest.py` builds a throw-away DuckDB so tests never touch `data/srtm.duckdb`.

**How to run**: `.venv\Scripts\python -m loader.build_duckdb` then `.venv\Scripts\python -m loader.apply_sql` (second command is safe to repeat). Tests: `.venv\Scripts\python -m pytest -q`.

**Checked**: V_SCOPE AS003 = AS003, TS003, DS005, DS006; 101 rows in total. V_DSR_DAY DS005 on 10 Dec = PH000800, Pending, planned 29, genuine 7, target 20 (matches CONTRACT). Target = CEIL(0.66 × planned): 25→17, 30→20, 29→20.

**Decisions / things to know**
- Views read the day spine from PLAN_HEADER ∪ ATTENDANCE_LOG (DSR 544 rows, TSE 272). Nine TSE leave days have no plan header, so basing V_TSE_DAY on plans alone would drop them. Days with a plan but no attendance row yet (future days) have `day_status` NULL, so `is_working_day` is not true and `target_met` is NULL.
- All table references carry `APP.` / `CORE.`; no search_path is set. On Snowflake the schemas must be named APP and CORE (`schema_core`/`schema_app` only choose the default schema at connect).
- PRIMARY KEY / UNIQUE are enforced by DuckDB but informational on Snowflake: engine code (A3) must still insert with WHERE NOT EXISTS.
- **A3 must insert with WHERE NOT EXISTS** (or an equivalent existence check) for every idempotent write (checklist items, escalations, emails, approval log): Snowflake does not enforce PRIMARY KEY / UNIQUE, so the keys alone will not stop duplicates there.
- DuckDB caveat for A3: updating a column that is part of a UNIQUE/PK key can fail, so job code should update status columns only.
- Attendance statuses in the data are exactly Present / Leave / Absent.

**Discrepancy – resolved 2026-12-04 (views unchanged; PROJECT_BRIEF.md corrected to 2 of 5 = 40%, absent days excluded; LANE_A_VEERU.md fixed to 4 rows). CONTRACT.md line ~434 example still says 29%: change only with Ashish's agreement.** Original note: the brief says DS006 meets 66% on "29% of Dec days" and DS008 on "14%". With CONTRACT rules (leave/absent excluded, 10 Dec included) the views give DS006 2 of 5 working days = 40% (3 of 5 below), DS008 1 of 7 = 14%. The 29% for DS006 equals 2/7, i.e. 1–9 Dec with the 3 absent days counted as misses. The CLAUDE.md rule says absent days are excluded, so I followed that. A4's AI summary text (CONTRACT example "29%") should use view numbers, or the example should change. Also, DS008 invalid visits: 41 of 144 in Dec (28%), 8% over Sep–Dec.
- 10 Dec is a partial day (data stops at 12:00), so every DSR's 10 Dec completion is low.

**Left**: `docs/LANE_A_VEERU.md` A2 still says V_SCOPE for AS003 has 3 rows (4 is correct). `loader/push_to_snowflake.py` is A6. Not tested against a live Snowflake account (no credentials). Next: A3 engine.

## A3 – engine (Lane A, 2026-12-04)
**Built** (`engine/`, no Streamlit imports, all DB access through `core/db.py`; every APP insert is `WHERE NOT EXISTS` via `_util.insert_once`):
- `errors.py`, `_util.py` (fetch, ids, insert_once, haversine, job tally), `clock.py` (DEMO_NOW in CONFIG_THRESHOLD, `advance_day`, `advance_to`), `accounts.py` (check_login, scope, chat_contacts), `team.py` (team_table).
- `visits.py`: validate_visit (100 m / 3 min / mock / outcome from CONFIG), check_in (at_outlet 20–40 m, away_300m, PlanLocked while Pending), check_out(demo_minutes), skip_outlet, close_day, my_day; second "Shop closed" on a weekday writes MOVE_DAY_SUGGESTION.
- `plans.py`: pending_plans, approve / edit (= edit + approve, cap REPLAN_CAP) / reject (back to beat), notify_pending, `replan_all()` (19:00, uses `engine/replan.py`, writes PLAN_HEADER, JOURNEY_PLAN, CARRY_DROPPED, `Submitted` log).
- `checklist.py` (build, tick, sync_visits, team_completion), `tasks.py`, `messages.py` (@mentions, Send as email, nudges), `notifications.py`, `emailer.py`, `escalation.py` (R1–R6), `jobs.py` (`run_job`).
- `engine/replan.py`: now takes `T` and `haversine_m` as parameters (falls back to `common` when run by the generator; the generator still imports it – checked by import only, generator not re-run, CSVs untouched). `core/db.py`: added public `get_secret`.
- Tests: `tests/test_clock.py`, `test_visits.py`, `test_plans.py`, `test_jobs.py`, `test_engine_rest.py` (+ `fresh_db` and a no-real-email fixture in `conftest.py`). `pytest -q` = 98 passed.

**How to run/test:** `.venv\Scripts\python -m pytest -q`. Tests use a throw-away copy of the DB per test; `data/srtm.duckdb` is never touched.

**Definitions to confirm with the manager (R1–R6 are proposed, not confirmed):**
- "Resolved" escalation = task Done / plan no longer Pending / nudge acknowledged; R4 and R5 are resolved when the holder reads the escalation notification. R5 step 2 (ASM) fires 24 h after step 1 if still Open.
- R3 pushes any Open escalation from R1, R2, R5, R6 and MANUAL up one `reports_to` step (not R4), repeats every 48 h, stops at GT001.
- R6 fires for any Pending plan with plan_date today or earlier once now ≥ plan_date 07:30. The 07:30 deadline is a constant in `engine/escalation.py` (no CONFIG_THRESHOLD key exists; proposal: add `PLAN_APPROVAL_BY=07:30`).

**Decisions / things to know**
- Checklist build mapping: Visited → Done; "Invalid visit…" → Flagged; Missed with a skip reason → Skipped; other Missed → Missed; the rest → Open. Leaders get Task items only; TSE/ASM also get Approval items.
- `close_day` also sets Awaiting-approval rows to Missed ('Not visited'), so an unapproved plan's carry-overs are carried again by the 19:00 re-plan.
- `send_message(send_as_email=True)` logs one EMAIL_LOG row per other member (a TEAM thread gives several); `email_id` on the message is the first.
- `my_day.built` is true when any checklist row exists for that person/day (a Task item created before 07:30 also counts).
- Escalated plans: the ASM sees them in `pending_plans` and can approve after R6.
- `EMAIL_MODE=snowflake` is not built: mail is logged `Skipped`.

**Left / gaps**
- TSE plans for tomorrow are not created by the 19:00 job (the generator's TSE plans are not re-planned; only DSR plans are). TSE checklist for a new day will have no Visit items until a TSE plan source is agreed.
- CONTRACT.md not changed. `accounts.py`/`team.py` follow Part 3.1/3.8; `ai/` (3.10) is A4.
- SMTP never exercised against real Gmail (no credentials); tested with a fake sender.
- Not tested against Snowflake.
