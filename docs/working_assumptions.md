# Working assumptions (decided by the team on 14 Dec, to be confirmed by the manager)

Written for: the Smart RTM team (Veeru, Ashish) and the manager who will confirm them.

These are the team's decisions for building the executive screen, taken on 14 Dec 2026. They answer open questions 4 to 9 of the audit in `docs/poc_assessment.md` (section 14, on the branch `veeru-panel-v2`). None of them is confirmed by the manager. Every item below has the status **working assumption, not confirmed**.

Overlay rule that applies to all four: core history, the existing config rows and the existing views are not edited. New behaviour is added next to them (new config rows, new engine code that reads them).

All data is synthetic. Figures quoted from the audit were read from `data/srtm.duckdb` on 14 Dec 2026.

---

## 1. Market day rule: the same for TSE and DSR

**Assumption.** A person-day is a **market day** when the person was present and made **10 or more genuine visits**. TSE and DSR use the same number.

**Where it is used.** The "not working" share, "people with 0 market days", "yesterday 10+ visits share", the present-not-market days, the market days lost, and "outlets with no TSE in market" on the executive screen. The screen's "Method and assumptions" text shows the rule in words.

**How the setting is kept.** One setting per role in `CONFIG_THRESHOLD` (proposed names, new rows):

| Name | Value |
|---|---|
| `MIN_VISITS_MARKET_DAY_DSR` | 10 |
| `MIN_VISITS_MARKET_DAY_TSE` | 10 |

The existing `MIN_VISITS_MARKET_DAY` and the view `V_TSE_DAY` are **not edited**. The new engine reads the two per-role settings.

**How to change it later.** Change one value in `CONFIG_THRESHOLD`: for example set `MIN_VISITS_MARKET_DAY_TSE` to a different number if the manager wants a separate TSE rule. No code change.

**Consequence, stated plainly.** With this rule TSEs count as not working on **30 to 39 % of days** (audit: Sep 32.1 %, Oct 30.3 %, Nov 37.5 %, Dec to date 39.3 %). The company target `TARGET_NOT_WORKING_PCT` is 15 %, so **the 15 % company target will be breached** while this rule stands. That is a result of the rule, not necessarily of poor field work. If the manager wants a TSE-specific rule or a separate TSE target, it is a config change (above).

**Status.** Working assumption, not confirmed.

---

## 2. No next-month cost forecast

**Assumption.** The forecast covers the **current month-end only**. There is **no next-month cost forecast**. **January is not added** to the calendar (`CALENDAR` ends on 31 Dec 2026 and stays as it is).

**Where it is used.** Card 2 (field cost with no market work) shows the cost to date and the current month's projection; Card 5 (month-end forecast) shows baseline, target and intervention for December only.

**How to change it later.** It needs two decisions together: the manager approves adding January working days (new rows through a new table or an approved calendar extension), and the team adds a next-month line to the forecast. Until both happen, the screen does not show a next-month figure.

**Status.** Working assumption, not confirmed.

---

## 3. Rupee figures use DEMO values

**Assumption.** The four rupee assumptions are filled with demo values so that rupee figures can be shown. They are new `CONFIG_THRESHOLD` rows, each with the comment **"DEMO VALUE, replace when the manager confirms"**:

| Name | Demo value | Used for |
|---|---|---|
| `FIELD_COST_PER_PERSON_DAY` | 2500 | Field cost with no market work (present-not-market person-days x this value) |
| `SALES_REALISATION_RATE` | 0.6 | Secondary sales at risk (potential of outlets with no TSE in market x this rate) |
| `SALES_LOSS_WITHOUT_TSE` | 0.10 | Secondary sales at risk (share of sales lost when no TSE covers the patch) |
| `INTERVENTION_RECOVERY_PCT` | 0.5 | Intervention line of the month-end forecast (share of the lost days' billing that is recovered) |

**Labelling.** Every rupee figure built from these values shows the **ESTIMATE** label and a method note. **Counts and days stay facts** (for example 10 present-not-market person-days, 250 outlets) and carry no ESTIMATE label.

**Where it is used.** Cards 2, 3 and 5, the impact figures, and the expected impact on the Top 5 actions.

**How to change it later.** Replace the four values in `CONFIG_THRESHOLD` once the manager confirms them, and remove the "DEMO VALUE" comment. No code change.

**Caution carried over from the audit.** The data shows no observed sales effect yet for TS004's patch (its billing did not fall while the TSE was out of the market), so "secondary sales at risk" is a risk estimate, never a loss.

**Status.** Working assumption, not confirmed (demo values).

---

## 4. The 264 TSE visits with no plan (all time): a neutral count

**Two different figures are both 264. They are not the same figure. The equal value is a coincidence.**

| | Figure A: TSE visits with no plan | Figure B: genuine TSE visits, 1 to 9 Dec |
|---|---|---|
| Value | **264** | **264** |
| Period | All time in the data (1 Sep to 10 Dec) | 1 to 9 Dec only |
| What is counted | `VISIT_LOG` rows with no `plan_id` (all are TSE visits) | All genuine TSE visits |
| Split | TS001 83, TS002 76, TS003 64, TS004 41 | 234 in plan + 30 not in plan |
| Meaning | UNKNOWN | Known: a reconciliation (in plan + not in plan = genuine) |

Do not read them as one number, and do not add or compare them. Only the 30 not-in-plan visits of Figure B belong to Figure A (they are its December part); the 234 in-plan visits are not in Figure A at all.

**Assumption (Figure A).** The all-time count of TSE visits with no plan, **264**, is shown as a **neutral count** ("visits not in plan"), with **no "good" or "bad" wording**. Their meaning is **UNKNOWN**.

**What is known about Figure A (audit).** All 264 are TSE visits (TS001 83, TS002 76, TS003 64, TS004 41), all outcome "No order", all genuine, spread over every month. No DSR visit lacks a plan. What they are (joint visits, ad-hoc calls, supervision) is not in the data.

**Figure B is a separate figure.** For 1 to 9 Dec the genuine TSE visits are **264**, of which **234 are in plan** and **30 are not in plan**. It is a reconciliation check, not an assumption, and it has nothing to do with the all-time 264 beyond sharing the value.

**Where it is used.** Card 4 (MJP adherence: in plan and not in plan). The screen shows the in-plan and not-in-plan counts side by side for the selected period (for 1 to 9 Dec: 234 and 30). Whenever the screen quotes the all-time no-plan count it must say "all time", so the two 264s are never confused.

**How to change it later.** When the manager explains what these visits are, the label and the NOW WHAT wording for Card 4 can be updated. Until then no recommendation depends on them.

**Status.** Working assumption, not confirmed. Meaning UNKNOWN.

---

## Still open with the manager

1. **Targets never change by month.** `TARGETS` holds 12,048,600 for every month, the TSE target equals the DSR total, and the billed-outlets target is 989 of 1,000 outlets (99 %). There is no cluster or region target row. Does the manager want realistic month-varying cluster targets added as **new** rows in a new table, or should we work with what exists?
2. **The 15 % company target** (`TARGET_NOT_WORKING_PCT`). Under the working rule in section 1 it is breached by the TSE share alone. Does the manager keep 15 % for everyone, or set a separate TSE rule or target?
3. **The forecast method.** The team uses run rate on completed working days x working days in the month, with the sensitivity of including the open day, and an intervention line from the recovery assumption. The manager has not confirmed this method, nor that the data of the first 7 days is a fair basis for the month.
4. **Replacing the demo values** in section 3 with real ones (cost per person-day, realisation rate, share lost without a TSE, recovery share).
5. **Confirming the field-people definition** (DSR + TSE), "yesterday" as the previous working day, and "secondary sales" as invoice lines (audit open question 6).
6. **The ranking weights** for the Top 5 actions (audit section 9).
7. **What the 264 no-plan TSE visits mean** (section 4).
8. **Next-month forecast and January calendar**, if the manager later wants them (section 2).

---

## Added 14 Dec 2026 (working assumptions, not confirmed by the manager)

These cover open items 1, 3 and 4 of the signature sheet (`docs/executive_signatures.md`, section 3.12 of `CONTRACT.md`). They use the sheet's current definitions. All are illustrative demo choices.

### Open item 1: settings that are new
- `MIN_VISITS_MARKET_DAY_DSR` and `MIN_VISITS_MARKET_DAY_TSE` (10 each) and the four rupee demo values (`FIELD_COST_PER_PERSON_DAY` 2500, `SALES_REALISATION_RATE` 0.6, `SALES_LOSS_WITHOUT_TSE` 0.10, `INTERVENTION_RECOVERY_PCT` 0.5, each "DEMO VALUE, replace when the manager confirms") are already in sections 1 and 3 above and are not repeated. Not confirmed.
- `TOP_ACTIONS_N` = 5: the number of next best actions shown on the executive screen (a new `CONFIG_THRESHOLD` row). Not confirmed.

### Open item 3: Card 5 intervention rule (illustrative, ESTIMATE)
- Intervention = baseline + days lost x the patch's average daily billing per completed working day x `INTERVENTION_RECOVERY_PCT`. Not confirmed.
- Stand-in example: TS004's patch, 7 days x 155,390 a day (1,087,732 invoiced / 7 completed working days) x 0.5 = 543,866 added to the baseline of 11,611,462, which gives about 12,155,328. Illustrative only. Not confirmed.
- It is an ESTIMATE with a method note, and the wording is "could reach about", never "will". Whether lost days can still be recovered, and whose days count, is not defined. Not confirmed.

### Open item 4: secondary sales at risk
- Secondary sales at risk = potential x `SALES_REALISATION_RATE` x `SALES_LOSS_WITHOUT_TSE` (stand-in: 2,742,740 x 0.6 x 0.10 = about 164,564 a month). Not confirmed.
- The "share of the month without cover" that the audit mentions is **not used**. Not confirmed.
- It is an ESTIMATE, a risk and not a loss (the patch's billing has not fallen so far). Not confirmed.

## Signal rules, 14 Dec 2026 (not confirmed)
All eight settings already exist in `CONFIG_THRESHOLD`; no new rows. `engine/signal_rules.py` reads them and hard-codes none. These are working readings of what each setting means. Values are the existing ones.
- `NO_MARKET_DAY_STREAK` (5): a person fires when the run of their latest Present days, each under the market-day minimum, is at least 5 working days. Absent and Leave days are skipped (neither counted nor breaking the run). Data check: TS004 has 13 (23 Nov to 9 Dec). Not confirmed.
- `ABSENT_DAYS_ALERT` (2): a person fires when their Absent days in the window reach 2. Leave is not absence. Data check, 1-9 Dec: DS006 3 (7-9 Dec in a row) and DS004 2 fire. Not confirmed.
- `ADHERENCE_MIN` (0.7): a person (or a group of people) fires when visits made / visits planned is under 0.70. DSR: genuine visits on Present days over planned lines; TSE: Visited lines over lines not Removed. Data check, 1-9 Dec: TS004 15 of 84 and DS008 95 of 166 fire; the pooled TSE figure 234 of 336 (69.6 %) is 0.4 points under. Not confirmed.
- `RUNRATE_GAP` (0.1): fires when the run rate (invoiced / completed working days x working days in the month) is more than 10 % under the target, as a fraction of the target. Built from DSR-level rows. Data check, 1-9 Dec: CL001 89.2 % of target (gap 10.8 %) fires; CL002 and the company (96.4 %) do not. Not confirmed.
- `OUTSIDE_APP_RATE` (0.05): fires when more than 5 % of a distributor's invoice value has source "Outside app". Data check: DB002 138,958.84 of 1,087,059.24 = 12.8 % for 1-10 Dec, and 99,651.32 of 960,384.00 = 10.4 % for 1-9 Dec; the other three distributors are under 2 %. Not confirmed.
- `INVALID_PCT_ALERT` (0.05) and `INVALID_VISITS_ESCALATE` (2): a person fires on share when invalid visits are at least 5 % of their visits in the period, and on a day when they have at least 2 invalid visits that day. Data check, 1-9 Dec: DS008 38 of 133 and DS004 8 of 112 fire. `ANOMALY_RATE_7D` (0.1) is not used. Not confirmed.
- Market day, two names: `engine/signal_rules.py` reads `MIN_VISITS_MARKET_DAY_DSR` and `MIN_VISITS_MARKET_DAY_TSE` when they exist in `CONFIG_THRESHOLD`; otherwise it falls back to `MIN_VISITS_MARKET_DAY` (10). The two role keys are planned for Tuesday; until then every role uses the plain key. Not confirmed.
- Severity: one level, "breach", plus `breach_ratio` (measured value against the setting; 1.0 is exactly on it). A finer scale would need a new setting. Not confirmed.

## Grouping signals by person, 14 Dec 2026 (approved by Ashish on 14 Dec 2026; not confirmed by the manager)
- `engine/signal_rules.py: group_by_person` groups only person-level signals (`subject_type` "person") by person. Distributor, cluster and pooled-group signals (for example DB002 outside-app, CL001 run-rate, pooled TSE adherence) stay as separate alerts in the `other` list. Not confirmed.
- A person's headline is the first of their signals in `HEADLINE_ORDER`: no-market-day streak, absent days, run-rate gap, outside-app rate, adherence floor, invalid-visit share, then invalid-visit day count (the last is placed after the share so that a person with only that signal is not orphaned). Not confirmed.
- The person's other signals are kept as "also flagged" in the same order; same-code signals are sorted by period start. The Top 5 ranking later uses the full set, so every signal stays reachable (in a person's `all` list or in `other`). Not confirmed.
- People are ordered by the headline's breach ratio, largest first, then person code. `HEADLINE_ORDER` is a rule in code, not a `CONFIG_THRESHOLD` setting. Not confirmed.
- An unknown signal code or a missing subject code raises a ValueError. Not confirmed.
- Outside-app is a distributor signal today; it would head a person only if a per-person version were produced. Not confirmed.

## Executive engine: fallback settings and working definitions, 14 Dec 2026 (not confirmed by the manager)
Written for the team and the manager. Every item here is a **working assumption, not confirmed**. None of these settings has a `CONFIG_THRESHOLD` row yet: `engine/executive.py` holds them in one `FALLBACKS` dict and reads each through `config_value(name, default)`, so a table row, when it exists, wins and no code changes. `method_and_assumptions` says for each setting whether its value comes from the table or the fallback.

### Fallback settings (all not confirmed)
| Name | Fallback | Used for |
|---|---|---|
| `FIELD_COST_PER_PERSON_DAY` | 2500 | DEMO VALUE, replace when the manager confirms. Field cost with no market work |
| `SALES_REALISATION_RATE` | 0.6 | DEMO VALUE, replace when the manager confirms. Secondary sales at risk |
| `SALES_LOSS_WITHOUT_TSE` | 0.10 | DEMO VALUE, replace when the manager confirms. Secondary sales at risk |
| `INTERVENTION_RECOVERY_PCT` | 0.5 | DEMO VALUE, replace when the manager confirms. Card 5 intervention and the "pts if half recover" chip |
| `TOP_ACTIONS_N` | 5 | Default number of next best actions |
| `TOP_ACTIONS_W_IMPACT` | 25 | Ranking weight, financial impact (audit section 9, proposed) |
| `TOP_ACTIONS_W_SEVERITY` | 20 | Ranking weight, severity |
| `TOP_ACTIONS_W_URGENCY` | 15 | Ranking weight, urgency |
| `TOP_ACTIONS_W_RECOVERABILITY` | 15 | Ranking weight, recoverability |
| `TOP_ACTIONS_W_NUMBER_AFFECTED` | 10 | Ranking weight, number affected |
| `TOP_ACTIONS_W_FEASIBILITY` | 10 | Ranking weight, feasibility |
| `TOP_ACTIONS_W_EVIDENCE` | 5 | Ranking weight, evidence confidence |
| `TOP_ACTIONS_DUE_DAYS` | 2 | Due date of an action = reporting day plus this many working days |
| `OFFICE_WORK_SINCE` | 2026-11-17 | DEMO ANCHOR from the audit (docs/poc_assessment.md), replace when the manager confirms. Start date of the office-work line count |

`MIN_VISITS_MARKET_DAY_DSR` and `MIN_VISITS_MARKET_DAY_TSE` have no fallback of their own: `engine/signal_rules.py` falls back to `MIN_VISITS_MARKET_DAY` (10) when the role key is absent.

### Office-work lines (card 2 and card 4)
- The count is the person's plan lines with `miss_reason` "Office / review work" from `OFFICE_WORK_SINCE` through the **last completed working day**: 146 for TS004 for 1 to 9 Dec. The audit's 156 includes the open day (10 Dec); the engine does not count the open day. Both numbers are pinned in tests. The text says "since 17 Nov, to 9 Dec". Not confirmed.
- A fixed anchor is used because no rule on the data gives 17 Nov: the first "Office / review work" line of TS004 is 2 Sep (374 lines in all, 364 up to 9 Dec), and TS004 had earlier days under 10 genuine visits. If the person has no such lines since the anchor, the card leaves the row out. Not confirmed.

### Top next best actions: ranking (all working definitions, not confirmed)
- Score = sum of weight x criterion; each criterion is scaled to 0-1 as the value divided by the largest value among the day's candidates (0 when the largest is 0). Ties: due date, then `action_id`.
- **Impact:** the ESTIMATE rupee amount of the action's expected impact (field cost of the person's present-not-market days; the run-rate gap in rupees; sales at risk on A-class outlets). 0 when the expected impact is a FACT count (absent days, visits not made, invalid visits, outside-app value).
- **Severity:** the headline signal's `breach_ratio`. A ratio of None (a value of 0 under a floor) counts as the largest finite ratio of the day. The patch action takes the severity of its TSE's own headline signal (1.0 when the TSE has none).
- **Urgency:** 1.0 for a loss that grows with every working day (no-market-day streak, patch action); for every other rule 1 / (1 + working days left in the month from the reporting day).
- **Recoverability:** 0 for a day that has passed (absent days, invalid-visit day); otherwise working days left in the month (reporting day included) / working days in the month.
- **Number affected:** people (or DSRs of the cluster or distributor, or outlets of the patch) in the candidate / people (DSRs, outlets) in the viewer's scope.
- **Feasibility:** 1 when the preliminary owner (reports_to of the affected person) is in the viewer's scope, else 0.
- **Evidence confidence:** 1.0 for a signal counted from rows; 0.5 for a projection (run-rate gap) or an assumption (the patch action).

### Top next best actions: candidates and owners (not confirmed)
- One action per person, from the headline signal of `group_by_person`; the person's other signals are named in the evidence as "also flagged" (the first 3, then "and N more").
- The run-rate rule is applied at **cluster** level only (CL001 is an action); a run-rate action for a single DSR is not produced. The outside-app rule is per distributor. Pooled-role signals (for example the pooled TSE adherence) are never actions.
- The card-3 patch action: one per TSE with 0 market days that has at least one A-class outlet, with its own rule code `NO_TSE_PATCH` (TS004 can have both this and the streak action).
- Owner = `reports_to` of the affected person (TS004 to AS004). A distributor alert goes to the ASM above the TSE of its DSRs; a cluster alert to that cluster's Cluster Head. The owner moves one up while it is the subject of a higher-ranked action (DS008's owner TS004 is the subject of the streak action, so DS008's action goes to AS004).
- A CH sees the person alerts in their V_SCOPE, their own cluster alert (owner: themselves, so `assignable` is false) and distributor alerts whose DSRs are in scope.

### Due date (not confirmed)
Reporting day plus `TOP_ACTIONS_DUE_DAYS` working days (10 Dec gives 14 Dec), counted on `CALENDAR`; every action of a day has the same due date. When the calendar ends before the count is reached (it ends on 31 Dec), the last working day in the calendar is used.

### Derived action_id (not confirmed)
`AC` + 6 digits from a stable hash (SHA-256) of `as_of|rule_code|entity_code`, so the same data and day always give the same id and nothing is stored. A collision inside one day's list moves to the next free number, in the order of rule code then entity code. The proposal is that this derived id stays as the stored id when the action tables exist (`status` is always "Open" and `task_id` null until then).

### Chips (not confirmed)
Fixed templates per rule code (docs/executive_signatures.md, section C), built only from numbers in the action's evidence and expected impact. "Biggest gap" goes to the candidate with the largest breach ratio of the day (the patch action has none). The "pts if half recover" chip is ESTIMATE: present-not-market days of the person x `INTERVENTION_RECOVERY_PCT` / all field person-days in the viewer's scope x 100.

### Cards, other readings (not confirmed)
- Card 3 "outlets reached" counts outlets of the patch with a genuine TSE visit from the 1st of the month to the reporting day, the open day included (16 of 250), as the audit does.
- Card 5 intervention adds, for each TSE with 0 market days, that TSE's days that were not market days x the patch's invoiced value per completed working day x `INTERVENTION_RECOVERY_PCT`. "Baseline counting the open day" uses the open day as an extra working day when it is one.
- Percentages in texts are printed from the unrounded ratio (CL002 31.0%); the card fields round to 4 places.
- When the month has no completed working day yet, counts are 0, ratios and forecasts are None and `top_actions` returns an empty list.


### Card status colour (added 14 Dec 2026, not confirmed)
Each card has an optional `status` ("green", "amber", "red" or none), made by the same comparison on the same unrounded numbers that writes its text. Rules are in section 3.12 of `CONTRACT.md` (Card `status`).
- Card 1: red when the share is above `TARGET_NOT_WORKING_PCT` (0.15); amber when within target but a cluster is above `CLUSTER_NOT_WORKING_MAX` (0.20) or the rise is above `NOT_WORKING_TREND_PTS` (5); else green. No previous month: the trend test is skipped.
- Card 2: no status (the text makes no comparison).
- Card 3: green at 0 outlets with no TSE in market, amber above 0.
- Card 4: per role against `ADHERENCE_MIN` (0.7): green none under, amber one, red both. It follows the per-role comparison, not the headline value against 70%; for GT001 the headline is 79.2% and the status is amber because the TSE figure is 69.6%.
- Card 5: green when the baseline is above the target, amber otherwise.
- **The amber/red split on cards 3, 4 and 5 is our choice, the text only makes a yes/no comparison; to confirm with the manager.**


### Executive screen wording and recency fixes (14 Dec 2026, not confirmed)
- **Card 4, "the other TSE(s)":** one other TSE is written "the other TSE 92.9%", two or more "the other TSEs a, b and c", none: no clause.
- **Card 5, gap row:** above target the detail row is "Above target by" with the absolute value; otherwise "Gap to target". With no TSE patch that lost days, the next step line says nothing is added to the baseline; below target it names the step (close the gap with billing in the days that remain, no owner); above target it says no step is needed.
- **Card 3, no TSE-less patch:** no parts and one detail row, "Outlets with no TSE in market" = 0 (CONTRACT 3.12 now says 1 to 8 detail rows).
- **Titles:** "this week" is removed from the action "Cover TS004's 40 A-class outlets first" and from the card 1 follow-up line. **The due date rule is unchanged (as_of + 2 working days, `TOP_ACTIONS_DUE_DAYS`).**
- **Recency of INVALID_DAY actions:** kept only when the day (`period_end`, a date) is at most `ESCALATION_HOURS` / 24 whole days before as_of. 48 hours = 2 days, counted in calendar days: as_of 10 Dec keeps 8, 9 and 10 Dec. No new setting. `ABSENT_DAYS` is not changed. Result: the Top 5 of CH001 (3 actions) and CH002 (4 actions) on 10 Dec is shorter than 5; it is not padded.


### Action tables, settings rows and reset (15 Dec 2026, not confirmed)
- **Settings rows** (`sql/05_action_tables.sql`, insert if missing): the values equal the code fallbacks, so no figure changes. `CONFIG_THRESHOLD` has only `param_name` and `value` (text), so the "DEMO VALUE, replace when the manager confirms" label for the four rupee settings stays in `engine/executive.py` (DEMO_NAMES). `MIN_VISITS_MARKET_DAY_DSR` and `_TSE` (10 each) are working assumptions. `ASSISTANT_SQL_FALLBACK` = 'on' is **dormant**: nothing reads it until `ai/ask.py` does.
- **The id is bound to the as_of date. When top_actions reads saved actions it will match them on rule code plus entity code, and it will match Done actions too: a Done action leaves the Top 5 and the next-ranked candidate moves up (the filter runs before the limit, so the list still fills to TOP_ACTIONS_N where candidates remain). A rule that brings a Done action back after N days while its signal is still breached is not built; decide later, not needed for the demo. Decided 15 Dec 2026 (team lead).** The merge of saved status into `top_actions` is not built yet.
- **Scope check** of an action: `owner_code` (and `assigned_to` once set) against V_SCOPE of the viewer.
- **Times** come from `engine/clock.py: now()` (demo clock), as `create_task` and the nudges do. No column has `DEFAULT now()` or `CURRENT_TIMESTAMP`.
- **Reset** (`python -m loader.reset_actions`): removes from `APP.TASKS` only the tasks listed in `ACTION_ITEM.task_id`, then empties `ACTION_EVENT` and `ACTION_ITEM`. This is safe only because **`assign_action` will always create a new task and never link an existing one**, so a seed task is never referenced. For those tasks only, it first removes the rows that point at them: their notifications (`ref_type` 'Task'), checklist items (`item_type` 'Task') and escalations (`subject_type` 'Task'), plus what hangs off those escalations by their own keys (later R3 steps, their notifications and emails; the chain is short because it stops at GT001, and the command stops without deleting anything if it is longer than 10 steps). Order: collect the ids, delete the dependents, then the tasks, then `ACTION_EVENT` and `ACTION_ITEM`. Nothing that points at a seed task is touched. It prints the count removed per table.


### Saving actions (15 Dec 2026, not confirmed)
- **Atomic assign:** `assign_action` writes ACTION_ITEM, the task (with its notification and checklist item), the link, the status and the Assigned event inside one transaction (`core/db.py: transaction()`, BEGIN / COMMIT, ROLLBACK on any error). A crash or an error leaves no unlinked task, no event and no action row, so `reset_actions` (which finds action tasks through `ACTION_ITEM.task_id`) cannot miss one. `mark_action_done` and `remind_task` use the same helper.
- **Reminder window:** `ACTION_REMINDER_HOURS`, code fallback 24, no settings row. Not `ESCALATION_HOURS` (48).
- **No self-assignment.** `assigned_to=None` means the suggested owner only if that owner is strictly below the viewer, else BadInput "choose an assignee".
- **Write scope:** the owner or above; first to assign wins. Comments need only that the viewer can see the action.
- **Next day:** saved actions are matched in `top_actions` on (rule code, entity code), ignoring the date; the latest saved row (updated_at, then created_at) decides. An action assigned on 10 Dec is still Assigned on 11 Dec (same task, assignee and due time, under the new day's id). Done and Dismissed stay out, with no "comes back after N days" rule (15 Dec decision). The new id finds the saved row, so a second assign raises InvalidState and Done / comments act on the stored row.
- **mark_action_done by a viewer who is not part of the task** closes the task as its assigner.


### Role KPI strips as built (15 Dec 2026, not confirmed)
- **Our choice, to confirm with the manager** (each has a `# our choice` comment in `engine/role_kpis.py`): `visits_today`, `own_visits_today` and `team_on_target_today` (also on the CH strip) are amber while the day is open and red after `KPI_DAY_CLOSE_TIME` when the target is not reached (`visits_today` is red earlier when the DSR is behind the pace, an existing rule); the month-end billing KPIs are green (above the target) or amber, never red, as card 5; `team_absent_today` has status null because no setting says how many is too many.
- **Existing settings used:** `DSR_MIN_COMPLETION_PCT`, `KPI_SCORE_TARGET_PCT` (through `score_on_target`), `INVALID_PCT_ALERT`, `ABSENT_DAYS_ALERT`, `ADHERENCE_MIN`, `KPI_TEAM_TARGET_PCT`, `KPI_DAY_CLOSE_TIME`, `MIN_VISITS_MARKET_DAY_TSE`, and `MIN_MARKET_DAY_PCT` (first reader: `tse_kpis`, `config_value` with the fallback 0.66).
- **Lowest and highest** are the team's DSRs sorted by (score, code): lowest first, highest last; the same person only when one DSR is scored (decided 15 Dec 2026, team lead).
- **Windows:** the score, completion, plan adherence and billing use completed days (`period_end`); market days, absent days, invalid visits and "today" figures include the open day, and every caption says which, with dates taken from the data.
- **TSE market days** count the open day as a working day in the denominator (the view does), so a TSE can look low early on a day that is not over.
- **No KPI is invented:** an unavailable KPI keeps its key with value null, status null and a caption with the reason.


### Assistant fixed functions and the six-part answer (15 Dec 2026, not confirmed)
- **Billing conversion = invoiced / ordered.** To confirm with the manager. Orders and invoices stay separate measures; the ratio is null when nothing was ordered.
- **Coverage = outlets reached / outlets owned.** To confirm with the manager. "Reached" means at least one genuine visit this month; coverage is not billing coverage (billed outlets).
- **The six-part answer is template text with no model on the question path.** Code fills What happened, Why, Business impact, Recommended action, Owner and Evidence from the figures of the fixed function and from the existing cards and top actions (GT and CH). Every number is checked against the facts; a part that fails the check is dropped. A reworded Why or Recommended action is not part of the first build.
- **beat_adherence is dropped** (no view lists a beat's visits). **sales_variance_drivers is a stretch item**, built only after the six agreed functions are done and tested.

### Executive report (15 Dec 2026, not confirmed)
- **The demo_note comes out when the manager confirms the rupee values.** Until then every executive report carries "Rupee estimates use demo values that the manager has not confirmed." (CONTRACT 3.15).
