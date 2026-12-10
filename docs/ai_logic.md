# How the AI answers are produced and checked

Audience: the manager. Purpose: show what is a fixed rule, what is the model, and what is checked before an answer is shown.
Not in docs/policies/ on purpose (that folder feeds the AI search). Written from the code as of branch `stream3`
(base commit 02df575). Every fact is tagged **VERIFIED file:line** (read in the code) or **UNKNOWN** (not found / not checked).

## 1. Three tiers (what the label means)

| Tier | Meaning | Where it applies |
|---|---|---|
| **certified** | Fixed-rule answer or summary fact, built by code from the views; numbers reconcile to the raw tables. | Intent answers (section 3), summary fact bullets (section 6), and, once switched on, the certified-metrics path (section 8). |
| **model** | The model wrote the SQL. It is scope-checked, SELECT-only, views-only and number-checked, but **not certified**: a plausible query can still use the wrong filter, grain or date window. | The free text-to-SQL path (section 2, step 7). |
| **guide** | Text from the written rule book or the app guide, shown with its file name. No numbers computed. | Rule questions and how-to questions. |

Status of the label in the code today: there is **no tier field** in the answer dict. `ai_ask` returns `{answer, table, sql, source}` (VERIFIED ai/ask.py:546, :437, :442, :642). `source` is `intent:<name>`, `sql`, `rag:<file>`, `no_data` or None (VERIFIED ai/intents.py:1126, ai/ask.py:437, :442, ai/intents_more.py:464). The tier is derived from `source` (helper `ai.metrics.tier_of`, new) until Stream 1's CONTRACT adds an explicit field: `intent:*` -> certified, `sql` -> model, `rag:*` -> guide. **To update after merge** (the real field name, the source-and-tier wording, what the page shows). Whether the AI page shows the tier today: UNKNOWN.

## 2. How a question is routed (in order)

`ai_ask(viewer_code, question)` (VERIFIED ai/ask.py:545):

1. Empty question -> `BadInput`; unknown viewer -> `NotFound`; the question is cut to 500 characters (VERIFIED :558-562).
2. `_known()` (the fixed rules, no model SQL) (VERIFIED :645-680), tried in this order:
   1. `fix_typos` (one-slip spelling fixes against a domain word list) (VERIFIED ai/intents_more.py:507).
   2. `no_data` : a question the data cannot answer gets a fixed honest reply, source `no_data` (VERIFIED ai/ask.py:648, ai/intents_more.py:459).
   3. Guide: how-to / where-do-I / what-does-X-mean about the app, answered from `docs/policies/guide-*.md` only when the guide beats the rule book (VERIFIED :618-642).
   4. Windowed absence/leave/late and "missed outlets" questions (last week, this week, yesterday) (VERIFIED :654, ai/intents_more.py:406).
   5. Future leave/absence -> "no future data" reply (VERIFIED :657, :469).
   6. A named person, a compare, one person's one fact, an area/beat (VERIFIED :659-676).
   7. The intent table (section 3), then the names guard (VERIFIED :677-680).
3. If nothing above answered: `_cached()` - same user, same question, same demo day, status OK in CHAT_LOG; the stored SQL is unwrapped, **validated and scoped again**, and re-run (VERIFIED :505-532). Intent and "not found" answers are never replayed from the cache (VERIFIED :515-522).
4. If still nothing: `_route_answer()` on the typo-fixed question (VERIFIED :571, :700):
   - "how many outlets" with no activity word -> no-answer text (VERIFIED :702).
   - **Router** (no model call): weighted phrases decide `rule` / `data` / `vague` (VERIFIED :45-78). `classify()` (VERIFIED :81-92) can ask the model one word on a tie, but no production code calls it (VERIFIED by grep: only tests/test_a9.py and tests/test_ai.py call it); `_route_answer` uses `_route`, which treats a tie as vague (VERIFIED :75-78, :704).
   - `rule` -> RAG over `docs/policies/*.md` (VERIFIED :705-707, ai/rag.py:209). Shown only if confident; for who/which/how-many/list questions also only if the passage topic words appear in the question (VERIFIED :475-485).
   - `data` -> model SQL (step 7 below). `vague` -> model SQL, and if that fails or the model says NOT_DATA, the rule book (VERIFIED :708-718).
   - Nothing found -> fixed no-answer text plus up to 4 suggested questions (VERIFIED :449-454).
5. Every outcome is written to `APP.CHAT_LOG` (question, answer, sql_text, source, row_count, status, error) (VERIFIED :536-542, sql/02_app_tables.sql:134-145). An error also logs each rejected query (VERIFIED :424-427).

## 3. The intents (fixed rules, no model, no model SQL)

Each intent matches by phrase weights (VERIFIED ai/intents.py:1100-1119) and runs a code handler (VERIFIED :1122-1128). Handlers read the views below through `engine/kpi.py` (scoped by `_person` -> `V_SCOPE` check at engine/kpi.py:21-30, or a `JOIN APP.V_SCOPE` in the query) or directly with a `V_SCOPE` join. "Scope" column: **J** = query joins V_SCOPE (VERIFIED in the line shown); **P** = person checked against V_SCOPE first (VERIFIED engine/kpi.py:21-30); **?** = not checked line by line (UNKNOWN).

| Intent | Handler (file:line) | Reads | Scope |
|---|---|---|---|
| my_score, score_trend, completion, below_target, worst, best, ranking, at_target_count | intents.py:83, :92, :462, :101, :245, :249, :253; intents_more.py:275 | V_KPI_SUMMARY (engine/kpi.py:88-115) | P / J |
| team_status, headline | intents.py:67; intents_more.py:21 | V_KPI_SUMMARY, V_KPI_TODAY | P |
| missed_target | intents.py:130 | V_DSR_DAY, V_KPI_SUMMARY | J |
| behind | intents.py:157 | V_DSR_DAY (engine/kpi.py:262) | J |
| absent, leave, late | intents.py:279, :294, :307 | V_KPI_ATTENDANCE, V_KPI_ATTENDANCE_MTD (engine/kpi.py:161-195) | J |
| leave_ranking | intents.py:686 | V_KPI_ATTENDANCE (engine/kpi.py:282) | J |
| not_checked_in, visits_today, target_gap_today, present_today, outlets_left | intents.py:320, :361, :366, :372; intents_more.py:292 | V_KPI_TODAY (engine/kpi.py:243-260) | P / J |
| open_escalations, escalations_resolved, oldest_escalation | intents.py:332; intents_more.py:125, :136 | V_KPI_ESCALATION_COUNTS | J (intents_more.py:119) |
| escalations_to_me | intents.py:342 | V_KPI_ESCALATIONS (engine/kpi.py:205) | J |
| pending_plans, open_tasks | intents.py:386, :394 | V_KPI_OPEN | J (intents.py:378) |
| overdue_tasks, tasks_by_me | intents_more.py (via `_task_rows`, :68) | APP.TASKS | J (:68-77) |
| what_today, attention | intents.py:410; intents_more.py:53 | V_KPI_OPEN, V_KPI_TODAY, other KPI reads | ? |
| invalid_visits | intents.py:423 | V_VISIT_QUALITY | J |
| invalid_by_reason, invalid_ranking | intents_more.py:160, :178 | V_KPI_QUALITY (engine/kpi.py:139) | J |
| sales | intents.py:723 | V_KPI_SALES (engine/kpi.py:304) | J |
| market_day | intents.py:441 | V_TSE_DAY | J |
| team_size | intents.py:453 | V_SCOPE | J |
| outlet_counts | intents_more.py:211 | V_KPI_OUTLETS | J |
| my_manager | intents_more.py:245 | CORE.HIERARCHY_MASTER | UNKNOWN (own manager only) |
| plan_tomorrow | intents_more.py:262 | V_DSR_DAY | J |
| person, person_fact, compare | intents.py:530, :872, :799 | V_KPI_SUMMARY, attendance, sales, escalation counts | P |
| area | intents.py:934 | V_KPI_AREA (engine/kpi.py:318) | J |
| windowed absence/leave/late | intents_more.py:322 | V_KPI_ATTENDANCE | J |
| windowed missed outlets | intents_more.py:381, :359 | V_DSR_DAY (+ V_KPI_AREA for areas) | J |

Fixed texts: `no_data` replies (jokes, forecasts, live location, other years, SKU/distributor data, why-absent) (VERIFIED ai/intents_more.py:459-473 and the table above it). The intent set is a table, so the list above is exhaustive for `INTENTS` + `EXTRA` (VERIFIED ai/intents.py:1011-1075, :1152, ai/intents_more.py:526-564).

## 4. Validation of a model-written query (the "model" tier)

The model path is `_data_answer` (VERIFIED ai/ask.py:414-437). The prompt carries the view list with column meanings (VERIFIED :24-42) and rules such as "missed outlets = planned - genuine on completed working days" (VERIFIED :258-260). Each step below can reject; a rejection is sent back to the model once (VERIFIED :280-295).

| Step | What it does | Where |
|---|---|---|
| 1. NOT_DATA | The model may reply `NOT_DATA`; it is never run or shown, the question falls to the rule book. | ai/ask.py:282-283, :710-712 |
| 2. SELECT only | One statement; no `--`, `/*`, `;`; must start with SELECT or WITH. | :180-183 |
| 3. Forbidden words | insert/update/delete/drop/create/pragma/read_*/glob/... and information_schema; no quoted identifiers. | :96-99, :186-190 |
| 4. Views only | Every FROM/JOIN source must be one of the 17 whitelisted views, a CTE of the query, or a sub-SELECT; no comma joins; no schema prefix (`core.`/`app.`); no CTE named like a view. | :12-14, :133-172, :191-195 |
| 5. Row limit | `LIMIT 200` added or lowered to 200. | :15, :197-200 |
| 6. Scope through V_SCOPE | Each view named is shadowed by a CTE that joins `APP.V_SCOPE` on `viewer_code = ?` (the viewer is a bound parameter); a query naming no view is rejected. | :203-220 |
| 7. File access off | DuckDB `enable_external_access` is switched off before running. | :370-379 |
| 8. Run errors | A database error is retried once with the error text; division by zero / `inf` gives a plain message; each failed attempt is logged. | :398-411, :421-436 |
| 9. Answer text | Built from a template over the returned rows, **not** by the model. The number guard then checks every number in the sentence against the rows; a failure falls back to "N row(s) found. See the table." | :351-367, ai/guard.py:44-48 |
| 10. Names guard (A14) | For "who / which person" questions: an intent answer that names nobody (no person code, no "nobody/none/no one") is dropped, so the question goes on to the model SQL or the no-answer text. A DSR is exempt. **Applies to intent answers only, not to model SQL.** | :683-697, applied at :680 |

The number guard (ai/guard.py): numbers in the text must equal a number in the data within 0.05; codes, dates and the year are ignored (VERIFIED ai/guard.py:26-48). The name/code guard checks codes and capitalised words against the source (VERIFIED :66-84); it is used for message polishing and the rule-book combine step, not for model SQL answers (VERIFIED by grep: ai/polish.py:65-67, ai/rag.py:200-204).

**What this does not prove (model tier):** the checks stop unsafe and out-of-scope queries and stop invented numbers in the sentence. They do not prove the query is the *right* one: a wrong filter, grain, date window, or a correct-looking wrong aggregate passes every step. That is why the tier is "model, not certified". (`ai/fit.py`, section 7, adds a partial check; it cannot close this gap.)

## 5. Rule book and guide (the "guide" tier)

`rag.answer` (VERIFIED ai/rag.py:209-226): one clear best passage is shown as written with its file name and no model call; two close passages from different files are combined by one model call, accepted only if it adds no number and cites a given file; nothing confident -> "Not in the rule book" (source None). Search uses sentence-transformers embeddings when available, else keyword matching (VERIFIED :100-156). Guide pages are `docs/policies/guide-*.md` (VERIFIED ai/ask.py:609, docs/policies/).

## 6. AI executive summary

`ai_summary` (VERIFIED ai/summary.py:288-311): leaders only. Fact bullets are written by **code** from numbers computed in `compute_numbers` (VERIFIED :86, :173) and checked by `guard.unknown_pairs` (every number must belong to the person named in the bullet) (VERIFIED :301, ai/guard.py:106-122). The **model** writes only up to 3 action lines (VERIFIED :237-247): a line with a digit, a person code or a capitalised name is rejected (VERIFIED :206-216), two attempts at most. If the model is down or rejected: a labelled template summary (facts only) is saved (VERIFIED :306-308). Result cached per (viewer, demo day) in `APP.AI_SUMMARY` (VERIFIED :251-271); a saved real summary is never replaced by a template one (VERIFIED :306-307). "Reconciled" for the facts means they equal the dashboard figures from the same views; a separate automated reconciliation against raw tables: UNKNOWN (not found in ai/summary.py).

## 7. Rule versus AI, in one table

| Part | Rule (code) | Model |
|---|---|---|
| Routing: no_data, guide, windows, person/area/compare, intents | yes | no |
| Router rule/data/vague | phrase weights (`_route`) | none (`classify()` could ask on a tie but is not called in production) |
| Intent answers | yes | no |
| Free-SQL question | validators, scoping, answer sentence | writes the SQL |
| Rule book answer | search, one passage | combines two close passages only |
| Summary facts | yes | no |
| Summary action lines | checks | writes (<= 3 lines) |
| Message polish | number and name guard | rewrites the text |

Fit check (`ai/fit.py`, new, model tier only): compares the question's topic words with the view and columns the SQL uses, and requires a person column for who/which questions. It **can** catch: a topic served by the wrong view (e.g. late starts read from a visits view), legacy score columns when the score is asked, a who/which answer with no person column, a percentage topic with no ratio columns, and **double counting**: SUM / COUNT / AVG over a team view that has a row for every level (V_KPI_SALES, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_TODAY, V_KPI_DAILY, V_KPI_OPEN) with no role or person filter and no per-person grouping (`fit.rollup_problems`, section 10). It **cannot** catch: a wrong filter, wrong grain, wrong date window, a correct-looking wrong aggregate, a roll-up summed inside a CTE or sub-query whose guard sits elsewhere, or a ranking that mixes leaders and DSRs in one list (no aggregate). Tier stays "model, not certified". **To update after merge:** where it is called.

## 8. Roadmap: certified-metrics layer (`ai/metrics.py`, new, default OFF)

Goal: move the common numbers from "the model wrote SQL" to "the model picked a metric, code wrote the SQL".
- A catalogue defines each metric once: definition, formula, grain, allowed filters/group-bys, and a reconciliation against the raw CORE tables (score, completion %, missed outlets, invalid visits, invalid %, late starts, absent days, leave days, invoiced value, bills, visits, outlets left; stretch: overdue tasks, genuine visits).
- The model returns only JSON `{metric, group_by, filters, window}`; the code builds the SQL from the catalogue and still wraps it in V_SCOPE. If nothing fits, the existing free-SQL path runs unchanged.
- The tier becomes **certified** only when the metric path was used **and** the reconciliation to the raw tables holds; if it does not hold, the answer is not shown as certified (the hook-in falls back to the free-SQL path).
- Hand-checked values the catalogue is tested against (December to 10 Dec, local demo database): DS008 71 missed of 166 planned (completed working days); DS004 4 late days; DS008 41 of 144 visits invalid; AS003 area invoiced value 735,851.
- Switch: `METRICS_LAYER` (secret or environment variable), default off. Not wired into `ai/ask.py` yet: patch text is given separately and applies only after the merge and a green full suite.
- Next: more metrics from the same pattern (tasks, escalations, checklist completion), a metrics page for the manager, and reconciliation run as a nightly job.

## 9. Sections to update after merge (Stream 1 CONTRACT)

- Section 1: the answer field that carries the tier and the source, and its allowed values.
- Section 2: how `source` / tier are written for each path.
- Section 7: where `ai/fit.py` is called.
- Section 8: where the metrics path is hooked in and how the flag is set in secrets.

## 10. Known facts and gaps

- **Double counting in the team views (VERIFIED, local demo data, GT001, December 2026).** Seven views hold a row for every level and a leader's row is the team below: V_KPI_SALES, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_TODAY, V_KPI_DAILY, V_KPI_OPEN (the audit table below proves each). The worked example: `SELECT SUM(invoiced_value) FROM V_KPI_SALES WHERE is_current_month = TRUE` for GT001 (23 rows: 8 DSR, 4 TSE, 4 ASM, 4 RSM, 2 CH, 1 GT) returns **24,235,747.80**; the correct DSR-only total is **4,039,291.30** (equal to GT001's own row, to SUM over V_SALES_MTD and to the raw invoice lines). It is 6.0 times too high, because each of the six levels contains all the sales. The validators in section 4 cannot see this (the query is scoped and read-only). The fit check flags it (`ai/fit.py`: `ROLLUP_VIEWS`, `rollup_problems`): SUM / COUNT / AVG over one of these views with no `role` / `persona_code` / `reports_to` comparison against a literal or list and no GROUP BY on persona_code, persona_name or role. Reading one leader's row (`WHERE persona_code = 'AS003'`), a DSR-only filter, or per-person grouping is not flagged. **V_KPI_OPEN is the exception:** a DSR-only filter is not a fix there (leaders hold tasks of their own), so only one person's row (`persona_code = '...'`, or `reports_to = '...'`) or per-person grouping passes. The metrics layer reads DSR-grain views only, so it does not have this problem. **To update after merge:** the one-line prompt note in ai/ask.py.

### Audit of every view the AI reads (VERIFIED: GT001 on a private copy of data/srtm.duckdb; tests/test_metrics.py pins each number)

"Rows" = rows in GT001's scope by role. "Truth" = the same quantity from the raw CORE/APP tables. R = leader rows are roll-ups (summing all rows is wrong); I = independent rows (summing is right).

| View | Rows by role | Type | Proof (all-rows sum vs truth) | Right way to total |
|---|---|---|---|---|
| V_DSR_DAY | DSR 544 | I | SUM(planned) 14,133 = raw JOURNEY_PLAN 14,133 | sum |
| V_TSE_DAY | TSE 272 | I | SUM(genuine_visits) 2,518 = raw TSE genuine visits 2,518 | sum |
| V_TEAM_CHECKLIST | DSR 64, TSE 33, ASM 2, RSM 2, CH 2 | I (each person's own items) | SUM(items_total) 2,127 = raw DAILY_CHECKLIST 2,127; ASM rows 2 = raw ASM-own 2 | sum |
| V_SALES_MTD | DSR 32 | I | December invoiced 4,039,291.30 = raw invoice lines 4,039,291.30 | sum |
| V_VISIT_QUALITY | DSR 516, TSE 255 (person-days) | I | SUM(visits) 14,072 = raw VISIT_LOG 14,072 | sum (filter role for DSR only) |
| V_KPI_SUMMARY | DSR 8, TSE 4, ASM 4, RSM 4, CH 2, GT 1 | **R** | genuine_visits all rows 6,534; GT001 row 1,089 = DSR rows 1,089 = V_DSR_DAY 1,089; AS003 row 242 = its DSR rows 242 | `role = 'DSR'`, or one leader's row |
| V_KPI_BY_REPORT | as V_KPI_SUMMARY without GT (22 rows) | **R** | all rows 5,445 = 5 x 1,089 (five levels); DSR rows 1,089 | `role = 'DSR'`, or one leader's row |
| V_KPI_OPEN | all six levels (23 rows) | **R, includes the person's own items** | open_tasks all rows 46; GT001 row 9 = raw tasks not done 9; **DSR rows only 5 (wrong too)**; AS003 row 3 = raw own + below 3; pending_plans 6 / 1 / raw 1, open_escalations 48 / 8 / raw 8, unchecked_items 969 / 166 / raw 166 (all rows / GT001 row / raw) | one person's row only; a DSR-only filter undercounts |
| V_KPI_AREA | DSR 40 (one per beat) | I | SUM(planned_outlets) 1,000 = raw BEAT_MASTER 1,000 | sum |
| V_KPI_QUALITY | all six levels | **R** | invalid all rows 384; GT001 row 64 = DSR rows 64 = raw DSR invalid 64 | `role = 'DSR'`, or sum V_VISIT_QUALITY |
| V_KPI_SALES | DSR 32, TSE 16, ASM 16, RSM 16, CH 8, GT 4 (4 months) | **R** | December all rows 24,235,747.80; DSR rows = GT001 row = raw = 4,039,291.30 | `role = 'DSR'`, or sum V_SALES_MTD |
| V_KPI_TODAY | all six levels | **R** | planned_today all rows 1,290; DSR rows 215 = V_DSR_DAY today 215 | `role = 'DSR'`, or one leader's row |
| V_KPI_DAILY | DSR 544, TSE 272, ASM 272, RSM 272, CH 136, GT 68 (68 days) | **R** (no role column) | planned on 9 Dec: all rows 924; DSR rows 154 = V_DSR_DAY 154 | sum V_DSR_DAY, or one leader's rows |
| V_KPI_ATTENDANCE | DSR 544, TSE 272 | I | COUNT(*) 816 = raw ATTENDANCE_LOG 816 | sum |
| V_KPI_ATTENDANCE_MTD | DSR 8, TSE 4 | I | present+absent+leave 96 = raw December rows 96 | sum |
| V_KPI_ESCALATION_COUNTS | all six levels (holder rows) | I (escalations held by that person) | SUM(received_total) 28 = raw ESCALATION_LOG 28; GT001 row 0 = raw to GT001 0; open 8 = raw 8 | sum (not a roll-up: a leader's row does not include the team's) |
| V_KPI_OUTLETS | DSR 458 rows, no other role | I | SUM(outlets) 1,000 = raw OUTLET_MASTER 1,000. **Not in the SQL writer's allowed views** (ai/ask.py:12-14, read only by the outlet_counts intent); **absent from the local data/srtm.duckdb file** (view defined in sql/04_kpi_views.sql:554, tested on a copy with the view created) | sum |
| V_SCOPE | all six levels (23 rows for GT001; 4 for AS003) | membership list, not data | COUNT(*) 23 = HIERARCHY_MASTER 23, each person once per viewer | count (filter role for "how many DSRs") |

Notes: V_KPI_SUMMARY and V_KPI_BY_REPORT also roll up the TSE-own columns (tse_*); not separately proven, UNKNOWN. A leader row that equals the sum of its DSR rows is what makes a DSR-only filter the correct fix, except in V_KPI_OPEN where the leader row also contains the leader's own items.
- Scoping is per view (each named view is shadowed by its own V_SCOPE-joined CTE), so every row a model query can read is inside the viewer's team (VERIFIED ai/ask.py:203-220). It does not make the query's own filters or grouping correct.
- Live-model behaviour (valid answers, JSON rate) is **UNKNOWN** here: tests use stubs. Ollama checks are listed in the Stream 3 report.
