# Smart RTM POC: assessment against the enhancement brief

Written for: the Smart RTM team (Veeru, Ashish, the manager). Read-only audit done on Mon 14 Dec 2026: no code and no data were changed for it.
All data is synthetic and illustrative. Demo clock 10 Dec 2026 12:00 IST; 1,000 outlets, 23 people, 2 clusters, Bangalore.

How facts are tagged: **VERIFIED** = read in the code or queried read-only in `data/srtm.duckdb` today. **PROPOSED** = a design suggestion, not built.
Every new table or file name below is PROPOSED and needs a "go" before it is created (project rule: never invent a table without asking).

---

## 1. Architecture as it is

```
config/config.yaml (seed 20261210, thresholds, holidays)
   -> generator/ (masters, simulate, derived)  -> data/*.csv (20 files)
   -> loader/build_duckdb.py                   -> data/srtm.duckdb, schema CORE (20 tables)   [never re-run: it rebuilds from scratch]
   -> loader/apply_sql.py (sql/02,03,04)       -> schema APP: 10 tables + 19 views             [safe to re-run]
   -> generator/workflow_seed.py               -> demo rows in APP (tasks, nudges, escalations)
core/db.py   one interface (query / execute / write_df), DuckDB now, Snowflake later (DB_MODE)
engine/      business logic, no Streamlit: visits, plans, replan, checklist, tasks, messages, notifications, escalation, jobs, clock, kpi, verify
ai/          summary, ask (router), intents (+more), rag, llm, guard, fit, metrics (off), suggest, assistant_panel (new today)
pages/       1_My_Day .. 5_Messages, 6_AI, 7_Admin, 8_Dashboard (Streamlit, one app, role-based)
```

| Layer | How it works today (VERIFIED) |
|---|---|
| **Data generation** | One RNG seeded from `config.yaml` (`generator/common.py:19`, seed 20261210). `simulate.py` produces attendance, plans, visits, orders; `derived.py` builds invoices, targets, claims. The same seed gives the same CSVs. |
| **DuckDB** | `build_duckdb.py` loads 20 CSVs into CORE with no keys or constraints. `apply_sql.py` runs three hard-coded files (`FILES` list) into APP. APP tables have primary keys; CORE has none (keys hold only "by data check": `docs/data_model.md`). |
| **Business calculations** | In SQL views (`V_DSR_DAY`, `V_SALES_MTD`, `V_KPI_*`) and thin Python in `engine/kpi.py` that reads them. Rules (100 m, 3 min, 66 %, cap 30, 2 km) come from `CONFIG_THRESHOLD`. `engine/verify.py` re-computes figures from raw CORE tables to certify answers. |
| **AI context retrieval** | Two paths. Numbers: about 26 fixed-rule intents (no LLM) in `ai/intents*.py`, then model-written SQL on 18 views wrapped in `V_SCOPE`. Rules and how-to: RAG over `docs/policies/*.md` (`ai/rag.py`; MiniLM embeddings if `sentence-transformers` is installed, else a keyword search; it is not in `requirements.txt`). |
| **LLM** | `ai/llm.py: complete(prompt, system)`; providers groq, gemini, ollama, cortex; one retry then next provider. The model writes: SQL, the 2-3 action lines of the summary, polish of drafts, one RAG combine step. Numbers in model text are checked by `ai/guard.py`. |
| **Streamlit** | `app.py` + `pages/`. Pages only display; they call `engine/` and `ai/`. `core/charts.py` is Altair; there is **no map anywhere** (VERIFIED: no `pydeck` / `st.map` in `pages/` or `core/`). |

Two findings that change the plan (both VERIFIED):

1. **`ai/metrics.py` already is the "predefined parameterised functions" idea** (catalogue of ~15 metrics; the model only returns JSON `{metric, group_by, filters, window}`; code builds the SQL; result reconciled to raw tables). But it is **not wired into `ai_ask`** (no import in `ai/ask.py`) and is off by default (`METRICS_LAYER`). We extend it; we do not start another one.
2. **The data already contains planted scenarios** (section 5). Absences, an outside-app billing spike and a rise in invalid visits are in the history today. The brief's "data built from scenarios" can start by *naming and linking* what is there.

---

## 2. Existing state

| Component | What exists | Reusable | Gap vs the brief | Change needed |
|---|---|---|---|---|
| Data generation | `generator/` (seeded, reproducible), 20 CSVs, scale 1,000 outlets / 23 people | **Partial** | Seed yes; **no scenario config**; scenario events are baked into `simulate.py` rather than declared | New `config/scenarios.yaml` + overlay generator that **adds** rows/tables; do not re-run `run_all.py` over CORE history |
| DuckDB schema | CORE 20 tables (no keys), APP 10 tables + 19 views, `V_SCOPE` recursive | **Yes** | No tables for signals, actions-with-impact, scenarios, forecast, exceptions, KPI dictionary | New `sql/05_*.sql` applied by `apply_sql` (needs its `FILES` list extended) |
| Attendance | `ATTENDANCE_LOG` (816 rows: 778 Present, 20 Leave, 18 Absent), `LEAVE_LOG` (20), views `V_KPI_ATTENDANCE(_MTD)` | **Yes** | Market-working days vs attendance days exist only inside score logic; no explicit "attendance vs market-working" KPI | Define both in the KPI dictionary |
| Beat planning | 807 `PLAN_HEADER`, 17,289 `JOURNEY_PLAN` (Visited 13,417, Missed 3,712, Open 156, Awaiting 4), replan engine, approval flow | **Yes** | No monthly plan table (plan is per day; the weekday beat is in `BEAT_MASTER.weekday_iso`); no skipped-beat KPI | Derive a monthly view; add `beat adherence` metric |
| Business logic | `engine/kpi.py` (team score, today, sales by person), verify layer | **Partial** | No single KPI dictionary; definitions are spread over 3 view files, `kpi.py`, `ai/metrics.py`, `engine/verify.py`. No variance, forecast, root-cause. Financial categories (actual / missed / opportunity / at risk / forecast) do not exist as concepts | Central `engine/kpi_dictionary.py` that the others read |
| RAG | `ai/rag.py`, 20 policy / guide files, confidence floor, file cited | **Yes** | Needs a KPI-dictionary policy file so "what does billing coverage mean" is answered from the same text | Add `docs/policies/kpi-dictionary.md` generated from the dictionary |
| Ollama integration | `ai/llm.py` `_ollama`, 300 s timeout, temp 0, seed 42, fallback chain | **Yes** | Not testable on the Veeru machine (no Ollama). Tests mock `llm.complete` | Keep; add `ai/insight.py` (explain-only) on top |
| Frontend | 9 pages; `6_AI` now thin (uses `ai/assistant_panel.py`); Altair charts | **Partial** | Direction F look (Ashish), floating assistant, beat map, root-cause screen, action list | Lane B |
| Role dashboards | `pages/8_Dashboard.py`: dashboards for all six roles, today + month cards, heat maps | **Yes (data)** / **Partial (brief)** | Built on score/completion, not on the brief's story (what / why / cost / next / who / tracking) | Re-point cards to new functions; Lane B |
| Tasks / nudges / notifications | `TASKS`, `MESSAGES` (nudges, chat), `NOTIFICATIONS`, `ESCALATION_*`, email log; all scoped | **Yes** | No link from an action to a task; no owner suggestion | `engine/actions.py` creates a task through the existing `tasks.create_task` |
| AI assistant | `ai_ask`: intents (no LLM) -> cache -> router -> RAG / model SQL; provenance (`sources`, `highlights`) | **Partial** | Not the brief's six-part diagnostic answer; model SQL path; no "cannot establish cause" rule | See section 4 |
| Validation | 118 data-quality checks, ~800 tests | **Yes** | No scenario or reconciliation tests for decompositions | New tests, Friday |

---

## 3. Dataset inventory (the 18 datasets of the brief)

Grain / keys are from `docs/data_model.md` (CORE keys are "unique by data check", nothing is enforced). Row counts VERIFIED today.

| # | Dataset | Table(s) | Grain | Primary key / foreign keys | Status | What we reuse |
|---|---|---|---|---|---|---|
| 1 | Hierarchy | `HIERARCHY_MASTER`, `V_SCOPE` | person | `persona_code`; `reports_to`, `cluster_code`, `rsm_code`, `asm_code`, `tse_code` | **EXISTS** | 1 GT / 2 CH / 4 RSM / 4 ASM / 4 TSE / 8 DSR. Maps to national / cluster / region / area / territory / employee. |
| 2 | Employees | `HIERARCHY_MASTER`, `USER_ACCOUNT` | person | `persona_code` | **EXISTS** | Same table; no separate HR table needed at this scale |
| 3 | Attendance and leave | `ATTENDANCE_LOG`, `LEAVE_LOG` | person-day | `attendance_id`, `(persona_code, att_date)` | **EXISTS** | 778 Present / 20 Leave / 18 Absent, 1 Sep-10 Dec |
| 4 | Monthly journey plans | `PLAN_HEADER` (+ `BEAT_MASTER.weekday_iso`) | person-day | `plan_header_id` | **PARTIAL** | A monthly view over plan headers is enough (view, not a table) |
| 5 | Beats | `BEAT_MASTER` | beat | `beat_code`; `dsr_code`, `tse_code`, `distributor_code` | **EXISTS** | 40 beats, 8 areas x 5, centre lat/lon (feeds the beat map) |
| 6 | Outlets | `OUTLET_MASTER` | outlet | `outlet_code`; `beat_code`, `dsr_code`, `cluster_code`, `distributor_code` | **EXISTS** | 1,000 (500 per cluster), class A 160 / B 360 / C 480, lat/lon, `monthly_potential` |
| 7 | Planned visits | `JOURNEY_PLAN` | planned outlet-day | `plan_id`; `plan_header_id`, `outlet_code`, `visit_id` | **EXISTS** | `visit_status`, `miss_reason` (e.g. DSR absent 476, DSR on leave 256) already link absence to missed outlets |
| 8 | Actual visits | `VISIT_LOG` | check-in | `visit_id`; `plan_id`, `outlet_code` | **EXISTS** | `is_genuine`, `invalid_reason`, `outcome` (Order 7,890 / No order 6,033 / Shop closed 148) |
| 9 | Orders | `ORDER_LINE` | order line (29,893 rows, 7,890 orders) | `order_line_id`; `order_id` repeats; `visit_id`, `sku_code` | **EXISTS** | Order = group of lines; one order per visit with outcome Order |
| 10 | Invoices | `INVOICE_LINE` | invoice line (30,426 rows, 8,043 invoices) | `invoice_line_id`; `order_id` (686 empty, all `Outside app`) | **EXISTS** | `ordered_qty` vs `invoiced_qty`, `source` App order / Outside app |
| 11 | SKUs | `SKU_MASTER` | SKU | `sku_code` | **EXISTS** | 30 SKUs |
| 12 | Sales targets | `TARGETS` | person-month (48 rows: 32 DSR + 16 TSE) | `(target_month, persona_code)` | **EXISTS, limited** | See below |
| 13 | Historical sales | `ORDER_LINE`, `INVOICE_LINE` | line | as above | **PARTIAL** | Only 1 Sep-10 Dec 2026 (3 full months + 10 days). Enough for a run-rate baseline; **no prior-year**, so no seasonality or year-on-year |
| 14 | Outlet coverage and opportunity | `OUTLET_MASTER.monthly_potential`, `OUTLET_UNIVERSE` (1,400 census shops: 1,000 matched to our outlets, 400 unmatched with an estimated potential), `V_KPI_OUTLETS` | outlet / census shop | `census_id`; `matched_outlet_code` | **PARTIAL** | Potential and census exist; **no coverage KPI** (visited vs billed vs planned) and no opportunity estimate labelled as an estimate |
| 15 | AI signals | none (`ai/fit.py` flags query problems, not business signals) | signal | - | **NEW** | Rules read thresholds already in `CONFIG_THRESHOLD` (`BILLED_DROP`, `LPB_DROP`, `ORDERS_PER_VISIT_DROP`, `OUTSIDE_APP_RATE`, `RUNRATE_GAP`, `NOT_BILLED_DAYS` ...: VERIFIED present, **not yet read by any view**) |
| 16 | Actions and assignments | `TASKS` (+ `PLAN_APPROVAL_LOG`, `ESCALATION_LOG`) | task | `task_id` | **PARTIAL** | Tasks exist; **no action record** (problem, evidence, expected impact, KPI, rank) |
| 17 | Notifications and nudges | `NOTIFICATIONS`, `MESSAGES`, `EMAIL_LOG` | item | ids per table | **EXISTS** | Full bell + nudge + email flow, scoped |
| 18 | Data-quality exceptions | `tests/test_data_quality.py` (118 checks, `docs/data_quality.md`) | check | - | **PARTIAL** | Checks exist as tests; **no table of exceptions the app can show** |

**Sales, orders, invoices, targets: what already exists (VERIFIED in code and DB)**

- `ORDER_LINE` 29,893 rows and `INVOICE_LINE` 30,426 rows (686 with no `order_id`, all `Outside app`) match the figures you gave.
- `TARGETS` 48 rows: 32 DSR + 16 TSE. **No view reads the TSE rows** (`V_SALES_MTD` filters `role = 'DSR'`, `sql/03_views.sql:183`; the only other reader, `engine/verify.py:93`, also filters DSR). Team and cluster targets are the **sum of DSR targets** inside `V_KPI_SALES`.
- `V_SALES_MTD` (per DSR per month: ordered value, invoiced value, bills, billed outlets, target, achievement %) and `V_KPI_SALES` (same, rolled up for every person) already give sales vs target, and the dashboard shows it.
- Month totals (VERIFIED): ordered 12.39 M / 11.14 M / 11.08 M / 3.74 M and invoiced 11.96 M / 10.99 M / 11.48 M / 4.04 M for Sep / Oct / Nov / 1-10 Dec. Target 12,048,600 **every month** (DSR rows and TSE rows each).
- Things the brief will trip over: (a) the target is **identical every month** and the TSE target equals the DSR total, so they carry no information of their own; (b) the target for **billed outlets is 989 of 1,000 outlets** (99 %), which makes "billed outlets" look like a coverage target nobody can miss by much; (c) there is **no cluster or region target row**; (d) double counting: seven KPI views hold a row for every level, so summing a column over a leader's rows overstates by up to 6x (documented in `docs/ai_logic.md` section 10; `ai/fit.py` flags it). The KPI engine must read DSR-grain data only.
- ordered vs invoiced: 208,091 ordered units vs 209,782 invoiced units on invoice lines. 39 orders (181,796) have no invoice, all dated 9-10 Dec, so today they look like invoicing lag, not leakage.

---

## 4. Gap analysis (every capability in the brief)

Depth: **Deep** = the three functions the team chose; everything else is thin.

| Capability | Today | Gap | Thin version for Friday | Depth |
|---|---|---|---|---|
| Linked scenario data | History is linked (visit -> order -> invoice, plan -> miss reason) | No scenario declaration, no impact records | `scenarios.yaml` (3-4 scenarios) + `SCENARIO_EVENT` + impact views over existing rows | thin |
| Central KPI engine and dictionary | KPIs are in views + `kpi.py` + `metrics.py` + `verify.py` | Four places define "score", "visits", "billed" | One dictionary (data, not code) read by metrics, assistant, dashboards; each KPI: name, formula, grain, unit, category, not-to-be-confused-with | thin, but the base of everything |
| Kept-apart definitions (attendance vs market-working days, visits vs productive, orders vs invoices, coverage vs billing coverage, opportunity vs revenue, % vs pp, MTD vs full month) | Partly separate by accident | No labels, no guard | Dictionary field `confused_with` + `unit` (`pct` / `pp`) + `period` (`MTD` / `full month`); tests assert pairs differ | thin |
| Financial categories never merged | Only invoiced and ordered value | Missed billing, estimated opportunity, revenue at risk, forecast do not exist | Five named measures, each with `category` and `is_estimate`; UI label "Estimate" | thin |
| Root-cause analysis | None | Whole chain | Outcome -> KPI -> driver -> issue -> entities -> intervention, rules in Python, **observed vs plausible** flag per link | **deep (1)** |
| Sales variance decomposition | None | Whole thing | One method: **billed outlets x billing frequency x average invoice value** (sums reconcile exactly); drill national -> cluster -> region -> area -> territory -> distributor -> employee -> outlet | thin, inside (1) |
| AI signals | Thresholds in `CONFIG_THRESHOLD`, unused | Detection code | 6-8 deterministic signals reading those thresholds | thin |
| Month-end forecast | Calendar runs to 31 Dec; no forecast | Whole thing | Run rate x remaining working days; baseline vs intervention vs target; intervention range from recoverable items; wording "if recovered", never "will" | thin |
| Next best actions | None | Ranking, record, owner | Action record + documented score (financial impact, severity, urgency, recoverability, number affected, feasibility, evidence confidence) | **deep (2)** |
| Assign, owner suggestion, nudge, notify | Tasks, nudges, bell, email all exist | Owner suggestion; action -> task link | Owner = the nearest manager of the affected entity (from `HIERARCHY_MASTER`), shown as a suggestion the leader confirms | **deep (2)** |
| Role dashboards | Exist for six roles | Not the brief's story | Lane B re-uses `8_Dashboard`, adds the story cards | thin (B) |
| Persistent assistant | `render_assistant_body` (today) | Floating shell, grounded functions | Shell: Ashish. Functions: below | **deep (3)** |
| Assistant answers from predefined parameterised functions | 26 intents + `metrics.py` (off) + model SQL | Eight functions of the brief, six-part diagnostic answer, "cannot establish cause" | `ai/functions.py` (new): sales_performance, cluster_performance, attendance_summary, beat_adherence, outlet_coverage, billing_conversion, sales_variance_drivers, recommended_actions; templates for plain KPI questions (the existing intents already do this with no LLM call) | **deep (3)** |
| Diagnostic answer format (What happened / Why / Business impact / Recommended action / Owner / Evidence) | None | Format and rule "if the data cannot establish a cause, say so" | Code fills the six parts; LLM only rewords Why and Recommended action, number guard on | **deep (3)** |
| Beat map | None | Whole thing | Lane B: `st.map` / pydeck on outlet lat/lon coloured by status; Lane A gives a view | thin (B) |
| Validation tests | 800 tests, 118 data checks | Reconciliation of decomposition, forecast, scenario | Friday | thin |
| Reproducible from seed + scenario config | Seed exists | Scenario config | `scenarios.yaml` + overlay generator, run twice = same rows | thin |

### Decision for the team: keep the model-written SQL stage as a labelled fallback, or remove it?

Today `ai_ask` tries: fixed intents (no LLM) -> cache -> router -> **model-written SQL (stage 3)** or rule book. The brief wants answers from predefined parameterised functions, not free SQL.

| | **Keep as labelled fallback** | **Remove** |
|---|---|---|
| What stays | Stage 3 runs last, only when no function matches; tier "model" and an "Not certified: written by the AI model" banner (the tier and `sources` already exist) | Functions, intents, RAG only; anything else gets the no-answer text plus suggested questions |
| For | Open questions still get an answer; the demo survives a question nobody planned; no rework of existing tests | Matches the brief literally; no wrong-grain number can reach an executive; the 6x double-count hazard cannot occur (VERIFIED it is possible today; `ai/fit.py` only warns) |
| Against | An executive may still read a number the engine cannot reconcile; contradicts the "one calculation" aim unless the banner is read; stage 3 needs the live model (only Ashish can check it) | More "I cannot answer that" in the demo; **12 test files reference the SQL path** (NOT checked line by line; counts by grep: `test_a10`, `test_a13`, `test_a14`, `test_a7`, `test_ai`, `test_scope_ch` each match once or more) and would need to be rewritten or marked as removed behaviour; loses the "Show SQL" feature people liked |
| Effort | ~0.5 h (order the router, add a setting) | ~3-4 h (remove stage, fix tests) |

**Recommendation: keep it as a labelled fallback, off for diagnostic ("why") questions, behind a setting `ASSISTANT_SQL_FALLBACK` (default on), and never offered as the answer to a question one of the eight functions can take.** It costs half an hour, keeps the 12 test files valid, and is honest because the tier label is already built. If the manager wants the literal brief, turning the setting off is a one-line change, and we remove the code later if wanted. This is the team's call; I will not change it before you decide.

---

## 5. Scenarios (3-4, fitted to 2 clusters and 1,000 outlets)

All four are **already visible in the history** (queries run today, read-only). New data only *adds* impact records and labels to them. Dates are from the data; "start" is the first month it shows.

| | S1 Absent DSR -> skipped beats -> lost billing | S2 Low billing coverage in CL002 | S3 Orders and invoices out of step (DB002) | S4 Invalid visits inflate "visits" (DS008) |
|---|---|---|---|---|
| **Affected people** | DS006 (CL002, DB003; TS003 > AS003 > RS003 > CH002) | CL002 DSRs, mostly DS006 and DS008 (TS003, TS004) | DS003 and DS004 (CL001, DB002; TS002 > AS002 > RS002 > CH001) | DS008 (CL002, DB004; TS004 > AS004 > RS004 > CH002) |
| **Root cause** | DS006: 6 Absent + 5 Leave days, the latest **3 absent in a row 7-9 Dec**. Miss reasons for DS006: DSR absent 166 + on leave 130 planned outlets | S1 plus DS008's invalid visits: fewer genuinely worked outlets | A share of billing happens outside the app: DB002 5.9 % of value vs 0.6-1.3 % elsewhere; DS004 69 and DS003 62 outside-app invoices | DS008: invalid visits 17 / 18 / **43** / **41 of 144** by month (Sep-Dec), about 28 % in Dec vs 2 % for DS001 |
| **Start** | 15 Sep first absence; active now (7-9 Dec) | Nov: billed outlets 455 vs 494 (91 % vs 99 %); Dec to date 294 vs 353 | Nov: DS003 47, DS004 41 outside-app invoices vs 2-4 a month before | Nov (about 10 % invalid), worse in Dec |
| **Consequences** | DS006 billed outlets 93 (Sep) -> 97 (Nov) -> **36 (Dec to date)**; Dec invoiced 138 k vs 607 k target | CL002 trails CL001 on billing coverage; the cluster is the one pulling the month-end gap | Orders understate sales (686 invoice lines with no order, 892,921 value, 192 invoices); 39 app orders (181,796) wait for an invoice since 9-10 Dec, 74 k of it DB004 | "Visits" look fine; genuine visits and the DSR score fall; geo-fence and short-visit rejections (224 + 163 plan lines) |
| **Expected signals** | Absent 2+ days (`ABSENT_DAYS_ALERT`); beat adherence below `ADHERENCE_MIN`; billed outlets drop (`BILLED_DROP`) | Billing coverage gap between clusters; run rate behind `RUNRATE_GAP`; not billed for `NOT_BILLED_DAYS` | Outside-app rate above `OUTSIDE_APP_RATE`; order-to-invoice gap | Invalid share above `INVALID_PCT_ALERT`; orders per visit falls (`ORDERS_PER_VISIT_DROP`) |
| **Corrective action** | TSE covers the beat or re-plans (re-plan engine exists); ASM confirms leave plan | TS003 / TS004 joint visits on unbilled outlets of A and B class; ASM covers DS006 beat | TS002 reviews the outside-app invoices with DB002; DB004 invoices the 39 pending orders | TS004 coaches DS008 on geo-fence and visit time; mock-GPS check |
| **Evidence quality** | Observed (attendance, miss reason) | Billed outlets observed; link to S1 is **plausible**, not proven | Observed rates; cause (why DB002 bills outside the app) **not in the data** | Observed rates; cause (device, habit) not in the data |

Cautions: the S2 link to S1 and the reason in S3 and S4 are exactly the "plausible, not proven" class the brief asks us to separate. I did not run the percentages for S2 as revenue loss: a "missed billing" number has to come from the KPI engine on Wednesday and carry the label **estimate**.

---

## 6. File plan

Tags: **A** = Lane A (Veeru / this lane), **B** = Lane B (Ashish). Times are for Claude Code including tests, one working session each.

### Group A: reuse unchanged

`core/db.py` (A), `core/auth.py` (B), `engine/` visits, plans, replan, checklist, tasks, messages, notifications, escalation, jobs, clock, team, accounts, drafts, emailer, `verify.py` (A); `ai/llm.py`, `ai/rag.py`, `ai/guard.py`, `ai/summary.py`, `ai/fit.py`, `ai/intents*.py`, `ai/suggest.py`, `ai/assistant_panel.py` (A); `sql/02-04` (A); `generator/` existing files and `loader/build_duckdb.py` (A; **never run**); `pages/1-5` and `core/ui.py` (B); `tests/` existing (A).

### Group B: modify

| File | Lane | Change | Estimate |
|---|---|---|---|
| `loader/apply_sql.py` | A | Add the new `sql/05_*.sql` and `06_*.sql` to `FILES` (all `CREATE ... IF NOT EXISTS` / `CREATE OR REPLACE VIEW`; no DROP of existing objects) | 0.25 h |
| `tests/conftest.py` | A | Load the scenario rows after `apply_all()` so tests see the new tables | 0.25 h |
| `ai/ask.py` | A | Try the eight functions first; setting for the SQL fallback; tier shows `function` | 1.5 h |
| `ai/metrics.py` | A | Read definitions from the dictionary; wire into `ai_ask` behind the flag | 1.5 h |
| `ai/summary.py` | A | Add one "root cause" fact bullet (code-written, numbers guarded) | 1 h |
| `engine/kpi.py` | A | Delegate definitions to the dictionary; no behaviour change | 1 h |
| `docs/policies/` | A | `kpi-dictionary.md`, `action-ranking.md` (RAG sources); `guide-ai-page.md` update | 0.5 h |
| `CONTRACT.md` | A | Add the new function signatures (**ask before editing**, project rule) | 0.5 h |
| `pages/7_Admin.py` | A | Button "Load scenarios" (idempotent) | 0.5 h |
| `pages/6_AI.py` | A | Done today | - |
| `pages/8_Dashboard.py`, `core/ui.py`, `app.py` | B | Direction F, story cards, floating assistant shell | Ashish |

### Group C: new

| File | Lane | Purpose | Estimate |
|---|---|---|---|
| `config/scenarios.yaml` | A | The 4 scenarios (entities, start date, expected signals); seed reused | 0.5 h |
| `generator/scenarios.py` | A | Overlay generator: **adds** rows only, deterministic from the seed; running twice gives the same rows | 2 h |
| `sql/05_scenario_tables.sql` | A | PROPOSED tables: `SCENARIO_EVENT`, `SIGNAL`, `ACTION_ITEM`, `DQ_EXCEPTION`, `FORECAST_RUN` (APP schema, primary keys declared) | 1 h |
| `sql/06_kpi_views.sql` | A | Coverage, billing coverage, beat adherence, order-to-invoice, outlet opportunity (estimate), monthly plan view; all DSR-grain, all through `V_SCOPE` | 2 h |
| `loader/load_scenarios.py` | A | `python -m loader.load_scenarios`: create + fill the new tables; safe to run twice | 1 h |
| `engine/kpi_dictionary.py` | A | The dictionary as data + helper to look up a definition | 1.5 h |
| `engine/variance.py` | A | Three-factor decomposition, reconciles to the total, drill levels | 2 h |
| `engine/forecast.py` | A | Run rate, baseline / intervention / target | 1.5 h |
| `engine/signals.py` | A | Deterministic signals from the thresholds | 2 h |
| `engine/rootcause.py` | A | The chain; observed vs plausible | 2.5 h |
| `engine/actions.py` | A | Ranked actions, owner suggestion, create task + nudge + notification via existing functions | 3 h |
| `ai/functions.py` | A | The eight assistant functions + plain-KPI templates | 3 h |
| `ai/insight.py` | A | LLM explains only; number guard; saved text (so the demo never waits) | 1.5 h |
| `tests/test_scenarios.py`, `test_kpi_dictionary.py`, `test_variance.py`, `test_forecast.py`, `test_signals.py`, `test_rootcause.py`, `test_actions.py`, `test_functions.py` | A | A real case per function (e.g. DS006, DS008, DB002) with no model | 3 h total |
| Floating assistant shell, root-cause screen, action list and assign dialog, beat map, role story cards | B | Screens on the outputs above | Ashish |

### What Ashish needs from Lane A each day

| Day | Delivered by Lane A (Ashish builds the screen on it the same day) |
|---|---|
| **Tue 15 Dec** | New tables and scenario rows loaded; `get_scenarios()` / `scenario_entities(scenario)`; `V_BEAT_MAP` (outlet lat/lon, beat, status) so the beat map can start; list of what changed in `CONTRACT.md` |
| **Wed 16 Dec** | `kpi_definition(name)`; `kpi_value(viewer, name, window)`; `variance_drivers(viewer, level, period)`; `forecast(viewer, month)` returning baseline, intervention, target and the label "estimate" |
| **Thu 17 Dec** | `signals(viewer)`; `root_cause(viewer, scenario_or_entity)`; `recommended_actions(viewer)`; `suggest_owner(action_id)`; `create_action_task(action_id, actor)`; the eight assistant functions; one `insight_text(viewer)` for the executive insight (Ashish checks live wording with Ollama) |
| **Fri 18 Dec** | Frozen signatures and the run notes in `NOTES.md`; validation tests green; a scenario reset command |

Exact names above are PROPOSED; I will write them into `CONTRACT.md` only after you say go.

---

## 7. (A) Screen-to-data map: the executive screen for GT and CH

Scope: GT and CH only (TSE and DSR dashboards stay as they are). The reference screen came from a different, larger dataset; **no number, code or cluster name from it is used**. Every figure below is computed from our data and is shown only as the value the engine must reproduce.

Conventions used in all of sections 7-13:
- **Reporting date** = `CONFIG_THRESHOLD.DEMO_NOW` (VERIFIED: the KPI views read it, e.g. `sql/04_kpi_views.sql` `win` CTEs). Today it is 10 Dec 2026 12:00. "Completed days" exclude the reporting day while it is still open, so December figures run **1-9 Dec (7 working days)**. Evidence that this matters: 7 DSR-days in December look "below 10 visits" and none of them falls on a completed day (0 for 1-9 Dec), so they are all the open day 10 Dec.
- **Field people** = the 8 DSRs + 4 TSEs = **12** (PROPOSED; leaders do no market work). Whole company: 23.
- **Not working (a person-day)** = Absent or Leave, **or** a working day with fewer than 10 genuine visits (PROPOSED: the one TSE market-day rule, `MIN_VISITS_MARKET_DAY` = 10, applied to DSRs too; see section 11 for why this is not yet confirmed).
- **Secondary sales** = invoice lines (distributor to outlet) = `INVOICE_LINE.line_value` (PROPOSED reading; the manager confirms the term).
- Status words: **EXISTS** (a view or table gives it as is), **PARTIAL** (the inputs exist, the figure or roll-up does not), **NEW** (needs new data or an assumption). **Fact** = counted from rows. **ESTIMATE** = contains an assumption; carries the label and a method note on screen.

### 7.1 KPI strip

| Figure | Feeding numbers (table or view, column, formula, grain) | Assumption (name, proposed value, who confirms) | Status | Fact / ESTIMATE | Value from our data (completed days) |
|---|---|---|---|---|---|
| People on roll | `HIERARCHY_MASTER` where `status = 'Active'` and `role IN ('DSR','TSE')`; COUNT; person | Field roles = DSR + TSE (`FIELD_ROLES`, manager) | EXISTS | Fact | 12 (23 incl. leaders) |
| % not working, this month and the last 2 months | `V_DSR_DAY` (`day_status`, `is_working_day`, `genuine_visits`) UNION `V_TSE_DAY` (`day_status`, `market_day`); not-working person-days / person-days on completed working days; person-day, rolled to month and to cluster via `HIERARCHY_MASTER.cluster_code`. Change shown in **percentage points**, never %. | 10+ genuine visits for DSRs (`MIN_VISITS_MARKET_DAY`, 10, manager). Targets already in config but read by nothing (grep today): `TARGET_NOT_WORKING_PCT` 0.15, `CLUSTER_NOT_WORKING_MAX` 0.20, `NOT_WORKING_TREND_PTS` 5 (`config/config.yaml:26-28`) | PARTIAL | Fact | Oct 12.3 %, Nov 15.4 %, Dec 22.6 % (19 of 84); +7.2 pts vs Nov. By cluster Dec: CL001 14.3 %, CL002 31.0 % (gap 16.7 pts). By role: DSR 14.3 %, TSE 39.3 % |
| People not working (yesterday) | Same union, filtered to the previous working day (9 Dec); COUNT of person-days with not-working = TRUE | "Yesterday" = previous working day, so Monday looks at Friday (engineering rule, no confirmation) | PARTIAL | Fact | 3 of 12: DS002 and DS006 absent, TS004 present with 4 genuine visits |
| People with 0 market days (month to date) | Same union; COUNT of people whose market-day count is 0 in the month to date (market day = working day with 10+ genuine visits) | Same 10+ rule | PARTIAL | Fact | 1: TS004 (0 of 7). Lowest DSR: DS006 4 of 7 |
| Yesterday 10+ visits share | `V_DSR_DAY.genuine_visits`, `V_TSE_DAY.genuine_visits` on 9 Dec; people with >= 10 / people on roll | Denominator = people on roll, not people present (manager). On present people the same figure is 9 of 10 | PARTIAL | Fact | 9 of 12 = 75 % |
| MJP adherence | DSR: SUM(`V_DSR_DAY.genuine_visits`) / SUM(`planned`) on completed working days. TSE: `JOURNEY_PLAN` rows with `visit_status = 'Visited'` / rows not `'Removed'`. Split into in-plan and not-in-plan visits: see card 4. Grain: person-day. Our plan is per day (`PLAN_HEADER`), so "MJP" = the month's daily plans | `ADHERENCE_MIN` 0.70 exists, unread (`config.yaml:37`). Whether "MJP adherence" means genuine or any visit (manager) | PARTIAL | Fact | DSR 1,029 / 1,258 = 81.8 %; TSE 234 / 336 = 69.6 % (1-9 Dec) |
| Field cost with no market work (also an impact figure) | Not-working person-days **where the person was Present** (paid, not in the market) x cost per person-day. Days: `V_TSE_DAY` / `V_DSR_DAY` | **`FIELD_COST_PER_PERSON_DAY`: value blank** (no cost data exists; manager / finance). Leave days are excluded (a legitimate absence) | NEW | **ESTIMATE** (rupees); the day count itself is a Fact | 10 person-days: TS004 7, TS001 1, TS002 1, TS003 1; rupees only when the assumption is filled |
| Month-end forecast of % not working | Not-working rate to date applied to the month's working days (22 in December: `CALENDAR.is_working_day`), with known leave added; baseline vs "TS004 back in market" | `INTERVENTION_RECOVERY_PCT` (blank, manager) for the scenario line | NEW | **ESTIMATE** | Baseline about 22.6 % (rate held); no promise made for the scenario |

### 7.2 Impact figures

| Figure | Feeding numbers | Assumption | Status | Fact / ESTIMATE | Value from our data |
|---|---|---|---|---|---|
| Field cost with no market work | As in 7.1 | `FIELD_COST_PER_PERSON_DAY` (blank) | NEW | ESTIMATE (cost) / Fact (days) | 10 person-days |
| Next-month cost forecast | Present-not-market rate per working day x 12 people x next month's working days x cost per day. **The calendar stops at 31 Dec** (`config.yaml:7`, `CALENDAR` 122 days), so January working days do not exist | Cost per day (blank); January calendar rows (new rows added through a new table or a one-time calendar extension approved by the manager); two lines: "TS004 continues" and "TS004 back" | NEW | ESTIMATE | Needs the two assumptions first |
| Market days lost | Not-working person-days on completed working days = absent/leave + present-not-market | 10+ rule | PARTIAL | Fact | 19 person-days (9 absent/leave + 10 present-not-market) |
| Outlet visits not made | DSR: SUM(`planned` - `genuine_visits`) on completed working days (the same definition as "missed" on the AI page: DS008 71 of 166 is a golden value in `tests/test_verify.py`). TSE: planned - visited in plan (a not-in-plan visit does not close a planned one). Grain: person-day | None. Note: `JOURNEY_PLAN` "Missed" lines (446 for DSRs in 1-9 Dec) are **not** the shortfall: carried-over lines are counted again later | EXISTS (DSR) / PARTIAL (TSE) | Fact | DSR 229 (CL001 643-564 = 79; CL002 615-465 = 150); TSE 102 = 336 planned - 234 visited in plan (TS004 69, TS001 14, TS002 13, TS003 6); total 331 |
| Outlets with no TSE in market | Outlets whose `OUTLET_MASTER.tse_code` TSE had **0 market days** in the period, COUNT and SUM(`monthly_potential`); grain: outlet | 0 market days = the "no TSE in market" test (PROPOSED; `NO_MARKET_DAY_STREAK` 5 exists, unread: TS004 has a 13-working-day streak) | PARTIAL | Fact | 250 outlets (25 % of 1,000), all TS004's; potential 2,742,740 a month (A 40 outlets, B 90, C 120) |
| Secondary sales at risk | Potential of those outlets x realisation rate x share of the month without cover (`OUTLET_MASTER.monthly_potential`; the realisation rate calibrated from our own history, invoiced / potential per outlet class, Sep-Nov) | **`SALES_REALISATION_RATE`: blank until calibrated**; share lost when no TSE covers (`SALES_LOSS_WITHOUT_TSE`, blank, manager). Caution in 11.3 | NEW | **ESTIMATE only** | Base potential 2,742,740 a month; a rupee figure only when both are filled |

---

## 8. (B) The five cards: inputs for WHY, SO WHAT, NOW WHAT

Each card = one line each of WHY, SO WHAT, NOW WHAT, filled by a **template** from the numbers below. A model may reword the three lines; its text is rejected when it contains a number not in the input (the existing guard: `ai/guard.py:unknown_pairs`, used by `ai/summary.py`). The same fallback (template text) is shown when the model is unavailable, so nothing waits for Ollama. The "Detail" link opens a page of the same numbers; no source tables on the dashboard.

| Card | WHY inputs (cause, what changed) | SO WHAT inputs (cost, consequence) | NOW WHAT inputs (the next step) |
|---|---|---|---|
| **1. Share of people not working** | % not working this month vs last month in **points**; cluster gap in points (CL002 vs CL001); split absent/leave vs present-not-market; the people with the most not-working days. Dec: 22.6 % vs 15.4 %, +7.2 pts; CL002 31.0 % vs CL001 14.3 %; 9 absent/leave + 10 present-not-market | Market days lost (19); versus `TARGET_NOT_WORKING_PCT` 0.15 and `CLUSTER_NOT_WORKING_MAX` 0.20 (both breached in CL002); `NOT_WORKING_TREND_PTS` 5 (breached: +7.2) | Owner and one step for the largest contributor (TS004: 7 of the 10 present-not-market days; DS006: 3 absent days); a link to the action in the Top 5 |
| **2. Field cost with no market work and its forecast** | Present-not-market person-days by person (TS004 7 of 10); streak length (13 working days); plan reason on those days (`JOURNEY_PLAN.miss_reason` = "Office / review work", 156 TSE lines for TS004 since 17 Nov) | Days x `FIELD_COST_PER_PERSON_DAY` (ESTIMATE, blank until set); next-month forecast under "continues" and "returns" (ESTIMATE) | One step for the manager of TS004 (AS004): a review of why the TSE is on office work, with a date |
| **3. Outlets with no TSE in market and the sales at risk** | Outlets of TSEs with 0 market days (250, all TS004's); TSE genuine visits to them this month (16 of 250 outlets reached by any TSE visit, 1-10 Dec); A-class share (40 outlets) | Potential 2,742,740 a month; sales at risk (ESTIMATE). **Observed so far: the patch's billing has not fallen** (TS004 patch invoiced 1,087,732 in 1-9 Dec, the highest of the four patches; 163 billed outlets), so the screen must say "no loss observed yet; this is a risk estimate" | Cover the 40 A-class outlets first (owner AS004 or a neighbouring TSE through the ASM) with a date |
| **4. MJP adherence: in plan and not in plan** | Adherence = visits in plan / planned; DSR 81.8 %; TSE 69.6 % (TS004 15 of 84 = 17.9 %; the other three 83.3 %, 84.5 %, 92.9 %). Not-in-plan visits = `VISIT_LOG` rows with no `plan_id`: 30 in 1-9 Dec (TS001 11, TS002 10, TS003 9, TS004 0). Reconciles: 264 genuine TSE visits, 1-9 Dec = 234 in plan + 30 not in plan (total TSE visits 1-9 Dec are 265, of which 235 have a plan; 264 are genuine). The other "264" in this audit is 264 all time (all `VISIT_LOG` rows with no `plan_id`, all TSE). These two 264s are a coincidence: they are different counts. | Gap to `ADHERENCE_MIN` 0.70 (TSE overall 69.6 % is 0.4 pts under); visits not made 331 (DSR 229, TSE 102) | Which plan to fix: TS004's plan has 156 office-work lines; "not in plan" visits are TSE visits that did not come from the plan, **their meaning is UNKNOWN** (11.2), so NOW WHAT may not call them good or bad |
| **5. Month-end forecast: baseline, target, intervention** | Run rate = invoiced to date / completed working days x working days in the month (`V_SALES_MTD`, `CALENDAR`): total 3,694,556 / 7 x 22 = **11.61 M** vs target 12,048,600 (96.4 %). By cluster: CL001 6.02 M vs 6,747,700 (89.2 %); CL002 5.59 M vs 5,300,900 (105.5 %) | Gap to target (0.44 M total, 0.73 M in CL001), shown as a range of the two run-rate windows (7 completed days vs 8 days incl. the open day: 96.4 % vs 92.2 %) | **Intervention line** = baseline + recoverable amount, where recoverable = the days lost x the person's own average daily billing x `INTERVENTION_RECOVERY_PCT` (blank). Wording: "if X is recovered, the month could reach about Y"; never "will"; the ESTIMATE label and method note always show |

Two honesty rules for the cards: (1) correlation is not proof: CL002 has the attendance problem but is **ahead** on the forecast; CL001 is behind on the forecast with a smaller attendance problem, so card 1 and card 5 must not be joined by a causal sentence; (2) an effect not seen in the data (card 3) is written as a risk, not a loss.

---

## 9. (C) Top 5 next best actions

**Ranking criteria and weights (PROPOSED; manager confirms the weights).** Score = sum of weight x criterion (each criterion scaled 0 to 1 within the day's candidates); ties broken by deadline, then by action id.

| Criterion | Weight | How it is scaled (deterministic) |
|---|---|---|
| Financial impact | 25 | ESTIMATE rupees if the assumptions are filled, otherwise 0 and the weight is shared by severity and number affected (stated on screen) |
| Severity | 20 | Distance past the threshold (e.g. share not working vs `TARGET_NOT_WORKING_PCT`) |
| Urgency | 15 | Days until the effect lands (month end, plan date) |
| Recoverability | 15 | Share of the loss that can still be recovered this month |
| Number affected | 10 | People or outlets involved / total |
| Feasibility | 10 | Is there an owner in scope with a clear step (1 / 0) |
| Evidence confidence | 5 | Observed (1.0) / plausible (0.5), from the root-cause link types |

**Fields:** problem, evidence (numbers, each with its source), action, owner (suggested: the `reports_to` of the affected person; if that person is the subject of a higher-ranked action, the next one up, e.g. DS008's manager TS004 is itself under action, so the suggestion moves to AS004), priority (1-5 from rank), deadline (reporting date + days by urgency), expected impact (value + unit + ESTIMATE flag + method note), KPI, status (Open / Assigned / Done / Dismissed).

**New table design (PROPOSED, `sql/05_*.sql`, APP schema, `CREATE TABLE IF NOT EXISTS`, primary keys declared):**
- `APP.ACTION_ITEM`: `action_id` PK; `as_of_date`; `rule_code`; `entity_code` (person / outlet / cluster); `UNIQUE (as_of_date, rule_code, entity_code)` so the job can run twice without duplicates; `problem`; `evidence_json`; `action_text`; `suggested_owner`; `priority`; `rank_score`; `deadline`; `impact_value`; `impact_unit`; `impact_is_estimate`; `method_note`; `kpi_code`; `status`; `task_id` (set on assign); `created_at`; `done_at`.
- `APP.ACTION_EVENT` (also serves tasks, see section 10): `event_id` PK; `ref_type` ('Action' | 'Task'); `ref_id`; `event_type` ('Comment' | 'Reminder' | 'Accepted'); `by_persona`; `at`; `body`.
- New `CONFIG_THRESHOLD` rows (inserted, nothing existing touched): `FIELD_COST_PER_PERSON_DAY`, `SALES_REALISATION_RATE`, `SALES_LOSS_WITHOUT_TSE`, `INTERVENTION_RECOVERY_PCT` (all blank), the ranking weights, and `TOP_ACTIONS_N` = 5.

**Behaviour:**
- **Assign** calls `engine.tasks.create_task(assigned_by, assigned_to, title, due_at, description)` (VERIFIED `engine/tasks.py:30`): it checks that the assignee is strictly below the assigner, writes `TASKS`, notifies the assignee and adds the assignee's checklist item for the due day. The action then stores the returned `task_id` and status 'Assigned'. A CH can assign to any person in their chain (V_SCOPE); an owner above the viewer (e.g. a CH viewing an action owned by GT) cannot be assigned and is shown as "for GT".
- **Done** on an action with a task calls `update_task(task_id, actor, 'done')` (VERIFIED `engine/tasks.py:71`) and sets the action's status; on an action with no task it only sets the action. **Comment** writes an `ACTION_EVENT`.
- **Scope:** every read joins `V_SCOPE` for the viewer; GT sees all 23, a CH only their cluster. Actions are computed from DSR-grain and person-grain data, never from the leader roll-up rows (section 11.1).
- **Idempotent:** the daily build inserts with `WHERE NOT EXISTS` on the unique key; re-running does not duplicate rows, tasks or notifications.

---

## 10. (D) Tasks you assigned

| Need on the screen | What exists today (VERIFIED) | Gap |
|---|---|---|
| Task, to, due, status | `APP.TASKS` (`task_id`, `title`, `description`, `assigned_by`, `assigned_to`, `created_at`, `due_at`, `status`, `snoozed_until`, `completed_at`, `escalated_to`, `escalated_at`, `updated_at`; `sql/02_app_tables.sql:51`); `engine/tasks.list_tasks(persona, 'assigned_by_me')` returns names and `is_overdue` (`engine/tasks.py:53`) | None |
| Status values | `Open`, `Snoozed`, `Escalated`, `Done` (set in `create_task`, `update_task`, `escalate_task`, `engine/escalation.py` R1) | **No "Accepted"** |
| Latest comment | Nothing: TASKS has no comment column | New: `ACTION_EVENT` rows with `event_type = 'Comment'`; latest by `at`. A column on TASKS would alter an existing table, so a side table is proposed |
| Remind | `messages.send_nudge(sender, recipient, body)` exists (`engine/messages.py:110`, strictly below) but is not tied to a task | New: Remind = `send_nudge` plus an `ACTION_EVENT` of type 'Reminder' for the task; ignore if one was sent in the last 24 h (PROPOSED rule) |
| Assignment rule | `create_task` raises `NotAllowed` unless the assignee is strictly below the assigner (`_below`, `engine/tasks.py:12`) | A GT or CH cannot assign sideways or upwards: the screen offers only the people below; an action owner above the viewer is shown, not assignable |
| "Accepted" | Not stored | Proposal: record it as an `ACTION_EVENT` ('Accepted') and show it as a chip; do **not** add a status value, because the status list is also read by `V_KPI_OPEN` (`status <> 'Done'`), R1 escalation and `list_tasks`; changing it risks the escalation rules |
| Overdue handling | R1 escalates an overdue task to the assignee's manager automatically | Reuse as is |

---

## 11. (E) What we already found, and starting points to verify

### 11.1 Reuse
- The **four planted scenarios** (section 5) are the data for this screen; section 12 reworks them against the cards.
- **`ai/metrics.py`** is the predefined-function layer: add the new measures (not-working, present-not-market, outlets with no TSE in market, MJP adherence, run-rate forecast) to its catalogue so the assistant and the dashboard share one definition. It is DSR-grain by design and reconciles against raw CORE tables; extend it to the person-day union (TSE rows) rather than writing a second engine.
- **DSR-level / person-level data only**: seven KPI views contain a row for every level, so SUM over a leader's rows is overstated up to 6x (`docs/ai_logic.md` section 10). All strip and card figures are computed from person-day rows (`V_DSR_DAY`, `V_TSE_DAY`) or from CORE tables, then rolled up in code or in a new view that groups from the base grain.

### 11.2 Starting points
| Starting point | Result of the check | Status |
|---|---|---|
| `V_TSE_DAY.market_day` and `MIN_VISITS_MARKET_DAY` | View: `market_day = day_status = 'Present' AND genuine_visits >= min_visits` (`sql/03_views.sql:135`); the threshold is read from `CONFIG_THRESHOLD` (`:119`), value 10 (`config/config.yaml:24`). The policy file says 10 genuine visits and 66 % of working days (`docs/policies/tse-market-day.md`). **Not confirmed by the manager.** Applying it to DSRs is our proposal. Effect of the choice: TSEs are "not working" 30-39 % of days under this rule (Sep 32.1, Oct 30.3, Nov 37.5, Dec 39.3 %), so a 15 % company target would be breached all the time unless the manager sets a separate TSE rule | VERIFIED; confirmation UNKNOWN |
| The 264 all time `VISIT_LOG` rows with no `plan_id` as "visits not in plan" | Queried today: all 264 (all time) are TSE visits (TS001 83, TS002 76, TS003 64, TS004 41), all outcome "No order", all genuine, spread over every month (75 / 78 / 81 / 30). No DSR visit lacks a plan. Candidate for "visits not in plan": **yes for TSEs**. What they really are (joint visits, ad-hoc calls, supervision) is **UNKNOWN**; `docs/data_model.md` section 6 lists the same unknown | VERIFIED counts; meaning UNKNOWN |
| `OUTLET_MASTER.monthly_potential` as the base for sales at risk | Column exists (1,000 rows; read by `V_KPI_OUTLETS`, `sql/04_kpi_views.sql:560`); sum 10,948,848 a month, which is **below** the actual invoiced value (Nov 11.48 M), so potential is not a ceiling in this data. The realisation rate must be calibrated from our own history and stays an assumption. **Weak spot:** TS004's patch billing did not fall while the TSE was out of the market (section 8, card 3), so the data does not show an effect; any rupee figure is a risk estimate | VERIFIED; ESTIMATE |
| Cost per day | No cost, salary or rupee column exists anywhere (grep of `sql/`, `engine/`, `ai/`, `generator/`, `config/` found none; CORE columns listed in `docs/data_model.md`). Field cost = `FIELD_COST_PER_PERSON_DAY` in `CONFIG_THRESHOLD`, **value left blank**; every rupee figure labelled ESTIMATE and hidden (days shown instead) while it is blank | VERIFIED (none exists) |
| Forecast | None exists. Proposed single method: run rate on **completed** working days x working days in the month (`CALENDAR.is_working_day`), shown with the sensitivity of including the open day. Needs a January calendar for the next-month cost forecast (calendar ends 31 Dec) | NEW |
| Thresholds already waiting | `TARGET_NOT_WORKING_PCT`, `CLUSTER_NOT_WORKING_MAX`, `NOT_WORKING_TREND_PTS`, `NO_MARKET_DAY_STREAK`, `ADHERENCE_MIN`, `RUNRATE_GAP`, `OUTSIDE_APP_RATE`, `NOT_VISITED_DAYS` are in `config/config.yaml:26-47` and in the table, and no `.py`, `.sql` or `.md` file reads them (grep today) | VERIFIED |

---

## 12. (F) Scenarios reworked for the cards and the Top 5

These supersede section 5 for the executive screen (S1 -> F2, S2 -> F1 + F2, S3 -> F3, S4 -> F4). All four are in the existing history; "numbers that must come out" were queried read-only today for 1-9 Dec and are the values the engine and `engine/verify.py` must reproduce. **Scenario data is added through `loader.apply_sql` (new `sql/05`/`06` files: labels, impact views, assumptions); no existing table is wiped or edited.**

| | **F1 TSE in the office, not in the market (TS004)** | **F2 Absent DSRs skip beats (DS006, DS002 and others)** | **F3 The month-end gap sits in CL001, billing leaks outside the app (DB002)** | **F4 Invalid visits (DS008)** |
|---|---|---|---|---|
| People | TS004 (CL002, AS004, RS004, CH002); his 250 outlets; DSRs DS007, DS008 | DS006 (CL002, TS003), DS004 (CL001, TS002), DS002 (CL001, TS001) | DS003, DS004 (CL001, DB002, TS002, AS002) | DS008 (CL002, TS004, AS004) |
| Root cause | **Observed:** present every day, 0 market days in Dec; 4 genuine visits yesterday; plan lines "Office / review work" 156 since 17 Nov. **Not established:** why | **Observed:** DS006 absent 7, 8 and 9 Dec (3 in a row), DS002 absent 9 Dec, DS004 absent 2 and 4 Dec. Cause of absence: not in the data | **Observed:** CL001 run rate 89.2 % of its target; DB002 outside-app share of invoice value 12.8 % in Dec (11.7 % Nov; the other three distributors 0.3-1.8 % in Dec); DS004 4 absent days. **Plausible, not proven:** the outside-app billing and the gap are linked | **Observed:** 38 of 133 visits invalid in 1-9 Dec (about 29 %); 17 / 18 / 43 of ~440 a month in Sep / Oct / Nov. Cause not in the data |
| Start | First isolated day 17 Nov; continuous from 23 Nov | 15 Sep (first DS006 absence); latest run 7 Dec | Outside-app spike from Nov (DS003 47 and DS004 41 invoices vs 2-4 a month) | Nov |
| Cards it feeds | 1 (7 of the 10 present-not-market days), 2, 3, 4 (TS004 17.9 %) | 1 (9 absent/leave days), 4 (DSR shortfall), 5 | 5 (CL001 gap), Top 5 | 4 (genuine vs recorded) |
| Numbers that must come out | 0 market days of 7 (13-day streak since 23 Nov); 15 of 84 planned visits made (17.9 %); 250 outlets, potential 2,742,740 (A 40 / 1,066,401); 16 of 250 outlets reached; present-not-market 10 days of which 7 TS004; TSE visits not made 102 (TS004 69) | DSR absent/leave days 1-9 Dec: 8 (DS006 3, DS004 2, DS002 1, DS007 1, DS008 1; the 9th absent/leave person-day of the company is a TSE leave); DSR visits not made 229; DS006 28, DS004 33 | CL001 run rate 6.02 M vs 6,747,700 (gap 0.73 M, 89.2 %); CL002 5.59 M vs 5,300,900 (105.5 %); total 11.61 M vs 12,048,600 (96.4 %) | DS008 shortfall 71 (golden value, `tests/test_verify.py`); 38 invalid of 133 in 1-9 Dec (41 of 144 to 10 Dec, golden value) |
| Top 5 actions it creates | (1) AS004 meets TS004 on the office-work pattern: owner AS004, deadline 2 working days; (2) cover TS004's 40 A-class outlets this week: owner AS004; (3) RS004 reviews TS004's plan reasons | (4) TS003 / TS002 back-fill DS006's and DS004's beats; ASM confirms the leave record. Owner TS003 for DS006 | (5) AS002 reviews DB002 outside-app invoices with the distributor; CL001 recovery plan | DS008 geo-fence coaching: the suggested owner TS004 is the subject of action 1, so the owner moves to AS004 (rule in section 9) |
| What makes it non-trivial | The cause is "not established"; the sales effect is not observed, so the card says "risk"; the TSE who owns DS008's coaching is the problem | Two clusters, absent DSRs in both; CL002 has the larger attendance gap but the better forecast | Where the attendance problem is (CL002) is not where the forecast gap is (CL001): the screen must not link them | Visits recorded vs visits genuine; adherence counts genuine only |
| Expected signals | Streak >= `NO_MARKET_DAY_STREAK`; share not working > `TARGET_NOT_WORKING_PCT`; trend > `NOT_WORKING_TREND_PTS` | `ABSENT_DAYS_ALERT`, `ADHERENCE_MIN` | `RUNRATE_GAP`, `OUTSIDE_APP_RATE` (12.8 % vs 5 %) | `INVALID_PCT_ALERT` |

Numbers come from the base tables as of 9 Dec; the screen must recompute them for any reporting date.

---

## 13. (G) Validation: how each figure is re-computed

`engine/verify.py` already re-computes figures from CORE tables with its own SQL, with the labels `independent` and `re-derivation` (CONTRACT 3.10 A16; `Facts()` reads VISIT_LOG, ATTENDANCE_LOG, JOURNEY_PLAN, INVOICE_LINE, ORDER_LINE, TARGETS, HIERARCHY_MASTER, CONFIG_THRESHOLD, PLAN_HEADER, OUTLET_MASTER, ESCALATION_LOG, TASKS). New figures would be added to `METRICS` / `INTENT_FIGURES` in the same way.

| Figure | Independent re-computation from CORE (not from `V_*`) | Label |
|---|---|---|
| People on roll | COUNT `HIERARCHY_MASTER` by role | independent |
| Person-day not working | Per person-day: `ATTENDANCE_LOG.status` for absent/leave; genuine visits = COUNT of `VISIT_LOG` rows with `is_genuine` (the verify layer's own rule: distance <= `GEOFENCE_M`, duration >= `MIN_VISIT_MIN`, no mock, outcome set) compared with `MIN_VISITS_MARKET_DAY`; working day from `CALENDAR` | independent (all inputs are raw rules) |
| % not working, change in points, by cluster | Same per-day flag summed and divided; cluster via `HIERARCHY_MASTER.cluster_code` | independent |
| People not working yesterday, 0 market days, 10+ share | Same per-day flag on one date or one month | independent |
| MJP adherence | `JOURNEY_PLAN` rows (`visit_status`, excluding 'Removed') and `VISIT_LOG.plan_id` join; check the identity for 264 genuine TSE visits, 1-9 Dec (not the 264 all time): genuine TSE visits = in plan + not in plan | independent |
| Visits not made | planned (`JOURNEY_PLAN`) - genuine (`VISIT_LOG`) on completed working days | **re-derivation** (the "completed days" definition lives only in the dashboard, as `engine/verify.py` already states for missed outlets) |
| Present-not-market days, market days lost | Per-day flag with `ATTENDANCE_LOG.status = 'Present'` | independent |
| Outlets with no TSE in market; their potential | `OUTLET_MASTER.tse_code` x TSE market-day count; SUM(`monthly_potential`) | independent |
| Invoiced to date, run rate, forecast baseline | SUM `INVOICE_LINE.line_value` by date and DSR cluster; arithmetic on completed working days from `CALENDAR` | independent for the inputs; the forecast itself is a **projection**, checked for arithmetic only |
| Targets and gap | `TARGETS` (DSR rows) summed per cluster | independent |
| Decomposition, rank score | Contributions must add to the total (checked in tests) | re-derivation |

**Can only be labelled ESTIMATE, and why**
- **Field cost (rupees) and next-month cost forecast:** no cost data exists; the rupee value is a person-day count x an assumption; the count is a Fact.
- **Secondary sales at risk:** needs the realisation rate and the share lost without cover; the data shows **no observed effect** for TS004's patch yet.
- **Month-end forecast, baseline and intervention:** a projection of a rate; the data cannot prove the month will behave like its first 7 days, and the intervention line adds an unconfirmed recovery assumption.
- **Month-end forecast of % not working:** a projection.
- **Expected impact on every action:** ESTIMATE whenever a rupee assumption is used.
- **Why (cause) lines:** the observed part is a Fact; the "plausible" part is labelled as such and never presented as proof.

Tests to add (Friday): each Fact above against a hand-checked value from sections 7-12 (e.g. TS004 0 of 7 market days, 250 outlets, 2,742,740; DSR adherence 1,029 / 1,258; TSE 234 in plan + 30 not in plan = 264 genuine TSE visits, 1-9 Dec; run-rate 11.61 M), each ESTIMATE shows its label and method note, the template text passes the number guard with and without a model, the Top 5 is stable when the job runs twice, and a CH sees only their cluster's actions.

---

## 14. Open questions for the team (I did not guess)

1. Overlay rule: can we agree that **CORE history is never edited** and every scenario effect is an added table / view? (Recommended; it keeps the hand-checked numbers in `docs/ai_logic.md` and the 118 data checks valid.) The cost: a scenario can only *explain and extend* existing history, not rewrite it.
2. The stage-3 decision in section 4.
3. May `CONTRACT.md` be extended on Tuesday (it says never to change it without asking)?
4. Targets: identical every month and 99 % billed-outlet target (section 3). Do you want realistic cluster and month-varying targets added as **new** rows in a new table, or work with what exists?
5. Whether `sentence-transformers` should be added to the requirements for deployment (RAG falls back to keyword search without it; not checked on Ashish's machine).
6. (Executive screen) Confirm: field people = DSR + TSE; the 10+ genuine-visits rule for DSRs as well as TSEs (and whether TSEs need a separate target, since 30-39 % of TSE days fail it); "yesterday" = previous working day; "secondary sales" = invoice lines.
7. (Executive screen) Fill or approve the blank assumptions: `FIELD_COST_PER_PERSON_DAY`, `SALES_REALISATION_RATE`, `SALES_LOSS_WITHOUT_TSE`, `INTERVENTION_RECOVERY_PCT`, and the ranking weights in section 9. Until then rupee figures stay hidden and days / counts are shown.
8. (Executive screen) January calendar: may we add January working days (new rows through a new table or an approved calendar extension) so the next-month cost forecast can run?
9. (Executive screen) What do the 264 all time visits with no plan (all TSE, all "No order") mean? Until known, the card must not call them good or bad.
