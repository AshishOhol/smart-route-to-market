# Executive screen signatures (Head of GT and Cluster Heads)

Written for: Ashish (Lane B), who builds the GT and CH screens against stand-in data; and the manager who confirms the open items at the end.

The same text is appended as section 3.12 at the end of `CONTRACT.md`. Source: `docs/poc_assessment.md` sections 7-13 and `docs/working_assumptions.md` (both not confirmed by the manager).

### 3.12 Executive screen for Head of GT and Cluster Heads [engine/executive.py, engine/actions.py] (NEW, proposed, additive)
**Change control for this section.** Ashish (Lane B) approved additions to CONTRACT.md on 14 Dec 2026: additions only, no edits to existing lines. Nothing above this line was changed. Status: **proposed signatures, not yet implemented**; Lane B builds the GT and CH screens against the stand-in examples below (copy them into `core/mock.py`). Every example is **"stand-in, not computed"**: synthetic values consistent with the audit of 1-9 Dec 2026 (`docs/poc_assessment.md` sections 7-13) and the team's working assumptions (`docs/working_assumptions.md`, not confirmed by the manager). Pages never read tables or views; they call only the functions below.

**Rules for every function in this section**
- **Viewer.** `viewer_code` is `GT` or `CH` role only; any other role raises `NotAllowed`, an unknown code `NotFound`. Scope = V_SCOPE of the viewer: GT sees all 23 people, a CH only their cluster (figures, actions and tasks of other clusters are never returned). Exception: `comment_task` and `accept_task` take an `actor_code` because the assignee (any role) uses them.
- **Reporting date and period.** `as_of` ('YYYY-MM-DD', default the demo date `engine.clock.today()`) is the reporting day and is treated as still open. Period = 1st of that month up to the last COMPLETED working day before `as_of` (today: 2026-12-01 to 2026-12-09, 7 working days). A bad date raises `BadInput`. Ratios are fractions (0.226 = 22.6 %), `None` on a zero denominator. Differences between two shares are **percentage points** (`change_pts`, 1 decimal), never %. Rupees are whole numbers, unit `"INR"`.
- **Where numbers come from.** Deterministic Python or SQL over DSR-level and person-level rows only. Never SUM over the roll-up rows of the leader levels (the double-counting trap, `docs/ai_logic.md` section 10). Every figure is recomputable by `engine/verify.py`.
- **Text.** `why`, `so_what`, `now_what` are filled from those numbers by **templates**. A model may only reword them and the reworded text must pass the existing number guard (`ai/guard.py: unknown_pairs`); otherwise the template text is returned (`text_source` "template" or "model"). Action `chips` are fixed templates and are never reworded by a model; their numbers are checked with the same guard (`ai/guard.py`) against the numbers of that action's own evidence and `expected_impact`, plus the one computed number named in the pts chip (section C). A string that quotes an ESTIMATE figure carries the word ESTIMATE next to it. Card 3 writes sales at risk as a risk, never a loss (no fall in billing is observed yet). Card 4 uses no good or bad wording for visits not in plan. Cards 1 and 5 are never joined by a causal sentence.
- **FACT or ESTIMATE.** Counts and days are `FACT`. Any rupee figure built from the DEMO settings (`FIELD_COST_PER_PERSON_DAY`, `SALES_REALISATION_RATE`, `SALES_LOSS_WITHOUT_TSE`, `INTERVENTION_RECOVERY_PCT`) and every projection is `ESTIMATE`: it carries `"label": "ESTIMATE"` and a plain-words `"method"`. A FACT has `label` and `method` null.
- **Market day.** A person-day is a market day when the person was present and made at least `MIN_VISITS_MARKET_DAY_DSR` (DSR) or `MIN_VISITS_MARKET_DAY_TSE` (TSE) genuine visits (both 10 today). Field people = DSR + TSE (12).
- **Forecast** covers the current month-end only. There is no next-month figure.
- **Return values never contain** table names, view names or SQL. The company name is never used.
- **IDs.** New prefixes (proposed): `AC` action, `AV` action event (6 digits, like the others). Storage is new APP tables; their columns are not part of this sheet.

**Shared shape "figure"** (used by A, by the cards and by `expected_impact`):
`{"key": str, "value": number, "unit": "INR"|"person-days"|"visits"|"outlets"|"share"|"points", "kind": "FACT"|"ESTIMATE", "label": "ESTIMATE"|null, "method": str|null, "caption": str}`

---

#### A. Six impact figures [engine/executive.py]
**`impact_figures(viewer_code, as_of=None) -> list[dict]`** – always 6 rows in this order. Each row is a figure plus `parts` (list of figures that explain it, may be empty), `period_start`, `period_end` (dates).
| key | value, unit | kind | how it is computed (words) |
|---|---|---|---|
| `field_cost_no_market_work` | INR | ESTIMATE | present-not-market person-days x `FIELD_COST_PER_PERSON_DAY`; leave days excluded; part: the day count (FACT) |
| `field_cost_forecast` | INR | ESTIMATE | days to date / completed working days x working days in the month x cost per day; rate held; month-end only |
| `market_days_lost` | person-days | FACT | absent or leave + present-not-market, on completed working days; parts: the two |
| `outlet_visits_not_made` | visits | FACT | DSR: planned - genuine; TSE: planned - visited in plan; parts: DSR, TSE |
| `outlets_no_tse_in_market` | outlets | FACT | outlets whose TSE had 0 market days in the period; part: their monthly potential (INR, FACT) |
| `secondary_sales_at_risk` | INR | ESTIMATE | potential of those outlets x `SALES_REALISATION_RATE` x `SALES_LOSS_WITHOUT_TSE`; a risk per month, not a loss |
Errors: `NotFound` (unknown viewer), `NotAllowed` (not GT or CH), `BadInput` (as_of).
```
# stand-in, not computed: impact_figures("GT001") ->
[{"key":"field_cost_no_market_work","value":25000,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 present-not-market person-days x 2,500 per person-day (DEMO value); leave days not counted","caption":"Paid days with no market work, 1-9 Dec","parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"TS004 7, TS001 1, TS002 1, TS003 1"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 days / 7 completed working days x 22 working days in Dec x 2,500 (DEMO value); rate held; December only","caption":"Month-end if the rate holds","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"9 absent or leave + 10 present, not in market","parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":"Planned visits not made","parts":[{"key":"dsr_visits_not_made","value":229,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""},{"key":"tse_visits_not_made","value":102,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlets_no_tse_in_market","value":250,"unit":"outlets","kind":"FACT","label":null,"method":null,"caption":"Outlets whose TSE had no market day this month","parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT","label":null,"method":null,"caption":"Potential per month of those outlets"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"2,742,740 potential x 0.6 realisation x 0.10 share lost without a TSE (DEMO values); per month","caption":"A risk, not a loss: billing in these patches has not fallen so far","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"}]
```

#### B. Five cards [engine/executive.py]
**`cards(viewer_code, as_of=None) -> list[dict]`** – always 5 rows in this order. Keys: `id`, `headline` (title text), `headline_value` (number), `headline_unit`, `change_pts` (number or null; card 1 only), `kind`, `label`, `method` (of the headline value), `parts` (list of figures), `why`, `so_what`, `now_what` (strings), `text_source` ("template"|"model"), `detail` (list of 1-8 rows `{"name": str, "value": number or str, "unit": str, "kind": "FACT"|"ESTIMATE"}`; the rows the Detail button shows; a row of kind ESTIMATE is shown with the word ESTIMATE; `name`, not `label`, because `label` already means the ESTIMATE tag), `assumptions` (list of setting names used), `period_start`, `period_end`.
| id | headline_value | kind | assumptions |
|---|---|---|---|
| `not_working_share` | share of person-days not working (fraction) | FACT | MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE, TARGET_NOT_WORKING_PCT, CLUSTER_NOT_WORKING_MAX, NOT_WORKING_TREND_PTS |
| `field_cost` | field cost with no market work (INR) | ESTIMATE | FIELD_COST_PER_PERSON_DAY, MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE |
| `no_tse_outlets` | outlets with no TSE in market (count) | FACT (part sales at risk: ESTIMATE) | MIN_VISITS_MARKET_DAY_TSE, SALES_REALISATION_RATE, SALES_LOSS_WITHOUT_TSE |
| `mjp_adherence` | adherence, visits in plan / planned, DSR + TSE together (fraction) | FACT | ADHERENCE_MIN |
| `month_end_forecast` | baseline month-end billing (INR) | ESTIMATE | INTERVENTION_RECOVERY_PCT |
With no TSE-less patch, the card has no parts and one detail row (card 3, `no_tse_outlets`: `parts` is `[]`, `detail` is the single row "Outlets with no TSE in market" = 0).
Parts per card: 1 = absent_or_leave_days, present_not_market_days, market_days_lost; 2 = present_not_market_days (FACT), field_cost_forecast (ESTIMATE); 3 = monthly_potential, a_class_outlets, outlets_reached (FACT), secondary_sales_at_risk (ESTIMATE); 4 = dsr_adherence, tse_adherence, tse_visits_in_plan, tse_visits_not_in_plan, tse_genuine_visits, outlet_visits_not_made (FACT); 5 = baseline_with_open_day (ESTIMATE), target (FACT), attainment (ESTIMATE), intervention (ESTIMATE). Card 5 intervention = baseline + days lost x the person's patch's average daily billing per completed working day x `INTERVENTION_RECOVERY_PCT`; worded "could reach about", never "will". Card 4 quotes only period counts; any all-time count must say "all time".
`parts` and `detail` differ in one way: `parts` = the figures behind the headline; `detail` = the rows the Detail button shows (there is no separate Detail function). Card 4 headline stays the combined DSR + TSE adherence (79.2%); its `detail` shows DSR and TSE adherence separately with the counts.
Errors: as A.
**Card `status` (added 14 Dec 2026, optional key, additive).** Every card carries one more key, `status`, listed **last** (after `period_end`): `"green"`, `"amber"`, `"red"` or `null`. The screen colours the big value and the caption from it; `null` or a missing key means neutral. Each card's status is made by the **same comparison, on the same unrounded numbers**, that writes its `why` / `so_what` text (one helper per card, read by both the text and the status), so the colour and the words cannot disagree. It is `null` on every card when the month has no completed working day.
| card | status rule (the text's own comparison) |
|---|---|
| `not_working_share` | **red**: the share is above `TARGET_NOT_WORKING_PCT` (15%; the text says "above the 15% target"). **amber**: the share is within target but a cluster is above `CLUSTER_NOT_WORKING_MAX` (20%) or the rise on last month is above `NOT_WORKING_TREND_PTS` (5 points). **green**: none of the three is breached. If the viewer has no previous-month figure, the rise cannot be computed and the trend test is skipped, as the text skips it. A CH sees one cluster, so the share and the cluster share are the same number. |
| `field_cost` | always `null`: the text makes no comparison with a target or limit. |
| `no_tse_outlets` | **green**: 0 outlets with no TSE in market (the text says no action is needed). **amber**: 1 or more. Never red: the card words the figure as a risk, not a loss. |
| `mjp_adherence` | **green**: neither DSR nor TSE adherence is under `ADHERENCE_MIN` (70%). **amber**: one of the two is under. **red**: both are under. Status follows the per-role comparison (DSR and TSE each against `ADHERENCE_MIN`), not the headline value against 70%; for GT001 the headline is 79.2% and the status is amber because the TSE figure is 69.6%. Visits not in plan play no part. |
| `month_end_forecast` | **green**: the run-rate baseline is above the target (the text says "above the target"). **amber**: otherwise. No red: there is no severity threshold. |
The amber/red split on cards 3, 4 and 5 is our choice, the text only makes a yes/no comparison; to confirm with the manager. The `cards(` JSON example above is the stand-in sheet and is not changed; it has no `status` key, which a screen treats as neutral. `docs/samples/cards_CH002.json` is the real output and carries `status`.
```
# stand-in, not computed: cards("GT001") -> (parts shortened to {key,value,unit,kind} here; the real rows carry the full figure shape)
[{"id":"not_working_share","headline":"Share of people not working","headline_value":0.2262,"headline_unit":"share","change_pts":7.2,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT"},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT"}],
  "detail":[{"name":"Not working, Dec (1-9 Dec)","value":0.2262,"unit":"share","kind":"FACT"},{"name":"Not working, Nov","value":0.154,"unit":"share","kind":"FACT"},{"name":"Not working, CL002, Dec","value":0.31,"unit":"share","kind":"FACT"},{"name":"Not working, CL001, Dec","value":0.143,"unit":"share","kind":"FACT"},{"name":"Absent or leave","value":9,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"Market days lost","value":19,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market: TS004","value":7,"unit":"person-days","kind":"FACT"}],
  "why":"22.6% of person-days in Dec (1-9 Dec) were not working, up 7.2 points on Nov (15.4%). CL002 is at 31.0% and CL001 at 14.3%. 9 person-days were absent or leave and 10 were present but not in the market.",
  "so_what":"19 market days were lost. The share is above the 15% target; CL002 is above the 20% cluster limit; the rise of 7.2 points is above the 5-point limit.",
  "now_what":"Start with TS004 (7 of the 10 present-not-market days) and DS006 (3 absent days): AS004 and TS003 to follow up this week.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE","TARGET_NOT_WORKING_PCT","CLUSTER_NOT_WORKING_MAX","NOT_WORKING_TREND_PTS"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"field_cost","headline":"Field cost with no market work","headline_value":25000,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"10 person-days x 2,500 (DEMO value)",
  "parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"of which TS004","value":7,"unit":"person-days","kind":"FACT"},{"name":"TS004 working days without a market day","value":13,"unit":"days","kind":"FACT"},{"name":"TS004 plan lines Office / review work since 17 Nov","value":156,"unit":"lines","kind":"FACT"},{"name":"Cost per person-day (DEMO value)","value":2500,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost so far","value":25000,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost by end of December, rate held","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "why":"10 person-days were paid but not in the market (TS004 7, TS001 1, TS002 1, TS003 1). TS004 has had no market day for 13 working days; the plan shows 'Office / review work' on 156 lines since 17 Nov.",
  "so_what":"ESTIMATE: 25,000 so far this month at the demo cost of 2,500 per person-day, and 78,571 by the end of December if the rate holds.",
  "now_what":"AS004 to review with TS004 why the days are office work and report by 14 Dec.",
  "text_source":"template","assumptions":["FIELD_COST_PER_PERSON_DAY","MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"no_tse_outlets","headline":"Outlets with no TSE in market","headline_value":250,"headline_unit":"outlets","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT"},{"key":"a_class_outlets","value":40,"unit":"outlets","kind":"FACT"},{"key":"outlets_reached","value":16,"unit":"outlets","kind":"FACT"},{"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT"},{"name":"Monthly potential of those outlets","value":2742740,"unit":"INR","kind":"FACT"},{"name":"A-class outlets","value":40,"unit":"outlets","kind":"FACT"},{"name":"Outlets reached by a TSE visit, 1-10 Dec","value":16,"unit":"outlets","kind":"FACT"},{"name":"TS004 market days, 1-9 Dec","value":"0 of 7","unit":"days","kind":"FACT"},{"name":"Invoiced in the patch, 1-9 Dec","value":1087732,"unit":"INR","kind":"FACT"},{"name":"Outlets billed in the patch, 1-9 Dec","value":163,"unit":"outlets","kind":"FACT"},{"name":"Secondary sales at risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "why":"All 250 outlets belong to TS004, who had 0 market days of 7. A TSE visit reached 16 of the 250 in 1-10 Dec (includes today's open day); 40 are A-class.",
  "so_what":"Their potential is 2,742,740 a month. Sales at risk: 164,564 (ESTIMATE). This is a risk, not a loss: billing in this patch has not fallen so far (1,087,732 invoiced in 1-9 Dec).",
  "now_what":"Cover the 40 A-class outlets first: AS004, or a neighbouring TSE through the ASM, by 14 Dec.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_TSE","SALES_REALISATION_RATE","SALES_LOSS_WITHOUT_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"mjp_adherence","headline":"MJP adherence: in plan and not in plan","headline_value":0.7923,"headline_unit":"share","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"dsr_adherence","value":0.8180,"unit":"share","kind":"FACT"},{"key":"tse_adherence","value":0.6964,"unit":"share","kind":"FACT"},{"key":"tse_visits_in_plan","value":234,"unit":"visits","kind":"FACT"},{"key":"tse_visits_not_in_plan","value":30,"unit":"visits","kind":"FACT"},{"key":"tse_genuine_visits","value":264,"unit":"visits","kind":"FACT"},{"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT"}],
  "detail":[{"name":"DSR adherence","value":0.818,"unit":"share","kind":"FACT"},{"name":"TSE adherence","value":0.6964,"unit":"share","kind":"FACT"},{"name":"TSE visits in plan","value":234,"unit":"visits","kind":"FACT"},{"name":"TSE visits not in plan","value":30,"unit":"visits","kind":"FACT"},{"name":"Genuine TSE visits, 1-9 Dec","value":264,"unit":"visits","kind":"FACT"},{"name":"Visits not made","value":331,"unit":"visits","kind":"FACT"},{"name":"Visits not made: DSR","value":229,"unit":"visits","kind":"FACT"},{"name":"Visits not made: TSE","value":102,"unit":"visits","kind":"FACT"}],
  "why":"1,263 of 1,594 planned visits were made in plan (79.2%): DSR 81.8%, TSE 69.6%. TS004 made 15 of 84 (17.9%); the other TSEs 83.3%, 84.5% and 92.9%. Of 264 genuine TSE visits, 234 were in plan and 30 were not in plan.",
  "so_what":"331 planned visits were not made (DSR 229, TSE 102). TSE adherence is 0.4 points under the 70% minimum.",
  "now_what":"Fix TS004's plan: 156 lines are office work. The 30 visits not in plan are shown as a count only.",
  "text_source":"template","assumptions":["ADHERENCE_MIN"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"month_end_forecast","headline":"Month-end forecast: baseline, target, intervention","headline_value":11611462,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"3,694,556 invoiced / 7 completed working days x 22 working days in Dec; December only",
  "parts":[{"key":"baseline_with_open_day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"key":"target","value":12048600,"unit":"INR","kind":"FACT"},{"key":"attainment","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"key":"intervention","value":12155328,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Baseline month-end billing (7 completed days)","value":11611462,"unit":"INR","kind":"ESTIMATE"},{"name":"Baseline counting the open day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"name":"Target","value":12048600,"unit":"INR","kind":"FACT"},{"name":"Attainment of target","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"name":"Gap to target","value":437138,"unit":"INR","kind":"ESTIMATE"},{"name":"Intervention: could reach about","value":12155328,"unit":"INR","kind":"ESTIMATE"},{"name":"Invoiced, 1-9 Dec","value":3694556,"unit":"INR","kind":"FACT"},{"name":"Completed working days","value":7,"unit":"days","kind":"FACT"}],
  "why":"At the pace of the 7 completed working days, December billing reaches about 11,611,462 against a target of 12,048,600 (96.4%). Counting the open day it would be about 11,108,809 (92.2%).",
  "so_what":"ESTIMATE: the gap to target is about 437,138. The month may not behave like its first 7 days.",
  "now_what":"ESTIMATE: if the lost days of TS004's patch are half recovered, the month could reach about 12,155,328.",
  "text_source":"template","assumptions":["INTERVENTION_RECOVERY_PCT"],"period_start":"2026-12-01","period_end":"2026-12-09"}]
```
**Real output, not a stand-in.** `docs/samples/cards_CH002.json` is the real return value of `cards("CH002", as_of="2026-12-10")` for 1-9 Dec 2026, written by the function on the database built from the CSV files (not hand-written). It shows the shape and the numbers of a Cluster Head screen (CL002 only); use it for the CH screen instead of the Head of GT stand-in above.

#### C. Top 5 next best actions [engine/actions.py]
**`top_actions(viewer_code, as_of=None, limit=None) -> list[dict]`** – ranked, best first; `limit` default = `TOP_ACTIONS_N` (5), `BadInput` if < 1. Scope: a CH sees only actions about their cluster. Safe to call twice (unique per date, rule and entity; no duplicates). Keys:
`rank` (int), `action_id` (str `AC000001`), `title`, `problem`, `evidence` (short text, numbers only from the data), `action`, `owner_code`, `owner_name`, `priority` (1-5, from rank), `due_date` ('YYYY-MM-DD'), `expected_impact` (a figure: value, unit, kind, label, method, caption), `kpi` (a card `id`), `status` ("Open"|"Assigned"|"Done"|"Dismissed"), plus `task_id` (null until assigned), `chips` (list of at most 3 `{"text": str, "kind": "FACT"|"ESTIMATE"}`, see below) and `assignable` (bool: owner is strictly below the viewer; false shows "for <owner>" and no Assign button; added so Lane B needs no hierarchy logic).
Rank = fixed weights over impact, severity, urgency, recoverability, number affected, feasibility, evidence confidence (weights are settings, not confirmed); ties: due date, then action_id. The suggested owner is the `reports_to` of the affected person, moved one up when that person is the subject of a higher-ranked action.
**Chips.** `chips` is a list of at most 3 `{"text": str, "kind": "FACT"|"ESTIMATE"}`. A chip is a fixed template filled only from numbers that are already in that action's own `evidence` and `expected_impact`; no other number is used, except the one computed number named in the formula of the "pts" chip below. An ESTIMATE chip has `kind` "ESTIMATE" and its text starts with "ESTIMATE: "; a FACT chip has `kind` "FACT". Percentages are printed with one decimal from the unrounded ratio. Order: "Biggest gap" first when it applies, then the rule's own chips in the order of the table, cut to 3. No chip is written by a model.
- **Biggest gap** (FACT, text exactly "Biggest gap"): this candidate has the largest `breach_ratio` of the day's candidates (ties: person code). It is not used for the card-3 patch action, which has no breach ratio.
- **Pts chip** (ESTIMATE, only for `NO_MARKET_DAY_STREAK`): "ESTIMATE: -X.X pts if half recover" is the change in the not-working share (card 1, the viewer's scope, same period) if `INTERVENTION_RECOVERY_PCT` of this person's present-not-market days recover: X.X = (present-not-market days of the person x `INTERVENTION_RECOVERY_PCT`) / (all field person-days in scope in the period) x 100, one decimal. Both counts are stated in that action's evidence. The word "half" is used when the setting is 0.5, else the percentage ("30%"). Example: TS004, 7 x 0.5 / 84 x 100 = 4.2, so "ESTIMATE: -4.2 pts if half recover".
- **Per rule code** (the numbers in braces are the signal's own numbers or settings, which the evidence also states):

| rule code | chip 1 | chip 2 | chip 3 |
|---|---|---|---|
| `NO_MARKET_DAY_STREAK` | FACT "{streak_days} working days with no market day" | pts chip (above) | |
| `ABSENT_DAYS` | FACT "{absent_days} absent days" | FACT "{longest_run} days in a row" (only when {longest_run} is 2 or more) | |
| `RUNRATE_GAP` | ESTIMATE "ESTIMATE: run rate {gap}% under target" | FACT "{completed_days} of {month_days} working days done" | |
| `OUTSIDE_APP_RATE` | FACT "{share}% billed outside the app" | FACT "limit {OUTSIDE_APP_RATE}%" | |
| `ADHERENCE_FLOOR` | FACT "{visited} of {planned} planned visits made" | FACT "{adherence}% against a {ADHERENCE_MIN}% minimum" | |
| `INVALID_SHARE` | FACT "{invalid} of {visits} visits invalid" | FACT "{share}% against a {INVALID_PCT_ALERT}% limit" | |
| `INVALID_DAY` | FACT "{invalid_visits} invalid visits in one day" | FACT "escalates at {INVALID_VISITS_ESCALATE}" | |
| `NO_TSE_PATCH` (the card-3 patch action) | FACT "{a_class_outlets} A-class outlets" | FACT "{outlets_reached} of {outlets} outlets reached" | ESTIMATE "ESTIMATE: {expected_impact value} a month at risk" |

The number guard (`ai/guard.py: unknown_numbers`) is run in tests on every chip text against the numbers of that action's evidence and `expected_impact` plus the computed number of the pts chip; a chip with any other number fails.
Errors: as A; `BadInput` (limit).
```
# stand-in, not computed: top_actions("GT001") -> (rank 3-5 omitted, same shape)
[{"rank":1,"action_id":"AC000001","title":"Meet TS004 about the office-work days","problem":"TS004 had 0 market days of 7 and is present every day.","evidence":"0 of 7 market days; 13 working days with no market day; 7 present-not-market days of 84 person-days; 4 genuine visits on 9 Dec; 156 plan lines 'Office / review work' since 17 Nov","action":"AS004 meets TS004, agrees a plan back into the market and reports back.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":1,"due_date":"2026-12-14",
  "expected_impact":{"key":"field_cost_no_market_work","value":17500,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"7 present-not-market person-days x 2,500 (DEMO value)","caption":"Cost of TS004's days so far"},"kpi":"not_working_share","status":"Open","task_id":null,
  "chips":[{"text":"Biggest gap","kind":"FACT"},{"text":"13 working days with no market day","kind":"FACT"},{"text":"ESTIMATE: -4.2 pts if half recover","kind":"ESTIMATE"}],"assignable":true},
 {"rank":2,"action_id":"AC000002","title":"Cover TS004's 40 A-class outlets this week","problem":"250 outlets have no TSE in market; 40 are A-class.","evidence":"250 outlets, potential 2,742,740 a month; A-class 40, potential 1,066,401; 16 of 250 reached","action":"AS004, or a neighbouring TSE through the ASM, visits the 40 A-class outlets first.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":2,"due_date":"2026-12-11",
  "expected_impact":{"key":"secondary_sales_at_risk","value":63984,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"1,066,401 A-class potential x 0.6 x 0.10 (DEMO values), per month","caption":"Sales at risk on the A-class outlets"},"kpi":"no_tse_outlets","status":"Open","task_id":null,
  "chips":[{"text":"40 A-class outlets","kind":"FACT"},{"text":"16 of 250 outlets reached","kind":"FACT"},{"text":"ESTIMATE: 63,984 a month at risk","kind":"ESTIMATE"}],"assignable":true}]
```
**`assign_action(viewer_code, action_id, assigned_to=None, due_at=None, note=None) -> dict`** – `assigned_to` default = the action's `owner_code`; `due_at` ('YYYY-MM-DD HH:MM:SS') default = `due_date` 17:00:00. Calls `engine.tasks.create_task(viewer_code, assigned_to, title=<action title>, due_at, description=<problem + action + note>)`, stores the returned `task_id`, sets status "Assigned". Returns `{"action_id","status":"Assigned","task_id","assigned_to","assigned_to_name","due_at"}`.
Errors: `NotFound` (unknown action_id or person), `NotAllowed` (viewer not GT or CH; action outside the viewer's scope; assignee not strictly below the viewer: the error of `create_task` is passed on), `InvalidState` (action already Assigned, Done or Dismissed), `BadInput` (due_at format).
```
# stand-in, not computed: assign_action("CH002","AC000001") ->
{"action_id":"AC000001","status":"Assigned","task_id":"TK000007","assigned_to":"AS004","assigned_to_name":"Meena Krishnan","due_at":"2026-12-14 17:00:00"}
```
**`comment_action(viewer_code, action_id, body) -> dict`** – writes an action event of type Comment. Returns `{"action_id","event_id":"AV000001","by":viewer_code,"at","body"}`. Errors: `NotFound`, `NotAllowed` (not GT or CH; outside scope), `BadInput` (empty body).
```
# stand-in, not computed: comment_action("CH002","AC000001","Please include the A-class list") ->
{"action_id":"AC000001","event_id":"AV000001","by":"CH002","at":"2026-12-10 12:05:00","body":"Please include the A-class list"}
```
**`action_comments(viewer_code, action_id) -> list[dict]`** – the comments on one action, oldest first; comments only (not reminders or other events). Each row is `{"event_id","by","by_name","at","body"}`; `event_id` is the id that `comment_action` returned when the comment was written. Returns `[]` when there are no comments. Errors: `NotFound` (unknown action), `NotAllowed` (viewer not GT or CH; action outside the viewer's scope). It needs the action tables (Tuesday); until they exist it returns `[]`.
```
# stand-in, not computed: action_comments("CH002","AC000001") ->
[{"event_id":"AV000001","by":"CH002","by_name":"Priya Nair","at":"2026-12-10 12:05:00","body":"Please include the A-class list"}]
```
**`mark_action_done(viewer_code, action_id) -> dict`** – if the action has a task that is not yet Done, calls `engine.tasks.update_task(task_id, viewer_code, "done")`; if the task is already Done, or there is no task, only the action is set. Returns `{"action_id","status":"Done","task_id": str|null,"done_at"}`. Errors: `NotFound`, `NotAllowed` (not GT or CH; outside scope), `InvalidState` (action already Done or Dismissed).
```
# stand-in, not computed: mark_action_done("CH002","AC000001") ->
{"action_id":"AC000001","status":"Done","task_id":"TK000007","done_at":"2026-12-11 16:40:00"}
```

#### D. Tasks you assigned [engine/actions.py]
**`assigned_tasks(viewer_code, status=None, as_of=None) -> list[dict]`** – tasks the viewer assigned (built on `engine.tasks.list_tasks(viewer, "assigned_by_me")`), in scope, ordered by `due_at`. `status` filter ∈ Open \| Accepted \| Snoozed \| Escalated \| Done (else `BadInput`). Keys: `task_id`, `title`, `assigned_to` (code), `assigned_to_name`, `due_at`, `status`, `latest_comment` (`{"text","author","author_name","at"}` or null), `is_overdue` (bool; same rule as `list_tasks`).
**"Accepted"** is a display status: the stored `TASKS.status` keeps its four values (Part 1.3 and escalation rule R1 are unchanged); a task shows Accepted when its stored status is Open and the assignee has accepted it (`accept_task`). Snoozed, Escalated and Done win over Accepted.
**`remind_task(task_id, actor_code) -> dict`** – sends a nudge to the assignee through `engine.messages.send_nudge` and records a Reminder event. Actor must be the assigner. Returns `{"task_id","reminded":<assignee code>,"message_id","at"}`. Errors: `NotFound`, `NotAllowed` (actor is not the assigner), `InvalidState` (task Done, or a reminder was already sent in the last 24 h).
**`comment_task(task_id, actor_code, body) -> dict`** – the way comments are added; actor must be the assignee, assigner or current holder (same rule as `update_task`). Returns `{"task_id","event_id","by","at","body"}`. Errors: `NotFound`, `NotAllowed`, `BadInput` (empty body).
**`accept_task(task_id, actor_code) -> dict`** – the assignee accepts. Returns `{"task_id","status":"Accepted","at"}`. Errors: `NotFound`, `NotAllowed` (actor is not the assignee), `InvalidState` (task Done).
```
# stand-in, not computed: assigned_tasks("CH002") ->
[{"task_id":"TK000007","title":"Meet TS004 about the office-work days","assigned_to":"AS004","assigned_to_name":"Meena Krishnan","due_at":"2026-12-14 17:00:00","status":"Accepted","latest_comment":{"text":"Meeting set for Friday","author":"AS004","author_name":"Meena Krishnan","at":"2026-12-10 14:20:00"},"is_overdue":false},
 {"task_id":"TK000004","title":"Confirm DS006 leave record","assigned_to":"AS003","assigned_to_name":"Arjun Singh","due_at":"2026-12-09 17:00:00","status":"Open","latest_comment":null,"is_overdue":true}]
remind_task("CH002","TK000004") -> {"task_id":"TK000004","reminded":"AS003","message_id":"MS000112","at":"2026-12-10 12:10:00"}
comment_task("AS004","TK000007","Meeting set for Friday") -> {"task_id":"TK000007","event_id":"AV000002","by":"AS004","at":"2026-12-10 14:20:00","body":"Meeting set for Friday"}
accept_task("AS004","TK000007") -> {"task_id":"TK000007","status":"Accepted","at":"2026-12-10 14:15:00"}
```

#### E. Method and assumptions [engine/executive.py]
**`method_and_assumptions(viewer_code) -> dict`** – `{"text": str, "settings": list[dict]}`. `text` states in words the market-day rule, field people, completed days, forecast method (current month only), the FACT / ESTIMATE rule and that rupee values are DEMO. Each setting: `{"name","value","is_demo","note"}`; `is_demo` is true for the four rupee settings (note: "DEMO VALUE, replace when the manager confirms"), false otherwise. Settings listed: MIN_VISITS_MARKET_DAY_DSR, MIN_VISITS_MARKET_DAY_TSE, TARGET_NOT_WORKING_PCT, CLUSTER_NOT_WORKING_MAX, NOT_WORKING_TREND_PTS, ADHERENCE_MIN, TOP_ACTIONS_N, FIELD_COST_PER_PERSON_DAY, SALES_REALISATION_RATE, SALES_LOSS_WITHOUT_TSE, INTERVENTION_RECOVERY_PCT. Errors: `NotFound`, `NotAllowed`.
```
# stand-in, not computed: method_and_assumptions("GT001") -> (text and 4 of 11 settings shown)
{"text":"A person-day is a market day when the person was present and made 10 or more genuine visits (same number for DSR and TSE). Field people are DSRs and TSEs. Figures cover completed working days of the month. The month-end forecast is the pace of those days x the month's working days; it covers this month only. Counts and days are facts. Rupee figures use demo values and are labelled ESTIMATE.",
 "settings":[{"name":"MIN_VISITS_MARKET_DAY_DSR","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"MIN_VISITS_MARKET_DAY_TSE","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"FIELD_COST_PER_PERSON_DAY","value":2500,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"},
             {"name":"INTERVENTION_RECOVERY_PCT","value":0.5,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"}]}
```

#### Open items: not decided here, need the manager or Ashish
1. **Setting names.** `MIN_VISITS_MARKET_DAY_DSR`, `MIN_VISITS_MARKET_DAY_TSE`, `TOP_ACTIONS_N` and the four rupee settings are proposed new `CONFIG_THRESHOLD` rows (not yet created). Manager: confirm the market-day rule for DSRs and TSEs and the four demo values. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
2. **Card 4 headline.** Decided 14 Dec 2026 (Ashish): combined adherence stays as the headline; DSR and TSE shown separately in detail. Earlier question: combined DSR + TSE adherence (79.2%) is my choice; the audit gives only the DSR and TSE shares. Ashish or the manager: combined, or TSE only?
3. **Card 5 intervention.** The audit's formula (days lost x the patch's average daily billing (1,087,732 / 7 = 155,390) x recovery %) counts days already lost; whether lost days can still be recovered, and whose days (TS004's patch, or everyone's), is not defined. The stand-in value (TS004: 7 days x 155,390 a day x 0.5 = 543,866 added to the baseline) is illustrative only. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
4. **Sales at risk.** The audit also mentions a "share of the month without cover"; the signature uses only realisation x share lost. Confirm. Working assumption adopted 14 Dec 2026 (Ashish); see docs/working_assumptions.md; still not confirmed by the manager.
5. **Accepted.** Shown as a derived display status, not a stored value (to leave R1 and V_KPI_OPEN untouched). Confirm, or approve a change to Part 1.3.
6. **Reminder limit.** One reminder per task per 24 h is the audit's proposal, not confirmed.
7. **Top 5 build trigger.** `top_actions` creates the day's actions on first call (idempotent). Alternative: build it in the 07:30 job. Confirm.
8. **Default task due time** for `assign_action` (due_date at 17:00:00) is my choice.
9. **Detail page.** Decided 14 Dec 2026 (Ashish): a `detail` list on each card, no separate function.
10. **Ranking weights** (audit section 9) are not confirmed.
11. **Card 1 sentence** names TS004 and DS006 from the data; whether names or codes alone are shown to leaders is a screen decision for Ashish.
12. Chips and action_comments added 14 Dec 2026 at Ashish's request.
