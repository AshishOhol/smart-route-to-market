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

## A4 – AI layer, AI page, Admin page (Lane A, 2026-12-04)
**Built**
- `ai/llm.py`: `complete(prompt, system=None)`. LLM_MODE provider first, then groq → gemini → ollama → cortex (cortex only with DB_MODE=snowflake); providers without a key/host are skipped. Each provider is retried once, then the next is tried; all failing → `AIError`. Groq/Gemini/Ollama use `requests` (no `openai` package needed). Keys and prompts are never logged; errors carry only the provider name and HTTP code.
- `ai/guard.py`: the number guard (numbers in the text must be in the input data; person/outlet codes, dates and the year are ignored; ±0.05 or the rounded value is accepted).
- `ai/summary.py`: `ai_summary(viewer, refresh)`. Numbers are December month-to-date from the views joined to V_SCOPE (per DSR: target days %, not-working days, invalid %, mock GPS, sales achievement %; per TSE market days %; team totals; pending plans; open escalations). Two LLM attempts, then `AIError` with `err.numbers` (the page shows the numbers table). Cached in AI_SUMMARY, one row per (persona, date), latest wins.
- `ai/rag.py` + 6 files in `docs/policies/` (geofence, dsr-daily-target, tse-market-day, replan-and-approval, escalation-rules, move-day), written from PROJECT_BRIEF §4 only. Chunks by `##` heading, top 3. **Keyword search is what runs today.** The sentence-transformers code (all-MiniLM-L6-v2) is in place behind an import check and switches on automatically once installed. If the LLM is down or adds a number that is not in the policy text, the best chunk is shown as it is (a rule question never fails).
- `ai/ask.py`: `ai_ask(viewer, question)`. Router: keyword score decides clear cases, the LLM decides close ones. Data path: LLM writes SQL → validator (one SELECT, no comments, no schema prefix, only the six views, no comma joins, no read_*/information_schema/DDL words, `LIMIT` forced to ≤ 200) → every view the query names is shadowed by a CTE that joins V_SCOPE for the viewer (parameterised), so scope is enforced and not trusted. One repair attempt when the SQL is rejected, else `AIError`. The answer sentence passes the number guard against the result rows, else "N row(s) found". Every call is written to CHAT_LOG (OK/Error). The returned `sql` is the executed SQL with the viewer code written in.
- `pages/6_AI.py` (GT/CH/RSM/ASM): summary (Refresh button, numbers table inside an expander), question box, answer + table + "Show SQL". `pages/7_Admin.py` (GT001 only): the three jobs, Advance to next day, demo time, DB_MODE, "Test Snowflake connection", switch steps.
- `core/db.py`: added `test_snowflake()` (its own connection, returns account + warehouse, raises `DbError` with a safe message).
- `requirements-ai.txt`: sentence-transformers only (not in requirements.txt).
- **CONTRACT.md changed (as agreed):** the ai_summary example now uses the view numbers (DS008 28% invalid, DS006 40% of working days) and says `AIError.numbers` carries the numbers dict.
- Tests: `tests/test_ai.py` (39, offline, stub LLM). `tests/ten_questions.py` runs the 10 questions (5 data, 5 rules); `--stub` is offline, without it uses the real LLM. `pytest -q` = 137 passed.

**How to run/test:** `.venv\Scripts\python -m pytest -q`; `.venv\Scripts\python -m tests.ten_questions --stub`; with a Gemini key in secrets.toml (`LLM_MODE="gemini"`): `.venv\Scripts\python -m tests.ten_questions`. Pages were smoke-tested with Streamlit AppTest and a throw-away `core.auth` stub kept outside the repo (login as GT001, AS003, CH001): no exceptions.

**Decisions / things to know**
- Pages use Lane B's contract: `from core.auth import require_login` and `st.session_state["persona_code"]`. They cannot load until Ashish's `core/auth.py` is in the repo.
- Rule answers never raise: without a working LLM they show the best policy chunk. Data answers and summaries need the LLM (`AIError`).
- Summary period is the demo month to date (1 Dec – today). The summary is cached per demo day, so Refresh or a day advance regenerates it.
- Percentages in `numbers` are whole numbers (DS006 40, DS008 28); the LLM is told to copy, not calculate.

**Left / gaps**
- Not yet run against a real LLM: waiting for the Gemini key (stub results only). Prompt wording may need a tweak once real answers are seen.
- sentence-transformers not installed (decision: install Monday if time allows: `pip install -r requirements-ai.txt`). Embedding path untested until then.
- The router can misroute an ambiguous question; the SQL repair step and the validator limit the damage.
- Cortex provider and Snowflake connection test not run (no credentials). `loader/push_to_snowflake.py` named in the Admin switch steps is A6.

### A4 follow-up – fewer Gemini calls (2026-12-04)
- Gemini 404 cause: `gemini-2.5-flash` is retired for new users. Default and secrets now use `gemini-3.5-flash-lite`. `[gemini] model` and `thinking_level` are read from secrets.
- Thinking: sent as `generationConfig.thinkingConfig.thinkingLevel` (default `"minimal"`; checked against the Gemini thinking docs and a live call, 200 OK). Models that do not accept it (`gemini-3.8-flash`, Gemini 4) need `thinking_level = ""`.
- Retry policy (`ai/llm.py`): 400/401/403/404 are not retried; 429 waits for the API's retry time (Retry-After header or "retry in Ns", else 20 s, max 60 s) and retries once, then `AIError("AI quota reached, try again in a minute.")`; other errors retry once after 1 s. Error text includes HTTP status and body with keys removed.
- LLM calls per question: rule = 1 (RAG answer), data = 1 (the SQL; the answer sentence is a template over the rows, number-guarded), repeat of the same question by the same user on the same demo day = 0 (served from CHAT_LOG: the logged SQL is unwrapped, re-validated, re-scoped and re-run for the table). The router uses the LLM only when keywords are ambiguous. Errors are not cached. Summary is still one cached call.
- `tests/ten_questions.py` pauses 6 s between questions with a real LLM. `pytest -q` = 147 passed.
- Not re-run against Gemini after these changes (the free-tier quota for `gemini-3.5-flash` was used up).

## A3b – engine fixes requested by Lane B (Lane A, 2026-12-04)
**BREAKING CHANGE (tell Ashish):** `visits.check_out(visit_id, outcome, no_order_reason=None, demo_minutes=None, *, caller_code)` – `caller_code` is now a **required keyword-only** argument. Without it Python raises `TypeError`; an empty value raises `BadInput`. Pages must pass the logged-in persona code (`st.session_state["persona_code"]`).

**Behaviour changes**
- `check_out`: only the visit's owner or the owner's TSE (`reports_to`, DSR visits only) may close it, else `NotAllowed`. After `close_day` for that person and day → `InvalidState("The day is closed")`.
- `close_day`: raises `InvalidState("Check out of your open visit first")` while a visit is open (no auto check-out, no data guessing). **Effect on the 19:00 job:** it now skips anyone with an open visit and returns them as `not_closed` in its result (the job does not fail); their items stay Open until they check out and the job is run again. Note the re-plan in that same run does not carry that person's still-Open outlets.
- `edit_plan`: an added outlet must have `OUTLET_MASTER.dsr_code` = the plan's DSR, else `BadInput("... does not belong to DSxxx's beats")`. (Two older tests added DS001 outlets to DS005's plan; they now use `addable_outlets`.)
- `chat_contacts` / `send_message`: a person can chat with anyone who sent them a nudge (`relation: "nudge_sender"`); `SYSTEM` nudges add nobody.

**New (CONTRACT Part 3 updated):** `visits.open_visit_id`, `visits.day_closed`, `visits.no_order_reasons`; `my_day` now also returns `open_visit_id`, `day_closed` and `outlet_class` per item; `plans.plan_detail` (scope-checked, source / carry_from_beat / priority_score / outlet_class), `plans.addable_outlets`; `messages.thread_members` and `member_names` in `chat_threads`; `open_escalations` in `team_table` (Open escalations whose subject is that person); `run_job` result has `not_closed`.

**Tests:** `tests/test_a3b.py` (14, one or more per fix); existing `check_out` calls in `tests/test_visits.py` now pass `caller_code`.

**Gaps:** `chat_contacts` extra rule applies only to nudge senders in MESSAGES (a nudge sent later appears at once; no expiry). `day_closed` relies on ATTENDANCE_LOG.day_end, so a person with no attendance row for the day is never "closed" (check_out is still blocked because their open visits are refused by `close_day`).

### A3b additions (2026-12-04, second batch)
- **Peers in chat – proposed, please confirm:** `chat_contacts` / `send_message` now allow peers = people with the same `reports_to` as the viewer (relation `peer`; GT001 has none). PROJECT_BRIEF §4 says "manager, team and peers"; CONTRACT 3.1 documents it. Earlier text said "no peers".
- `skip_outlet` raises `PlanLocked` while today's plan is Pending (`close_day` unchanged: it still works with a Pending plan).
- `edit_plan` (reorder / remove / add) renumbers `plan_seq` 1..n and re-syncs the built DAILY_CHECKLIST for that DSR and day (removed items deleted, new items inserted, `plan_seq` copied). Nothing happens to the checklist if the day is not built yet.
- `my_day` also returns `attendance` (`status, day_start, day_end, hours_worked` or null).
- Tests: `tests/test_a3c.py` (peers, skip lock, re-sync); earlier tests that assumed "no peers" were updated.

**Replacing Ashish's temporary `core/api.py` queries** (I do not have his file, so this maps by name; tell me if a query returns something not covered):

| core/api.py query | Use instead (CONTRACT Part 3) |
|---|---|
| `open_visit` | `visits.open_visit_id(persona_code, date=None)` (also `my_day(...)["open_visit_id"]`) |
| `attendance_today` | `visits.day_closed(persona_code, date=None)` for the flag; `my_day(...)["attendance"]` for status / day_start / day_end / hours_worked |
| `no_order_reasons` | `visits.no_order_reasons()` |
| `plan_outlets` | `plans.plan_detail(plan_header_id, viewer_code)["outlets"]` (any viewer in scope; has `source`, `carry_from_beat`, `priority_score`, `outlet_class`, `visit_status`); approvers also get the same list in `pending_plans` |
| `addable_outlets` | `plans.addable_outlets(plan_header_id, viewer_code)` (`outlet_code, outlet_name, outlet_class, beat_code`) |
| `team_members` | `messages.thread_members(thread_id, viewer_code)` for a thread, `chat_threads(...)[i]["member_names"]`, `accounts.chat_contacts(viewer_code)` for who can be chatted with, `accounts.scope(viewer_code)` for everyone below |

Outlet class for the plan editor: `outlet_class` is in `pending_plans` outlets, `plan_detail` outlets, `addable_outlets` and every `my_day` Visit item. No duplicates of these were added.

### A4 follow-up – AI page roles (2026-12-04)
- `pages/6_AI.py` is for GT, CH and RSM only (PROJECT_BRIEF §5). It calls `require_login(roles=["GT","CH","RSM"])` and also checks `st.session_state["role"]` itself, so ASM / TSE / DSR see an error and nothing else even if `require_login` does not filter. Hiding the page in the sidebar is Lane B's (`app.py` / `core/auth.py`): please show "6_AI" only for GT, CH, RSM.
- Not changed: `ai_summary` / `ai_ask` in the engine still accept any known person (CONTRACT 3.10 lists ASM as a leader for the summary). Say if they should be aligned with the page.
- Test: `tests/test_ai_page.py` (Streamlit AppTest with a `core.auth` stub): GT001, CH001, RS003 see the summary and question box; AS003, TS003, DS005 get the error. `pytest -q` = 174 passed.

## Lane A summary – A3b + A4 (2026-12-04)
**What I built**
- `ai/`: `llm.py` (Gemini/Groq/Ollama/Cortex, retries), `guard.py` (number guard), `summary.py`, `rag.py`, `ask.py` (router, SQL validator, V_SCOPE wrapping, CHAT_LOG cache).
- `docs/policies/` (6 rule files from PROJECT_BRIEF §4), `requirements-ai.txt` (sentence-transformers, optional).
- `pages/6_AI.py` (GT, CH, RSM only), `pages/7_Admin.py` (GT001 only: jobs, advance day, DB_MODE, Test Snowflake).
- `engine/` A3b fixes: `visits.py`, `plans.py`, `accounts.py`, `messages.py`, `team.py`, `checklist.py`, `jobs.py`; `core/db.py` (`test_snowflake`). CONTRACT.md Part 3 updated.
- Tests: `test_ai.py`, `test_ai_page.py`, `test_a3b.py`, `test_a3c.py`, `ten_questions.py`.

**How to run and test**
- `.venv\Scripts\python -m pytest -q` (174 passed; about 1 min).
- `.venv\Scripts\python -m tests.ten_questions --stub` (offline); without `--stub` it uses Gemini from `.streamlit/secrets.toml` (`[gemini] model = "gemini-3.5-flash-lite"`, `thinking_level = "minimal"`).
- Pages need Lane B's `core/auth.py`; they were smoke-tested with a stub (AppTest).

**Not done**
- Not re-run against real Gemini after the call-reduction changes (free-tier quota used up); embeddings (sentence-transformers) not installed or tested, keyword search runs today.
- Cortex provider and Snowflake connection untested (no credentials); `loader/push_to_snowflake.py` is A6.
- `ai_summary` / `ai_ask` still allow ASM although the page does not; peers in chat are "proposed, please confirm".

**For Lane B (Ashish)**
- **BREAKING:** `visits.check_out(..., *, caller_code)` is required; pass `st.session_state["persona_code"]`.
- `skip_outlet` now raises `PlanLocked` while the plan is Pending; `close_day` raises `InvalidState` while a visit is open.
- Replace `core/api.py` temp queries with the engine functions in the A3b mapping table above (`open_visit_id`, `day_closed`, `plan_detail`, `addable_outlets`, `thread_members`, `my_day["attendance"]`).
- Pages 6 and 7 use `require_login(roles=...)` and `st.session_state["persona_code"]`, `["role"]`; show "6_AI" in the nav only for GT, CH, RSM and "7_Admin" only for GT001.

## B1 (Lane B): login, app shell, bell - done 4 Dec
- Files: app.py, core/auth.py, core/ui.py, core/mock.py, pages/1-5 (skeletons), .streamlit/config.toml, tests/.
- Run: `streamlit run app.py` (password Demo@123). Test: `pytest -q`.
- For Lane A: app.py draws the header, so pages 6-7 only need `auth.require_login(("GT","CH","RSM"))` / `(("GT",))`; they appear in the menu once the files exist.
- TEMPORARY, connect once CONTRACT.md is available (B4):
  - core/mock.py: login, name, scope, people below (CSV reads).
  - mock.DEMO_NOW -> demo-clock function.
  - bell: unread count 0 and empty list -> notifications functions.
  - nudge Send shows "Not sent: nudges aren't connected yet", saves nothing -> nudge function.
- Known gaps: refreshing the browser or typing a page URL logs you out (login lives in session state).

## B2 (Lane B): My Day - done 4 Dec
- Files: pages/1_My_Day.py, core/mock.py (My Day section), tests/test_my_day.py.
- Try: ds005 (locked, plan Pending, 7 of 20), ds006 (check-ins, 7 of 20), ts003 (5 of 10, DS005 pending), as003 (placeholder).
- TEMPORARY, connect once CONTRACT.md is available (B4):
  - reads of today's plan, outlets, visits, attendance, outlet names, pending DSR plans.
  - check in, check out, visit rule (invalid_reasons), skip, close day: session only, "Temporary: not saved".
  - "Minutes spent" manual entry (demo clock does not move); 300 m / 0 m are simulated distances.
  - DSR_MIN_COMPLETION_PCT_PLACEHOLDER = 0.66 until CONFIG_THRESHOLD has the key.
  - leaders' checklist ("Checklist isn't connected yet").
- OPEN DECISION (confirm with Veeru): can a Flagged visit be retried? Brief has no rule; for now it cannot.
- Known gaps: no re-plan on Close day (Lane A); approval on Plans does not unlock ds005 yet (B3/B4);
  the check-out form opens at the top of the page, so scroll up after checking in lower down.
- Lane A: CLAUDE.md lists docs/features_and_data_dictionary.md, app_generated_data.md, build_plan.md - not in docs/.

## B3 (Lane B): Plans, Tasks, Team, Messages - done 4 Dec
- Files: pages/1-5, core/api.py (new: pages import from here), core/mock.py (all temporary logic), core/ui.py, tests/.
- Demo: ds005 locked -> ts003 Plans: remove an outlet, approve -> ds005 28 planned, can check in; ts003 task + @DS005 + nudge -> ds005 sees them.
- TEMPORARY shared memory (mock.STORE): plans, My Day, tasks, messages, nudges. Shared by all logins until the app restarts;
  nothing written to files or the database. (Replaces the B2 "session only" and B1 "save nothing" decisions.)
- Connect to the engine (B4): switch core/api.py. Not simulated: notifications, bell (0), email, escalation log, nudge acknowledge.
- Still to align with CONTRACT.md at B4: fixed skip reasons, Flagged at check-in, my_day signature and return shape, check_in/skip signatures.
- OPEN (confirm with Veeru): chat with peers. CONTRACT.md 3.1 "No peers"; PROJECT_BRIEF section 4 allows peers. Built as CONTRACT
  (peers only via the TEAM:<manager> thread).
- OPEN (confirm with Veeru): retry of a Flagged visit; Pending lock also blocking skip and Close day.
- CONTRACT.md gaps for Lane A: no open visit_id or "day closed" in my_day; no outcomes / No order reasons list; no outlet class or
  day status in items; no read-only plan list or addable outlets; no open escalations in team_table; who builds the 10 Dec checklist;
  thread member names for the @ picker. AI page: hidden from ASM, CONTRACT ai_summary allows ASM.

## B4 (Lane B): wired to the engine - done 4 Dec
Replaces the TEMPORARY mock items in B1-B3 above. core/mock.py is deleted; actions are saved in data/srtm.duckdb.
- Files: app.py, core/api.py, core/auth.py, core/ui.py, pages/1-5, tests/test_auth.py, test_my_day.py, test_b3.py.
- Setup: `python -m loader.build_duckdb`, `python -m loader.apply_sql`, then log in as gt001 > Admin >
  "Run 07:30 job" (the checklist is empty until then).
- Works with A4: core/auth.require_login sets st.session_state["persona_code"], which pages 6-7 read.
  Lane B page tests stub the LLM, so they never call a real provider.
- Email: if SMTP is set in secrets, the 07:30 job, task escalation and "Send as email" send real mail.
- Test: `pytest -q` (226 passed, 6 xfailed, on top of A4); `python validate_csv.py` 25/25.

(The temporary queries and open Lane A items listed at B4 are superseded by the section below.)

Page behaviour kept from earlier decisions, stricter than the engine: Skip and Close day are disabled while the
plan is Pending; Close day asks to check out first; minutes spent and task due date/time are required.

## B4b (Lane B): switched to the A3b engine functions - done 4 Dec
- Pages and tests import from engine/ directly; core/api.py is deleted (see the end of this section).
  database_problem -> app.py, people_below -> core/auth.py, dm_thread -> core/ui.py.
- Replaced: attendance_today -> my_day["attendance"] / ["day_closed"]; plan_outlets -> my_day item outlet_class and
  plans.plan_detail; addable_outlets -> plans.addable_outlets; team_members -> messages.thread_members.
- Team page shows open_escalations ("Escalations"). An R6 escalation counts against the TSE (its subject), not the DSR.
- Peer chat works through chat_contacts (CONTRACT 3.1 still marks it "proposed, please confirm").
- AI page: GT, CH, RSM only (menu and page); ASM block tested.
- Test: `pytest -q` (see B4c); `python validate_csv.py` 25/25.

core/api.py is deleted: A3d added visits.open_visit(persona_code) and visits.no_order_reasons(role), and nothing temporary is left in Lane B.

Still open for Lane A: the 19:00 job creates no TSE plans, and skips people with an open visit (Monday);
ai_summary / ai_ask still accept ASM although the page does not.

## B4c (Lane B): core/api.py deleted, checked against A3d and the A5 seed - done 7 Dec
- A3d gave visits.open_visit(persona_code) and visits.no_order_reasons(role). My Day uses them (role from the session),
  so core/api.py is deleted and Lane B has nothing TEMPORARY left.
- Test: `pytest -q` = 287 passed; `python validate_csv.py` 25/25.
- Browser (localhost, no secrets): plain database, the Friday walkthrough (job from Admin, plan edit and approval, valid and
  flagged check-in, task, tag, nudge, bell, close day, peer chat) passed. Seeded database (`python -m generator.workflow_seed`):
  gt001, ch001, ch002, rs001, rs003, as003, ts003, ts004, ds005, ds006 and ds008 each load all their pages with no errors.
- With the seed, today's checklist is already built, so "Run 07:30 job" is not needed first. Rebuilding the database resets the demo.
- Email: the seed writes about 27 EMAIL_LOG rows; with SMTP set in secrets it would send real mail, so run it without SMTP.
- Left for B5 (deployment): requirements, the hosted app needs a build step because data/srtm.duckdb is not in GitHub, secrets in
  the Cloud settings.

## A5 – workflow seed (Lane A, 2026-12-07)
**Built:** `generator/workflow_seed.py` (run `python -m generator.workflow_seed` after `build_duckdb` -> `apply_sql`), `tests/test_workflow_seed.py` (12 tests), README section 9 (run order + "rebuilding resets the demo").
**How it works:** a timeline for the 8 working days 1-10 Dec is replayed in time order. For each event the demo clock is set to that moment and the real engine function runs, so rules apply and timestamps are in the past; the clock is restored to 2026-12-10 12:00 in a `finally`. The seed refuses to run if DEMO_NOW is not that value or the APP tables/views are missing. Emails: `emailer._smtp_config` is switched off for the run, so all seeded emails are **Skipped** ("SMTP not configured") and none is ever Sent. CSVs and CORE rows are untouched (a test compares row counts and hashes of JOURNEY_PLAN, VISIT_LOG, ATTENDANCE_LOG, PLAN_HEADER).
**Per day:** 07:30 `checklist.build` + `notify_pending` + sweep (R1/R2/R3/R5 step 2); 09:00 everyone reads their bell; 11:00 R4 + sweep; 19:00 (1-9 Dec) `rule_r5_day` + `close_day` for everyone + sweep. `replan_all` is not called (the re-planned plans are already in the CSVs).
**Content:** 16 tasks (every level downward; 7 Done, 7 Open, 1 Snoozed, 1 Escalated and overdue = DS004's, escalated by R1 on 9 Dec 19:00); 15 chat messages (DMs and team threads, 12 messages carry @mentions, 2 sent as email); 3 nudges (2 acknowledged, 1 unread: TS002 -> DS004, 10 Dec 09:00); 15 R5 step-1 escalations (literal replay) plus 3 R5 step-2 and 5 R3 hops from the ignored DS008 item and from weekend gaps, 4 R4 (DS004 7/8/9 Dec, DS002 3 Dec, notification only); PLAN_APPROVAL_LOG Submitted + Approved for the 36 Approved plans (real created_at / approved_at) plus Done Approval items for the TSEs, and a Submitted row for PH000800.
**Planted stories:** DS006 absent 7-9 Dec gets no R4/R5 (not working days); DS005 3 Dec = R5 (12 of 26) and its 13 "Not visited" outlets show as Missed (the data has no skip-reason rows for that day); TS004 has no escalation (no rule covers market days) but a nudge + task from AS004; TS004 never reads the R5 for DS008 on 4 Dec, so that item climbs R5 step 2 and R3 hops (AS004, RS004) and stays Open.
**Left for the live demo (deliberate):** PH000800 stays Pending, no R6/R3 row, TS003's "Plan waiting for your approval" notification unread. Running the 07:30 job once creates exactly one R6 escalation TS003 -> AS003 and one Skipped email; a second run creates none (tested). The 19:00 job of 10 Dec is not run.
**Engine gap (Monday):** R4 only catches DSRs with no check-in at all (`first_check_in IS NULL`), so it misses check-ins after 11:00 when replayed over history or run late. The seed calls `escalation.raise_escalation` directly with the same arguments `rule_r4` uses for DS004 (7, 8, 9 Dec) and DS002 (3 Dec). A fix would be for R4 to compare `first_check_in` with the 11:00 cut-off of that day.
**Notes:** the seed is not meant to run on a database a user has already worked on; build fresh, then seed. Seeding takes about 12 s.

## A3d – open_visit and role-aware no_order_reasons (Lane A, 2026-12-07)
**Changed (CONTRACT.md Part 3, "A3b additions to my_day" paragraph, updated):**
- New `visits.open_visit(persona_code, date=None) -> {"visit_id", "outlet_code", "distance_m"} | None` (VISIT_LOG row with check_out NULL that day). `open_visit_id` keeps its signature and result; it now calls `open_visit`.
- `visits.no_order_reasons(role="DSR")` now takes the role and returns the distinct `VISIT_LOG.no_order_reason` values for it: DSR = Competitor scheme, Credit limit issue, Owner not available, Price concern, Stock sufficient; TSE = `TSE review call` only; any other role = []. The default is "DSR", so the old no-argument call is unchanged and never returns the TSE reason.
- Tests: `tests/test_a3d.py` (DS005 checked in 300 m away -> open_visit gives outlet and 300.0, None after check-out; DSR list has no "TSE review call", TSE list is exactly that).
**For Lane B:** `core/api.py` `open_visit` / `no_order_reasons(persona_code)` can now call `visits.open_visit(persona_code)` and `visits.no_order_reasons(role)` (role from the session). `pages/1_My_Day.py` and its tests were not touched.

## A3e – group chat, @mentions, nudge replies, history (Lane A, 2026-12-07)
**Built (`engine/messages.py`, CONTRACT.md Part 3.6 + 1.5 updated, items marked NEW / BREAKING):**
- **Groups** computed from HIERARCHY_MASTER, no new table: `GRP:ROLE:CH|RSM|ASM|TSE|DSR` ("Cluster Heads" incl. GT001, "RSMs", "ASMs", "TSEs", "DSRs"), `GRP:TSE:<tse>` ("TSE team - TS003 (Kiran Naik)": TSE + DSRs), `GRP:ASM:<asm>` ("ASM area - AS003 (Arjun Singh)": ASM + TSE + that TSE's DSRs). `chat_groups(viewer)`; `chat_threads` lists them; only members read/send/see members.
- **Aliases:** `TEAM:<TSE>` -> `GRP:TSE:<TSE>`, `TEAM:<ASM>` -> `GRP:ASM:<ASM>` for every function; messages stored under the old id (the seed's) show in the group, new ones are stored under the `GRP:` id. `TEAM:<RSM|CH|GT001>` have no group, so they stay as legacy manager threads (the seed's RS003 and GT001 messages use them).
- **Mentions:** `send_message` parses `@DS005` and `@FirstName` (only when exactly one member has that first name; else plain text), merges the optional `mentions=` list, non-member code -> `BadInput`, one Mention notification each (sender excluded), returns the codes. `mention_candidates(thread_id, prefix, viewer_code=None)` for the page dropdown (code, name or any name word starts with the prefix).
- **Nudge replies:** a reply in the DM sets `acknowledged_at` on the nudges sent to the replier (`acknowledged_nudges` in the result); the notification stays unread until read. `list_messages` rows carry `type` (Nudge | Reply | Chat) and `reply_to`.
- **History:** `list_messages(thread, viewer, limit=None, since_hours=None)` returns everything by default (was `limit=100`).
- Tests: `tests/test_a3e.py` (15). Changed: `generator/workflow_seed.py` (`make_chat` idempotency check looks under the alias ids), `tests/test_a3b.py` and `tests/test_engine_rest.py` (they listed `TEAM:TS003` in `chat_threads`; now `GRP:TSE:TS003`, the old id is still accepted as input).

**Open questions**
- ~~GT001 in no group~~ **Closed:** GT001 is added to the "Cluster Heads" role group only (GT001 + CH001 + CH002); no other group changed. GT001 also keeps DMs and the legacy `TEAM:GT001` thread.
- DSRs now see old AS/TS messages in the ASM area group (the old `TEAM:AS003` thread is an alias of it) and the TSE team group shows the old `TEAM:TS003` messages.
- "Send as email" in a role group emails every other member (up to 7 rows for DSRs).

**For Lane B (not touched, my lane only):**
- `pages/5_Messages.py`: the TSE team / ASM area threads now come as `GRP:...` ids. `label()` and `member_names()` assume `TEAM:`; for a group use `chat_threads(...)[i]["title"]`, `kind`, and `thread_members(thread_id, me)` for the @ picker names (`member_names` falls back to the thread title for non-TEAM threads, so every name would show as the title). `mention_candidates` can drive the dropdown. Show `type` ("Nudge" / "Reply") instead of `msg_type`.
- `tests/test_b3.py` (`test_chat_rules`, `test_messages_page_tag_and_email`, `test_messages_page_shows_the_engine_refusal`) still use `TEAM:TS003` as a listed/selectable thread id; they need `GRP:TSE:TS003` (the engine calls with the old id still work).

## A3f – close_day and overnight open visits (2026-12-07)
- `close_day`: with no ATTENDANCE_LOG row for the day it now creates one (Present, day_start = first check-in that day or NULL, day_end = now, hours_worked when day_start exists), so `day_closed` is true (e.g. 11 Dec after `advance_day`). Existing rows behave as before (Leave/Absent rows without day_start are untouched).
- `open_visit(persona)` / `open_visit_id` / `my_day`: with no date they report the latest open visit on or before today, with its `visit_date` (`my_day` adds `open_visit_date`). `check_out` already worked on any date. `check_in` now refuses while any visit is open (not only today's).
- 19:00 job: `visits.force_close_open_visits` closes every open visit as "outcome not recorded" (before R5, so it counts as an invalid visit), then every day is closed. The `not_closed` skip is gone; the result has `force_closed` instead (BREAKING, CONTRACT 3.3 / 3.9). A visit with other faults (e.g. 300 m away) keeps all its reasons in `invalid_reason`; the JOURNEY_PLAN `miss_reason` is always "Invalid visit - outcome not recorded".
- Tests: `tests/test_a3f.py` (7); the old A3b "job skips open visits" test was replaced by the force-close test in `tests/test_a3b.py`.

## A7 – AI hardening from Lane B's review (Lane A, 2026-12-07)
**Security (`ai/ask.py`).** Reported bypass: `SELECT * FROM V_SCOPE JOIN 'data/user_account.csv' ON TRUE` passed the validator (only `FROM|JOIN <identifier>` was checked, a quoted path was masked away). Now `validate_sql` tokenizes the query and, at every depth, allows only a whitelisted view, a CTE defined in the same query, or `( SELECT ...` after `FROM` / `JOIN`. Rejected: quoted paths and identifiers, `name.` / `name(`, a comma between tables, `$`, backslash, prefixed strings (`E'..'`, `x'..'`), unbalanced quotes. `FROM` inside `EXTRACT` / `SUBSTRING` / `TRIM` / `POSITION` and `IS DISTINCT FROM` are not table sources. The word blacklist also has `*_scan`, `sniff_csv`, `query`, `query_table`, `getenv`, `current_setting`, `getvariable` (plus the existing `read_*`, `glob`, `copy`, `attach`, `pragma`, `;`).
- `ask._lock_external_access()` runs `SET enable_external_access = false` before every AI query (DuckDB only; skipped on Snowflake). **Side effect:** DuckDB applies it to the whole database instance and cannot undo it while the instance is open, so after the first AI question that process can no longer read or write files through DuckDB until `db.close()` (the app never does; the loader runs as its own process). Reads and writes of tables still work. A second read-only connection with its own config is not possible on the same file.
- Tests: `tests/test_a7.py` (the exact bypass string and 29 variants, 14 queries that must still pass, a real `read_csv` failing after the lock).

**LLM (`ai/llm.py`).** `timeout` in any provider section (default 300 for `[ollama]`, 60 for the others; one default constant, no literal in the request). Ollama: `num_ctx` (default 8192), `num_predict` (omitted when unset) in `options`, `keep_alive` as the top-level field. A non-numeric value gives a clear `ProviderError`. "No provider" message now names groq, gemini, ollama and cortex. `secrets.toml.example`: ollama model `qwen2.5:7b` and the new keys (commented). The code default `DEFAULT_MODELS["ollama"]` is still `llama3.1`; say if it should be `qwen2.5:7b`.

**Summary parser (`ai/summary.py`).** If any line starts with `-`, `*`, `•`, `1.` or `1)`, only those lines are bullets (so "Here is the summary:" is ignored); otherwise lines ending in ":" are skipped. Prefixes and markdown fences are removed before the number guard (a "1." prefix used to count as the number 1).

**Known limit of the number guard (`ai/guard.py`) – presence only.** It checks that every number in the text appears *somewhere* in the input JSON (within a small tolerance). It does not check that the number belongs to the person or metric named in the sentence: "DS006 made 17 visits" passes if 17 is DS004's figure. It also lets through any small number that happens to exist in the JSON (counts like 3, 5).

**Proposal, not built: per-entity check.** (1) Split each bullet into the persona codes it mentions (`DS006`) and its numbers. (2) For a bullet with codes, every number must appear in the sub-dict of one of those people (`dsrs[code]` / `tses[code]`), or in `team` / top-level values; for a bullet with no code, only in `team` and top-level values. (3) Optionally ask the LLM for structured items `{entity, metric, value}` and verify each against `numbers[entity][metric]`, then render the sentence from a template. Cost: more rejected answers, so the retry prompt should name the wrong pairs ("17 is not DS006's"). Decide before building.
## Lane B review fixes - done 7 Dec
Review of the Lane B files against docs/REVIEW_PROMPT.md.
- Files: app.py, pages/1-5, tests/test_auth.py, test_my_day.py, test_b3.py.
- Assign and Send clear their form after success only (a refused one keeps its text), so a second click adds nothing.
- My Day: "Target met" / "Target missed" for a DSR once the day is closed. Close day is hidden on Leave, Absent and
  no-plan days and disabled until the outlet items are built (and, as before, while the plan is Pending). Leaving the page
  cancels "Close the day?". A TSE's own checklist now comes before the DSR plans waiting for approval.
- Plans and My Day show the plan date. Team has a "Day" column (Present / Leave / Absent), also in the drill-down.
- A system-nudge thread has no reply box. System nudges themselves are not created yet (Lane A).
- DELIBERATE: Tasks accepts a due time in the past, so overdue and escalation can be demoed.
- Test note: AppTest runs only the page file after switch_page; the confirmation test patches PagesManager so app.py
  runs as it does on a server (see tests/test_my_day.py, server_navigation).
- Test: `pytest -q`; `python validate_csv.py`. Not checked in a real browser.

After pulling 675dc51 (A3d/A3e/A3f):
- Messages: group chats are labelled "(Group)" and replies to a nudge show a "Reply" badge.
- Tests moved to the GRP:TSE:<tse> thread id and to open_visit returning visit_date.
- Not used yet: messages.mention_candidates (the @ picker still lists thread_members).
- Lane A: close day from 11 Dec and the overnight open visit are fixed by A3f. Nothing creates system nudges yet.

## A7c – summary checks, fallback, LLM retry and temperature, divide by zero (Lane A, 2026-12-07)
- **Per-entity number check (`ai/guard.py: unknown_pairs`)** replaces the presence-only check for summary bullets (the A7 note "guard checks presence only" is now fixed for summaries; `unknown_numbers` is still used for SQL answers). A bullet naming DSRs / TSEs may use only their own numbers plus `team` and the top-level numbers; a bullet naming nobody only team and top-level; a code that is not an input key is rejected, leader codes included (the prompt says to name DSRs and TSEs only). The retry prompt lists the wrong pairs ("17 is not DS006's"). `_matches` no longer accepts the integer rounding of a decimal (17 for 17.4).
- **Prompt:** "why it happened" removed (no cause fields); the system prompt says not to give reasons.
- **Fallback (`summary.fallback_bullets`):** when the AI is down or its text fails twice, `ai_summary` returns deterministic template bullets (team target days, team invalid visits, open items, lowest-target DSR, most-invalid DSR; fewer than 3 only if the team has no working days or visits), `fallback: true`, `notice: "Auto-generated from data, AI summary unavailable."`. It is saved in AI_SUMMARY with provider `template` so the page never waits on a dead AI. A saved real summary is never overwritten by it; Refresh retries the AI (a failed refresh returns the saved real summary with a notice). CONTRACT 3.10 updated (BREAKING: no more `AIError` with `.numbers` from `ai_summary`). `pages/6_AI.py` shows the notice and the numbers table.
- **LLM (`ai/llm.py`):** `ProviderError.timeout` is set for `requests.Timeout` / `ConnectionError`; `_try` does not retry those (next provider instead). Server errors and empty answers are still retried once. Temperature: `DEFAULT_TEMPERATURE = 0` plus `[groq]` / `[ollama]` `temperature` key; Ollama also gets `seed` (default 42). **Gemini: no temperature is sent** (Google: keep the default of 1.0 for Gemini 3.x; 3.5 Flash-Lite ignores it, later models may reject it), so with a thinking level the body is `{contents, generationConfig: {thinkingConfig}, systemInstruction}` and with `thinking_level = ""` there is no `generationConfig`. Cortex untouched.
- **SQL (`ai/ask.py`):** the prompt says to use `NULLIF(y, 0)` and prefer ready columns. `_run` gives a clear message (`DIV_ZERO_MESSAGE`) for a database "division by zero" error (DuckDB `%` and `//`; Snowflake any `/`) and when a result has `inf` / `-inf` (DuckDB `x / 0`). **Limit:** DuckDB's `0.0 / 0` gives NaN, which cannot be told from NULL after the pandas conversion, so it shows as an empty cell, not an error.
- Tests: `tests/test_a7c.py` (35), one page test in `tests/test_ai_page.py`; four older tests updated for the changed behaviour (`test_ai.py` rejected-twice now expects the fallback and the Gemini body has no `generationConfig` without a thinking level; two Ollama option assertions in `test_a7.py`).

## A8 – KPI views for the Dashboard (Lane A, 2026-12-08)
- **Built:** `sql/04_kpi_views.sql` (registered in `loader/apply_sql.py`): `V_KPI_SUMMARY`, `V_KPI_DAILY`, `V_KPI_BY_REPORT`, `V_KPI_SALES`, `V_KPI_QUALITY`, `V_KPI_OPEN`; new config key `KPI_TEAM_TARGET_PCT = 0.80` (inserted if missing, in `sql/02_app_tables.sql`, same place as `DSR_MIN_COMPLETION_PCT`). Column list, scope rule and window are in CONTRACT.md 2.7 - 2.12 (NEW). Ashish builds `pages/8_Dashboard.py` on them. No tables, no data change.
- **Rule:** `persona_code` is the person whose team the row covers; scope with the usual V_SCOPE join; own row = `persona_code = viewer`, direct reports = `reports_to = viewer`. Population is the DSRs in scope; a TSE's own visits are only the `tse_*` columns. Month to date on the demo clock **including today's partial day**, identical to `ai/summary.py`. Ratios are NULL, never an error, when the denominator is 0.
- **Getting the views into an existing database:** `python -m loader.apply_sql` is enough. It only runs `CREATE TABLE IF NOT EXISTS`, `INSERT ... WHERE NOT EXISTS` and `CREATE OR REPLACE VIEW`, so it keeps every APP table (AI_SUMMARY / CHAT_LOG cache, tasks, messages, escalations, checklist, the workflow seed) and the demo clock (`DEMO_NOW` is not reset). It cannot run while the Streamlit app has `data/srtm.duckdb` open (DuckDB file lock): stop the app first. `python -m loader.build_duckdb` is **not** needed and **does** wipe: it builds a new file from the CSVs and replaces the old one, so all APP tables, the seed and the clock are gone until `apply_sql` (and the seed, and Admin jobs) are run again.
- **AI:** `ai/ask.py` now also offers V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_OPEN (schema text +3 lines, about 1.2k characters). DAILY, SALES, QUALITY are not offered. Existing CHAT_LOG cache rows still unwrap.
- **Timings** (GT001, DuckDB, seeded copy, 30 runs, median): SUMMARY 44 ms, BY_REPORT 39, DAILY 24, SALES 22, QUALITY 16, OPEN 13, all six 155 ms. A 30 s refresh is fine. SUMMARY does not get cheaper for a DSR (35-50 ms): the view builds all 23 people and the filter is applied after.
- **Tests:** `tests/test_a8.py` (26): totals reconcile with V_DSR_DAY / V_TSE_DAY / V_SALES_MTD / V_VISIT_QUALITY for all 23 people, GT001 = its direct reports, scope for GT001, CH001, RS003, AS003, TS003, DS005, DS005 sees one row with 66%, others 80% (and the cell is configurable), zero-plan days / empty team / zero sales target, window follows the demo clock, `apply_sql` twice keeps APP data and the clock, AI whitelist and scoping.

## A9 – RAG hardening: minimum score, fast path, router, glossary and roles (Lane A, 2026-12-08)
- **`ai/rag.py`:** `search(question, k=3, backend="auto"|"keywords"|"embeddings")` returns only chunks that match (no zero-score filler) with `score`, `rank`, `method`, `confident`. Keywords: `score` = share of the question's idf-weighted terms the chunk has (a word no chunk has still counts, so an off-topic question is never confident), best chunk = highest tf-idf `rank`, minimum `MIN_SCORE["keywords"]` = 0.60. MiniLM: cosine, minimum 0.50. Synonym table `SYNONYMS` (absent/absentee/leave, mock/fake, invalid/flagged, target/goal, approve/approval, pending/waiting, escalate/escalation, nudge/reminder, long/minutes/last, plan/beat/route, cap/limit, distance/far, outlet/shop, carry-over). The plan/beat group is kept: without it "who approves the changed beat" drops below the minimum and nothing gets worse.
- **`rag.answer`:** one clear passage -> shown as it is with its own file, no LLM. Two confident passages of different files within 5% of each other -> one LLM call to combine; its text is used only if it cites one of those files and adds no number that is not in the passages, otherwise the best passage is shown. Nothing confident -> `rag.NOT_FOUND` ("Not in the rule book" + pointer to glossary.md, roles.md and a data-question hint), `source` None. `source` is always the file of the text shown. CHAT_LOG stores `source` NULL for it and a repeat is served from the log (no LLM).
- **Router (`ai/ask.py classify`):** weighted phrase lists (rule decisive 4, strong 2, weak 1 vs data strong 2, weak 1); the LLM is asked only on an exact tie. Times such as 07:30 no longer count as data. "What is the absentees among the DSRs" -> data.
- **`pages/6_AI.py`:** one line, the source caption is skipped when `source` is None.
- **New documents (only from PROJECT_BRIEF and CONTRACT.md):** `docs/policies/glossary.md` (genuine visit, invalid visit and its three causes, mock GPS, visit completion, target day, days at target, market day, absent and leave, carry-over, plan status Pending / Approved / Rejected / Auto, escalation, nudge) and `docs/policies/roles.md` (brief section 5, no target figures). `escalation-rules.md` is unchanged and still says the rules are proposed and await manager confirmation. **No definition of "adherence"** (the dashboard score is days at target).
- **TODO / to confirm (not written as fact):** (1) "Auto": the brief and CLAUDE.md do not define it; `engine/replan.py:66` sets Auto when no carry-over comes from another beat and Pending otherwise, which is what the glossary says. The brief says "any changed plan = Pending", so a plan with only same-beat carry-overs is Auto in code but "changed" in the brief: please confirm which is intended. (2) The difference between Absent and Leave is not defined in the brief (only that both are non-working days), so the glossary does not state one. (3) The glossary says mock GPS means "the location was faked", a plain-words gloss; the brief only says "no mock GPS". (4) Nobody has confirmed the escalation rules (R1-R6).
- **Known limits:** the router cannot tell "what is the goal for a DSR each day" (the word "each" is a data word) from a data question and sends it to data (test marked xfail); a question about something the glossary mentions but does not answer ("how many days of leave do I get") shows the Absent and leave passage; MiniLM cannot separate "what is the penalty for an invalid visit" (0.77) from real hits.
- **Tests:** `tests/test_a9.py` (the 12 questions, 18 plain-language variants, not-in-the-rule-book cases, source = shown file, LLM combine and its rejections, synonyms, router, `ai_ask` end to end, the documents). MiniLM tests are skipped when `sentence-transformers` is not installed (they pass in a throwaway venv, 12 of 12). Existing tests changed: see the A9 report (`tests/test_ai.py`: five assertions).

## A8b – dashboard data: completed-days score, attendance, escalations, today, pace, engine/kpi.py (Lane A, 2026-12-08)
- **Score (Option B):** `score_pct` in `V_KPI_SUMMARY` / `V_KPI_BY_REPORT` = days at target on COMPLETED days (a day counts once `plan_date` is before the demo date, or the demo clock is at or after `KPI_DAY_CLOSE_TIME` 19:00). DSR = days met / completed working days, every other role = simple average of the scores directly under them (role-chain CTEs DSR -> TSE -> ASM -> RSM -> CH -> GT, NULL scores skipped). Target 66% for every role in one new cell `KPI_SCORE_TARGET_PCT`. Also `score_days_met`, `score_days`, `score_from`, `score_through`, `score_on_target`, `score_trend_pts`, `planned_done`, `genuine_done`, `completion_done_pct`. **The A8 columns are untouched and marked LEGACY** (they include the day in progress): nothing is BREAKING, `tests/test_a8.py` is unchanged and green. `V_KPI_DAILY` gains `day_status`, `target_met`, `target_visits`, `is_complete`.
- **New views:** `V_KPI_ATTENDANCE`, `V_KPI_ATTENDANCE_MTD`, `V_KPI_ESCALATIONS`, `V_KPI_ESCALATION_COUNTS`, `V_KPI_TODAY` (CONTRACT 2.13 - 2.17). ATTENDANCE_LOG only has DSR and TSE rows. Nobody is absent today (10 Dec), so `absent_today` is empty at the demo clock. ESCALATION_LOG stores no resolver (the engine sets Resolved when the cause is cleared), so the views say "received", "held by", "resolved while held by", "forwarded onward", never "resolved by".
- **`engine/kpi.py` (CONTRACT 3.11):** `kpi_summary`, `kpi_by_report`, `kpi_daily`, `attendance_today`, `attendance_days`, `escalation_counts`, `escalation_list`, `today_progress`, `today_by_report`, `behind_pace`, plus the pure pace rule `expected_genuine` / `is_behind_pace`. Every function takes `viewer_code` first and is scoped by V_SCOPE (`NotAllowed` outside the team).
- **Trend:** score through the latest completed date minus the score through the one before, in points (same roll-up for managers); "flat" within +/- `KPI_TREND_FLAT_PTS` (5). Someone who did not work the latest day shows no change (DS006 shows 0, not -16.7).
- **Behind pace:** `expected = target x clamp((at - 09:40) / (15:30 - 09:40), 0, 1)`, behind when genuine is below `expected x (1 - 0.30)`. Config cells `PACE_START_TIME`, `PACE_END_TIME`, `PACE_TOLERANCE`. At 12:00 on 10 Dec only DS004 is flagged. Backtest on 508 completed DSR days at 12:00: 7% flagged, 9% of those ended below target, 8% of all misses caught, so it is "behind the usual pace", not a forecast.
- **Config cells (insert-if-missing in `sql/02_app_tables.sql`):** `KPI_SCORE_TARGET_PCT=0.66`, `KPI_DAY_CLOSE_TIME=19:00`, `KPI_TREND_FLAT_PTS=5`, `PACE_START_TIME=09:40`, `PACE_END_TIME=15:30`, `PACE_TOLERANCE=0.30`. `KPI_TEAM_TARGET_PCT` (0.80) and A8 `on_target` are unchanged.
- **AI:** `ai/ask.py` schema text for `V_KPI_SUMMARY` and `V_KPI_BY_REPORT` now lists the `score_*` columns and calls the A8 ones legacy. The whitelist is unchanged (no new view is offered). **`ai/summary.py` is NOT touched (A10).** It still quotes the legacy pooled number including today: GT001 71% vs 81.5% on the dashboard, CH002 56 vs 63.1, TS003 chain 62 vs 67.9, TS004 chain 50 vs 58.3, DS006 40 vs 50.0, DS008 14 vs 16.7 and every other person too. A10 would change `_dsr_numbers` (completed days), `team.dsr_target_days_pct` (average of the direct reports), the prompt, `fallback_bullets`, the number guard's allowed set, `tests/test_ai.py`, `tests/test_a7c.py`, `tests/test_ai_page.py` (40% / 14% examples), the CONTRACT 3.10 sample and today's cached AI_SUMMARY rows (regenerate).
- **Getting it into an existing database:** `python -m loader.apply_sql` (the app must be stopped). It adds the six config cells and replaces the views, and keeps every APP table and the clock. Do not run `loader.build_duckdb` (it wipes APP data).
- **Timings** (GT001 / DS005, DuckDB, seeded copy, 30 runs, median ms): SUMMARY 79 / 56 (was 44 in A8: it now also rolls the score up), BY_REPORT 67 / 62, DAILY 19 / 20, ATTENDANCE 9 / 9, ATTENDANCE_MTD 12 / 12, ESCALATIONS 8 / 8, ESCALATION_COUNTS 12 / 12, TODAY 32 / 32; engine functions: kpi_summary 63 / 58, kpi_by_report 65 / 57, kpi_daily 28 / 28, attendance_today 23 / 24, escalation_counts 20 / 23, escalation_list 14 / 14, today_progress 109 / 49, today_by_report 43 / 39, behind_pace 70 / 25; all nine together 446 / 323 ms, all 11 views for GT001 258 ms.
- **Tests:** `tests/test_a8b.py` (41): the Option B table pinned for all 23 people (GT001 81.5, CH002 63.1, TS003 67.9, DS006 50.0 ...), roll-up = average of the direct reports, 18:59 vs 19:00 boundary and the close-time cell, no completed day yet, trend, zero cases (empty team, DSR with no working day), scope per role and `NotAllowed` for every function, attendance counts and planted stories (DS006 absent 7-9 Dec, DS002 9 Dec, DS008 7 Dec, DS004 late 7-10 Dec, TS002 leave 4 Dec with a start time, TS004 zero market days), absent/leave today and the late-start cell, escalation counts and lists, today reconciles with V_DSR_DAY / V_TSE_DAY, the pace rule and its cells, apply_sql twice, AI schema text.

## A10 – summary on the dashboard numbers, failed-SQL logging, AI page, plain-language questions (Lane A, 2026-12-08)
**Core**
- **`ai/summary.py` rewritten.** Numbers come from `engine/kpi.py` (`kpi_summary`, `kpi_by_report`, `kpi_people` NEW, `behind_pace`), so the summary equals the dashboard: score = `score_pct` (completed days; manager = average of the scores directly under them). Removed: `_dsr_numbers`, `team.dsr_target_days_pct`, `dsr_target_pct` and the pooled working/target days. `numbers` = period, score_through, score_target_pct, team, reports, dsrs, tses.
- **Code writes the facts, the model only actions.** `fact_bullets(numbers)` (3-5 bullets, alias `fallback_bullets`) is deterministic and still goes through `guard.unknown_pairs` (the guard now also knows the `reports` group, so a manager code is allowed when it is in the data). The model gets the facts and writes up to 3 action lines; a line with a digit, a code, a name or an unknown capitalised word is dropped, one retry, nothing valid = labelled template with the facts only. A saved real summary is never overwritten by the template. New `ai_summary_cached(viewer)` reads the saved row without an LLM call.
- **Failed SQL is logged.** `ask._run` raises `QueryFailed` (type: message kept); every failed query is written to CHAT_LOG (question, SQL, `error` = "ExceptionType: message", status Error), one row per attempt. The database error is given to the model for **one retry**. A final failure is a clean `AIError` (no exception type in the text) carrying `.suggestions`.
- **"who missed their target this week?"**: the BinderException did NOT reproduce. Two real calls (Gemini) wrote valid SQL on 2026-12-08 (one per viewer GT001 and CH002). The cause is therefore **not found**; the prompt now says "'This week' means Monday of the demo week to the demo day" and "'missed the target' = a completed working day, today excluded" and asks for `score_pct`. **These two prompt lines are guesses until the real error is seen.** Please re-ask "who missed their target this week?" in the running app and read the CHAT_LOG row: `SELECT asked_at, status, error, sql_text FROM APP.CHAT_LOG WHERE status = 'Error' ORDER BY chat_id DESC`. The question is now also an intent (answered without SQL).
- **`pages/6_AI.py`:** the saved summary and the question box draw first, with 5 clickable suggested questions per role (`ai/intents.py` `suggestions`). The summary is written only on the "Generate summary" / "Refresh summary" click, never on page load.
- **Gemini default** `gemini-3.5-flash` in `ai/llm.py` and `.streamlit/secrets.toml.example`. Your own `secrets.toml` still says `gemini-3.5-flash-lite` and wins. In a real test `gemini-3.5-flash` took 20 s for one word (and once timed out at 60 s); the lite model answers in about 1 s.
**Add-on: plain-language questions**
- `ai/intents.py`: 26 intents (missed_target, below_target, behind, worst, best, ranking, team_status, score_trend, my_score, completion, absent, leave, late, not_checked_in, escalations_to_me, open_escalations, target_gap_today, visits_today, present_today, pending_plans, open_tasks, what_today, invalid_visits, sales, market_day, team_size). Each has trigger phrases and a vetted read (`engine/kpi.py` or an allowed view joined to V_SCOPE). No LLM. Skipped (left to SQL or the rule book): definitions ("what is a", "why is my"), person codes, dates, months, digits, beats/products, and past windows ("last week").
- `ai_ask` order: cache -> intent -> by wording (rule -> rule book, data -> SQL, vague -> SQL then rule book). The model may answer `NOT_DATA`. Nothing found = `NO_ANSWER` + `suggestions` (up to 4 per role, each answered by an intent). `ai/rag.py`: "geofence" now equals "geo-fence".
**Existing tests changed (and why):** `tests/test_ai.py` (3 summary tests: new design and numbers GT001 81.5, DS006 50.0, DS008 16.7), `tests/test_a7c.py` (guard examples 40/71 -> 50.0/81.5, retry-prompt test, fallback tests, `_good` stub, division-by-zero log now two rows with the database message), `tests/test_ai_page.py` (page does not call the LLM on load, Generate button, suggested questions; `numbers_from` import removed), `tests/test_a9.py` (2 assertions: not-found answer is `NO_ANSWER` + suggestions, not the bare rule-book text). `tests/test_a7.py` (`test_numbered_list_passes_the_number_guard` called the removed `_generate(numbers)`: now `test_numbered_list_of_action_lines_is_read`; the two `_bullets` parser tests are unchanged, the parser was kept), `tests/test_auth.py` (**Lane B's file**, one test: `test_ai_page_gets_the_logged_in_persona` expected the summary text on page load, which A10 forbids; it now checks nothing is written on load, clicks Generate, then checks the text). `tests/test_a10.py` is new.
**Clearing old cached answers (I cleared nothing; run these yourself, app stopped, after `git pull`)**
- `DELETE FROM APP.AI_SUMMARY WHERE numbers LIKE '%dsr_target_days_pct%';` removes the old-design summaries. Regenerating (Generate / Refresh) replaces exactly the (person, day) row. Cached summaries of the new design are kept.
- `DELETE FROM APP.CHAT_LOG WHERE source = 'sql' AND (sql_text LIKE '%days_target_pct%' OR sql_text LIKE '%adherence_pct%' OR sql_text LIKE '%working_days%');` removes cached answers built on the legacy columns. A repeat of a question on the same demo day replays its logged SQL, so these would keep the legacy numbers.
- `DELETE FROM APP.CHAT_LOG WHERE answer LIKE 'Not in the rule book%';` removes the old bare not-found answers (they are replayed as the new no-answer text anyway).
- Rule-book answers (source rag:...) and intent answers need no clearing (intents are never replayed from the log).

## Lane B dashboard - all six roles on engine/kpi.py (8 Dec)
- **Built:** `pages/8_Dashboard.py` for all six roles (landing pages unchanged); cards in `core/ui.py`; charts in `core/charts.py` (score bars, daily completion, DSR-by-day heat map). The temporary `core/api.py` is deleted.
- **Data:** `engine/kpi.py` for score, trend, attendance, today and pace; `my_day`, `pending_plans`, `list_tasks`, `team_completion` for the rest. The page reads no view or table.
- **"Waiting for data" (no engine function):** sales vs target; invalid share and reasons (only the count is shown); a TSE's own market days this month. Ask Lane A for kpi_sales, kpi_quality, and tse_market_days / tse_working_days in kpi_summary.
- **Score** is `score_pct` (completed days only); heat bands: green at or above `score_target_pct`, amber 50% to below it, red below 50%, value always printed.
- **GT:** today (DSRs at target, behind the usual pace, absentees, pending plans, escalations with holder), month (score, clusters side by side, DSR ranking, heat map). DSR rows come from `kpi_summary` per DSR (no function lists all DSRs below).
- **Not built:** RSM and CH, then ASM; AI box; draft pre-fill.
- **Tests:** `tests/test_dashboard.py`; the DS005, TS003 and GT001 menus in `tests/test_auth.py` include the dashboard. Not yet checked in a browser.

## A10b – relevant suggestions, named person, no eager rule-book passage, top-rows sentence (Lane A, 2026-12-08)
- **`ai/suggest.py` (new):** ranks the 27 intents plus 7 rule-book questions against what was typed, for the asker's role (a DSR sees no team question). Topic words from a general lexicon (sales, absence, escalations, visits, score, plans, quality, people, tasks, rules) weigh 8 times a plain word, rarer words weigh more, a named person or role adds a little to the people intents. The best topic gives its questions first. Used for the no-answer text and for `AIError.suggestions`. Each suggestion is tested to answer for GT001, CH002, TS003 and DS006 (rule-book ones: fast path, confident, file shown, no LLM call).
- **Relevance result (tests/test_a10b.py, 4 suggestions per question, expected topic fixed in the test):** set 1 (mine, 44 questions) 158/176 = 89.8% of suggestions in the expected topic, 44/44 questions with 3 of 4 or more. Set 2 (the user's, 25 questions) 92/100 = 92.0%, 25/25. Combined 250/276 = 90.6% and 69/69 = 100%. Acceptance (80% and 90% of questions with 3 of 4) met. History of the combined share while tuning, all through general changes: 60.9% / 53.6% of questions first, 67.4% / 60.9% after weighting topic words and padding, 86.6% / 95.7% after a real bug fix (an intent's word list carried topic words of other topics, e.g. visits_today mentioned "orders" and so counted as sales), 90.6% / 100% after general phrases ("how long", "what is a ...", "works under", "what should I do"). Words I added to the lexicon after seeing results were generic synonyms (long, minutes, priority, urgent, count/counts) and four phrase cues, not question wording; I had already seen the user's questions before tuning, so set 2 is not a blind test.
- **Person intent** (`intents.person_match`, `person_answer`): see CONTRACT 3.10. Only a question that is just about the person counts; any other content word, a number or a month leaves it to SQL ("How many outlets did DS005 not visit on 3 Dec?" stays SQL).
- **A DSR can now ask about their own absence / leave / late starts** (absent, leave, late intents no longer need a team); needed so the absence topic has questions for a DSR.
- **Rule-book guard and outlet count:** the allowed views hold no count of outlets (only `billed_outlets`, `target_billed_outlets` and planned outlets), so "how many outlets do we have" answers with the no-answer text and that note, without an LLM call.
- **Top-rows sentence:** "Lowest 3 by ...", "Highest 3 by ..." or "First 3 by ..." (order unknown or equal), never "Top"; checked by the number guard.
- **Existing tests changed:** `tests/test_a10.py` (person intent excluded from the 26-intent matrix, DSR attendance expectations, suggestions equal `suggest()`), `tests/test_ai.py` (2 answer-template tests: the new people sentence replaces "Result: persona code DS005, not visited 13." and "2 rows found: ...").
- **Known gaps:** the person intent cannot find a name that is only typed in lower case and is not in the team (it falls to the normal route); suggestion relevance depends on the topic lexicon (words outside it score nothing and the role list is used); the page still shows its own 5 role questions on top.
- **RSM, CH, ASM:** RSM region score, trend and ASM-TSE-DSR breakdown; CH regions compared and DSR ranking; ASM approval queue (fills after the 07:30 job), TSE and DSR scores. Senior roles show escalations with their holder.
- **Speed:** page loads measured 2.4-4.6 s on this laptop, 9-14 s when it was busy; most of it is the KPI queries. Everything refreshes every 30 s.
- **Not built:** AI box; draft pre-fill.
- **Tests:** `tests/test_dashboard.py`; every menu in `tests/test_auth.py` includes the dashboard. Browser check on 8 Dec: TSE, Head of GT, RSM, Cluster Head (CH002) and ASM (AS003) looked fine.

## A10c – leave ranking, no future leave, areas (V_KPI_AREA), sales numbers, compare, nearest-topic suggestions (Lane A, 2026-12-08)
- **Trigger:** two real questions failed on the AI page: "Can u give me the person who took the most leaves?" and "Who is covering BTM Layout". Findings: "leaves" (plural) matched no intent; the router sent both to SQL; the model answers NOT_DATA when there is no view with place names; the suggestion ranking let the weak word "person" outweigh "leaves" and let "covering" mean visits. Also: the live `data/srtm.duckdb` (built 7 Dec) has no `V_KPI_*` views, so `person_match` and every KPI intent raise a CatalogException on it. **Run `python -m loader.apply_sql` on the live file** (the user and Ashish do this; I did not touch the live file).
- **New view `V_KPI_AREA`** in `sql/04_kpi_views.sql` (CONTRACT 2.19): one row per beat with owner DSR, TSE, locality, area, weekday, planned outlets, scoped by V_SCOPE. In `ask.VIEWS` and the schema, so text-to-SQL can use it too.
- **New in `ai/intents.py`:** `leave_ranking` (most / fewest leave, absent, late; ties listed; this month and whole window), `future_leave` (plain "no future leave data", never today's list), `sales` rewritten (ranks by invoiced value; percent only when asked), `compare_match/compare_answer`, `person_fact_match/person_fact_answer`, `area_answer`, `resolve_people`. `leave` now matches "leaves". `FIRST = ("leave_ranking", "sales")` are checked before the general intents.
- **New in `engine/kpi.py`:** `attendance_counts`, `sales_by_person`, `area_rows`.
- **`ai/ask.py`:** `_known` (vetted paths) runs before the CHAT_LOG cache, so an old cached SQL answer cannot shadow a new intent; `_no_area`, `_no_future`; `count_star()` labelled "count"; `V_KPI_AREA` in the schema.
- **`ai/suggest.py`:** `weighted()` (weak generic words count 0.3), typo folding with difflib (cutoff 0.84, words of 5+ letters), `area` topic, new phrase cues, `examples()` per asker (person / area / compare), `cover/covers/covered` removed from the visits words, `skip` removed from the absence words (it is now only "skipped work").
- **Third blind set (tests/test_a10c.py, 40 questions, 10 per asker, topics fixed before the run):** baseline on the unchanged ranking 109/160 = 68.1% of suggestions, 30/40 = 75.0% of questions at 3 of 4; after the changes 147/160 = **91.9%**, **40/40 = 100%**. Sets 1 and 2 unchanged: 89.8% / 100% and 92.0% / 100%. Honest note: the baseline showed what was missing (an area topic, "how close", "how many minutes", "in my team"); the phrases and the area topic were added for those general patterns after I saw the baseline. The three sets are therefore not independent of the changes.
- **Real model, TS004 (DS008's manager), 17 questions after the changes:** the two failing questions now answer or say plainly why not (Q1: DS007 with 1 leave day this month, DS007 and DS008 tied with 1 since 1 Sep; Q2 for TS004: "I can't find that area in your team." because BTM is DS005's beat under TS003; GT001 gets BT022, Mahesh Rao, Kiran Naik, Tuesday).
- **Existing tests changed (intended behaviour changes):** `tests/test_a10.py` (28 intents: `own_function = {person, area, compare}`; `leave_ranking` added to the question and number checks; `check_sales` now also checks invoiced value and order; `test_sales_most_lists_the_highest_first` now checks invoiced value, "Lowest" for "least", percent only for "achievement"), `tests/test_a10b.py` (the every-suggestion test uses `suggest.examples` and covers `area` and `compare`; the outlet-column test allows `planned_outlets` of V_KPI_AREA).
- **Known gaps:** the future-leave rule covers leave and absence only (not "visits tomorrow"); an area is found by its words in beat name, locality and area (no pincode, no outlet names); "sales by beat" still has no answer (no view has sales per beat); with `V_KPI_AREA` the sum of `planned_outlets` is a count of outlets on beats, but "how many outlets do we have" still gets the no-answer text (decision for the user); `compare` of two managers uses team totals.

## A11 - rule-based message drafts with AI polish

- **Built:** `engine/drafts.py` (`suggest_draft`, rules D0-D8, R1, R2), `ai/polish.py` (`polish_draft`, 15 s budget, number + name guard, falls back to the rule text), `ai/guard.py` `unknown_names`, `engine/messages.py` (`dm_thread`, `escalation_pair`, `reply_to_nudge`, `reply_to_escalation`, `thread_of_notification`, `email_message`; `send_nudge`/`send_message` return `text` and `recipient_code`), `engine/accounts.py` (`chat_contacts` includes the other person of an escalation), four proposed thresholds in `sql/02_app_tables.sql`. CONTRACT.md 1.11 and 2.20.
- **Test:** `pytest tests/test_drafts.py -q` (25 tests: DS008 shortfall, DS007 acknowledgement, TS004 escalation reply in DM:DS008|TS004, out-of-scope refused, polish failure/invented number/name/timeout, thread_of_notification, email_message). Full suite: 1035 passed, 12 skipped, 1 xfailed.
- **Decisions:** unchecked items = items left Missed on the last completed day (today's Open items would flag a person on target at noon). Thresholds are proposed, pending manager. Chat drafts to a manager or peer are neutral. `email_message` is DM only and only by the message's sender.
- **Existing test changed (intended):** `tests/test_engine_rest.py::test_nudge_and_acknowledge` expects the two extra keys.
- **Left to do:** run `python -m loader.apply_sql` on `data/srtm.duckdb` (Streamlit stopped) so the four config cells exist in the live DB (code defaults cover the gap). Ashish wires the buttons: Draft, Polish, Reply, Send to Gmail (`email_message`). Group chats out of scope.

## A12 - questions: new intents, vague questions, correctness audit, app guide, kpi_quality

- **Built:** `ai/intents_more.py` (12 new intents, windows, honest no-data, typo fixer), `ai/intents.py` (role words, top N with ties, person fact `plan`, soft eligibility for the new intents), `ai/ask.py` (8 more KPI views in text-to-SQL, last-week and level hints in the prompt, `_guide_answer`, typo fix before matching), `ai/rag.py` (`only=` prefix, synonyms for close/far, bell, chat, tab), `ai/suggest.py` (topics and examples for the new intents), `engine/kpi.py` (`kpi_quality`, `tse_working_days` / `tse_market_days`), `sql/04_kpi_views.sql` (`V_KPI_OUTLETS`), 12 guide files `docs/policies/guide-*.md`, `docs/policies/geofence.md` (a section on checking in from far away), CONTRACT 2.21, 3.10 addendum, 3.11.
- **Live DB:** run `python -m loader.apply_sql` on `data/srtm.duckdb` (Streamlit stopped) to create `V_KPI_OUTLETS` (and the four A11 config cells). Until then the outlet questions fail on the live DB.
- **Test:** `pytest tests/test_a12.py -q` (82 tests: kpi_quality for DS008 against VISIT_LOG, market days, 8 new views x DSR/TSE/ASM scope, outlets, every new intent with real numbers, windows, typos, no-data, 36 guide retrieval phrasings, guides name no page or button that is not in the code, scope of every answer for 5 viewers).
- **Measured on blind set 1 (60 questions, 7 viewers, real model; path logged per question in the scratchpad):** before 31 correct / 5 honest no-data / 11 wrong / 12 no answer / 1 unverified (answer text with no number); after (Gemini, fresh scratch DB) 52 intent/rule/SQL answers judged correct, 6 honest no-data or not-found replies, 2 out-of-scope questions (weather, joke) with the no-answer text and suggestions, 0 known wrong; 2 not verified by hand (#5 'which region has the lowest sales' answered at cluster level while the SQL prompt reads region as RSM; #41 checklist question answered by text-to-SQL). 32 answered numbers were re-checked with direct queries on the CORE tables (DB reads only, team built from HIERARCHY_MASTER): 32 matched, 0 differences in the app.
- **Email robustness:** `engine/emailer.py` now returns Failed (short reason, logged in EMAIL_LOG) for a bad or non-numeric smtp.port, bad host, timeout or refused connection; missing password stays Skipped; the 20 s timeout, idempotency and EMAIL_ROUTE_TO routing are unchanged. Tests: `tests/test_email_robust.py`.
- **Wrong answers found by the baseline, fixed by category:** (1) wrong grain: a cluster, region, area or regional manager question answered with a list of people (now role words, and "per area" says it is not counted per area); (2) "overdue" answered with "open"; (3) "show me ..." answered for the asker; (4) "last week" answered with this week (now calendar windows); (5) last year answered with this month; (6) a location guess ("where is DS004 right now"); (7) ties in a top 3 not disclosed; (8) a wrong rule file for check-in distance; (9) "how are things" returned a row with invoiced value 0.
- **Findings for the dashboard:** the three invalid reasons overlap (DS008: 36 + 3 + 5 = 44 against 41 invalid visits, 3 visits have two reasons). `tse_market_days` and `tse_working_days` are the TSE's own and None for everyone else.
- **Not built (time):** V_KPI_VISIT_OUTCOME, V_KPI_APPROVAL, V_KPI_CARRY, V_KPI_COMMS and the low-value intents (#12, #19, #22): no-order reasons, who approved a plan, carry-over counts and unread nudge / message / notification counts have no allowed view. Planted facts: distributor claim above eligibility, invoices outside the app and class-C outlets not visited since 1 Nov are NOT reachable (honest reply built); closed outlets on BT034 and lines per bill by month ARE reachable.
- **Guide refresh needed after Ashish's push:** guide-messages-and-chat (draft, polish, Send to Gmail buttons), guide-ai-page (summary charts), guide-my-day and guide-beat-plan-and-approval if buttons change, guide-team and guide-dashboard if columns or labels change.
- **Known gaps:** a cached CHAT_LOG answer is returned for a question asked before a guide file changed; typo fixing only covers words near a domain word; "region" means RSM in the SQL prompt and CH in the sales intent.

## Lane B: A11 switch, sales card, AI summary charts (9 Dec)
- **`core/a11.py`:** now only re-exports the real A11 functions (CONTRACT 2.20): `suggest_draft`, `polish_draft`, `reply_to_nudge`, `reply_to_escalation`, `thread_of_notification`, `email_message`, `escalation_pair`. The mocks are deleted. The drafts UI (nudge dialog, chat box, replies) is **not built yet**.
- **Email result wording:** `ui.EMAIL_NOTES` and `ui.show_email_note(status)`; Skipped says "Email isn't set up (check EMAIL_MODE and the [smtp] settings)". `.streamlit/secrets.toml.example` has `EMAIL_ROUTE_TO` and the `[smtp]` keys. The real Gmail send has not been run yet (waiting for the test inbox; the app password is typed into secrets.toml by the owner only).
- **Dashboards:** "Sales vs target" on every role reads `kpi.sales_by_person` (invoiced of the whole month's target, no colour band). **Invalid visits** card = `kpi.kpi_quality` (count of visits, share, reasons side by side because a visit can fail on two rules; never stacked). **My market days** card (TSE only; `ui.market_days_card`, "Not applicable" for anyone else) = `tse_market_days` / `tse_working_days` of `kpi_summary`. Nothing on the dashboards is "Waiting for data" for lack of an engine function now.
- **AI page, summary section only:** `charts.summary_frames(viewer)` plus `attendance_bars` and `sales_bars` in `core/charts.py`; four tabs (Score, Attendance, Escalations, Sales) under the summary, also with no summary and with the fallback template. Live numbers, so the caption says the saved summary may be older.
- **Tests:** `tests/test_b_ai_charts.py` (new), `tests/test_b_email.py`, `tests/test_dashboard.py`.
- **Left:** drafts UI (Task 1), the real Gmail test, deployment plan (B5).
- **Drafts UI, step 1 (nudge dialog):** `core/drafts.py` (`draft_box`: Suggest text, Polish with AI, Clear, Send, Send to Gmail tick; polish falls back with a grey note; a failed email never loses the message). Every call to Lane A's draft/message functions is in `core/a11.py` (a test checks no page or core file calls them directly). Tests: `tests/test_b_drafts_ui.py`. Left: chat box, nudge replies, escalation replies, bell click-through.
- **Drafts UI, step 2 (chat box and nudge reply, 9 Dec):** a direct chat (`DM:...`) in `pages/5_Messages.py` now uses `drafts.draft_box` with `prefill=True`: the suggested text is put in the empty box once per chat (never over typed text; Clear stays cleared until you switch thread; a failed or empty suggestion leaves it empty, no banner). A chat where I have an unanswered nudge is answered as `nudge_reply` through `a11.reply_to_nudge` (same thread, acknowledges the nudge); otherwise `a11.send_message`. Send to Gmail tick works as in the nudge dialog. **The nudge dialog also pre-fills now** (once per recipient; before it filled only on a Suggest text click). Group threads keep the old form with the @ picker; a direct chat has no @ picker (one other person; typing `@CODE` still works). After a send the page reruns and shows the result at the top (`drafts.show_flash`). Tests: `tests/test_b_drafts_chat.py`; `test_b3.py::test_messages_page_peer_chat` changed to match. Left: escalation reply and the bell click-through (`a11.escalation_pair`, `a11.reply_to_escalation`, `a11.thread_of_notification` are in place).

## A13 - held-out fixes (mechanisms, not questions)

- **Guide routing (`ai/ask.py`, `ai/rag.py`):** `HELP` (how/where/what-does/who-can-see) always goes to the guide; the new `BROAD` shapes (what happens when, can I, who can/gets, how is/will, what is ... for) go to the guide only when the guide scores higher than the rule book (`_guide_fits_better`, a tie goes to the rule book, so rule questions are not taken by how-to pages). `APP_WORDS` widened (advance, demo, clock, reply, re-plan, unread, acknowledge, email, visits, icon). New synonym groups in `rag.py` (icon, reply, reach, advance, unread, see/visible, evening, ask/request, day/hour). A `` typed as a backspace character in the `HELP` pattern was found and fixed.
- **Guide content:** `guide-escalations` (how an escalation reaches you; how to reply: Messages page, direct chat with the other person, no reply button in the bell), `guide-nudges-and-bell` (what happens when a nudge is not read: 24 hours, one level up), `guide-beat-plan-and-approval` (how the 19:00 re-plan works, cannot ask for one), `guide-team` (who can see whose visits). Written from pages/5_Messages.py, engine/messages.py, engine/accounts.py and docs/policies.
- **Honest no-data (`ai/intents_more.py`):** per-outlet last-visit questions ("not visited since ...", "for N weeks"), claims above eligibility, and per-day order counts (the app has invoiced value and bills this month, and visits today). Answerable questions (left today, missed this week, visits since Monday) are not caught; tests list both sides.
- **Labels:** `ask._label` turns an SQL expression into total / count / average / value; the SQL prompt asks for plain aliases.
- **SQL-writer failure:** the message is now a plain sentence ("I could not turn that into a safe query. Try rephrasing ..."); the technical reason is in `err.detail` (CHAT_LOG) and the log. `ai_ask` still raises AIError (CONTRACT unchanged); `pages/6_AI.py` already shows the message and suggestions. The earlier "AIError: ..." text came from the test runner printing the class name.
- **Late start (no code change):** the rule is CONFIG_THRESHOLD `LATE_START_AFTER` = 10:30, applied in `sql/04_kpi_views.sql` (V_KPI_DAILY `late_start`, V_KPI_ATTENDANCE_MTD `late_days`) as `CAST(day_start AS TIME) > 10:30`. DS004 has 4 late days; a check that compared against a timestamp (1 Dec 10:30) was wrong. The late-start intent, the views and the Team page read the same flag.
- **Not built (on hold):** item 2, a relevance threshold for the rule-book fallback (unrelated glossary/roles hits still possible for loosely worded rule questions).
- **Tests:** `tests/test_a13.py` (41). 

## A14 - Checkpoint 1: mechanisms from the third held-out set

- **c, small talk and NOT_DATA (`ai/intents_more.py`, `ai/ask.py`):** the NOT_DATA marker anywhere in the model's output raises NotData (never run, never shown). Joke / weather / greeting / who-are-you questions get one line (`OUT_OF_SCOPE`); forecast and next-week questions get an honest "no forecast" reply. Two older tests used a weather / joke question as their "nothing found" case and were moved to other unanswerable questions (`tests/test_a9.py`, `tests/test_a10.py`); the test that the model's NOT_DATA is handled now uses a data-shaped question.
- **Revert:** `visits?` removed from `APP_WORDS` (it sent how-to visit questions to the Tasks guide). `escalat*` stays; its misrouting is fixed by the guide hints.
- **d, guide ranking (`ai/rag.py`, `ai/guide_questions.py`, `ai/ask.py`):** per-section "questions this answers" hints (matching only, never shown, written by category), heading counted three times, extra stop words (one, someone, anyone ...), synonym groups (done/finished, mark/record/log), a floor of 0.45 for how/where/what-do-I questions that still has to beat the rule-book hit; a guide hit beats a glossary or roles hit; a tie with a real rule file goes to the rule book (a tie goes to the guide for "how do I / what do I do if"). `no_data` now runs before the guide. "How is X calculated / worked out" goes to the guide.
- **b:** new intent `at_target_count` ("how many people are at the score target", whole scope, or one level); `team_size` no longer takes "how many people ... target / behind / absent ..."; sales by area / area managers uses the ASM level and says so when there is only one; regions and clusters keep their old grain.
- **a:** a who / which question needs an answer that names someone (or says nobody): otherwise the intent is dropped (`_names_guard`; not applied to DSR viewers); "my team / under me / in my chain" ranks everyone in scope; "furthest from target" is a ranking; missed outlets lists the people with their counts; listing the individual missed outlets is an honest no-data; the open-task list includes the viewer's own row; the SQL prompt says "my team" is everyone in V_SCOPE.
- **Tests:** `tests/test_a14.py` (positive and must-still-be-answered-the-old-way cases). Existing tests changed for intended reasons: test_a9 and test_a10 (small-talk questions no longer the "nothing found" case), test_a10 (new intent name in the A12 exclusion set), test_a12 (43 intents).
- **Not started (waiting):** no-answer fixes and the LLM router.

## A15 checkpoint 1 (Lane A)
Built (items 2, 1, 5, 3 plus one guide line):
- **Item 2** `ai/intents.py` `sales()`: a leader asking for "my / our" sales at their own level gets their own team's invoiced value ("Your team's invoiced value this month is ..."), not the team status text. Region/cluster direct-report grain and the DSR text are unchanged.
- **Item 1** `ai/ask.py`: V_KPI_OUTLETS removed from `VIEWS`/SCHEMA (the `outlet_counts` intent still reads it); SQL prompt note: missed = planned minus genuine on completed working days. `ai/intents_more.py`: `missed_outlets` answers without a window word (default this month) and has an "by area" answer (`_missed_by_area`, scoped). DS008 71 of 166; Yelahanka 21, Hebbal 14.
- **Item 5** `ai/rag.py`: a model combine that says the text does not answer/provide is `REFUSED` and gives the no-answer text, never a cited refusal.
- **Item 3** `ai/intents.py` `WHOLE_TEAM`: whole company / everyone / overall / in total / company-wide = the whole viewer scope for ranking questions.
- **Guide**: `docs/policies/guide-my-day.md` step 6 says there is no visit-note feature (page has no text input); hint lines in `ai/guide_questions.py`.
Tests: `tests/test_a15.py` (26). Changed existing tests: `tests/test_a10b.py` (allowed outlet-words set: the V_KPI_OUTLETS columns are gone from SCHEMA), `tests/test_a12.py` (V_KPI_OUTLETS dropped from NEW_VIEWS: no longer allowed in text-to-SQL), `tests/test_a8b.py` (ask.VIEWS equality list, same reason).
Run: `.venv/Scripts/python.exe -m pytest -q`.
Left: items 4, 6 (rest), 7. Gap: "can I add a note about a visit" (broad shape) is not routed to the guide when a rule-book chunk ties; "where can I type a note for a visit" is.

## Lane B: AI source panel on the A16 shape, plain-words sources, Score drill-down, dashboard sources (10 Dec)
- Source panel (core/ui.py) reads CONTRACT 3.10 addendum A16: summary `sources` + `pointers`, answer `sources` + `highlights`.
  Only the figure is tinted (a small chip) with its numbered dot right after it; the sentence is never tinted. In answers the
  figures are found inside each highlight's sentence part by row key + column (value from the source row); when no value is
  written there, the row's name (e.g. DS008) gets the chip. Legend: "Same colour = same number in the table below." Table cells
  are tinted by colour only (no dot numbers). One source line per distinct source with the same chain everywhere:
  view <- views it is built on <- tables (Score tab, answers and dashboard alike), tier and reconciled in words, "checked".
- ONE collapsed "How this was calculated" per summary / answer: for every source What it is, Where the data comes from
  (chain <- CSV files, synthetic demo data; app tables written by the app / generator/workflow_seed.py), How it is worked out,
  Technical (view, figures it feeds, SQL cut to 12 lines); then "What the labels mean" once. All plain-words text lives in
  core/ui.py SOURCE_TEXT (+ TIER_WORDS, RECONCILED_WORDS, LABELS_EXPLAINED, DASH_NOTES); a view not in it shows name, base
  tables and tier only. A summary saved before sources shows its bullets plus one grey line (ui.NO_SOURCES_NOTE).
- Withheld (A16 leaves the pointer out): bullet replaced by "Could not verify this point" (rules in ui.withheld_bullets).
- Score tab: kpi_children levels; list shows the role name from the engine `level` (Cluster Head, ...); names drawn as code.
- Dashboard: every card with a figure, every table and every chart has a source line. Only V_KPI_* views say "Certified rule";
  anything else says "read directly, not a certified KPI" (V_DSR_DAY, V_TEAM_CHECKLIST, PLAN_HEADER, DAILY_CHECKLIST, TASKS,
  ESCALATION_LOG). Notes: escalations held by you vs per holder, pace rule, today columns of V_KPI_ATTENDANCE_MTD, checklist of
  everyone below (card renamed "Checklist of everyone below me"). Leader today tables got a title ("Today by cluster" etc.).
- Tests: tests/test_source_panel.py (49), tests/test_b_ai_charts.py (31), tests/test_ai_page.py (10), tests/test_dashboard.py
  (88): `pytest -q tests/test_source_panel.py tests/test_b_ai_charts.py tests/test_ai_page.py tests/test_dashboard.py`.
- Left: browser check (GT001, CH001, CH002) and narrow-width check by eye; ask Lane A whether a withheld pointer can stay in
  `pointers` with a flag.

## A16 - provenance, tiers and reconciliation (Lane A, Stream 1)
**What:** every number in the AI summary and the AI assistant now says where it came from and how far it can be trusted (CONTRACT 3.10 addendum A16). Nothing in the data, the views, the scope or the existing return keys changed; only keys were added.
- **`engine/verify.py` (new):** `Facts()` reads the raw tables once (VISIT_LOG, ATTENDANCE_LOG, JOURNEY_PLAN, INVOICE_LINE, ORDER_LINE, TARGETS, HIERARCHY_MASTER, CONFIG_THRESHOLD, PLAN_HEADER, OUTLET_MASTER, APP.ESCALATION_LOG, APP.TASKS) and recomputes every figure with its own code from the rules (genuine = 100 m, 3 min, no mock, outcome; daily target = 66% rounded up; market day; late start; score) - never from the V_* view SQL. `check()` compares a shown figure: `ok | mismatch | error`, kind `independent | re-derivation`. `INTENT_FIGURES` maps each fixed-rule intent's table columns to metrics; `UNVERIFIED` lists the ones that are not recomputed, with the reason. `view_tables(view)` reads which tables a view sits on from `sql/*.sql`.
- **`ai/summary.py`:** `fact_items(numbers, viewer)` (fact bullets with the figures each uses; `fact_bullets` is unchanged in output), `provenance()` -> `sources[]`, `pointers[]` (one pointer per figure shown, cells = row key + column). A real mismatch withholds that pointer and logs it; a checker that errors shows `not_verified` and logs; if `Facts()` cannot start every pointer is `not_verified`. Stored inside `AI_SUMMARY.numbers` as `_sources` / `_pointers` (no schema change), removed from `numbers` on read; old rows without them return `[]`.
- **`ai/ask.py`:** `with_provenance()` adds `sources` and `highlights` to every `ai_ask` result (never raises, logs on failure): intent -> `certified` (or `rule` when nothing was recomputed or the checker failed / disagreed), model SQL -> `model` (views found with `_tokens`, SQL shown without the V_SCOPE shadows), rule book / guide -> `guide`.
- **Tiers:** `certified` = fixed rule and recomputed; `rule` (extra) = fixed rule, not (or not successfully) recomputed; `model` = model-written SQL, scope- and number-checked only; `guide` = document text.

**Figures that cannot be recomputed independently (re-derivation only, labelled so):** the score and its trend / on-target flag, days at target, visit completion on completed days, missed outlets, planned-on-completed-days (the "completed days" and "average of the people directly under" definitions exist only in the dashboard, so the second query uses the same definition), remaining to target / still to visit, expected visits and behind-pace (the pace window and tolerance are dashboard config). **Not recomputed at all** (`verify.UNVERIFIED`): what_today, overdue_tasks, tasks_by_me, escalations_to_me (stored records / selection rule), attention (text built from several figures), outlet_counts grouped tables, my_manager, plan_tomorrow, area (lookups, no figure), and the attendance windows `absent_window`, `leave_window`, `late_window` (the window is read from the question). **Model SQL answers are never reconciled.**
**Intent count:** `len(intents.INTENTS)` = 43 (not 44); 49 distinct `intent:<name>` sources including `person_fact`, `missed_outlets`, `absent_window`, `leave_window`, `late_window`, `future_leave`.
**Golden values (hand-checked, tests/test_verify.py):** DS008 71 missed of 166; DS004 4 late days; DS008 41 invalid of 144 visits; AS003 team invoiced value 735,851 (735,850.78 recomputed, 0.5 tolerance); GT001 score 81.5; CH002 score 63.1.
**Tests:** `tests/test_verify.py` (all summary facts for 7 leaders, 36 fixed-rule intents, mismatch / error / old-cache / checker-down cases, ask sources and highlights), `tests/test_scope_ch.py` (CH001 and CH002 see only their chain through ai_summary and ai_ask, other-cluster people are "not found", a model query is scoped, only GT001 sees both clusters). Run: `.venv/Scripts/python.exe -m pytest tests/test_verify.py tests/test_scope_ch.py -q`.
**Left:** reconciliation of the levels returned by `kpi_children` (waits for Stream 2 to be merged); attendance-window intents; grouped outlet counts; a page to show `sources` / `highlights` (Stream 3).
- **A16 kpi_children (Stream 2, reconciled here):** `kpi.kpi_children(viewer, person=None)` rows (worst score first, no score last, leaf DSR `[]`; fields persona_code, name, role, level, score_pct fraction, target_pct 0.66, on_target, has_children, path) are checked by `engine.verify.verify_children` (people, order, levels, has_children, target, breadcrumb, scores as `re-derivation`). Tests in `tests/test_verify.py` with GT001 81.5, CH002 63.1, DS008 16.7, DS005 85.7, DS006 50.

## Docs (Lane B, 2026-12-10): KPI calculations and data model
Built (docs only, no code changed):
- **`docs/kpi_calculations.md` (new):** the shared rules (genuine visit, working day, 66% daily target = CEIL(0.66 x planned), completed day from 19:00, month to date, V_SCOPE); every config value with where it is set and read; a catalogue of 28 KPIs (K1-K28) and 6 graphs (C1-C6), each with definition, formula, source view and base tables, config and validating tests; one table per persona (DSR, TSE, ASM, RSM, CH, GT) mapping every Dashboard card and graph to a KPI; every AI summary figure; 14 inconsistencies (I1-I14) and 7 unknowns (U1-U7). Every line is tagged VERIFIED (file:line) or UNKNOWN.
- **`docs/data_model.md` (finished):** corrected the AI view count (17 in `ai/ask.py:12-14`; V_KPI_OUTLETS read only by the `outlet_counts` intent); new 2.6 foreign keys declared (none), 2.7 every join that exists only inside a view, with its line, and the links no view uses, 2.8 the hierarchy (roles, reports_to, shortcut columns, V_SCOPE sizes, score roll-up); evidence labels mapped to VERIFIED / UNKNOWN; two more unknowns.
How to check: read the two files; the tests they cite pass. `pytest -q` on test_views, test_a8, test_a8b, test_dashboard, test_a10, test_b_ai_charts, test_a12, test_visits: 585 passed (run with the sibling `srtm_poc/.venv`, Python 3.14, because this folder has no `.venv`).
Left (decisions needed, see kpi_calculations.md section 6):
- `MIN_MARKET_DAY_PCT` (TSE: market days on >= 66% of working days) is read by no code; the market-days card has no pass/fail.
- Three definitions of "pending plans" and two of "open escalations" (AI summary vs Dashboard).
- Daily charts use `KPI_SCORE_TARGET_PCT`, not `DSR_MIN_COMPLETION_PCT` (both 0.66 today).
- `outcome not recorded` invalid visits fall in no reason column; TSE own invalid visits are on no card; "Team checklist" counts everyone below, not only DSRs.
- `ai/summary.py` allows ASM but the AI page does not.
- CONTRACT.md lines 272 and 608 disagree with the code on the AI views (3 / 18 vs 17).
- `DATEDIFF('minute', ...)` in V_KPI_ESCALATIONS is not ANSI; untested on Snowflake.

## Signal rules (Lane A, 14 Dec 2026, item 3)
- **`engine/signal_rules.py` (new):** pure rules over DSR-level and person-level rows: `no_market_day_streak`, `absent_days`, `adherence_floor`, `run_rate_gap`, `outside_app_rate`, `invalid_visits`; `load_settings()` reads CONFIG_THRESHOLD through `config_value`, `market_day_min(settings, role)` uses `MIN_VISITS_MARKET_DAY_DSR/_TSE` when present, else `MIN_VISITS_MARKET_DAY`. A signal is `{signal_code, subject_type, subject_code, period_start, period_end, numbers, setting, breach_ratio, severity: "breach"}`. No new settings, no SQL, no CONTRACT change; nothing calls it yet.
- **`tests/test_signal_rules.py` (new, 29 tests):** hand-built cases and changed settings for every rule, plus audit figures from the CSVs (TS004 streak 13, DS006 absent 3, TS004 15 of 84, DS008 95 of 166, CL001 89.2 %, DB002 12.8 % for 1-10 Dec and 10.4 % for 1-9 Dec, DS008 38 of 133).
- **`docs/working_assumptions.md`:** section "Signal rules, 14 Dec 2026 (not confirmed)" appended.
- **Run:** `pytest -q tests/test_signal_rules.py tests/test_audit_figures.py`. **Left:** feeders from the new tables, a CONTRACT signature (needs Ashish), the meaning of each setting (manager), whether DS004 should show two alerts.

- **`group_by_person` (14 Dec 2026):** `engine/signal_rules.py` gets `HEADLINE_ORDER` and `group_by_person(signals) -> {"people": [{person, headline, also_flagged, all, count}], "other": [...]}`; 15 new tests in `tests/test_signal_rules.py` (hand-built order cases, DS004, DS008, TS004, DB002/CL001/pooled TSE staying separate, every signal reachable). Section appended to `docs/working_assumptions.md`. No CONTRACT change.

## Executive screen: engine/executive.py and engine/actions.py (Lane A, 14 Dec 2026)
Built against docs/executive_signatures.md and CONTRACT.md section 3.12 (Ashish's screen for the Head of GT and Cluster Heads). All figures come from person-day, plan-line and invoice rows read through V_SCOPE; text is fixed templates (no model); nothing is written to a table.

**What was built**
- `engine/executive.py`: one `FALLBACKS` dict read through `config_value(name, default)` (a table row wins); the feeders (person-day, plan, DSR sales, invoice-by-source, outlet rows); `impact_figures` (block A, six rows); `cards` (block B, five cards with parts, detail, templates and the number-guard input via `card_facts` and `guard_input`); `method_and_assumptions` (block E). When the month has no completed working day the functions return counts 0 and ratios / forecasts None (no error).
- `engine/actions.py`: `top_actions(viewer_code, as_of=None, limit=None)` (block C): candidates from the six signal rules plus the card-3 patch action, ranked by the seven weighted criteria, owners moved one up when needed, derived `action_id`, `chips`, `assignable`. Pure and read-only.
- Not built (need the action tables, planned for Tuesday): `assign_action`, `comment_action`, `action_comments`, `mark_action_done`, `assigned_tasks`, `remind_task`, `comment_task`, `accept_task`. Their audit checks stay skipped.
- Samples of real output: `docs/samples/cards_CH002.json` and `docs/samples/top_actions_CH002.json` (the CH002 screen for 1-9 Dec). Tests keep each equal to the live output; regenerate them if a figure changes (throwaway script on the CSV-built temp database, never `data/srtm.duckdb`).
- Working assumptions for every fallback setting, the ranking, the office-work anchor, the due date and the derived id are in docs/working_assumptions.md ("Executive engine: fallback settings and working definitions"). None is confirmed by the manager.

**How to run / test**
- `pytest -q tests/test_executive.py tests/test_actions.py tests/test_audit_figures.py tests/test_signal_rules.py` (about 1 minute; reads the CSV-built temp database only). Reporting day 2026-12-10 means 1-9 Dec, 7 of 22 working days.
- In Python: `from engine import executive, actions` then `executive.cards("GT001", as_of="2026-12-10")`, `actions.top_actions("CH002", as_of="2026-12-10")`.

**What is left**
- The action tables, `assign_action`, `comment_action`, `action_comments`, `mark_action_done` and the task functions of block D; the Tuesday step also decides whether `top_actions` stores the derived ids.
- The manager confirms the four demo rupee values, the office-work anchor (17 Nov), the ranking weights and the market-day rule; until then every rupee figure carries ESTIMATE.

## assigned_tasks, read-only version (Lane A, 14 Dec 2026, block D)
- **`engine/actions.py: assigned_tasks(viewer_code, status=None, as_of=None)`:** the tasks a GT or CH assigned, built on `engine.tasks.list_tasks(viewer, "assigned_by_me")`, kept only when `assigned_to` is in the viewer's `APP.V_SCOPE` (strictly below), ordered by `due_at`, with exactly the sheet's keys (`task_id`, `title`, `assigned_to`, `assigned_to_name`, `due_at`, `status`, `latest_comment`, `is_overdue`). `status` filters on the display status in Python (Open, Accepted, Snoozed, Escalated, Done, else `BadInput`). Errors: `NotFound`, `NotAllowed` (not GT or CH), `BadInput`.
- **Caveat until the action tables exist (Tuesday):** `latest_comment` is always null and the status "Accepted" is never shown (filtering by it returns `[]`; a stored Open task stays Open). The two helpers `latest_comments` and `accepted_task_ids` return empty results today and are the only places to change when the event table exists; there is no try/except around a missing table. The sheet's stand-in (an Accepted task with a comment) cannot be reproduced yet. No CONTRACT.md change.
- **`as_of`:** validated (a bad date raises `BadInput`) and accepted for signature compatibility only; it is ignored. `is_overdue` always equals the value `list_tasks` computes (demo clock, `tasks.py` lines 64-67).
- **Not built (need the action tables):** `remind_task`, `comment_task`, `accept_task`.
- **Tests:** `tests/test_assigned_tasks.py` (32 tests, hand-built tasks on a private copy of the CSV-built test database). `pytest -q tests/test_assigned_tasks.py`. The audit check in `tests/test_audit_figures.py` now runs (the test database has no tasks, so it passes on an empty list; the real assertions are in the new file).


## Card status colour (Lane A, 14 Dec 2026)
- `engine/executive.py`: every card of `cards()` has a last key `status` ("green", "amber", "red" or None), made by the same helper and numbers as the text (card 1 `not_working_breaches`, card 4 `weak`, card 5 `gap < 0`, card 3 outlet count; card 2 always None). Rules: CONTRACT.md 3.12 "Card `status`", docs/working_assumptions.md. The amber/red split on cards 3, 4 and 5 is our choice, to confirm with the manager.
- Tests: `tests/test_executive.py` (status per card, text and status moving together, trend skipped with no previous month, None with no completed day). `docs/samples/cards_CH002.json` regenerated. The sheet's `cards(` JSON example and `core/` are unchanged.

## Executive screen blocks, card colours and login page (Lane B, 14 Dec 2026)
- **Head of GT and Cluster Head dashboard** (`core/exec_blocks.py`, `pages/8_Dashboard.py`), top to bottom: score banner, six impact figures (`impact_figures`), the five root cause cards, Top 5 next best actions, "Tasks you assigned" (`assigned_tasks`; "No tasks assigned yet." when empty), the earlier dashboard sections, then the closed expander "Method and assumptions" (`method_and_assumptions`). Cluster Heads see their own cluster. Cards, impact figures and actions are cached for 5 minutes; tasks are read on every draw.
- **Card status colour:** the card's `status` colours its title, big value and change line: green #1F7A4D, amber #8A6500 (the darker amber, readable as text), red #C0392B. None, missing or unknown keeps the earlier colours. The screen never works a status out itself.
- **Login page** (`core/auth.py`): full-window split, navy brand panel (46%) and white form; the panels stack below 800 px. Login logic, fields and error message are unchanged.
- **Tests (14 Dec, one worker):** `tests/test_exec_blocks.py` 68 passed; `tests/test_auth.py` 44 passed; the three persona tests (gt001, ch001, ch002) of `tests/test_dashboard.py` passed when run alone (they timed out at 60 s in a three-worker run on a busy machine). The whole suite was not run after these changes.

**How to run / test**
- `.venv/Scripts/python.exe -m streamlit run app.py --server.address localhost`, then log in as gt001 or ch002 (demo password).
- `.venv/Scripts/python.exe -m pytest tests/test_exec_blocks.py tests/test_auth.py -q`

**What is left**
- `engine.actions` has no `assign_action`, `comment_action`, `action_comments` or `mark_action_done` yet: `REAL_WRITES = False`, so Assign, Done and Comment are saved on screen only and an assigned action does not appear under "Tasks you assigned".
- The impact figure titles are written in `core/exec_blocks.py` (`IMPACT_TITLES`) because the function returns none.
- The seed database holds no tasks, so no screen test lists a real task (the listing tests use `core/mock.py`).
- The card colours have been checked by style class in tests, not looked at in a browser.

## Executive screen fixes (Lane A, 14 Dec 2026)
- `engine/executive.py`: card 4 "the other TSE/TSEs" by count; card 5 next-step wording with no lost days and "Above target by" row label when the baseline is above target; card 3 with no patch has no parts and one detail row; "this week" removed from the card 1 follow-up line. `engine/actions.py`: patch action title "...A-class outlets first"; `invalid_day_is_recent` drops INVALID_DAY signals older than `ESCALATION_HOURS` / 24 whole days (as_of 10 Dec: Top 5 of CH001 has 3 actions, CH002 has 4, GT001 5). Due date rule unchanged. Rules: docs/working_assumptions.md; CONTRACT 3.12 detail rows now "1-8".
- Not edited (Lane B): `tests/test_exec_blocks.py::test_every_viewer_gets_five_cards_with_four_to_eight_detail_rows` asserts 4 to 8 rows on the stand-in cards of `core/mock.py` (not engine output), so it still passes.


## Action tables, settings rows, reset (Lane A, 15 Dec 2026)
- **Built:** `sql/05_action_tables.sql` (`APP.ACTION_ITEM`, `APP.ACTION_EVENT`, 8 settings rows inserted if missing), added to `FILES` in `loader/apply_sql.py`; `loader/reset_actions.py`; `tests/test_action_tables.py`. Not built: `assign_action`, `comment_action`, `action_comments`, `mark_action_done`, `remind_task`, `comment_task`, `accept_task`, and the merge of saved status into `top_actions`.
- **Tests changed (own files):** the inserts of seeded settings in `tests/test_executive.py` and `tests/test_actions.py` are delete-then-insert; the "fallback" cases delete the row first; `tests/test_views.py` counts the two new tables.
- **Run:** `python -m loader.apply_sql` (adds the tables and rows, safe twice); `python -m loader.reset_actions` (tasks made from actions, then the two tables). Never run either against a database you want to keep without a copy.
- **Reset also removes** (for the removed action tasks only) their notifications, checklist items, escalations, later escalation steps, and the notifications and emails of those escalations, and prints the count per table. **Left:** `ASSISTANT_SQL_FALLBACK` is read by nothing yet; `docs/images/data_model_er_app.png` is stale for the two tables.

## Saving actions (Lane A, 15 Dec 2026)
- **Built:** `engine/action_store.py` (new leaf module: ACTION_ITEM/ACTION_EVENT reads and writes, `remind_task`, `comment_task`, `accept_task`, `latest_comments`, `accepted_task_ids`) and in `engine/actions.py`: `assign_action`, `comment_action`, `action_comments`, `mark_action_done`, `assignable_people`, `ranked_candidates` (the full list), and the saved-row merge in `top_actions`. `core/db.py` got an additive `transaction()` helper. Import structure: `actions -> action_store -> tasks/messages`; no module imports `actions` back; `core/exec_blocks.py` still calls `engine.actions`.
- **Atomic:** assign (item, task, link, event), done and remind each run in one transaction; tested by forcing an error between the task and the link.
- **Reminder window:** `ACTION_REMINDER_HOURS`, fallback 24, no settings row.
- **Test:** `pytest tests/test_action_save.py`. **Left:** the screen must set `REAL_WRITES = True`, clear its cache after a write, and show the new error messages; a saved assignment is not carried to the next day (new id).

## Role KPI strips (Lane A, 15 Dec 2026, CONTRACT 3.13)
- **Built:** `engine/role_kpis.py` (`dsr_kpis`, `tse_kpis`, `asm_kpis`, `rsm_kpis`, `ch_kpi_strip`, `role_kpis`); `engine/executive.py: month_end_pace` (card 5 uses it, output unchanged). The strips for DSR, TSE, ASM and RSM read only `engine/kpi.py` and `plan_rows` / `dsr_sales_rows` / `period_for`; only the CH strip calls `build_cards`. `viewer_row` and the GT / CH-only rule of 3.12 are untouched.
- **Test:** `pytest tests/test_role_kpis.py` (25 tests on a CSV-built database). **Left:** the screens still use stand-in strips (Lane B); `change_pts` is null for most KPIs; `as_of` other than the demo date raises BadInput (the V_KPI views read the demo clock); the amber/red choices in `docs/working_assumptions.md` need the manager.

## Executive report (Lane A, 15 Dec 2026, CONTRACT 3.15)
- **Built:** `engine/report.py: executive_report(viewer_code, as_of=None)`: one read-only dict from `impact_figures`, `cards`, `top_actions` (default limit) and `method_and_assumptions`; GT and CH only; `as_of` None or the demo date, else `BadInput`. Titles and the demo note are pinned equal to `core/exec_blocks.py` by a test. Spec: `docs/report_signatures.md`.
- **Test:** `pytest tests/test_report.py`. **Left:** the file (PDF or HTML) and the Download button (Lane B); the real sample `docs/samples/report_GT001.json` exists and is guarded by `tests/test_report.py`.

## Candidate cache for the save functions (Lane A, 15 Dec 2026)
- **Built:** `engine/actions.py: candidates()` caches the list `ranked_candidates` builds, for 30 s (`time.monotonic`), keyed on database mode, database path, viewer, `as_of` and the demo time. `top_actions` and `find_action` (so `assign_action`, `comment_action`, `mark_action_done`, `assignable_people`, `action_comments`) use it; `ranked_candidates` itself is not cached. No save clears the cache: the list reads CORE tables and settings only, and the saved status is applied after the cache from `saved_latest()`, so one click is one build, its save included. `clear_candidate_cache()` stays for tests. No signature changed; `saved_latest()` and `saved_by_id()` are still read fresh. `finish()` now copies the chips, so a caller changing a returned row cannot change the cache.
- **Test:** `pytest tests/test_action_cache.py` (16 tests, private CSV-built databases).
- **Known gap:** a check-in, a job or an Admin settings change that happens inside the same demo minute can show the old list for up to 30 s (the list reads CORE tables and settings only; the demo clock moving always gives a new list). Nothing clears the cache for those writes.
- **Router (Lane A, 15 Dec 2026):** `ai_ask` routes the six fixed functions before the intents; six-part answers (`ai/why_parts.py`) only for why-questions on sales and attendance (full chain GT/CH, reduced chain RSM/ASM/TSE/DSR), the other four answer plain facts without `parts`; when `ASSISTANT_SQL_FALLBACK` is "off" no stored model-SQL answer is served from the cache for any question. Test: `pytest tests/test_functions_router.py`.
- **Router (Lane A, 15 Dec 2026):** `ai_ask` routes the six fixed functions before the intents; all six have the six-part answer (`ai/why_parts.py`): five on why-questions, `recommended_actions` on its plain patterns, full chain GT/CH and reduced chain RSM/ASM/TSE/DSR; `billing_conversion` has no action or owner; a plain question to the other five gives plain facts; when `ASSISTANT_SQL_FALLBACK` is "off" no stored model-SQL answer is served from the cache for any question. Tests: `pytest tests/test_functions_router.py tests/test_functions_phase2.py`.
- **Beat map data (Lane A, 16 Dec 2026):** `engine/beat_map.py: beat_map(viewer_code, person_code=None)` returns today's beats with outlet latitude, longitude and status (visited, missed, invalid, pending); a manager gets the beats of all DSRs and TSEs below, each beat once with `owner_code` and `owner_name`. Read-only, no `as_of`. Spec: CONTRACT 3.16, `docs/beat_map_signatures.md`; sample `docs/samples/beat_map_DS001.json`; tests: `pytest tests/test_beat_map.py`.

## Lane B changes (15 Dec 2026)
- **Executive screen saves for real** (`core/exec_blocks.py`): Assign, Done, Comment and, on "Tasks you assigned", Remind and task Comment use the `engine.actions` save functions. Caches are split: the impact figures and cards are never cleared by a save; only the Top 5 and the tasks list refresh. A click takes about 3 to 4 s per Assign or Done, under 1 s for a task comment (measured on the demo database). The constant `TIMING_LOG` in `core/exec_blocks.py` prints the seconds of each engine call to the terminal: **SWITCH IT TO False BEFORE THE DEMO.**
- **Role strips** (RSM, ASM, TSE, DSR) read the real `role_kpis` functions; a change of zero shows "flat"; "Accepted" goes through `display_status`. TSE and DSR have a "My tasks" block with Accept and Comment.
- **Download report** on the GT and CH dashboards is a PDF built with `fpdf2==2.9.0` (added to `requirements.txt`), using Arial from `C:\Windows\Fonts` for the rupee sign. If fpdf2 or the font is missing it falls back to a self-contained HTML file, so a Linux deployment without the font gives the HTML. The GT001 and CH002 reports are 2 pages.
- **Login and landing:** the login page fills the window and the top bar is compact. Leaders (GT, CH, RSM, ASM) land on the Dashboard; TSE and DSR land on My Day. My Day shows a neutral message for a leader with an empty checklist.
- **AI tab removed from the navigation** (`auth.PAGES`); `pages/6_AI.py` stays on disk. The executive summary moved to the GT and CH dashboards (Generate summary / Refresh summary). Opening the dashboard never calls the model, so **GENERATE IT ONCE per viewer on the real demo database before the demo.** RSM and ASM no longer have a summary (manager's decision). The suggested questions are chips at the top of the floating assistant for every role; the panel is bigger (460 x 600) with CSS that was checked in Chrome only.
- **State at the time of this note:** the final code (merge `3f7c35d` plus these doc edits) has not had a full test run yet; the full suite runs overnight and must be read before pushing.
- **Open items:** amber shade on the cards, CH002 visual check, scenario selector, beat map (tomorrow).
- **Reset of multi-assigned actions:** `loader/reset_actions.py: action_task_ids` now also takes every task named by an Assigned event of a saved action (guard: the event's action must be in ACTION_ITEM), so the 2nd and 3rd task of a multi-assigned action, with their notifications, checklist items and escalations, go too; tests in `tests/test_action_tables.py`.
- **Router (Lane A, 15 Dec 2026):** `ai_ask` routes the six fixed functions before the intents; all six have the six-part answer (`ai/why_parts.py`): five on why-questions, `recommended_actions` on its plain patterns, full chain GT/CH and reduced chain RSM/ASM/TSE/DSR; `billing_conversion` has no action or owner; a plain question to the other five gives plain facts; when `ASSISTANT_SQL_FALLBACK` is "off" no stored model-SQL answer is served from the cache for any question. Tests: `pytest tests/test_functions_router.py tests/test_functions_phase2.py`.
- **Beat map data (Lane A, 16 Dec 2026):** `engine/beat_map.py: beat_map(viewer_code, person_code=None)` returns today's beats with outlet latitude, longitude and status (visited, missed, invalid, pending); a manager gets the beats of all DSRs and TSEs below, each beat once with `owner_code` and `owner_name`. Read-only, no `as_of`. Spec: CONTRACT 3.16, `docs/beat_map_signatures.md`; sample `docs/samples/beat_map_DS001.json`; tests: `pytest tests/test_beat_map.py`.
