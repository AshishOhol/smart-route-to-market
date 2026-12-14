# Smart RTM POC: coverage of the enhancement brief, phases 0 to 16

Status as of Mon 14 Dec 2026. All data is synthetic. Demo clock 10 Dec 2026 12:00.

Legend. Status: Done / Basic / Not started. N/A = a process step, not a build item. UNKNOWN = could not be proved from the repo. Lands: Done (pushed), Tue 15 Dec, or to agree. Tue 15 Dec is the only agreed date: the action tables, the reset command for the scenario tables, and the run section in `NOTES.md`.

| Phase | What the brief asks | Status | What exactly is basic or missing | Owner | Lands |
|---|---|---|---|---|---|
| 0 Understand the prototype | Audit what exists, with an assessment table | Done | `docs/poc_assessment.md` (in origin/veeru-panel-v2). | Veeru | Done (pushed) |
| 1 Business domain | Hierarchy, personas, KPIs | Done | Hierarchy and 23 personas (`data/hierarchy_master.csv`, `docs/policies/roles.md`); KPI logic in `docs/kpi_calculations.md`, `docs/policies/glossary.md` (all in origin). | Veeru | Done (pushed) |
| 2 Integrated data model | One linked model across sales, visits, attendance, actions | Basic | The existing 20 CORE and 10 APP tables are final and reused (`docs/data_model.md`, ER images in `docs/images/`). Scenario effects will be new tables added through `loader/apply_sql.py`, whose `FILES` list holds only `sql/02`, `03`, `04`. The action tables are not created yet. | Veeru | Tue 15 Dec |
| 3 Causally connected data and scenarios | Data built from declared scenarios | Basic | Existing data is reused, with no new generation. Planted stories exist in the history (`README.md` section 8). There is no scenario config file and no scenario event table in the repo. | Veeru | to agree |
| 4 Central KPI engine and dictionary | One place that defines every KPI | Basic | 13 `V_KPI_*` views (`sql/04_kpi_views.sql`), `engine/kpi.py`, `engine/executive.py`. No KPI dictionary exists. KPI functions per role (RSM, ASM, TSE, DSR) are not started; signatures first. | Veeru | to agree |
| 5 Root-cause analysis | Outcome, driver, cause, entities, intervention | Basic | `engine/executive.py: cards()` returns five cards (what happened, why, so what, now what) from fixed text templates, no model. No sales variance decomposition and no waterfall. | Veeru | to agree |
| 6 AI signals, next best actions, forecast | Detect signals, rank actions, forecast | Basic | Six signal rules grouped by person (`engine/signal_rules.py`); `top_actions` computed on the fly (`engine/actions.py`) with placeholder ranking weights and fixed text, no model rewording. Forecast is a run-rate baseline plus an intervention estimate (`impact_figures`), labelled ESTIMATE; rupee values are DEMO. No next-month forecast (Ashish's decision). | Veeru | to agree |
| 7 Role dashboards | A dashboard story per role | Basic | `pages/8_Dashboard.py` has Today and Month sections for the six roles. The executive blocks (`core/exec_blocks.py`) are drawn for GT and CH only and still use stand-in data (`USE_STAND_IN = True`, `core/mock.py`). Whether the RSM, ASM, TSE and DSR screens match the brief's story: UNKNOWN. | Ashish | to agree |
| 8 Frontend and visual fidelity, beat map | Screens match the design; a beat map | Basic | Streamlit pages exist. Beat map not started (no `pydeck` or `st.map` in `pages/` or `core/`). Match to the manager's visual design: UNKNOWN (no design file in the repo). | Ashish | to agree |
| 9 AI and RAG | Assistant answers from grounded sources | Basic | Built: fixed intents with no model call (`ai/intents.py`, `ai/intents_more.py`), RAG over `docs/policies/*.md` (`ai/rag.py`), model-written SQL stage (`ai/ask.py`, tier "model"), assistant panel (`ai/assistant_panel.py`), number guard (`ai/guard.py`). Not built: the eight predefined functions (`ai/functions.py` absent), the six-part diagnostic answer, the `ASSISTANT_SQL_FALLBACK` setting (named only in `docs/poc_assessment.md`). | Veeru | to agree |
| 10 Assignment, nudges, notifications | Assign actions, comment, remind, notify | Basic | Exists: tasks (`engine/tasks.py`), nudges (`engine/messages.py`), bell notifications (`engine/notifications.py`), escalation emails. `assigned_tasks` is read-only (comment always empty, "Accepted" never shown). Not started: `assign_action`, `comment_action`, `mark_action_done`, `action_comments`, `remind_task`, `comment_task`, `accept_task`. | Veeru | Tue 15 Dec for the tables; rest to agree |
| 11 Backend architecture | Layers, diagram, dependencies | Basic | Layers are real (`core/db.py`, `engine/`, `ai/`, `sql/`, `loader/`; `DB_MODE`). Described in text only (`docs/poc_assessment.md` section 1); no architecture diagram file. Dependencies: `requirements*.txt`. | Veeru | to agree |
| 12 Validation and reconciliation | Figures re-computed and reconciled | Basic | `tests/test_audit_figures.py`, `engine/verify.py` with `tests/test_verify.py`, `tests/test_data_quality.py`, `validate_csv.py`. No reconciliation test for variance decomposition, forecast or scenarios, because they are not built. | Veeru | to agree |
| 13 Implementation sequence | Order of work | N/A | A process step, not a build item. | Veeru | N/A |
| 14 Deliverables | The 12 deliverables | Basic | See table A below. | Veeru | Tue 15 Dec for the run section and reset command; rest to agree |
| 15 Acceptance criteria | The five acceptance groups | Basic | See table B below. | Veeru | to agree |
| 16 Working rules | Plan first, facts first, one source of truth, tests | Done | `CLAUDE.md`, `docs/working_assumptions.md`; tests for every engine and ai function. | Veeru | Done (pushed) |

## A. Phase 14: the 12 deliverables

| # | Deliverable | Status | Evidence, and what is missing |
|---|---|---|---|
| 1 | Existing Prototype Assessment | Done | `docs/poc_assessment.md`. |
| 2 | Gap Analysis | Done | `docs/poc_assessment.md` section 4. |
| 3 | Architecture (DuckDB, Python, Ollama, RAG, Streamlit) | Basic | Text description in `docs/poc_assessment.md` section 1; Ollama exists only as a provider in `ai/llm.py`; RAG in `ai/rag.py`. No diagram file. |
| 4 | Data Model (inventory, grain, keys, columns, generation logic) | Basic | `docs/data_model.md` and three ER images in `docs/images/`. CORE tables have no keys. New tables (actions, scenarios) not included. Whether grain is stated for every table: UNKNOWN. |
| 5 | Synthetic Data Generator | Basic | `generator/` (`run_all.py`, `masters.py`, `simulate.py`, `derived.py`, `workflow_seed.py`), seed in `config/config.yaml`. No scenario layer. |
| 6 | DuckDB Implementation (scripts, views, validation queries) | Basic | `loader/build_duckdb.py`, `loader/apply_sql.py`, `sql/02`, `03`, `04`, `tests/test_views.py`, `tests/test_build_duckdb.py`. No migration script for the new tables. |
| 7 | Business Logic Engine (KPIs, root cause, financials, forecast) | Basic | `engine/kpi.py`, `engine/executive.py`. No KPI dictionary, no decomposition, no next-month forecast. |
| 8 | AI Architecture (Ollama, knowledge documents, retrieval, grounded Q&A) | Basic | `ai/llm.py` (Ollama among four providers), 20 knowledge files in `docs/policies/`, `ai/rag.py`, `ai/guard.py`. Grounded answers from predefined functions not built. |
| 9 | Recommendation Engine (signals, actions, owner, nudges) | Basic | `engine/signal_rules.py`, `engine/actions.py: top_actions` (owner rule included), `engine/messages.py` nudges. Action-to-task link and action tables not built. |
| 10 | Frontend | Basic | `pages/1` to `8`, `core/ui.py`, `core/charts.py`, `core/exec_blocks.py`. Beat map not started; executive blocks on stand-in data. |
| 11 | Testing (data, calculations, AI grounding, role access, interactions) | Basic | Data: `tests/test_data_quality.py`. Calculations: `tests/test_audit_figures.py`, `test_executive.py`, `test_actions.py`. AI grounding: `tests/test_ai.py`, `test_verify.py`. Role access: `tests/test_scope_ch.py`, `test_auth.py`. Interactions: `tests/test_my_day.py`, `test_dashboard.py`. The full-suite result is not read for this page, so "all green": UNKNOWN. |
| 12 | Run Instructions (install, generate, update DuckDB, Ollama, Streamlit, test, tunnel) | Basic | `HOW_TO_RUN.txt`, `README.md` sections 2 to 9, `PUBLIC_DEMO_GUIDE.md` (tunnel with cloudflared). No step for starting Ollama in `HOW_TO_RUN.txt`. The `NOTES.md` run section for the new work and the reset command are Not started. |

## B. Phase 15: acceptance groups

No criterion is claimed as met unless a test or file below proves it. A test existing is not the same as the suite passing; the full-suite result is UNKNOWN here.

| Group | Can be shown now (evidence) | Cannot be shown now |
|---|---|---|
| Data | CSV checks (`validate_csv.py`, `tests/test_data_quality.py`); fixed seed in `config/config.yaml`; audit figures re-derived in `tests/test_audit_figures.py`. | Scale of the brief; scenario-driven causal links; scenario reset. "Same rows on a second run" was not checked here: UNKNOWN. |
| Business intelligence | KPI views and `engine/kpi.py`; five cards and Top-5 actions with tests (`tests/test_executive.py`, `tests/test_actions.py`) and real samples in `docs/samples/`. | KPI dictionary; variance decomposition and waterfall; next-month forecast; reconciliation of those. |
| AI | Intents, RAG with policy citation, number guard (`ai/guard.py`, `ai/rag.py`, `ai/intents.py`); tests in `tests/test_ai.py`, `tests/test_verify.py`. | The eight predefined functions; six-part diagnostic answer; the SQL-fallback setting. |
| Frontend | Role pages and dashboards for six roles (`pages/1` to `8`); executive blocks for GT and CH on stand-in data. | Beat map; executive blocks on live data; visual match to the design (UNKNOWN). |
| Technical | DuckDB build and apply scripts, one DB interface (`core/db.py`), Streamlit app, tests folder, tunnel guide. | Architecture diagram; run instructions for the new work; green full suite (UNKNOWN). |

## Decisions for the manager

1. **Scale.** The prototype has 1,000 outlets, 40 beats, 23 personas, 2 clusters (CL001, CL002), 4 regions (RSMs) and 4 areas (ASMs). The brief suggests 25,000 to 40,000 outlets, 500 to 800 DSRs, 6 clusters, 12 to 18 regions and 30 to 45 areas, and also says to keep the existing data if practical. We propose to keep it. Please confirm.
2. **Reporting period.** The brief says October 2026. The app reads a configurable date; the demo clock is 10 Dec 2026 and current figures cover 1 to 9 Dec (7 of 22 working days). Which period should the demo show?
3. **Rupee values and weights.** Four DEMO rupee values are placeholders: the cost of one person-day in the field (FIELD_COST_PER_PERSON_DAY, 2,500), the share of potential sales that is realised (SALES_REALISATION_RATE, 0.6), the share of sales lost when there is no TSE in the market (SALES_LOSS_WITHOUT_TSE, 0.10) and the share of the gap recovered by an intervention (INTERVENTION_RECOVERY_PCT, 0.5). The Top-5 ranking weights (25/20/15/15/10/10/5) are placeholders too. Please give real values or accept them as labelled estimates.
4. **Forecast method.** Only a run-rate baseline plus an intervention estimate is built; no next-month forecast. Choose a method or drop it.
5. **Model-written SQL.** Keep it as a labelled fallback (recommended) or remove it, since the brief prefers predefined functions.
