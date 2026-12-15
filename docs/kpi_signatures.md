# Role KPI strips (CH, RSM, ASM, TSE, DSR): signatures

Written for: Ashish (Lane B), who builds the role screens against stand-in data; and the manager who confirms the open items at the end.

The same text is appended as section 3.13 at the end of `CONTRACT.md`. Sources: `sql/04_kpi_views.sql`, `engine/kpi.py` (CONTRACT 3.11), `engine/executive.py` (CONTRACT 3.12) and `docs/working_assumptions.md` (not confirmed by the manager). Signatures only: nothing here is implemented.

### 3.13 Role KPI strips for CH, RSM, ASM, TSE and DSR [engine/role_kpis.py] (NEW, proposed, additive)
**Status: implemented (15 Dec 2026) in `engine/role_kpis.py`, tests in `tests/test_role_kpis.py`; see "G. As built" at the end of this section.** Lane B builds the screens against the stand-in examples below, which are still invented. Every example is **"stand-in, not computed"**: invented values that follow the rules of this section and the real names of `data/hierarchy_master.csv`; none was produced by a function. Additions only: no existing line of `CONTRACT.md` was edited. GT and CH also use the executive blocks A to E of section 3.12 (impact figures, cards, top actions, tasks, method); this section does not redefine them. Pages never read tables or views; they call only the functions below.

**Rules for every function in this section**
- **Viewer and target.** `viewer_code` is any person. `persona_code` (default: the viewer) is the person the strip is about. The target must be the viewer or below the viewer in `APP.V_SCOPE` (scope always through V_SCOPE, never the person's own cluster field); otherwise `NotAllowed`; an unknown code `NotFound`; a target whose role does not fit the function `BadInput`. (This differs from 3.12, where the viewer must be GT or CH.)
- **One call for the screen.** `role_kpis(viewer_code, persona_code=None, as_of=None)` picks the function by the target's role (DSR, TSE, ASM, RSM, CH). A GT target raises `BadInput`: GT uses the cards of 3.12.
- **Reporting date.** `as_of` follows 3.12 (default the demo date; the day is open; `period_end` is the last completed working day). Because the `V_KPI_*` views read the demo clock, any other `as_of` raises `BadInput` until those views take a date (listed under "needs new SQL"). Each KPI states its own window in `caption`: the `V_KPI_*` figures run from the 1st to the demo date (the score and the completion use completed days only), the sales and plan figures to the last completed working day, "today" to the demo date.
- **KPI entry** (`kpis` holds exactly the entries named for the role, in order): `{"key": str, "label": str, "value": number or null, "unit": "visits"|"share"|"days"|"INR"|"outlets"|"people"|"points", "kind": "FACT"|"ESTIMATE", "change_pts": number or null, "status": "green"|"amber"|"red"|null, "caption": str}`. Here `label` is the name shown on the screen (it is **not** the ESTIMATE tag of the figure shape in 3.12: an ESTIMATE has `kind` "ESTIMATE" and a caption that starts with "ESTIMATE: " and states the method). Ratios are fractions (0.5714 = 57.1 %), `None` on a zero denominator; a difference of two shares is in points, 1 decimal. Rupees are whole numbers.
- **Status** has the same convention as the cards of 3.12: `null` or a missing key means neutral, and the colour comes from the same comparison, on the same unrounded numbers, as the number it colours. A value that is `None` gets status `null`. "Day not closed" means the demo clock is before `KPI_DAY_CLOSE_TIME` (19:00): a "today" KPI that has not reached its target is **amber** while the day is open and **red** after the close. The amber/red choices marked (our choice) are not in the existing settings and are to confirm with the manager.
- **Return envelope** (all five functions): `{"role": str, "persona_code": str, "persona_name": str, "as_of": "YYYY-MM-DD", "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD" or null, "kpis": list, "lowest": entry or null, "highest": entry or null}`. `lowest` and `highest` are filled for ASM and RSM only (null for DSR, TSE, CH). When the month has no completed working day, the KPIs that need one return `value` null and `status` null.
- **Caption window (rule for every KPI, added 15 Dec 2026).** The `V_KPI_*` figures include the open day; the `executive` feeders stop at the last completed working day. Every KPI caption must say which window it uses, for example "to 9 Dec" (completed days) or "today, day open" (open day), so that two KPIs on one strip never disagree by a day without saying why.
- **Sources** (existing only): the views `V_KPI_SUMMARY`, `V_KPI_TODAY`, `V_KPI_QUALITY`, `V_KPI_ATTENDANCE` and `V_KPI_SALES` through the functions of 3.11 (`kpi_summary`, `today_progress`, `kpi_quality`, `attendance_counts`, `kpi_people`, `behind_pace`), and the feeders of `engine/executive.py` (`plan_rows`, `dsr_sales_rows`, the card builders). A function of this section never sums the roll-up rows of two leader levels (the double-counting trap of 3.12).

```python
dsr_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role DSR
tse_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role TSE
asm_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role ASM
rsm_kpis(viewer_code, persona_code=None, as_of=None) -> dict          # target role RSM
ch_kpi_strip(viewer_code, persona_code=None, as_of=None) -> dict      # target role CH (the viewer is that CH or the GT)
role_kpis(viewer_code, persona_code=None, as_of=None) -> dict         # picks one of the five by the target's role
# Errors: NotFound (unknown code), NotAllowed (target outside the viewer's V_SCOPE), BadInput (wrong role, bad or non-demo as_of)
```

---

#### A. DSR: `dsr_kpis` (6 KPIs, the DSR's own numbers)
| key | label, unit | source | status rule (existing settings) |
|---|---|---|---|
| `visits_today` | Genuine visits today, visits | `today_progress` (V_KPI_TODAY): `genuine_today`; caption has planned and target | Green when `genuine_today` is at or above `target_today` (`DSR_MIN_COMPLETION_PCT` 0.66 of the plan). Day open and not met: **red** when `behind_pace` (the pace rule: `PACE_START_TIME`, `PACE_END_TIME`, `PACE_TOLERANCE`), else **amber**. Day closed and not met: red. `null` when the DSR is absent, on leave, or has no plan today. |
| `month_score` | Days on target this month, share | `kpi_summary`: `score_pct`; `change_pts` = `score_trend_pts` | Green when `score_on_target` (score at or above `KPI_SCORE_TARGET_PCT` 0.66), else red. `null` without a score. |
| `month_completion` | Visits made against plan, share | `kpi_summary`: `completion_done_pct` (completed days) | Green at or above `DSR_MIN_COMPLETION_PCT`, else red. |
| `invalid_visits` | Invalid visits, share | `kpi_quality`: `invalid_pct` | Green below `INVALID_PCT_ALERT` (0.05), red at or above (the INVALID_SHARE rule). `null` without visits. |
| `absent_days` | Absent days this month, days | `attendance_counts`: `absent_days`; caption adds `leave_days` and `late_days` (`LATE_START_AFTER`) | Red when `absent_days` reaches `ABSENT_DAYS_ALERT` (2, the ABSENT_DAYS rule), else green. |
| `month_end_billing` | Month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows`: invoiced / completed working days x working days in the month, against `target_value` | Green when the pace reaches the target (the text rule of card 5: "above the target"), else amber. No red (as card 5). |

```
# stand-in, not computed: dsr_kpis("DS008") -> (as_of 2026-12-10, before 19:00; 4 of 25 planned is behind the pace at 12:00)
{"role":"DSR","persona_code":"DS008","persona_name":"Basava Raj","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"visits_today","label":"Genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"red","caption":"of 25 planned, target 17; behind the usual pace at 12:00"},
 {"key":"month_score","label":"Days on target this month","value":0.5714,"unit":"share","kind":"FACT","change_pts":-9.5,"status":"red","caption":"4 of 7 completed days at or above the daily target; target 66%"},
 {"key":"month_completion","label":"Visits made against plan","value":0.5723,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"95 of 166 planned visits, 1-9 Dec; target 66%"},
 {"key":"invalid_visits","label":"Invalid visits","value":0.2847,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"41 of 144 visits: 36 outside geo-fence, 3 mock GPS, 5 too short; limit 5%"},
 {"key":"absent_days","label":"Absent days this month","value":1,"unit":"days","kind":"FACT","change_pts":null,"status":"green","caption":"0 leave days, 2 late starts; alert at 2 absent days"},
 {"key":"month_end_billing","label":"Month-end billing at this pace","value":1760000,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 560,000 invoiced in 7 working days x 22 working days; target 1,800,000 (97.8%)"}],
 "lowest":null,"highest":null}
```

#### B. TSE: `tse_kpis` (6 KPIs: the TSE's own market work, then the team of DSRs)
| key | label, unit | source | status rule |
|---|---|---|---|
| `market_days` | Market days this month, days | `kpi_summary`: `tse_market_days` of `tse_working_days` (a market day is `MIN_VISITS_MARKET_DAY_TSE` genuine visits) | Green when market days / working days is at or above `MIN_MARKET_DAY_PCT` (0.66), else red. `null` with no working day. (The setting is in `CONFIG_THRESHOLD`; no code reads it yet.) |
| `own_visits_today` | Own genuine visits today, visits | `today_progress`: `tse_genuine_today` against `tse_min_visits` | Green at or above `tse_min_visits`; below it: amber while the day is open, red after the close (our choice). |
| `plan_adherence` | Visits made in plan, share | `executive.plan_rows` (the TSE's own row: visited / planned, as card 4) | Green at or above `ADHERENCE_MIN` (0.70), else red. |
| `team_on_target_today` | DSRs on target today, share | `today_progress`: `dsrs_on_target` / `dsrs_working` | Green at or above `KPI_TEAM_TARGET_PCT` (0.80); below it: amber while the day is open, red after the close (our choice). |
| `team_score` | Team days on target, share | `kpi_summary`: `score_pct` of the TSE row (plain average of the DSRs' scores); `change_pts` = `score_trend_pts` | Green when `score_on_target` (`KPI_SCORE_TARGET_PCT`), else red. |
| `team_month_end_billing` | Team month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows` of the TSE's DSRs, summed (DSR level, never a roll-up row) | As `month_end_billing` of the DSR: green when the pace reaches the target, else amber. |

```
# stand-in, not computed: tse_kpis("TS004") -> (the real data has TS004 with no market day, so most statuses are red)
{"role":"TSE","persona_code":"TS004","persona_name":"Lakshmi Bhat","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"market_days","label":"Market days this month","value":0,"unit":"days","kind":"FACT","change_pts":null,"status":"red","caption":"of 7 working days; a market day is 10 or more genuine visits; 66% of working days needed"},
 {"key":"own_visits_today","label":"Own genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"amber","caption":"of the 10 that make a market day; the day is not closed"},
 {"key":"plan_adherence","label":"Visits made in plan","value":0.1786,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"15 of 84 planned visits, 1-9 Dec; minimum 70%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of DS007 0.7143 and DS008 0.5714; target 66%"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":null,"highest":null}
```

#### C. ASM and RSM: `asm_kpis`, `rsm_kpis` (the same 6 KPIs, for the team below the person)
The team is everyone below the person in V_SCOPE (an ASM: their TSEs and DSRs; an RSM: their ASMs, TSEs and DSRs). The figures come from the person's own row of each view (that row already covers the person's whole subtree) and are never summed over two levels. In the demo data each RSM has one ASM, so an RSM's figures equal that ASM's.
| key | label, unit | source | status rule |
|---|---|---|---|
| `team_on_target_today` | DSRs on target today, share | `today_progress`: `dsrs_on_target` / `dsrs_working` | As the TSE: `KPI_TEAM_TARGET_PCT` (0.80); below it amber while the day is open, red after the close (our choice). |
| `team_score` | Team days on target, share | `kpi_summary`: `score_pct`; `change_pts` = `score_trend_pts` | Green when `score_on_target`, else red. |
| `team_completion` | Visits made against plan, share | `kpi_summary`: `completion_done_pct` (completed days) | Green at or above `DSR_MIN_COMPLETION_PCT`, else red. |
| `team_invalid_visits` | Invalid visits, share | `kpi_quality` row of the person | Green below `INVALID_PCT_ALERT`, red at or above. |
| `team_absent_today` | DSRs absent or on leave today, people | `today_progress`: `dsrs_absent` + `dsrs_on_leave` | `null`: no setting says how many is too many. |
| `team_month_end_billing` | Team month-end billing at this pace, INR, **ESTIMATE** | `dsr_sales_rows` of the DSRs below, summed | As the DSR: green when the pace reaches the target, else amber. |

**`lowest` and `highest`** (main KPI = `month_score`): among the **DSRs** below the person who have a score, the lowest and the highest `score_pct`; ties go to the lower `persona_code`; fewer than two scored DSRs: both fields hold the one DSR, none: null. Entry: `{"persona_code","persona_name","role","reports_to","value","unit":"share","status","caption"}` with the status of `month_score`. (DSRs, not direct reports: an RSM has one ASM in the demo data, so a direct-report ranking would show one person. Open choice, see the end.)

```
# stand-in, not computed: asm_kpis("AS004") -> (rsm_kpis("RS004") has the same six KPIs and the same lowest and highest in the demo data, only role and person change)
{"role":"ASM","persona_code":"AS004","persona_name":"Meena Krishnan","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of the DSRs' scores; target 66%"},
 {"key":"team_completion","label":"Visits made against plan","value":0.7725,"unit":"share","kind":"FACT","change_pts":null,"status":"green","caption":"275 of 356 planned visits, 1-9 Dec; target 66%"},
 {"key":"team_invalid_visits","label":"Invalid visits","value":0.1549,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"44 of 284 visits; limit 5%"},
 {"key":"team_absent_today","label":"DSRs absent or on leave today","value":1,"unit":"people","kind":"FACT","change_pts":null,"status":null,"caption":"1 absent, 0 on leave, of 2 DSRs"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":{"persona_code":"DS008","persona_name":"Basava Raj","role":"DSR","reports_to":"TS004","value":0.5714,"unit":"share","status":"red","caption":"4 of 7 completed days at or above the daily target"},
 "highest":{"persona_code":"DS007","persona_name":"Venkat Swamy","role":"DSR","reports_to":"TS004","value":0.7143,"unit":"share","status":"green","caption":"5 of 7 completed days at or above the daily target"}}
```

#### D. CH: `ch_kpi_strip` (a cluster strip of 6 KPIs)
The first four KPIs are the headline figures of cards 1, 5, 3 and 4 of section 3.12 for the same CH: the function **calls the card builders and copies their value, `change_pts` and `status`**, so the strip and the card always agree. `viewer_code` must be the CH or the GT; scope is the CH's cluster through V_SCOPE (a CH never sees the other cluster).
| key | label, unit | source | status rule |
|---|---|---|---|
| `not_working_share` | People not working, share | card `not_working_share`; `change_pts` from the card | The card's status (red above `TARGET_NOT_WORKING_PCT`; amber for a cluster above `CLUSTER_NOT_WORKING_MAX` or a rise above `NOT_WORKING_TREND_PTS`; else green). |
| `mjp_adherence` | Visits made in plan, share | card `mjp_adherence` | The card's status (per role against `ADHERENCE_MIN`; the headline is not compared). |
| `month_end_attainment` | Month-end billing against target, share, **ESTIMATE** | card `month_end_forecast`: attainment (baseline / target) | The card's status (green when the baseline is above the target, else amber). |
| `no_tse_outlets` | Outlets with no TSE in market, outlets | card `no_tse_outlets` | The card's status (green at 0, amber above 0). |
| `team_score` | Cluster days on target, share | `kpi_summary` of the CH; `change_pts` = `score_trend_pts` | Green when `score_on_target`, else red. |
| `team_on_target_today` | DSRs on target today, share | `today_progress` of the CH | As the TSE: `KPI_TEAM_TARGET_PCT`; below it amber while the day is open, red after the close (our choice). |

```
# stand-in, not computed: ch_kpi_strip("CH002") -> (the first four values and statuses are those of docs/samples/cards_CH002.json; the last two are invented)
{"role":"CH","persona_code":"CH002","persona_name":"Priya Nair","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"not_working_share","label":"People not working","value":0.3095,"unit":"share","kind":"FACT","change_pts":10.1,"status":"red","caption":"CL002, 1-9 Dec: 13 market days lost of 42 person-days; target 15%, cluster limit 20%, rise limit 5 points"},
 {"key":"mjp_adherence","label":"Visits made in plan","value":0.7126,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"558 of 783 planned visits: DSR 75.6%, TSE 55.4%; minimum 70%"},
 {"key":"month_end_attainment","label":"Month-end billing against target","value":1.0549,"unit":"share","kind":"ESTIMATE","change_pts":null,"status":"green","caption":"ESTIMATE: baseline 5,592,165 against a target of 5,300,900"},
 {"key":"no_tse_outlets","label":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT","change_pts":null,"status":"amber","caption":"the outlets of TS004, who had 0 market days of 7"},
 {"key":"team_score","label":"Cluster days on target","value":0.625,"unit":"share","kind":"FACT","change_pts":-1.8,"status":"red","caption":"average of the RSMs' scores; target 66%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.75,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"3 of 4 DSRs; team target 80%; the day is not closed"}],
 "lowest":null,"highest":null}
```

#### E. Needs new SQL (not computable today, so not in any list above)
1. **A date for the `V_KPI_*` views.** They read the demo clock, so `as_of` other than the demo date is refused. New SQL: the views (or a parameterised copy) take a date.
2. **`change_pts` for most KPIs.** Only `month_score` (`score_trend_pts`) and `not_working_share` (previous month, card 1) have a change. A change for visits today, completion, invalid share, absences and billing needs a previous-day or previous-period figure (the per-date view `V_KPI_DAILY` may supply some; not checked); until then `change_pts` is `null`.
3. **Strike rate or productive visits** (visits that ended with an order), and **lines per bill / average order value**: `VISIT_LOG` and `ORDER_LINE` hold the data; no view or function reads it for a KPI.
4. **Outlets visited at least once this month** against all outlets (coverage) for a DSR, TSE or team: only the card 3 patch has "outlets reached".
5. **Distributor claim KPIs:** `DISTRIBUTOR_CLAIM` has no view.
6. **Beat-level adherence** (which beats were skipped): `V_KPI_AREA` lists beats and planned outlets only.

#### F. Open items and what could not be proved
1. Nothing in this section was run: the examples are not computed, and I did not prove that the sources can produce every value (for example that `today_progress` gives `dsrs_on_target` over `dsrs_working` for an ASM as one row; the view columns say it does).
2. **Mixed windows.** The `V_KPI_*` figures include the open day (the score and completion do not); the `executive` feeders stop at the last completed working day. Each caption must say which, or two KPIs on one strip can disagree by a day.
3. **`MIN_MARKET_DAY_PCT`** (0.66) is in `CONFIG_THRESHOLD` but no code reads it; `tse_kpis` would be its first reader.
4. **Amber/red choices** marked "(our choice)" (the open-day amber, and green/amber only for billing, as card 5) are not in the existing settings; to confirm with the manager. If a red is wanted for billing, `RUNRATE_GAP` (0.10, the existing top-action rule) is the setting to reuse, but then the CH strip would differ from card 5.
5. **Lowest and highest** are DSRs of the team (above). The choice of direct reports instead, or of both TSEs and DSRs, is open.
6. **Demo data shape.** Each RSM has one ASM, each ASM one TSE, each TSE two DSRs, so ASM and RSM strips are equal and a "lowest and highest" has two people.
7. `role_kpis` and the module name `engine/role_kpis.py` are my proposal.
8. **Every amber or red that no existing setting backs is "our choice, to confirm with the manager"** (as for cards 3, 4 and 5 of 3.12): amber while the day is open and red after it closes (`visits_today`, `own_visits_today`, `team_on_target_today` and the same rule on the CH strip), and green or amber only, with no red, for the month-end billing KPIs. Green and red that come from a named setting (`DSR_MIN_COMPLETION_PCT`, `KPI_SCORE_TARGET_PCT`, `INVALID_PCT_ALERT`, `ADHERENCE_MIN`, `KPI_TEAM_TARGET_PCT`, `MIN_MARKET_DAY_PCT`) are not in question.
9. **Decided 15 Dec 2026 (team lead): lowest and highest are the team's DSRs.** An RSM has one ASM in the demo data, so the ASM and RSM strips are equal. This settles the open question in item 5 (direct reports, or TSEs and DSRs, are not used).
10. **`MIN_MARKET_DAY_PCT` (0.66)** is in `CONFIG_THRESHOLD` but no code reads it today; `tse_kpis` (`market_days`) would be its first reader. It is separate from `MIN_VISITS_MARKET_DAY_TSE` (10 genuine visits make a market day).

#### G. As built (added 15 Dec 2026; additions only, the text above is unchanged except the status line)
- **Where.** `engine/role_kpis.py`: `dsr_kpis`, `tse_kpis`, `asm_kpis`, `rsm_kpis`, `ch_kpi_strip`, `role_kpis`, with the signatures and errors above. The shared formula of the month-end run rate is `engine/executive.py: month_end_pace(rows, done, month_days) -> (invoiced, target, run)`, used by card 5 and by the strips (the card output did not change).
- **Not GT/CH-only.** The strips for DSR, TSE, ASM and RSM never call `viewer_row`, `context`, `cards`, `build_cards` or `top_actions` (those stay GT and CH only, unchanged). They read `engine/kpi.py` and the plain feeders `plan_rows`, `dsr_sales_rows` and `period_for`. The scope check is V_SCOPE of the viewer; the feeders are then read with the target as the scope person (the target is inside the viewer's scope, so its V_SCOPE is a subset). Only `ch_kpi_strip` calls `build_cards`, and only when the viewer is the Head of GT or a Cluster Head.
- **Source of each KPI.** DSR: `visits_today` = `today_progress`; `month_score`, `month_completion` = `kpi_summary`; `invalid_visits` = `kpi_quality`; `absent_days` = `attendance_counts`; `month_end_billing` = `dsr_sales_rows` + `month_end_pace`. TSE: `market_days` = `kpi_summary` (`tse_market_days` of `tse_working_days`); `own_visits_today` and `team_on_target_today` = `today_progress`; `plan_adherence` = `plan_rows` (the TSE's own row); `team_score` = `kpi_summary`; `team_month_end_billing` = `dsr_sales_rows` of the DSRs below + `month_end_pace`. ASM and RSM: the person's own row of `today_progress`, `kpi_summary`, `kpi_quality`, plus `dsr_sales_rows`; `lowest` and `highest` = `kpi_people(person, "DSR")`. CH: `not_working_share`, `mjp_adherence`, `no_tse_outlets` copy the headline value, `change_pts` and `status` of cards 1, 4 and 3; **`month_end_attainment` copies the part `attainment` of card 5 (`month_end_forecast`), with that card's status (its headline is the run rate in rupees, not the share)**; `team_score` = `kpi_summary`; `team_on_target_today` = `today_progress`.
- **Windows come from the data.** Completed-day captions use `period_for` (`period_end`) or `score_through`; open-day captions say "1 Dec to 10 Dec, day open" (or "day closed" after `KPI_DAY_CLOSE_TIME`) and "today, day open". The dates are built from the data, never typed. `market_days` and `absent_days` and `invalid_visits` include the open day (the views do); the score, completion, plan adherence and billing use completed days.
- **Unavailable KPIs.** The key stays in the list with `value` null, `status` null and a caption that says why, for example "no completed working day yet", "no plan today (absent, on leave or not a working day)", "no sales target this month". No value is ever invented. `change_pts` is null except `month_score`, `team_score` and `not_working_share` (1 decimal).
- **Lowest and highest.** The DSRs below the person that have a score, sorted by (`score_pct`, `persona_code`); `lowest` is the first, `highest` the last. They are the same person only when exactly one DSR is scored; none scored gives null for both.
- **Our choice, to confirm with the manager** (as marked in item 8 of F; each has a `# our choice` comment in the code): amber while the day is open and red after `KPI_DAY_CLOSE_TIME` for `visits_today` (red earlier when behind the pace), `own_visits_today` and `team_on_target_today` (also on the CH strip); billing is green or amber only (green only above the target, as card 5); `team_absent_today` has status null.
- **Settings read.** `MIN_MARKET_DAY_PCT` is now read by `tse_kpis` through `config_value` with the fallback 0.66 (it was unread before, see F item 3). The other thresholds are read the same way with their seeded values as fallbacks.
- **Checked on the demo data (10 Dec 12:00).** `today_progress` for AS004 and RS004 gives `dsrs_on_target` 0 over `dsrs_working` 2, as one row each, as this section assumes; the ASM and RSM strips are equal.
