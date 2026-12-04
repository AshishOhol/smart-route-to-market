# Smart RTM POC – instructions for Claude Code

Read this file first in every session, then PROJECT_BRIEF.md (full project memory, decisions log, rules) and your lane file (docs/LANE_A_VEERU.md or docs/LANE_B_ASHISH.md).
Never assume: if a fact is not in these files, CONTRACT.md or docs/, ask the user. Older docs in docs/ that mention FastAPI/HTML/JWT, Snowflake-first, a phone page or 24 signals are superseded.
The detailed specs are in `docs/`:
- `docs/features_and_data_dictionary.md` – the 9 agreed features + every column of the 20 generated CSVs
- `docs/app_generated_data.md` – the 10 app tables + 6 Snowflake views
- `docs/build_plan.md` – the 4-day plan, lanes, tests
- `CONTRACT.md` – exact app-table columns and the engine/ai function signatures the pages call (once written). Never change it without asking.
- `NOTES.md` – what is already built. Update it at the end of every task.

## What we are building
A field-sales web app (prototype) for 23 personas: Head of GT > 2 Cluster Heads > 4 RSMs > 4 ASMs > 4 TSEs > 8 DSRs.
Bangalore, 4 distributors, 40 beats, 1,000 outlets. Data window 1 Sep – 10 Dec 2026; demo "now" = 2026-12-10 12:00 (AS_OF).

## The 9 features (nothing more)
1. Login (USER_ACCOUNT, bcrypt) and role-based views. Same Streamlit app for every role; pages and sections change by role. DSR/TSE see their checklist first. No phone-style page.
2. Geotag visit check (DSR and TSE): genuine = within 100 m of outlet AND >= 3 minutes AND no mock GPS AND outcome recorded. Demo buttons: "Check in at outlet" and "Check in 300 m away".
3. Predefined beat plans (5 per DSR, Mon–Fri, 25 outlets). At 19:00 missed outlets are re-planned into the next day (engine/replan.py already exists: score, carry-overs first, cap 30, 2 km radius). A changed plan is Pending until the TSE approves / edits / rejects it; the DSR cannot check in until approved; not approved by 07:30 -> escalates to ASM.
4. Daily checklist per person (built 07:30, ticked live, open items -> Missed at 19:00). Leaders see team completion %.
   DSR daily target: genuine visits >= 66% of that day's planned outlets (DSR_MIN_COMPLETION_PCT = 0.66 in CONFIG_THRESHOLD; e.g. 17 of 25, 20 of 30). Show progress toward it on My Day; a day below 66% counts as 'target missed'. Leave and absent days are excluded from the % (they are not working days for that person). The TSE market-day rule (TSE's own genuine visits >= 10, 66% of working days) is separate and unchanged.
5. Assign tasks to anyone below you, with due time; done / snooze / escalate manually.
6. Nudges (manager -> below, plus system nudges) and a notification pane (bell, unread count, poll every 20 s).
7. In-app chat with @mentions (tagged person gets a notification) and "Send as email".
8. Automatic escalation (no manual trigger) by rules in ESCALATION_RULE: task past due -> manager; nudge unread 24 h -> one up; escalated item open 48 h -> next up (stop at GT001); DSR not checked in by 11:00 -> TSE (notification only); DSR completes < 66% of the day's plan or has >= 2 invalid visits in a day -> TSE, then ASM after 24 h; plan not approved by 07:30 -> ASM. Each escalation writes ESCALATION_LOG, NOTIFICATIONS for both people and an email (EMAIL_LOG).
9. AI executive summary (LLM writes 3–5 bullets per leader from view numbers; reject the text if it contains a number not in the input JSON; cache in AI_SUMMARY) and AI questions (LLM writes SQL on the views only, wrapped with V_SCOPE, LIMIT 200; show answer, table and SQL; log in CHAT_LOG). Not rule-based.

Out of scope: Teams bot, voice calls, phone app, push notifications, the old 24-signal design.

## Stack (free / trial only, runs on a laptop)
- Python 3.12, virtual env `.venv`
- UI: **Streamlit** (one app, `app.py` + `pages/`). No separate API, no HTML/JS. Use Streamlit's own widgets; light custom CSS only for colours.
- Data: **DuckDB is the default now** (`data/srtm.duckdb`, built from the CSVs by `loader/build_duckdb.py`; schemas CORE and APP). Snowflake (SRTM_DB, warehouse SRTM_WH) is optional later, pending approval. Switch with DB_MODE=duckdb|snowflake. Write plain ANSI SQL that runs on both (avoid engine-specific functions; if unavoidable, put both versions in core/db.py).
- LLM: one function `ai/llm.py: complete(prompt, system=None) -> str` with providers switched by LLM_MODE=groq|gemini|ollama|cortex. Default groq (llama-3.3-70b-versatile, free key), fallback gemini (free key), offline ollama, cortex only if Snowflake is approved. Retry once on a rate-limit error, then fall back to the next provider. Cache AI_SUMMARY so the demo never waits.
- RAG (small): `ai/rag.py` over `docs/policies/*.md` (rule book: geo-fence, visit time, re-plan, escalation, approval). Embeddings with sentence-transformers all-MiniLM-L6-v2 (local, free), stored in a DuckDB table or numpy file; top-3 chunks passed to the LLM; answer cites the policy file. Questions about numbers go to text-to-SQL; questions about rules go to RAG (a simple router in ai/ask.py).
- Email: Gmail SMTP with an app password (default), or Snowflake SYSTEM$SEND_EMAIL later. Switch with EMAIL_MODE=smtp|snowflake.
- Secrets in `.streamlit/secrets.toml` locally (never commit it, never print it); same keys in Streamlit Cloud settings when deployed.

## Must be deployable (shareable link)
Deployed on Streamlit Community Cloud as a private app (viewers invited by email). Build for that from day 1:
- Entry point `app.py`; `requirements.txt` at the repo root.
- DB_MODE=duckdb must work end to end from `data/srtm.duckdb` (built from the CSVs + seed by `loader/build_duckdb.py`), so the link keeps working after the Snowflake trial ends.
- No background timers: the 07:30 / 11:00 / 19:00 jobs run from Head of GT admin buttons ("Run 07:30 job", etc., plus "Advance to next day").
- Demo data only. No real client data, names or credentials in the repo.

## App structure
- `core/db.py` – query(sql, params) for Snowflake or DuckDB; every user-facing read joins V_SCOPE for the logged-in persona.
- `core/auth.py` – login form on USER_ACCOUNT (bcrypt), persona + role kept in st.session_state; every page calls `require_login()`.
- `core/ui.py` – shared pieces: header with bell (unread count, refreshes every 20 s with st.fragment), notification list, nudge dialog, chat panel.
- `pages/`: 1_My_Day (checklist first; DSR/TSE check-in with "Check in at outlet" / "Check in 300 m away"; skip with reason; close day), 2_Plans (TSE/ASM approve, edit, reject next-day plans), 3_Tasks (assign below, done, snooze, escalate), 4_Team (leaders: team table, checklist %, drill-down), 5_Messages (threads, @ tag picker, Send as email, nudges), 6_AI (executive summary + ask a question with table and SQL), 7_Admin (Head of GT only: demo-clock job buttons).
- `engine/` (business logic, no Streamlit imports), `ai/`, `sql/`, `loader/`, `tests/`.

## Folder layout
```
app.py  pages/  core/  engine/  ai/  sql/  loader/  generator/  config/  tests/  docs/  data/
```
Lane A (Veeru): core/db.py, sql/, loader/, engine/, ai/, pages 6–7. Lane B (Ashish): core/auth.py, core/ui.py, app.py, pages 1–5.
Pages call engine/ and ai/ functions only through the signatures in CONTRACT.md. Only edit files in your own lane unless the user says otherwise.

## Snowflake later: plug-in, not rebuild
Build so Snowflake can be switched on later by filling in credentials only, no code changes:
- `core/db.py` has two back ends behind one interface: `query(sql, params)`, `execute(sql, params)`, `write_df(df, table)`. DuckDB now; Snowflake via snowflake-connector-python (`write_pandas` for bulk writes). Chosen by `DB_MODE` in secrets.
- Credentials live only in `.streamlit/secrets.toml` under `[snowflake]`: account, user, password OR private_key_path (+ private_key_passphrase) OR token (programmatic access token), role, warehouse, database, schema_core, schema_app. Use whichever auth fields are filled.
- `loader/push_to_snowflake.py`: creates SRTM_DB.CORE / APP if missing and copies every DuckDB table to Snowflake with the same names; prints row counts both sides.
- Admin page section "Data source": shows the current DB_MODE, a "Test Snowflake connection" button (runs SELECT CURRENT_ACCOUNT(), CURRENT_WAREHOUSE()), and the exact steps to switch. Never display or log passwords/keys.
- Keep SQL portable (ANSI). Any engine-specific SQL goes in one place in core/db.py with both versions. Add a test that runs the main views on DuckDB; the same test runs on Snowflake when DB_MODE=snowflake.
- When Snowflake is on, LLM_MODE=cortex becomes available through the same ai/llm.py interface.

## Table names in Snowflake (CORE)
CALENDAR, HIERARCHY_MASTER, DISTRIBUTOR_MASTER, BEAT_MASTER, OUTLET_MASTER, SKU_MASTER, OUTLET_UNIVERSE,
USER_ACCOUNT, CONFIG_THRESHOLD, LEAVE_LOG, ATTENDANCE_LOG, PLAN_HEADER, JOURNEY_PLAN, VISIT_LOG,
ORDER_LINE, INVOICE_LINE, TARGETS, DISTRIBUTOR_CLAIM, CARRY_DROPPED, MOVE_DAY_SUGGESTION.
(CSV files leave/attendance/visit/claim were renamed to LEAVE_LOG/ATTENDANCE_LOG/VISIT_LOG/DISTRIBUTOR_CLAIM.)

## How to work
- Before coding: state in 3–5 lines what you will build and which files you will touch. Then build.
- Write complete, working files. Run them. Write a small test in `tests/` and run it. Fix until green.
- Use names exactly as in CONTRACT.md and the docs. If something is unclear or missing, ask – do not invent tables, columns or features.
- Every SQL read for a user goes through views joined to V_SCOPE (users never see outside their team).
- Use AS_OF (2026-12-10 12:00) / the demo clock, never the real current date, for "today".
- Keep it simple: prototype quality, readable code, no frameworks beyond the stack above.
- At the end of each task: update NOTES.md (what was built, how to run/test, what is left), then give the user a 3-line summary, the list of changed files and a suggested commit message. Do not commit.
- Never mention the client's company name in code, comments or docs; say "the company".

## Engineering standards (work like a senior engineer, not a code generator)
Plan before code
- For any task bigger than one small file: write a short plan first (files, functions, data touched, how you will test it) and wait for "go".
- Read the existing code and CONTRACT.md before writing new code. Reuse existing functions; never write a second version of something that exists.

Correctness
- Never invent a table, column, config key or function. If it is not in CONTRACT.md / docs / the database, stop and ask.
- Check real column names against the database (DESCRIBE / SELECT * LIMIT 1) before writing SQL against it.
- Parameterised SQL only (never f-strings with user input). Every user-facing query is scoped through V_SCOPE.
- No silent failures: no bare `except: pass`. Catch specific errors, show the user a clear message (st.error), log the detail.
- "Today" = demo clock / AS_OF, never datetime.now(). Times are IST.
- Jobs must be safe to run twice (idempotent): re-running the 07:30 job must not create duplicate checklist items, escalations or emails.
- Respect the rules exactly as written (100 m, 3 min, cap 30, 2 km, 48 h). They live in CONFIG_THRESHOLD / ESCALATION_RULE, not hard-coded numbers.

Scope and size
- Change only the files needed for the task. Never reformat or rewrite unrelated code.
- Small functions (< 50 lines), clear names, a one-line docstring each. Business logic in engine/ (no Streamlit there); pages only display and call functions.
- Streamlit: cache read-only lookups (st.cache_data with a short ttl), keep state in st.session_state, avoid running heavy queries on every rerun.

Proof it works
- Run what you wrote. Show the actual output. Never say "should work".
- Every engine/ and ai/ function gets a test in tests/ with a real case from our data (e.g. DS005 check-in 300 m away -> Flagged "outside geo-fence"). Run `pytest -q` before you say a task is done. Never weaken or delete a test to make it pass.
- After UI changes: run the app, log in as the affected roles, and confirm each page loads without errors.

Finish properly
- End every task with: files changed, how to test, known gaps. Update NOTES.md.
- **Git is human-only.** Never run `git commit`, `git push`, `git merge`, `git rebase`, `git reset` or create PRs. Never add Co-Authored-By or "Generated with" lines anywhere. At the end of a task, list the files you changed and suggest a one-line commit message; the user commits and pushes themselves. (`git status` / `git diff` to show changes are fine.)
- If you are unsure or stuck after two attempts, stop and explain the problem instead of guessing.
