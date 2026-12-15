# Assistant fixed functions and the six-part answer

Written for: Ashish (Lane B), who builds the assistant panel against these shapes; and the manager who confirms the open items.

The same text is appended as section 3.14 at the end of `CONTRACT.md`. Source: `docs/poc_assessment.md` (capability rows "Assistant answers from predefined parameterised functions" and "Diagnostic answer format").

### 3.14 Assistant fixed functions and the six-part answer [ai/functions.py, ai/ask.py] (NEW, proposed, additive)
**Status: the six functions of A are implemented in `ai/functions.py` and routed from `ai_ask`. The six-part answer (B, C, D) is built for all six: `sales_performance`, `attendance_summary`, `billing_conversion`, `cluster_performance` and `outlet_coverage` give it for why-questions, and `recommended_actions` gives it on its plain question patterns (it has no why route). A plain question to the other five still gets plain facts with source "function:<name>", tier "rule" and no `parts` key. `billing_conversion` has no recommended action and no owner for any role. `sales_variance_drivers` is not built.** Additions only: sections 3.12 and 3.13 are not touched. Lane B (Ashish) builds the panel against the shapes below; the layout example in G is **"layout only, not real figures"**. The first function (`sales_performance`) is pushed first; the others follow in the order of A.

**Scope of the build (agreed with Ashish).** In this order: `sales_performance`, `cluster_performance`, `attendance_summary`, `outlet_coverage`, `recommended_actions`, `billing_conversion`. `beat_adherence` is dropped (not computable yet: no view lists a beat's visits). `sales_variance_drivers` is a stretch item, built only if everything above is done and tested; it is not promised and has no shape here. Every function reads existing `engine/` functions only (no new SQL) and only the viewer's V_SCOPE.

---

#### A. The fixed functions (shared signature and return)
```python
sales_performance(viewer_code, entity=None, as_of=None) -> dict
cluster_performance(viewer_code, entity=None, as_of=None) -> dict
attendance_summary(viewer_code, entity=None, as_of=None) -> dict
outlet_coverage(viewer_code, entity=None, as_of=None) -> dict
recommended_actions(viewer_code, entity=None, as_of=None) -> dict
billing_conversion(viewer_code, entity=None, as_of=None) -> dict
```
- **Arguments.** `viewer_code` is any person. `entity` is a person code (default: the viewer); it must be the viewer or below the viewer in `APP.V_SCOPE`. `as_of` is `None` or the demo date ('YYYY-MM-DD'); any other date raises `BadInput`, because the KPI views read the demo clock.
- **Errors.** `NotFound` (unknown viewer or entity), `NotAllowed` (entity outside the viewer's V_SCOPE), `BadInput` (as_of is not the demo date, or has the wrong format; for `recommended_actions` an entity other than the viewer).
- **Return, the same keys for every function (exact):**

| key | type | meaning |
|---|---|---|
| `function` | str | the function name, e.g. "sales_performance" |
| `title` | str | a short heading for the answer |
| `window` | str | the period the figures cover, written from the data, e.g. "1 Dec to 9 Dec" or "1 Dec to 10 Dec, day open"; never a fixed date in code |
| `facts` | dict | every figure the answer may state: `{name: number or str or null}`. Shares are fractions (0.5714 = 57.1 %), rupees are whole numbers. Nothing outside `facts` may appear as a number in any text built from this result |
| `rows` | list[dict] | the table behind the answer (may be empty) |
| `unavailable` | list[str] | what the question asked for that cannot be answered today, one plain sentence each; `[]` when nothing is missing |

- **What `facts` and `rows` hold per function** (keys are fixed as listed; later versions may add keys, never remove or rename):
  - `sales_performance`: reads `kpi.sales_by_person`. `facts`: `invoiced_value`, `ordered_value`, `target_value`, `achievement_pct`, `bills`, `billed_outlets` (this month, for the entity's team). `rows`: one per person below (the DSRs, or the direct reports for a leader): `persona_code`, `persona_name`, `role`, `invoiced_value`, `ordered_value`, `target_value`, `achievement_pct`, `bills`. `unavailable`: a comparison with the previous month ("I can show this month only").
  - `cluster_performance`: reads `kpi.kpi_by_report` and `kpi.sales_by_person(…, "reports")`. `facts`: `reports`, `invoiced_value`, `target_value`, `achievement_pct`, `score_pct`. `rows`: one per direct report: `persona_code`, `persona_name`, `role`, `invoiced_value`, `target_value`, `achievement_pct`, `score_pct`. With nobody below to compare: `rows` is `[]` and `unavailable` says so.
  - `attendance_summary`: reads `kpi.attendance_counts` and `kpi.today_progress`. `facts`: `absent_days`, `leave_days`, `late_days` (this month, whole team), `dsrs_absent_today`, `dsrs_on_leave_today`, `dsrs_working_today`. `rows`: one per person with a record: `persona_code`, `persona_name`, `role`, `absent_days`, `leave_days`, `late_days`. `unavailable`: leave after the demo date (not in the data).
  - `outlet_coverage`: reads `executive.outlet_rows` and `executive.outlets_reached`. **Coverage = outlets reached / outlets owned (to confirm with the manager).** `facts`: `outlets_owned`, `outlets_reached`, `outlets_not_reached`, `coverage` (fraction, null when no outlet). `rows`: one per TSE in scope: `persona_code`, `persona_name`, `outlets_owned`, `outlets_reached`, `coverage`. `unavailable`: which beats were skipped (no beat-level view).
  - `recommended_actions`: reads `actions.top_actions` (and `assignable_people`). `facts`: `count`. `rows`: the viewer's Top actions: `rank`, `action_id`, `title`, `owner_code`, `owner_name`, `due_date`, `kpi`, `status`. Leaders only: for RSM, ASM, TSE and DSR `rows` is `[]` and `unavailable` says "Recommended actions are shown to the Head of GT and Cluster Heads".
  - `billing_conversion`: reads `kpi.sales_by_person` and `executive.invoice_source_rows`. **Billing conversion = invoiced / ordered (to confirm with the manager).** `facts`: `ordered_value`, `invoiced_value`, `conversion` (fraction, null when nothing is ordered), `billed_outlets`, `target_billed_outlets`, `outside_app_share`. `rows`: one per person below: `persona_code`, `persona_name`, `role`, `ordered_value`, `invoiced_value`, `conversion`. `unavailable`: how long ordered value has waited for an invoice (no view).
- **How a question reaches them.** The question router calls `ai/functions.py` (a keyword table, as the intents) after the how-to guide, definition, named-person, compare and area checks and before the intent table. A question none of them matches goes on as today.

---

#### B. The six-part result of `ask.ai_ask` for a why-question
`ai_ask(viewer_code, question)` keeps its signature and its errors. The existing keys stay with their meaning: `answer` (str), `table` (list[dict], the `rows` of the function), `sql` (null for a function), `source` (str), `sources`, `highlights`. For a why-question answered by a function:
- `source` is `"function:<name>"` of the main function (for example "function:sales_performance").
- **`parts` is a new key (dict) with exactly these six keys, always present:**

| key | type | content |
|---|---|---|
| `what_happened` | str | what the figures say, in one or two sentences, from `facts` |
| `why` | list of `{"link": str, "tag": "observed" or "plausible", "text": str}` | the chain from the outcome to its cause, one entry per link. `link` is one of "outcome", "driver", "issue", "entities", "checked". `observed` = a counted figure; `plausible` = an inference from timing or from another figure (never stated as a fact). `[]` is not used: see D |
| `business_impact` | `{"text": str, "label": "ESTIMATE" or null}` or null | what it costs; `label` is "ESTIMATE" when the figure is an estimate (a card ESTIMATE figure), null when it is a counted gap. null when no figure exists |
| `recommended_action` | str or null | the top action for the entity (its `action` text) when one exists |
| `owner` | str or null | "Name (CODE)" of the action's owner, the nearest manager of the affected entity (a suggestion the leader confirms) |
| `evidence` | list of `{"figure": str, "value": number or str or null, "source": str, "window": str}` | every figure used in any part. `figure` is the key in `facts`; `source` is "function:<name>" of the function the figure came from, or "kpi.kpi_summary" / "kpi.kpi_quality" (the KPI figures the reduced chain and the why-chain read), or "kpi.attendance_counts", "actions.top_actions", "executive.card_facts(month_end_forecast)" or "executive.card_facts(no_tse_outlets)"; `window` as in A |

- **`answer`** is the six parts joined as plain text, in this order, one heading per line: "What happened: …", "Why: …" (one entry per line, each starting "- "), "Business impact: …" (starts "ESTIMATE: " when the label is set), "Recommended action: …", "Owner: …", "Evidence: …" (each item as "figure value (window)"). A part that is null is left out. An old panel that shows only `answer` therefore still shows something useful.
- **Keys `ai_ask` returns for a six-part answer** (checked against a real call): `answer`, `table`, `sql` (None), `source` ("function:sales_performance" or "function:attendance_summary"), `tier` ("rule"), `parts`, `sources`, `highlights`. `parts` has exactly the keys `what_happened`, `why`, `business_impact`, `recommended_action`, `owner`, `evidence`. A plain function answer (the other four functions) has `answer`, `table`, `sql`, `source`, `tier`, `sources`, `highlights` and no `parts`. A `banner` key appears only on the model-written SQL stage.
- **Number guard.** Every number in the text of every part is checked against `facts` of the functions used (`ai/guard.py`). A part that fails is set to null; the other parts and the evidence stay.
- **Text is made by templates in code; no model is called on the question path.** (A reworded Why or Recommended action, if added later, is only by a button and goes through the same guard.)
- **`banner` (str) is present only on the model-written-SQL stage**, with exactly the text `Not certified: written by the AI model`. On every other stage the key is absent (not null). The existing `tier` value "model" and the source labels stay as they are.
- A why-question that no function can take is not answered by a guess: it gets the no-answer text with suggested questions, as today.

---

#### C. The reduced chain for RSM, ASM and TSE (and a DSR asking about themselves)
The cards, `top_actions` and `context` of 3.12 are for the Head of GT and Cluster Heads only (`viewer_row` is not relaxed). For an RSM, an ASM, a TSE (and a DSR about themselves) the answer is built from `engine/kpi.py` only (`kpi_summary`, `today_progress`, `kpi_quality`, `attendance_counts`, `sales_by_person`):
- `what_happened`: filled; it **starts with the sentence** "This is a reduced chain: it uses your team's KPI figures only (a DSR asking about themselves sees "it uses your own KPI figures only" instead; RSM, ASM and TSE see "your team's"); recommended actions and the executive cards are for the Head of GT and Cluster Heads."
- `why`: filled with the observed links the KPI figures allow (absent days, invalid share, completion), or the "cannot establish" entry of D.
- `business_impact`: filled only with the counted gap to target in rupees (label null); never an ESTIMATE (the ESTIMATE figures come from the cards).
- `recommended_action`: null. `owner`: null.
- `evidence`: filled.
- A GT or CH viewer always gets the full chain (cards, signals and the top action).

**Per function (what the chain reads).** Every number passes the guard; a part that fails is left out.
- `recommended_actions` (on its plain patterns): a GT or CH viewer gets the rank-1 action explained from the engine's own `problem` and `evidence` text, its `expected_impact` (ESTIMATE only when the engine marks it so), its `action` and its owner. Each engine text is kept only if every number in it is backed by a figure of the row; a text the guard rejects is left out and the title and action stay. Other roles get the reduced chain: the sentence that actions are not shown at their level, then their KPI figures.
- `billing_conversion` (invoiced / ordered, to confirm with the manager): above 1 the answer starts with the fixed sentence "Invoiced is higher than ordered this month. This is not an error: the definition of billing conversion is still to be confirmed with the manager."; at or below 1 the business impact is the counted rupees ordered but not invoiced. `recommended_action` and `owner` are null for every role. The outside-app share is shown to the Head of GT and Cluster Heads only, as a counted share and not as a cause.
- `cluster_performance`: the direct reports furthest from target, then the completion, absence and invalid-visit links of the one furthest. The Head of GT and Cluster Heads get the month-end ESTIMATE and the top action; others get the counted gap. A DSR has nobody below, so the answer is the D case.
- `outlet_coverage` (reached / owned, to confirm with the manager): the TSEs with the lowest coverage, then the lowest one's market days against working days and its absent days; "fewer market days means fewer visits" is tagged "plausible". The Head of GT and Cluster Heads get the card 3 ESTIMATE (a different group of outlets from the coverage figure) when outlets have no TSE in market; otherwise the impact is the counted outlets not reached. A DSR has no TSE outlets, so the answer is the D case.

---

#### D. When the data cannot establish a cause
If none of the linked figures explains the outcome, the answer does not guess:
- `why` holds exactly one entry: `{"link": "checked", "tag": "observed", "text": "The data shows what happened but not why: …"}`. The text **begins with the exact sentence** "The data shows what happened but not why" and then lists what was checked, for example "I checked absences, invalid visits and plan adherence for these people and none explains it."
- `what_happened` and `evidence` are filled. `business_impact` is filled when a figure exists, else null. `recommended_action` and `owner` are filled only for a GT or CH viewer when `top_actions` has an action for the entity, else null.

---

#### E. The model-written SQL stage and `ASSISTANT_SQL_FALLBACK`
- The setting is read with `config_value("ASSISTANT_SQL_FALLBACK", "on")`; the text is trimmed and compared in lower case. **"off" skips the model-written SQL stage for every question. Any value other than "on" or "off" counts as "on"** (and is logged). **When the setting is "off", no stored model-SQL answer is served from the cache for any question** (cached rule-book answers are still served).
- **The stage is also skipped for every why-question, whatever the setting.** A stored model-written answer in the cache is not served to a why-question either.
- When the stage is skipped the answer is the no-answer text with the suggested questions.
- When the stage runs, its result carries the `banner` of B and its tier stays "model".

#### F. Stage order
1. **Fixed functions** (A). 2. **Intents** (the existing fixed-rule answers, no model). 3. **Cache** of earlier answers. 4. **Rule book** (RAG over `docs/policies/*.md`). 5. **Model-written SQL**, last, and only under E. Stages 1 and 2 never call a model. The existing vetted answers (how-to guide, definitions, named person, compare, area, future leave) keep their place ahead of stage 1.

---

#### G. Layout only, not real figures
Only the shape: the placeholders in angle brackets stand for text or numbers that the code fills from `facts`; this object is not in `docs/samples`.
```
{"answer": "<the six parts as plain text>", "table": ["<rows of the function>"], "sql": null, "source": "function:<name>",
 "parts": {
   "what_happened": "<text>",
   "why": [{"link": "outcome", "tag": "observed", "text": "<text>"},
           {"link": "driver", "tag": "observed", "text": "<text>"},
           {"link": "issue", "tag": "plausible", "text": "<text>"}],
   "business_impact": {"text": "<text>", "label": "ESTIMATE"},
   "recommended_action": "<text>",
   "owner": "<Name> (<CODE>)",
   "evidence": [{"figure": "<facts key>", "value": "<number>", "source": "function:<name>", "window": "<window text>"}]}}
```
The model-written SQL stage adds one key and has no `parts`: `{"answer": "<text>", "table": [...], "sql": "<sql>", "source": "sql", "tier": "model", "banner": "Not certified: written by the AI model"}`.
