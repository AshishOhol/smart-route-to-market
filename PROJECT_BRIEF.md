# PROJECT BRIEF – Smart RTM POC (memory transfer)

Read this whole file before doing anything. It is the complete context of the project as agreed by the team up to Fri 4 Dec 2026. If something you need is not here, in CLAUDE.md, CONTRACT.md or docs/, ASK – do not assume.

## 0. How you must work (non-negotiable)
1. **Facts first.** Before any task, restate the task in 2–3 lines and list the facts you rely on, each with its source file (e.g. "geo-fence 100 m – PROJECT_BRIEF §4").
2. **Ask, don't assume.** If a fact, name, rule, column, file or decision is missing or two sources disagree, STOP and ask the user one clear question. Do not guess, do not pick a "reasonable default", do not invent tables, columns, features or data.
3. **No over-building.** Build only what the task asks, the simplest way that meets the rules. No extra features, frameworks, abstractions or "nice to haves".
4. **Plan, then wait.** For anything bigger than a one-file fix: show a short plan (files, functions, data, test) and wait for "go".
5. **Prove it.** Run what you write, show real output, run tests. Never say "should work".
6. **Stay in your lane.** Only touch the files your lane owns (§9). Needing something from the other lane = ask the user; never edit their files.
7. **Git is human-only.** Never commit, push, merge, rebase or open PRs; never add Co-Authored-By/"Generated with" lines. List changed files + a suggested commit message; Veeru/Ashish commit and push themselves.
8. **Never** name the client company in code, comments, docs or UI. Say "the company" / "the client".

Source precedence when things conflict: **CLAUDE.md > PROJECT_BRIEF.md > CONTRACT.md > docs/LANE_*.md > other docs/**. Older docs in docs/ mention FastAPI, HTML/JS, JWT, Snowflake-first, Cortex-first, a phone-style page, "misses ≥ 3 outlets" escalation and 24 signals – **all of these are superseded** (see §8).

## 1. What this is
- KPMG consulting proof of concept (POC) for an FMCG company's **Smart Route-to-Market** (general-trade field sales).
- Goal: a web app where every role sees a **checklist of the day's work**, field **visits are verified by geotag**, **missed outlets are re-planned** into tomorrow with **human approval**, work moves up/down the hierarchy with **tasks, nudges, chat, notifications and automatic escalation emails**, and leaders get an **AI executive summary** and can ask questions.
- Team: Veeru (Lane A) and Ashish (Lane B), both building by prompting Claude Code. Ranjana (manager) is exploring a paid Snowflake option; until confirmed we build on local SQL (DuckDB) + Python.
- Timeline: build Fri 4, Mon 7, Tue 8 Dec; test/fix/rehearse Wed 9 Dec (freeze 17:00); manager review after; corrections follow. No weekend work.
- Data is 100% synthetic. Never use real client data with free AI services.

## 2. The hierarchy (23 personas)
Head of GT (GT001) → 2 Cluster Heads (CH001 North & East = CL001, CH002 South & West = CL002) → 4 RSMs (RS001–RS004, 2 per cluster) → 4 ASMs (AS001–AS004, 1 per RSM) → 4 TSEs (TS001–TS004, 1 per ASM) → 8 DSRs (DS001–DS008, 2 per TSE).
- Reporting lines: CH001→RS001, RS002; CH002→RS003, RS004; RS00n→AS00n→TS00n (same number); TS001→DS001, DS002 (Hebbal, Yelahanka; DB001); TS002→DS003, DS004 (Whitefield, Marathahalli; DB002); TS003→DS005, DS006 (Jayanagar, Koramangala; DB003); TS004→DS007, DS008 (Rajajinagar, Malleshwaram; DB004).
- DSRs are employed by distributors (DB001–DB004, one per TSE); everyone else by the company.
- Each DSR has **5 beats** (routes), one per weekday Mon–Fri, **25 outlets per beat** → 40 beats, 1,000 outlets, Bangalore.
- Logins: persona code in lower case (gt001 … ds008), password `Demo@123` (bcrypt hash in USER_ACCOUNT).

## 3. The 9 agreed features (nothing more)
1. **Role-based login and views** – one Streamlit app for all roles; pages/sections by role; DSR and TSE see their checklist first. No phone-style page. Everyone sees only their own team (scope).
2. **Geotag visit verification** (DSR and TSE) – see rules §4. Demo buttons "Check in at outlet" and "Check in 300 m away".
3. **Predefined beat plans + automatic re-plan with approval** – missed outlets go into tomorrow's plan automatically; a changed plan must be approved/edited/rejected by the TSE before the DSR can check in; not approved by 07:30 → escalates to ASM (who can approve).
4. **Daily checklist** for everyone (built 07:30, ticked live, open items → Missed at 19:00); leaders see team completion %.
5. **Assign work and escalate** – assign tasks to anyone below you with a due time; done / snooze / manual escalate one level up.
6. **Nudges + notification pane** – manager nudges anyone below; system nudges; bell with unread count, refresh ~20 s.
7. **In-app chat with @mentions + Send as email** – tagged person gets a notification.
8. **Automatic escalation + email** – rule-based, no manual trigger (rules §4).
9. **AI** – executive summary (LLM writes 3–5 bullets from numbers computed in SQL; reject text containing numbers not in the input) and plain-English questions (text-to-SQL on scoped views; show answer, table and SQL); plus a small **RAG rule book** for policy questions. Not rule-based/templated.

Out of scope: Teams bot, AI voice calls, phone app, push notifications to the field app, the old 24-signal design.

## 4. Business rules (exact values; stored in CONFIG_THRESHOLD / ESCALATION_RULE, never hard-coded)
- **Genuine visit:** distance from outlet ≤ **100 m** AND duration ≥ **3 minutes** AND no mock GPS AND outcome recorded. (5 minutes was discussed and rejected – it stays 3.)
- **DSR daily target:** genuine visits ≥ **66%** of that day's planned outlets (e.g. 17/25, 20/30). Leave/absent days excluded.
- **TSE market day:** TSE's own genuine visits ≥ **10**; market days on ≥ **66%** of working days. (Separate from the DSR rule; unchanged.)
- **Re-plan (19:00):** tomorrow's beat (25) + missed outlets scored by: class weight (A=3, B=2, C=1) + days since valid visit ÷ 7 + days since bill ÷ 7 + times missed this month. Carry-overs first, **cap 30**, carry-overs from another beat only within **2 km** of tomorrow's beat centre (others wait for their own beat). Any changed plan = Pending until TSE approves. Already coded in `engine/replan.py`.
- **Move-day suggestion:** outlet "Shop closed" on its beat day twice → suggest moving it to another beat (TSE decides).
- **Escalation rules (proposed, awaiting manager confirmation – build them configurable):**
  R1 task not done by due time → assignee's manager (email);
  R2 nudge not acknowledged in 24 h → one level up (email);
  R3 escalated item open 48 h → next level up, stops at GT001 (email);
  R4 DSR not checked in by 11:00 → TSE (notification only);
  R5 DSR < 66% of plan or ≥ 2 invalid visits in a day → TSE, then ASM after 24 h (email);
  R6 next-day plan not approved by 07:30 → ASM (email).
- Every escalation writes ESCALATION_LOG, NOTIFICATIONS for both people, and EMAIL_LOG; jobs must be idempotent.
- **"Now"** = demo clock, starting AS_OF **2026-12-10 12:00 IST**. Never use the laptop's real date. Jobs 07:30 / 11:00 / 19:00 run from Head of GT admin buttons (+ "Advance to next day").
- Only downward assigning/nudging; chat allowed with manager, team and peers.

## 5. Role responsibilities in the app
| Role | Scope | Checklist / main actions | Receives escalations |
|---|---|---|---|
| Head of GT | everyone | AI summary & questions; assign/nudge anyone; Admin page (jobs, clock, data source) | end of chain (R3) |
| Cluster Head | own cluster | AI summary for cluster; assign/nudge down; team table | from RSM level (R3) |
| RSM | own region | team checklist %; assign/nudge; AI | from ASM level, overdue tasks |
| ASM | own area | approve/edit/reject escalated plans (R6); tasks; chat/email | R6, R5 second step, TSE overdue items |
| TSE | self + 2 DSRs | own checklist first (own visits, ≥10 = market day); approve/edit/reject DSR next-day plans; nudge/assign DSRs | R4, R5, DSR overdue tasks |
| DSR | self | own checklist first: visit 25–30 outlets (carry-overs on top), reach 66%, skip with reason, close day; tasks; chat. Check-in locked while plan Pending | none (gets nudges/tasks) |

## 6. Data (already generated – do NOT regenerate)
- `generator/run_all.py` produced 20 CSVs in `data/` (seed 20261210), 1 Sep – 10 Dec 2026 12:00, 68 working days. `python validate_csv.py` = 25/25 PASS.
- Load names (CSV → table): calendar→CALENDAR, hierarchy_master→HIERARCHY_MASTER, distributor_master→DISTRIBUTOR_MASTER, beat_master→BEAT_MASTER, outlet_master→OUTLET_MASTER, sku_master→SKU_MASTER, outlet_universe→OUTLET_UNIVERSE, user_account→USER_ACCOUNT, config_threshold→CONFIG_THRESHOLD, **leave→LEAVE_LOG, attendance→ATTENDANCE_LOG, visit→VISIT_LOG, claim→DISTRIBUTOR_CLAIM**, plan_header→PLAN_HEADER, journey_plan→JOURNEY_PLAN, order_line→ORDER_LINE, invoice_line→INVOICE_LINE, targets→TARGETS, carry_dropped→CARRY_DROPPED, move_day_suggestion→MOVE_DAY_SUGGESTION.
- Key counts: 23 personas, 4 distributors, 40 beats, 1,000 outlets, 30 SKUs, 816 attendance, 807 plan headers, 17,289 plan rows, 14,071 visits (97% genuine), 29,893 order lines, 30,426 invoice lines.
- Blank cells = NULL on purpose (e.g. 10 Dec day_end/hours_worked blank because data stops at 12:00; leave/absent rows have no day_start).
- Column-by-column meaning: `docs/features_and_data_dictionary.md` §2 (if present). If a column's meaning is unclear, check the CSV and ask.
- **Planted stories the demo must surface:** TS004 zero market days in Dec; TS002 on leave 4 Dec but has visits; DS004 late starts 7–10 Dec and 50% productivity in Dec; DS006 absent 7–9 Dec and 6 class-C outlets unvisited since 1 Nov (DS006 meets the 66% target on only 2 of 5 working days = 40% in Dec; the 3 absent days 7–9 Dec are excluded from the %); DS005 skipped ≥12 outlets on 3 Dec, Wednesday shop closures → move-day suggestion, and its 10 Dec plan is **Pending** TSE approval; BT034 has 4 permanently closed outlets; DS002 lines per order drop from Nov; DS008 ~25% invalid visits (location mismatch) + 3 mock-GPS visits + Nov claim 1.25× eligible (meets 66% on 14% of Dec days); DB002 ~13% invoices raised outside the app from Nov.
- Percentages for the 66% rule (e.g. "% of Dec days meeting the target") are always over working days only: leave and absent days are excluded, as in V_DSR_DAY.
- App tables (built by the app, not generated): DAILY_CHECKLIST, PLAN_APPROVAL_LOG, TASKS, NOTIFICATIONS, MESSAGES, ESCALATION_RULE, ESCALATION_LOG, EMAIL_LOG, AI_SUMMARY, CHAT_LOG; views V_SCOPE, V_DSR_DAY, V_TSE_DAY, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY. Exact columns: CONTRACT.md (written by Lane A first).

## 7. Tech stack (decided)
| Area | Choice |
|---|---|
| Database | DuckDB file `data/srtm.duckdb` (schemas CORE, APP); Snowflake later by credentials only (DB_MODE switch) |
| App | Streamlit (`app.py` + `pages/`), no separate API/HTML |
| LLM | `ai/llm.py` switch: Groq (default, free) → Gemini (free) → Ollama (offline) → Cortex (only if Snowflake approved) |
| RAG | sentence-transformers all-MiniLM-L6-v2 over `docs/policies/*.md`, top-3 chunks |
| Email | Gmail SMTP app password (default); Snowflake email later |
| Auth | bcrypt + st.session_state |
| Tests | pytest + validate_csv.py |
| Secrets | `.streamlit/secrets.toml` (never commit; template `.streamlit/secrets.toml.example`) |
| Hosting | Streamlit Community Cloud, one private app, DB_MODE=duckdb |
| Code | private GitHub repo; Claude Code (Sonnet to build, Opus for reviews) |

## 8. Decisions log (latest wins)
- Stack moved FastAPI+HTML → **Streamlit**; Snowflake-first → **DuckDB-first** with Snowflake plug-in; Cortex-first → **Groq/Gemini free** with Cortex optional.
- Same desktop page for all roles (no phone page). Visit minimum stays **3 min**. DSR **66%** rule added; escalation R5 now uses it (replaced "misses ≥ 3 outlets").
- Plans are predefined beats; misses re-planned automatically; **hierarchy approval required** before the DSR continues.
- @mentions in chat required. Escalation is automatic by rules; manual escalate also allowed.
- Must be deployable as a shareable link; offline DuckDB mode keeps it working without Snowflake.
- Data is final for now; the 66% rule needs no regeneration.

## 9. Lanes (who owns what)
- **Lane A – Veeru:** `core/db.py`, `sql/`, `loader/`, `engine/`, `ai/`, `generator/`, `docs/policies/`, `pages/6_AI.py`, `pages/7_Admin.py`, `CONTRACT.md`. Details: `docs/LANE_A_VEERU.md`.
- **Lane B – Ashish:** `app.py`, `core/auth.py`, `core/ui.py`, `pages/1_My_Day.py` … `pages/5_Messages.py`, deployment files. Details: `docs/LANE_B_ASHISH.md`.
- Shared (change only after both agree): `CLAUDE.md`, `PROJECT_BRIEF.md`, `CONTRACT.md` (Lane A writes, both approve), `requirements.txt` (add lines, never remove).
- Pages call engine/ai only through CONTRACT.md functions. Until a function exists, Lane B uses a mock that returns the CONTRACT.md example.

## 10. Open questions (ask the user; do not decide)
1. Manager confirmation of escalation rules R1–R6.
2. Whether the TSE market-day rule stays as is.
3. Snowflake paid approval (Ranjana) – until then DB_MODE=duckdb.
4. Any leader-specific targets (none defined now).
