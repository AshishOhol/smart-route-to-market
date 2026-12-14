# Smart RTM POC: coverage of the enhancement brief, phases 0 to 16

Status as of Mon 14 Dec 2026. All data is synthetic. Demo clock 10 Dec 2026 12:00.

Legend. Status: Done / Basic / Not started. N/A = a process step, not a build item. UNKNOWN = could not be proved from the repo. "(per team lead, not checked in the repo)" = stated by the team lead; the repo cannot prove it. Lands: Done (pushed), Tue 15 Dec, Wed 16 Dec, Thu 17 Dec, Fri 18 Dec, Not this week, to agree, N/A. Dates are for basic versions only.

| Phase | What the brief asks | Status | What exactly is basic or missing | Owner | Lands |
|---|---|---|---|---|---|
| 0 Understand the prototype | Audit what exists, with an assessment table | Done | `docs/poc_assessment.md` (in origin/veeru-panel-v2). | Veeru | Done (pushed) |
| 1 Business domain | Hierarchy, personas, KPIs | Done | Hierarchy and 23 personas (`data/hierarchy_master.csv`, `docs/policies/roles.md`); KPI logic in `docs/kpi_calculations.md`, `docs/policies/glossary.md`. | Veeru | Done (pushed) |
| 2 Integrated data model | One linked model across sales, visits, attendance, actions | Basic | The 20 CORE and 10 APP tables are final and reused (`docs/data_model.md`, ER images). Three datasets of the brief do not exist as tables. **AI signals (O):** no table; signals are computed on the fly in `engine/signal_rules.py`, thresholds are in `CONFIG_THRESHOLD`. **Action and assignment tracking (P):** partly exists: `APP.TASKS`, `APP.NOTIFICATIONS`, `APP.ESCALATION_LOG`; missing: an action table with an action id, `action_comments`, and the link action to task. **Data-quality and exception records (R):** partly exists: the genuine or invalid result sits on each visit in `VISIT_LOG`, and `CARRY_DROPPED` and `DISTRIBUTOR_CLAIM` hold some exceptions; checks run as tests (`tests/test_data_quality.py`, `docs/data_quality.md`), not stored; missing: an exception table. New tables go in through `loader/apply_sql.py` (its `FILES` list holds only `sql/02`, `03`, `04`). | Veeru | Tue 15 Dec |
| 3 Causally connected data and scenarios | Data built from the brief's 16 scenarios | Basic | **4 of 16 scenarios present, no scenario config file** (our count is also 4, see table C). No `scenarios.yaml` or scenario event table in the repo. Existing data is reused with no new generation. | Veeru | Not this week |
| 4 Central KPI engine and dictionary | One place that defines every KPI | Basic | 13 `V_KPI_*` views (`sql/04_kpi_views.sql`), `engine/kpi.py`, `engine/executive.py`. No KPI dictionary exists. KPI functions per role (RSM, ASM, TSE, DSR) not started; signatures first. | Veeru | Wed 16 Dec for the KPI view and a basic KPI dictionary (main KPIs only); Fri 18 Dec for other roles |
| 5 Root-cause analysis | Outcome, driver, cause, entities, intervention | Basic | Built: `engine/executive.py: cards()` returns five cards (what happened, why, so what, now what) from fixed text templates, no model. **Not started:** the drill-down National, Cluster, Region, Area, Territory, Distributor, Employee, Outlet; "contributions reconcile to the overall total" (brief section 5.3); sales variance decomposition and waterfall. | Veeru | Not this week |
| 6 AI signals, next best actions, forecast | Detect signals, rank actions, forecast | Basic | Built: `top_actions` computed on the fly (`engine/actions.py`) with placeholder ranking weights and fixed text, no model rewording. Forecast: run-rate baseline plus intervention estimate (`impact_figures`), labelled ESTIMATE, DEMO rupee values. **Signals: 6 of 12 signal types** (table D). **Not started:** market-working forecast, outlet coverage forecast, billing target achievement forecast, next-month forecast (team decision). | Veeru | Wed 16 Dec for the run-rate forecast (already computed in `impact_figures`; the Wed 16 Dec date is the team lead's); Thu 17 Dec for more signal types that use data we already have; Not this week for the remaining signal types, the market-working, coverage and billing-target forecasts and the next-month forecast |
| 7 Role dashboards | A dashboard story per role | Basic | Direction F is the agreed look (cited in `core/ui.py` line 17, `core/charts.py` line 8). RSM, ASM, TSE and DSR use the existing scoped pages (`pages/8_Dashboard.py` Today and Month sections) (per team lead, not checked in the repo). The executive blocks (`core/exec_blocks.py`) are drawn for GT and CH only and still use stand-in data (`USE_STAND_IN = True`, `core/mock.py`). | Ashish | Fri 18 Dec |
| 8 Frontend and visual fidelity, beat map | Screens match the design; a beat map | Basic | The brief's suggested palette (#15104D, #005A9C, #008FCB, #673AB7 and others) differs from Direction F (per team lead, not checked in the repo). Beat map not started: no `pydeck` or `st.map` in `pages/` or `core/`. | Ashish | Thu 17 Dec |
| 9 AI and RAG | Assistant answers from grounded sources | Basic | Built: fixed intents with no model call (`ai/intents.py`, `ai/intents_more.py`), RAG over `docs/policies/*.md` (`ai/rag.py`), model-written SQL stage (`ai/ask.py`, tier "model"), assistant panel (`ai/assistant_panel.py`), number guard (`ai/guard.py`). Not built: the eight predefined functions (`ai/functions.py` absent), the six-part diagnostic answer, the `ASSISTANT_SQL_FALLBACK` setting (named only in `docs/poc_assessment.md`). | Veeru | Tue 15 Dec for the `ASSISTANT_SQL_FALLBACK` setting (with the other settings rows); Thu 17 Dec for the six-part diagnostic answer and the fixed predefined functions (`ai/functions.py`) |
| 10 Assignment, nudges, notifications | Assign actions, comment, remind, notify | Basic | Exists: tasks (`engine/tasks.py`), nudges (`engine/messages.py`), bell notifications (`engine/notifications.py`), escalation emails. `assigned_tasks` is read-only (comment always empty, "Accepted" never shown). Not started: `assign_action`, `comment_action`, `mark_action_done`, `action_comments`, `remind_task`, `comment_task`, `accept_task`. | Veeru | Tue 15 Dec for the tables; Thu 17 Dec for saving actions |
| 11 Backend architecture | Layers, diagram, dependencies | Basic | Layers are real (`core/db.py`, `engine/`, `ai/`, `sql/`, `loader/`; `DB_MODE`). Text only (`docs/poc_assessment.md` section 1); no architecture diagram file. Dependencies: `requirements*.txt`. | Veeru | Fri 18 Dec for a simple one-page architecture diagram |
| 12 Validation and reconciliation | Figures re-computed and reconciled | Basic | `tests/test_audit_figures.py`, `engine/verify.py` with `tests/test_verify.py`, `tests/test_data_quality.py`, `validate_csv.py`. No reconciliation test for decomposition, forecast or scenarios (not built). Last full run, 14 Dec: 2,221 passed, 2 failed, 12 skipped, 1 xfailed (the two failures are listed under table B). | Veeru | Fri 18 Dec |
| 13 Implementation sequence | Order of work | N/A | A process step, not a build item. | Veeru | N/A |
| 14 Deliverables | The 12 deliverables | Basic | See table A. | Veeru | Tue 15 Dec for the run notes and reset command; Fri 18 Dec for the rest (including the Ollama start step) |
| 15 Acceptance criteria | The five acceptance groups | Basic | See table B. | Veeru | Fri 18 Dec: table B re-checked with the final full-suite count |
| 16 Working rules | Plan first, facts first, one source of truth, tests; rule 11: demo data is tagged | Done (DEMO DATA tag) | Rules in `CLAUDE.md`, `docs/working_assumptions.md`. Rule 11: the tag "DEMO DATA" with the demo clock is in the brand bar (`core/ui.py` line 777, `_brand_html`). That every page shows the bar was not checked. | Veeru | Done (pushed) |

## A. Phase 14: the 12 deliverables

| # | Deliverable | Status | Evidence, and what is missing |
|---|---|---|---|
| 1 | Existing Prototype Assessment | Done | `docs/poc_assessment.md`. |
| 2 | Gap Analysis | Done | `docs/poc_assessment.md` section 4. |
| 3 | Architecture (DuckDB, Python, Ollama, RAG, Streamlit) | Basic | Text description in `docs/poc_assessment.md` section 1; Ollama only as a provider in `ai/llm.py`; RAG in `ai/rag.py`. No diagram file. |
| 4 | Data Model (inventory, grain, keys, columns, generation logic) | Basic | `docs/data_model.md` and three ER images in `docs/images/`. CORE tables have no keys. New tables not included. Grain of every table stated: UNKNOWN. |
| 5 | Synthetic Data Generator | Basic | `generator/` (`run_all.py`, `masters.py`, `simulate.py`, `derived.py`, `workflow_seed.py`), seed in `config/config.yaml`. No scenario layer. |
| 6 | DuckDB Implementation (scripts, views, validation queries) | Basic | `loader/build_duckdb.py`, `loader/apply_sql.py`, `sql/02`, `03`, `04`, `tests/test_views.py`, `tests/test_build_duckdb.py`. No migration script for the new tables. |
| 7 | Business Logic Engine (KPIs, root cause, financials, forecast) | Basic | `engine/kpi.py`, `engine/executive.py`. No KPI dictionary, decomposition or next-month forecast. |
| 8 | AI Architecture (Ollama, knowledge documents, retrieval, grounded Q&A) | Basic | `ai/llm.py` (Ollama among four providers), 20 knowledge files in `docs/policies/`, `ai/rag.py`, `ai/guard.py`. Grounded answers from predefined functions not built. |
| 9 | Recommendation Engine (signals, actions, owner, nudges) | Basic | `engine/signal_rules.py`, `engine/actions.py: top_actions` (owner rule included), `engine/messages.py` nudges. Action tables and action-to-task link not built. |
| 10 | Frontend | Basic | `pages/1` to `8`, `core/ui.py`, `core/charts.py`, `core/exec_blocks.py`. Beat map not started; executive blocks on stand-in data. |
| 11 | Testing (data, calculations, AI grounding, role access, interactions) | Basic | Data: `tests/test_data_quality.py`. Calculations: `test_audit_figures.py`, `test_executive.py`, `test_actions.py`. AI grounding: `test_ai.py`, `test_verify.py`. Role access: `test_scope_ch.py`, `test_auth.py`. Interactions: `test_my_day.py`, `test_dashboard.py`. Last full run, 14 Dec: 2 failed (below). |
| 12 | Run Instructions (install, generate, update DuckDB, Ollama, Streamlit, test, tunnel) | Basic | `HOW_TO_RUN.txt`, `README.md` sections 2 to 9, `PUBLIC_DEMO_GUIDE.md` (tunnel with cloudflared). No Ollama start step in `HOW_TO_RUN.txt` (Fri 18 Dec). The `NOTES.md` run section for the new work and the reset command are Not started (Tue 15 Dec). |

## B. Phase 15: acceptance groups

No criterion is claimed as met unless a test or file proves it. Last full run, 14 Dec: 2 failures. `tests/test_exec_blocks.py::test_the_gt_stand_in_is_the_sheet_unchanged` (the stand-in in `core/mock.py` lacks the chips now in the sheet) and `tests/test_metrics.py::test_independent_views_sum_to_the_raw_truth[V_VISIT_QUALITY]` (view 14,072 vs raw 14,071). Cause: an open demo check-in (VS0014072) in the local demo database, not a code fault; it fails on a clean checkout of the code with that database (per team lead, not checked in the repo). The repo is consistent with this: `docs/data_quality.md` describes VS0014072 as the open "Check in 300 m away" demo visit, and `data/visit.csv` ends at VS0014071 (14,071 rows). The database itself was not read.

| Group | Can be shown now (evidence) | Cannot be shown now |
|---|---|---|
| Data | CSV checks (`validate_csv.py`, `tests/test_data_quality.py`); fixed seed in `config/config.yaml`; audit figures re-derived in `tests/test_audit_figures.py`. | Brief's scale; the other 12 scenarios; scenario reset. "Same rows on a second run" not checked: UNKNOWN. |
| Business intelligence | KPI views and `engine/kpi.py`; five cards and Top-5 actions with tests and real samples in `docs/samples/`. | KPI dictionary; variance decomposition, waterfall, drill-down; the extra forecasts; reconciliation of those. |
| AI | Intents, RAG with policy citation, number guard (`ai/guard.py`, `ai/rag.py`, `ai/intents.py`); tests `tests/test_ai.py`, `tests/test_verify.py`. | The eight predefined functions; six-part diagnostic answer; the SQL-fallback setting. |
| Frontend | Role pages and dashboards for six roles (`pages/1` to `8`); executive blocks for GT and CH on stand-in data. | Beat map; executive blocks on live data; match to the brief's palette. |
| Technical | DuckDB build and apply scripts, one DB interface (`core/db.py`), Streamlit app, tests folder, tunnel guide. | Architecture diagram; run notes for the new work; a green full suite (2 failures). |

## C. Phase 3: scenarios found in the repo

The brief's 16 scenarios are not in the repo; we matched by the names given. The repo has 13 planted stories (`README.md` section 8, S-1 to S-13) and 4 documented scenarios (`docs/poc_assessment.md` section 5). Matches: DSR absent so beats skipped (S-4, S-5); low billing coverage in a cluster (CL002); orders not invoiced (S-11, scenario 3); suspicious visit geolocation (S-9). That is 4, as the team lead said. The match is our reading; partial overlaps (S-8 falling lines per order, S-1 TSE with no market days) were not counted.

## D. Phase 6: signal types (brief's 12) against `engine/signal_rules.py`

| Covered (6) | Not covered (6) |
|---|---|
| Attendance deterioration (`absent_days`; absence runs only, no trend) | Declining distributor productivity |
| Market-working gaps (`no_market_day_streak`) | Outlet coverage deterioration |
| Cluster performance deterioration (`run_rate_gap` grouped by cluster, partial) | Billing conversion decline |
| Sales target shortfalls (`run_rate_gap`) | High-value uncovered outlets |
| MJP adherence problems (`adherence_floor`) | Missed beat execution |
| Potential visit anomalies (`invalid_visits`) | Recoverable month-end opportunities |

Our count is 6 of 12, the same as the team lead's. The code has one more rule, `outside_app_rate`, that is not among the brief's 12.

## Decisions for the manager

1. **Scale.** The prototype has 1,000 outlets, 40 beats, 23 personas, 2 clusters (CL001, CL002), 4 regions (RSMs) and 4 areas (ASMs). The brief suggests 25,000 to 40,000 outlets, 500 to 800 DSRs, 6 clusters, 12 to 18 regions and 30 to 45 areas, and also says to keep the existing data if practical. We propose to keep it. Please confirm.
2. **Reporting period.** The brief says October 2026. The app reads a configurable date; the demo clock is 10 Dec 2026 and current figures cover 1 to 9 Dec (7 of 22 working days). Which period should the demo show?
3. **Rupee values and weights.** Four DEMO values are placeholders: the cost of one person-day in the field (FIELD_COST_PER_PERSON_DAY, 2,500), the share of potential sales that is realised (SALES_REALISATION_RATE, 0.6), the share of sales lost when there is no TSE in the market (SALES_LOSS_WITHOUT_TSE, 0.10) and the share of the gap an intervention recovers (INTERVENTION_RECOVERY_PCT, 0.5). The Top-5 ranking weights (25/20/15/15/10/10/5) are placeholders too. Please give real values or accept them as labelled estimates.
4. **Forecast method.** Only the run-rate baseline plus an intervention estimate is planned (Wed 16 Dec); the next-month forecast and the other forecasts are Not this week. Choose a method or drop it.
5. **Model-written SQL.** Keep it as a labelled fallback (recommended) or remove it, since the brief prefers predefined functions.
6. **TSE market day.** Today `MIN_VISITS_MARKET_DAY` = 10 applies to every role (`data/config_threshold.csv`). The engine also reads `MIN_VISITS_MARKET_DAY_DSR` and `MIN_VISITS_MARKET_DAY_TSE`; they are not in `CONFIG_THRESHOLD` yet and fall back to 10 each (`docs/working_assumptions.md`). TS004 shows 0 market days of 7 while present every day. What should a TSE market day be?
7. **Visits with no plan.** Two different figures both equal 264, and they must not be added or compared. (a) All time, TSE visits with no plan: 264 (TS001 83, TS002 76, TS003 64, TS004 41), all genuine, all "No order". (b) For 1 to 9 Dec, genuine TSE visits: 264 = 234 in plan + 30 not in plan. What do the no-plan visits mean, and do they count toward adherence? Until answered the app shows them as a neutral count (`docs/working_assumptions.md` section 4).
8. **The 66% threshold.** `MIN_MARKET_DAY_PCT` = 0.66 (`data/config_threshold.csv`). Should it stay at 66%, or move to an 80 or 85% target? The repo holds no 80 or 85% target; that figure is the question, not a fact.
