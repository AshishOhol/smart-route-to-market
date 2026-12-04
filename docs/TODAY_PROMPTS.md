# Today (Fri 4 Dec) – exact work and prompts

## What "SQL now, Snowflake later" means in practice
- All data lives in ONE local SQL database file: `data/srtm.duckdb` (DuckDB = free SQL database in a file, no server).
- Every page and job talks to the database ONLY through `core/db.py` (`query`, `execute`, `write_df`).
- `core/db.py` has two back ends. Today only DuckDB is used. Later, filling `[snowflake]` in `.streamlit/secrets.toml` and setting `DB_MODE="snowflake"` switches everything – no other file changes.
- SQL is written in plain standard SQL so the same statements run on both.
- So today you build the real app; Snowflake is just a different "socket" plugged in later.

## Who does what today
| Time | Veeru – Lane A (data, rules, AI) | Ashish – Lane B (screens) |
|---|---|---|
| 12:30–13:00 | Setup (S1) | Setup (S1) |
| 13:00–13:30 | A0 Build the database | B1 Login, app shell, bell (with mock data) |
| 13:30–14:15 | A1 CONTRACT.md → send to Ashish | B1 continues |
| 14:15–15:15 | A2 app tables, views, db.py | B2 My Day page |
| 15:15–15:30 | MERGE 1 (both) | MERGE 1 (both) |
| 15:30–17:30 | A3 Engine (rules, approval, checklist, escalation, email, jobs) | B3 Plans, Tasks, Team, Messages pages |
| 17:30–19:00 | A4 AI (LLM, summary, questions, rule-book RAG) + AI and Admin pages | B4 Connect pages to real functions |
| 19:00–19:30 | MERGE 2 + end-to-end test → Monday list | MERGE 2 |

How to use the prompts: one prompt per step, in Claude Code, Sonnet model. Paste the OPENER first in every new session, then the step prompt. When it shows a plan, read it and reply "go" (or correct it). When a step is done, type `/clear` before the next step. After each step, run the review (docs/REVIEW_PROMPT.md) in a fresh session if time allows.

---

## OPENER (paste first in every new Claude Code session – both of you)
```
Read CLAUDE.md, PROJECT_BRIEF.md, CONTRACT.md (if it exists), NOTES.md (if it exists) and my lane file (docs/LANE_A_VEERU.md for Veeru / docs/LANE_B_ASHISH.md for Ashish).
Then, for the step I give you next:
1. Restate the step in 2-3 lines.
2. List the facts you will rely on, each with its source file and section.
3. List anything missing, unclear or conflicting as numbered questions. Do not assume or pick defaults.
4. Give a short plan: files you will create/change, functions, how you will test.
Then STOP and wait for my answers and "go". Only touch files my lane owns.
```

## S1 – Setup (both, 20 min)
```
Set up this project on my laptop: create a Python virtual environment in .venv, install requirements.txt, then run `python generator/run_all.py` and `python validate_csv.py`.
Show me the last 5 lines of each output. Do not change any project files. If anything fails, show the error and ask me before fixing.
```
Then (by hand, not in a prompt): copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste your own Groq key, Gemini key and Gmail app password.

---

## LANE A – Veeru

### A0 – Build the database (30 min)
```
Step A0 from my lane file.
Write loader/build_duckdb.py that creates data/srtm.duckdb with schemas CORE and APP and loads the 20 CSVs from data/ into CORE using exactly the table names in PROJECT_BRIEF §6 (leave->LEAVE_LOG, attendance->ATTENDANCE_LOG, visit->VISIT_LOG, claim->DISTRIBUTOR_CLAIM; others = upper-case file name).
Types: dates as DATE, timestamps as TIMESTAMP, TRUE/FALSE as BOOLEAN, empty cells as NULL. Re-running the script must rebuild cleanly.
Print each table with its row count next to the CSV's row count, and fail loudly if any differ.
Add tests/test_build_duckdb.py that checks counts and that VISIT_LOG.is_genuine is BOOLEAN. Run it.
```

### A1 – CONTRACT.md (45 min) – the hand-off to Ashish
```
Step A1 from my lane file. Write CONTRACT.md, short and exact. It is the agreement between my lane and Ashish's.
Part 1 – APP tables: for each of DAILY_CHECKLIST, PLAN_APPROVAL_LOG, TASKS, NOTIFICATIONS, MESSAGES, ESCALATION_RULE, ESCALATION_LOG, EMAIL_LOG, AI_SUMMARY, CHAT_LOG: columns, types, key, allowed values. Use docs/app_generated_data.md if present; otherwise PROJECT_BRIEF. Ask me about anything not covered.
Part 2 – views: V_SCOPE, V_DSR_DAY (incl. planned, genuine visits, pct, target_met for 66%), V_TSE_DAY (incl. market_day for >=10), V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY: columns and meaning.
Part 3 – functions the pages will call (engine/ and ai/): name, parameters, return value (dict / list of dicts / DataFrame with column names), errors raised, and one realistic example using our data (e.g. DS005, TS003, AS003, OL codes from the CSVs). Cover: login check, scope, demo clock, my-day checklist, check-in/check-out/validate visit, skip outlet, close day, plans pending/approve/edit/reject, tasks create/list/update/escalate, nudge, messages send/list with @mentions and send-as-email, notifications list/unread count/mark read, team table, run_job, advance_day, ai summary, ai ask.
Show me the draft before saving. No code yet.
```
After approval: commit and push CONTRACT.md yourself, then message Ashish "CONTRACT.md is in the repo".

### A2 – App tables, views, db.py (1 h)
```
Step A2 from my lane file, following CONTRACT.md exactly.
1. core/db.py: query(sql, params) -> DataFrame, execute(sql, params), write_df(df, table). DB_MODE from st.secrets (fallback env var): "duckdb" uses data/srtm.duckdb; "snowflake" uses the [snowflake] secrets (account, user, password OR private_key_path OR token, role, warehouse, database, schemas) via snowflake-connector-python. Snowflake path must import lazily so the app runs without that package. Parameterised SQL only.
2. sql/02_app_tables.sql: create the 10 APP tables (IF NOT EXISTS). Insert ESCALATION_RULE R1-R6 from PROJECT_BRIEF §4 and CONFIG_THRESHOLD key DSR_MIN_COMPLETION_PCT=0.66 only if missing.
3. sql/03_views.sql: the 6 views from CONTRACT.md in plain ANSI SQL.
4. loader/apply_sql.py: runs both files through core/db.py.
Test: run apply_sql twice (no duplicates); show V_SCOPE for AS003 (expect AS003, TS003, DS005, DS006); show V_DSR_DAY for DS006 and DS008 in December (most days below 66%). Add tests and run pytest.
```

### A3 – Engine (2 h)
```
Step A3 from my lane file. Build engine/ with the functions in CONTRACT.md Part 3, no Streamlit imports.
Rules exactly as PROJECT_BRIEF §4, read from CONFIG_THRESHOLD / ESCALATION_RULE (no hard-coded numbers):
- clock.py: demo "now" stored in the DB, starts 2026-12-10 12:00; advance_day().
- visits.py: check_in / check_out / validate (100 m haversine, >=3 min, mock GPS, outcome) -> updates VISIT_LOG, JOURNEY_PLAN, DAILY_CHECKLIST; blocked if today's plan is Pending.
- plans.py: pending plans for a TSE/ASM, approve / edit (remove, add, reorder) / reject with note -> PLAN_HEADER, JOURNEY_PLAN, PLAN_APPROVAL_LOG, notifications. Reuse engine/replan.py for the 19:00 re-plan.
- checklist.py: build (07:30), tick, close (19:00 -> Missed), team completion %.
- tasks.py, messages.py (@mentions -> notifications; send-as-email), notifications.py.
- escalation.py: sweep R1-R6, one level up via reports_to, stop at GT001, ESCALATION_LOG + NOTIFICATIONS for both + EMAIL_LOG; idempotent.
- emailer.py: Gmail SMTP from secrets; if not configured, log to EMAIL_LOG with status "Skipped" instead of failing.
- jobs.py: run_job("0730"|"1100"|"1900").
Write pytest tests with real cases: DS005 check-in at outlet -> Valid; 300 m away -> Flagged "outside geo-fence"; DS005 10 Dec plan Pending blocks check-in until TS003 approves; run_job("0730") twice -> one escalation TS003->AS003 and one email row. Run pytest and show results.
Do it in parts if large: show me the plan, then build clock+visits first, test, then the rest.
```

### A4 – AI + AI page + Admin page (1.5 h)
```
Step A4 from my lane file.
1. ai/llm.py: complete(prompt, system=None) -> str. LLM_MODE from secrets: groq (llama-3.3-70b-versatile via OpenAI-compatible API), gemini, ollama, cortex (only when DB_MODE=snowflake, via SNOWFLAKE.CORTEX.COMPLETE). On rate-limit/error: retry once, then try the next provider. Never log keys.
2. ai/summary.py: for a leader, compute numbers from the views (scoped), send them as JSON, get 3-5 bullets (what happened, why, what to do), reject the text if it contains any number not in the JSON (retry once, else show the numbers table), cache in AI_SUMMARY.
3. ai/rag.py: write 5-6 short policy files in docs/policies/ using ONLY PROJECT_BRIEF §4 (geo-fence & visit time, DSR 66% target, TSE market day, re-plan & approval, escalation rules, move-day). Embed with sentence-transformers all-MiniLM-L6-v2, store vectors in APP.RAG_CHUNKS (or a .npy file), top-3 retrieval, answer cites the file.
4. ai/ask.py: router – rule/policy questions -> RAG; data questions -> text-to-SQL over the views only, wrapped with V_SCOPE for the user, SELECT-only, LIMIT 200; validate SQL before running; log to CHAT_LOG.
5. pages/6_AI.py (leaders): summary on top, question box, answer + table + "Show SQL". pages/7_Admin.py (GT001 only): run 07:30/11:00/19:00, advance day, current DB_MODE, "Test Snowflake connection".
Test with 10 questions (5 data, 5 rules) and show question, SQL, answer for each.
```

---

## LANE B – Ashish

### B1 – Login, app shell, bell (1.5 h)
```
Step B1 from my lane file. CONTRACT.md may not exist yet: create core/mock.py (my lane) that reads the CSVs in data/ read-only and returns data in the shapes I will later get from CONTRACT.md functions.
Build:
- app.py: Streamlit entry; page config; if not logged in show the login form; after login route DSR/TSE to My Day and leaders to Team.
- core/auth.py: login on user_account (login_name + bcrypt check of password_hash), store persona_code, name, role, scope list (everyone below the user from hierarchy_master) in st.session_state; require_login(roles=None) for every page; logout.
- core/ui.py: header with name, role and demo date; bell with unread count (refresh about every 20 s using st.fragment(run_every=20)); notification list in a popover; nudge dialog (pick someone below you, short text).
- pages/1_My_Day.py … 5_Messages.py as skeletons visible only to the right roles.
Test by running streamlit and logging in as gt001, ch002, rs003, as003, ts003, ds005 (password Demo@123); wrong password must fail; ds005 must not see the Team page. Show me what each role sees.
```

### B2 – My Day page (1 h)
```
Step B2 from my lane file. Build pages/1_My_Day.py (mock data until CONTRACT.md functions exist).
- Checklist first: today's items with status (Open / Done / Flagged / Missed / Skipped).
- DSR: outlet list in plan order, carry-overs on top with a badge; progress bar "X of Y needed (66%)"; per outlet buttons "Check in at outlet" and "Check in 300 m away", then "Check out" with Order / No order (+ reason); result shown as Valid (green) or Flagged (red, with reason); "Skip" with a required reason; "Close day" button.
- TSE: own outlet list the same way, progress toward 10 genuine visits; plus a short list of DSR plans waiting for approval with a link to the Plans page.
- If today's plan is Pending: show a banner "Waiting for TSE approval" and disable check-in.
Keep all rule logic out of the page (it will call engine functions). Test as ds005 and ts003.
```

### B3 – Plans, Tasks, Team, Messages (2 h)
```
Step B3 from my lane file. Build (mock data until CONTRACT.md functions exist):
- pages/2_Plans.py (TSE, ASM, leaders read-only): pending next-day plans for my scope; open one to see outlets with source (Beat / Carry-over), score and reason; Approve; Edit (remove, add from the DSR's outlets, reorder); Reject with a required note.
- pages/3_Tasks.py: assign a task (title, detail, owner = only people below me, due date/time); my tasks and tasks I assigned; Done, Snooze, Escalate buttons.
- pages/4_Team.py (leaders, TSE): table of people in my scope with checklist %, 66% target met (DSR), market day (TSE), invalid visits, open escalations; click a person to see their day; Nudge button per row.
- pages/5_Messages.py: thread list; open thread; write a message; "@" tagging via a multiselect of people I can message; "Send as email" checkbox; nudges shown as a separate type.
Test each page as every role that should see it and confirm others can't.
```

### B4 – Connect to the real functions (1.5 h, after Veeru's A2/A3)
```
Step B4 from my lane file. CONTRACT.md and engine/ now exist (pull first).
Replace every core/mock.py call in my pages with the CONTRACT.md functions, one page at a time. Do not edit engine/ or ai/; if a function is missing or wrong, stop and tell me exactly what is needed so I can ask Veeru.
Then run the app and walk through: ds005 (locked while plan Pending), ts003 approves after removing one outlet, ds005 checks in at outlet (Valid) and 300 m away (Flagged), skips one, closes day; ts003 assigns a task to ds005 and sends a message to as003 with @ds005 and Send as email. Report what works and what fails.
```

---

## MERGE checklist (15:15 and 19:00)
1. Both (yourselves, not Claude): commit your work, pull, resolve conflicts only in your own files, push. Use VS Code's Source Control panel or GitHub Desktop.
2. Run `python loader/build_duckdb.py`, `python loader/apply_sql.py`, `pytest -q`, then `streamlit run app.py`.
3. Log in as ds005 and gt001 and click through. Write failures in NOTES.md under "Monday".

## End-of-session prompt (both, last thing in every session)
```
Update NOTES.md in under 10 lines: what you built (files), how to run and test it, what is not done, and anything the other lane must know. Then list the files you changed and suggest a one-line commit message. Do NOT commit or push – I will do it myself.
```
