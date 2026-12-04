# Lane A – Veeru: data, engine, AI

Owns: core/db.py, sql/, loader/, engine/, ai/, generator/, docs/policies/, pages/6_AI.py, pages/7_Admin.py, CONTRACT.md.
Never edit: app.py, core/auth.py, core/ui.py, pages/1–5 (Lane B). Need a change there → tell the user.

Run each step as its own prompt. Start every Claude Code session with:
"Read CLAUDE.md, PROJECT_BRIEF.md and this lane file. Restate the step, list the facts you will use with their source, list anything unclear as questions, and wait for my answers before coding."

| # | Step | Done when | Hand-off |
|---|---|---|---|
| A0 | `loader/build_duckdb.py`: load the 20 CSVs into `data/srtm.duckdb` schema CORE with the table names in PROJECT_BRIEF §6 (correct types: dates, timestamps, booleans). | Row counts printed and equal to the CSVs; `SELECT * FROM CORE.VISIT_LOG LIMIT 3` shows proper types. | Send Ashish the command so he can build the same file. |
| A1 | `CONTRACT.md`: (a) exact columns + types of the 10 APP tables (from docs/app_generated_data.md if present, else PROJECT_BRIEF §6 – ask if unsure); (b) every engine/ and ai/ function the pages need – name, inputs, return shape, one example from our data. Keep it short. | User approves it. | **Commit and send to Ashish immediately – Lane B depends on it.** |
| A2 | `core/db.py` (DuckDB now, Snowflake later per CLAUDE.md), `sql/02_app_tables.sql`, `sql/03_views.sql` (V_SCOPE, V_DSR_DAY incl. 66% target, V_TSE_DAY incl. market day, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY), insert ESCALATION_RULE R1–R6 and new CONFIG_THRESHOLD key DSR_MIN_COMPLETION_PCT=0.66. | Script runs twice without errors or duplicates; V_SCOPE for AS003 returns 4 rows (AS003, TS003, DS005, DS006); V_DSR_DAY shows DS006 below 66% on most Dec days. | Tell Ashish which views exist. |
| A3 | `engine/`: demo clock; validate_visit; plan approve/edit/reject + check-in lock; checklist build/tick/close; tasks; nudges; messages incl. @mentions; notifications; escalation sweep R1–R6 with Gmail email + logs; run_job('0730'/'1100'/'1900'); advance_day. Reuse `engine/replan.py`. Tests in tests/ for each rule. | `pytest -q` green; DS005 check-in 300 m away → Flagged "outside geo-fence"; running 07:30 twice creates one escalation, one email. | Update CONTRACT.md only if Ashish agreed. (Humans commit/push; Claude never does.) |
| A4 | `ai/llm.py` (Groq→Gemini→Ollama→Cortex switch, retry, cache), `ai/summary.py` (numbers from views → 3–5 bullets → number guard → AI_SUMMARY), `ai/ask.py` (router: numbers → text-to-SQL on views wrapped by V_SCOPE, LIMIT 200, read-only; rules → RAG), `ai/rag.py` + 5–6 short `docs/policies/*.md` written from PROJECT_BRIEF §4 only, `pages/6_AI.py`, `pages/7_Admin.py`. | 10 test questions answered correctly with SQL shown; a summary for GT001 mentions DS008/DS006 with correct numbers; "What is the geo-fence rule?" cites the policy file. | — |
| A5 (Mon) | `generator/workflow_seed.py`: pre-fill 1–10 Dec app tables (checklists, a few tasks, messages with @mentions, escalations + emails), incl. DS005's 10 Dec plan escalated TS003→AS003. | Screens show realistic history for every role. | — |
| A6 (Mon/Tue) | `loader/push_to_snowflake.py` + "Test Snowflake connection" on Admin page (only builds; runs when credentials exist). | Works with empty credentials (shows a clear "not configured" message). | — |
| Review | After each step: fresh session + docs/REVIEW_PROMPT.md. | Reviewer finds nothing serious. | — |
