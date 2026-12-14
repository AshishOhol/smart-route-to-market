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
