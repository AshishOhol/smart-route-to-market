# Lane B – Ashish: app screens and deployment

Owns: app.py, core/auth.py, core/ui.py, pages/1_My_Day.py, 2_Plans.py, 3_Tasks.py, 4_Team.py, 5_Messages.py, .streamlit/config.toml (theme), deployment.
Never edit: core/db.py, sql/, loader/, engine/, ai/, generator/, pages 6–7 (Lane A). Need something from them → tell the user; use a mock meanwhile.

Start every Claude Code session with:
"Read CLAUDE.md, PROJECT_BRIEF.md and this lane file. Restate the step, list the facts you will use with their source, list anything unclear as questions, and wait for my answers before coding."

Until CONTRACT.md arrives, read data directly from the CSVs in data/ (read-only) for the screens, behind one small `core/mock.py` you own; replace with CONTRACT.md functions in B4.

| # | Step | Done when |
|---|---|---|
| B0 | Set up: Python venv, `pip install -r requirements.txt` (+ streamlit, duckdb, bcrypt), `.streamlit/secrets.toml` from the example (your own keys), run `python generator/run_all.py` + `python validate_csv.py` (25/25 PASS). | Same data as Veeru. |
| B1 | `app.py`, `core/auth.py` (login on USER_ACCOUNT, bcrypt, role + scope in session), `core/ui.py` (header with name/role, bell with unread count refreshing ~20 s, notification list, nudge dialog), pages 1–5 as skeletons shown by role (DSR/TSE land on My Day; leaders on Team). | gt001, ch002, rs003, as003, ts003, ds005 (Demo@123) each log in and see only their pages; wrong password rejected. |
| B2 | `pages/1_My_Day.py`: checklist first; for DSR/TSE the day's outlets (carry-overs on top, badge), progress toward 66% (DSR) or 10 visits (TSE); per outlet "Check in at outlet" / "Check in 300 m away" → Valid / Flagged with reason; record Order / No order; skip with reason; Close day; locked banner when plan is Pending ("Waiting for TSE approval"). | Works for ds005 and ts003 with mock data. |
| B3 | `2_Plans` (TSE/ASM: list Pending plans; approve, remove/add/reorder outlets, reject with note), `3_Tasks` (assign only to people below, due time; done/snooze/escalate), `4_Team` (team table: checklist %, 66% target hit, invalid visits, drill-down to a person's day), `5_Messages` (threads; @ name picker; nudge; Send as email). | Each page loads for every role that should see it and is hidden for others. |
| B4 | Replace mocks with CONTRACT.md functions (once Lane A delivers). Run every page as each role; fix errors in your files only; report Lane A bugs to the user. | No errors across 6 roles; end-to-end test in PROJECT_BRIEF passes for your screens. |
| B5 (Tue) | Deployment: requirements.txt complete, Streamlit Community Cloud private app from the GitHub repo, DB_MODE=duckdb, secrets entered in the Cloud settings, invite viewers. | Link opens on another laptop; login works; demo flow runs. |
| Review | After each step: fresh session + docs/REVIEW_PROMPT.md. | Reviewer finds nothing serious. |

UI rules: Streamlit widgets only; light theme colours via .streamlit/config.toml; every page starts with `require_login()`; no business rules in pages (they call engine/ functions); never show passwords or keys.
