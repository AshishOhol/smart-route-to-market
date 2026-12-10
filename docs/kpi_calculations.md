# Smart RTM POC: KPI calculations

What every number on the Dashboard and in the AI summary means, how it is computed, where it comes from and which test checks it.
Sources read (read-only): `pages/8_Dashboard.py`, `pages/1_My_Day.py`, `pages/6_AI.py`, `core/charts.py`, `core/ui.py`, `core/auth.py`, `engine/kpi.py`, `engine/visits.py`, `engine/checklist.py`, `engine/tasks.py`, `engine/plans.py`, `engine/team.py`, `ai/summary.py`, `ai/ask.py`, `sql/02_app_tables.sql`, `sql/03_views.sql`, `sql/04_kpi_views.sql`, `data/config_threshold.csv`, `data/hierarchy_master.csv`, `CONTRACT.md`, `PROJECT_BRIEF.md`, `tests/`.

Every line carries a tag:

- **VERIFIED (file:line)**: read in that file at that line.
- **UNKNOWN**: not stated in any file read. The reason is given in section 7.

---

## 1. Ground rules shared by every KPI

| # | Rule | Evidence |
|---|---|---|
| G1 | "Now" is the demo clock `CONFIG_THRESHOLD.DEMO_NOW` (seeded `2026-12-10 12:00`). Every KPI view reads it, never the real date. | VERIFIED (sql/02_app_tables.sql:166, sql/04_kpi_views.sql:13-18) |
| G2 | **Genuine visit** = within `GEOFENCE_M` AND duration >= `MIN_VISIT_MIN` AND no mock GPS AND outcome recorded. Each failure adds a reason: `outside geo-fence (N m)`, `too short (N min)`, `mock location`, `outcome not recorded`. | VERIFIED (engine/visits.py:19-30) |
| G3 | **Invalid visit** = `VISIT_LOG.is_genuine = FALSE`. | VERIFIED (sql/03_views.sql:40, 195) |
| G4 | **Working day** (DSR or TSE) = the attendance status that day is `Present`. Leave and Absent days are not working days. | VERIFIED (sql/03_views.sql:76, 130) |
| G5 | **Planned outlets** = JOURNEY_PLAN rows of that person and day, except `visit_status = 'Removed'`. | VERIFIED (sql/03_views.sql:31-34) |
| G6 | **DSR daily completion** = genuine visits / planned outlets, only on a working day with planned > 0 (NULL otherwise). | VERIFIED (sql/03_views.sql:81-82) |
| G7 | **DSR daily target** = `CEIL(DSR_MIN_COMPLETION_PCT x planned)` genuine visits. 25 planned gives 17, 30 planned gives 20. | VERIFIED (sql/03_views.sql:86); test: tests/test_views.py:64 |
| G8 | **Target met (day)** = completion >= `DSR_MIN_COMPLETION_PCT`, only on a working day with planned > 0. | VERIFIED (sql/03_views.sql:84-85) |
| G9 | **Completed day** = a plan date before the demo date, or the demo date once the clock is at or after `KPI_DAY_CLOSE_TIME` (19:00). Only the score uses completed days. Today has its own "Today so far" section. | VERIFIED (sql/04_kpi_views.sql:7-8, 16, 27) |
| G10 | **Month to date** = the first of the demo month up to and including the demo date. | VERIFIED (sql/04_kpi_views.sql:14-15, 29) |
| G11 | **Scope**: a row for person P covers P's whole team (V_SCOPE: P and everyone below). A DSR's team is only themselves. Every engine function joins V_SCOPE on the viewer. | VERIFIED (sql/04_kpi_views.sql:2-4, engine/kpi.py:21-30) |
| G12 | **Population**: the team figures count the DSRs in scope. A TSE's own visits only appear in the TSE market-day figures. | VERIFIED (sql/04_kpi_views.sql:5) |
| G13 | Any ratio with a zero denominator is NULL. The card then shows "-" or "Waiting for data", never 0. | VERIFIED (sql/04_kpi_views.sql:9, pages/8_Dashboard.py:23-25, core/ui.py:45-48) |
| G14 | The Dashboard refreshes itself every 30 s. | VERIFIED (pages/8_Dashboard.py:9, 546) |

## 2. Config values used

| Key | Value | Where the value is set | Read by | Used for |
|---|---|---|---|---|
| `DSR_MIN_COMPLETION_PCT` | 0.66 | VERIFIED (sql/02_app_tables.sql:164) | VERIFIED (sql/03_views.sql:59; sql/04_kpi_views.sql:21) | DSR daily target and target met (G7, G8) |
| `KPI_SCORE_TARGET_PCT` | 0.66 | VERIFIED (sql/02_app_tables.sql:168) | VERIFIED (sql/04_kpi_views.sql:23) | score target for every role, chart target lines and heat bands |
| `KPI_TEAM_TARGET_PCT` | 0.80 | VERIFIED (sql/02_app_tables.sql:167) | VERIFIED (sql/04_kpi_views.sql:22, 157) | legacy `target_pct` / `on_target` only; no page shows them (grep of pages/, core/, ai/) |
| `KPI_DAY_CLOSE_TIME` | 19:00 | VERIFIED (sql/02_app_tables.sql:169) | VERIFIED (sql/04_kpi_views.sql:16, 199) | completed day (G9) |
| `KPI_TREND_FLAT_PTS` | 5 | VERIFIED (sql/02_app_tables.sql:170) | VERIFIED (engine/kpi.py:53) | trend arrow: flat within +/- 5 points |
| `PACE_START_TIME` / `PACE_END_TIME` | 09:40 / 15:30 | VERIFIED (sql/02_app_tables.sql:171-172) | VERIFIED (engine/kpi.py:67) | pace window |
| `PACE_TOLERANCE` | 0.30 | VERIFIED (sql/02_app_tables.sql:173) | VERIFIED (engine/kpi.py:74) | behind pace = below expected by more than 30% |
| `GEOFENCE_M` | 100 | VERIFIED (data/config_threshold.csv:11) | VERIFIED (engine/visits.py:22, 202) | genuine visit (G2) |
| `MIN_VISIT_MIN` | 3 | VERIFIED (data/config_threshold.csv:12) | VERIFIED (engine/visits.py:24) | genuine visit (G2) |
| `LATE_START_AFTER` | 10:30 | VERIFIED (data/config_threshold.csv:14) | VERIFIED (sql/04_kpi_views.sql:362, 373) | late start = day start strictly after 10:30 |
| `MIN_VISITS_MARKET_DAY` | 10 | VERIFIED (data/config_threshold.csv:5) | VERIFIED (sql/03_views.sql:119, 135) | TSE market day = working day with >= 10 own genuine visits |
| `MIN_MARKET_DAY_PCT` | 0.66 | VERIFIED (data/config_threshold.csv:6) | **not read by any code** (grep of engine/, ai/, core/, pages/, sql/) | should be the TSE period rule (CONTRACT.md:227); see inconsistency I3 |
| `DEMO_NOW` | 2026-12-10 12:00 | VERIFIED (sql/02_app_tables.sql:166) | every KPI view, e.g. VERIFIED (sql/04_kpi_views.sql:18) | "now" (G1) |

---

## 3. KPI catalogue

Each Dashboard card or graph points to one of these entries. The definition, formula, source and test are given once here.

### 3.1 Score and completion (month)

| ID | KPI | Definition and formula | Source view / base tables | Config | Validated by |
|---|---|---|---|---|---|
| K1 | **Score (DSR)** | Days at target / completed working days with a plan, month to date: `met_done / days_done`. Shown as a percentage with "N of M days". | V_KPI_SUMMARY.score_pct, score_days_met, score_days. VERIFIED (sql/04_kpi_views.sql:44-47, 70, 183-185). Base: V_DSR_DAY, which reads PLAN_HEADER, ATTENDANCE_LOG, JOURNEY_PLAN, VISIT_LOG, HIERARCHY_MASTER. VERIFIED (sql/03_views.sql:24-88) | DSR_MIN_COMPLETION_PCT, KPI_DAY_CLOSE_TIME, DEMO_NOW | tests/test_a8b.py:69, 113, 124, 140, 179; tests/test_dashboard.py:95 |
| K2 | **Score (TSE, ASM, RSM, CH, GT)** | Simple (unweighted) average of the `score_pct` of the people directly under them. NULLs are skipped. NULL if nobody under them has a score. "average of N below" = how many were averaged. | V_KPI_SUMMARY.score_pct, score_from. VERIFIED (sql/04_kpi_views.sql:78-122, 186) | as K1 | tests/test_a8b.py:82, 55; tests/test_dashboard.py:178, 244, 250 |
| K3 | **Score on target / band** | Card chip: `At target` if score >= `KPI_SCORE_TARGET_PCT`, `50% to target` if >= 0.50, else `Below 50%`. | core/charts.py:13-19 (band), sql/04_kpi_views.sql:188-189 | KPI_SCORE_TARGET_PCT. The 0.50 amber line is a code constant, not config. VERIFIED (core/charts.py:6) | tests/test_dashboard.py:105, 165, 169; tests/test_a8b.py:94 |
| K4 | **Score trend** | Score through the latest completed date minus the score through the completed date before it, in points. Arrow `up` / `down`, or `flat` within +/- KPI_TREND_FLAT_PTS. NULL with fewer than two completed dates. | sql/04_kpi_views.sql:32-35, 48-49, 190; engine/kpi.py:49-54 | KPI_TREND_FLAT_PTS | tests/test_a8b.py:148, 155 |
| K5 | **Score through** | The latest completed plan date counted. | sql/04_kpi_views.sql:31-33, 164, 187 | KPI_DAY_CLOSE_TIME | tests/test_a8b.py:63 |
| K6 | **Genuine of planned visits** | Pooled over the DSRs in scope, completed working days only: `SUM(genuine_done) / SUM(planned_done)`. | V_KPI_SUMMARY.completion_done_pct. VERIFIED (sql/04_kpi_views.sql:44-45, 61-62, 192) | KPI_DAY_CLOSE_TIME | tests/test_a8b.py:113 |
| K7 | **Daily completion (per day)** | For one person's team and one date: `SUM(genuine) / SUM(planned)` over the DSRs in scope who are working. The charts keep only completed days (`is_complete`). | V_KPI_DAILY.completion_pct, is_complete. VERIFIED (sql/04_kpi_views.sql:203-231); filter VERIFIED (pages/8_Dashboard.py:180-182) | KPI_DAY_CLOSE_TIME | tests/test_a8.py:107; tests/test_a8b.py:189, 202 |

### 3.2 Today

| ID | KPI | Definition and formula | Source | Config | Validated by |
|---|---|---|---|---|---|
| K8 | **Today's target (DSR)** | `genuine of target` for today, with "(66% of N planned)". Chip: `Target met`, else `Target missed` once the day is closed, else `N more needed`. | engine/visits.py:58-69 reads V_DSR_DAY for today. Card VERIFIED (pages/8_Dashboard.py:40-54) | DSR_MIN_COMPLETION_PCT | tests/test_dashboard.py:42; tests/test_views.py:72; tests/test_visits.py:167 |
| K9 | **Expected genuine by now (pace)** | `target x clamp((now - 09:40) / (15:30 - 09:40), 0, 1)`. | engine/kpi.py:65-69 | PACE_START_TIME, PACE_END_TIME | tests/test_a8b.py:369 |
| K10 | **Behind the usual pace** | A DSR with a plan today, working, whose genuine visits are < expected x (1 - 0.30). The card counts such DSRs and lists "name (genuine of target)". | engine/kpi.py:72-74, 262-278 (V_DSR_DAY, today, `is_working_day AND planned > 0`) | PACE_* | tests/test_a8b.py:377 (DS004 only at noon); tests/test_dashboard.py:109 |
| K11 | **DSRs at target so far** | `dsrs_on_target of dsrs_working` (DSRs with `target_met` today / DSRs working with a plan), plus `genuine_today of target_today`. | V_KPI_TODAY. VERIFIED (sql/04_kpi_views.sql:480, 484, 486, 488) | DSR_MIN_COMPLETION_PCT | tests/test_a8b.py:339, 357; tests/test_dashboard.py:189 |
| K12 | **My market day today (TSE)** | The TSE's own genuine visits today `of` MIN_VISITS_MARKET_DAY. Chip `Market day` when reached, else `N more needed`. | V_KPI_TODAY.tse_genuine_today, tse_min_visits. VERIFIED (sql/04_kpi_views.sql:500-501, 524-525); card VERIFIED (pages/8_Dashboard.py:207-214) | MIN_VISITS_MARKET_DAY | tests/test_dashboard.py:127 |
| K13 | **Pending outlets (DSR)** | Today's checklist `Visit` items still `Open`, and how many of them are carry-overs. | DAILY_CHECKLIST through engine/visits.py my_day. Card VERIFIED (pages/8_Dashboard.py:57-64, 121) | none | tests/test_dashboard.py:42, 65 |
| K14 | **Plan (DSR)** | Approval status of today's PLAN_HEADER and the lock message. | engine/visits.py:53-55; card VERIFIED (pages/8_Dashboard.py:67-74) | none | tests/test_dashboard.py:42; tests/test_my_day.py:50 |
| K15 | **Checklist (own)** | Own checklist items `Done of all` today. | DAILY_CHECKLIST through my_day. Card VERIFIED (pages/8_Dashboard.py:83-89) | none | tests/test_dashboard.py:42, 65 |
| K16 | **Team checklist** | `SUM(items_done) / SUM(items_total)` today, over everyone below the viewer (the viewer excluded), rounded to 2 decimals. | V_TEAM_CHECKLIST. VERIFIED (engine/checklist.py:119-127, sql/03_views.sql:139-152) | none | tests/test_views.py:115; tests/test_dashboard.py:127 |
| K17 | **Open tasks / Tasks I assigned** | Tasks with status other than `Done`, assigned to me (DSR) or by me (leaders). Chip "N overdue" = status Open, Snoozed or Escalated with due time before now. | APP.TASKS through engine/tasks.py:54-67. Card VERIFIED (pages/8_Dashboard.py:77-80) | none | tests/test_dashboard.py:57; tests/test_engine_rest.py:52 |
| K18 | **Plans waiting (TSE) / Approval queue (ASM)** | Pending plans in scope that the viewer may act on: `needs_approval_from = viewer`, or an R6 escalation of that plan reached the viewer. | PLAN_HEADER, ESCALATION_LOG. VERIFIED (engine/plans.py:41-56) | none | tests/test_dashboard.py:258 |
| K19 | **DSR plans pending today (RSM, CH, GT)** | People below the viewer whose today's DSR plan has `plan_status = 'Pending'`. | engine/team.py:8-29 (V_DSR_DAY.plan_status for today); card VERIFIED (pages/8_Dashboard.py:320-323) | none | tests/test_dashboard.py:189 |
| K20 | **Absent or on leave today** | DSRs and TSEs below the viewer whose attendance today is Absent or Leave, with names. Also lists who started late today. | V_KPI_ATTENDANCE_MTD.absent_today, leave_today, late_today. VERIFIED (sql/04_kpi_views.sql:397-416, engine/kpi.py:161-178); card VERIFIED (pages/8_Dashboard.py:223-229) | LATE_START_AFTER | tests/test_a8b.py:287 |
| K21 | **Open escalations with me** | Escalations with `to_persona = viewer` and status `Open`, about people in the viewer's team; "N received in total". | V_KPI_ESCALATIONS. VERIFIED (engine/kpi.py:205-229); card VERIFIED (pages/8_Dashboard.py:326-329) | none | tests/test_dashboard.py:189; tests/test_a8b.py:303, 326 |

### 3.3 Month: quality, sales, attendance

| ID | KPI | Definition and formula | Source | Config | Validated by |
|---|---|---|---|---|---|
| K22 | **Invalid visits** | `invalid of visits` month to date (today included), the share `invalid / visits`, and the reasons side by side. DSR visits of the viewer's team only. A visit can fail on two reasons, so the reasons can add up to more than the count. | V_KPI_QUALITY. VERIFIED (sql/04_kpi_views.sql:278-315). Base: V_VISIT_QUALITY over VISIT_LOG, reasons matched with `LIKE '%geo-fence%'`, `'%too short%'`, `'%mock%'`. VERIFIED (sql/03_views.sql:189-202). Card VERIFIED (pages/8_Dashboard.py:156-167) | GEOFENCE_M, MIN_VISIT_MIN (they set the flag) | tests/test_dashboard.py:268, 276; tests/test_a12.py:39; tests/test_views.py:101; tests/test_a8.py:155 |
| K23 | **Sales vs target** | `invoiced_value / target_value` for the current month. Invoiced is month to date, the target is for the whole month. A DSR sees their own figures, a manager the sum over the DSRs in scope. | V_KPI_SALES, from V_SALES_MTD: INVOICE_LINE and ORDER_LINE by CALENDAR month, driven by TARGETS rows with `role = 'DSR'`. VERIFIED (sql/03_views.sql:155-186, sql/04_kpi_views.sql:244-275); card VERIFIED (pages/8_Dashboard.py:170-177) | none | tests/test_dashboard.py:114, 120; tests/test_a8.py:133, 254 |
| K24 | **My market days (TSE)** | The TSE's own market days `of` own working days this month, and their share. Shows "Not applicable" for any other role. | V_KPI_SUMMARY.tse_market_days, tse_working_days, from V_TSE_DAY. VERIFIED (sql/04_kpi_views.sql:127-147, 160-161); card VERIFIED (core/ui.py:51-62) | MIN_VISITS_MARKET_DAY | tests/test_dashboard.py:284, 292, 300; tests/test_a12.py:75 |
| K25 | **Absent this month** | Total Absent days of the DSRs and TSEs below the viewer, month to date (today included), with each person's count and last absent date. | V_KPI_ATTENDANCE_MTD.absent_days, last_absent_date. VERIFIED (sql/04_kpi_views.sql:393, 396); card VERIFIED (pages/8_Dashboard.py:267-272) | none | tests/test_a8b.py:249, 261 |
| K26 | **Late starts this month** | Count of days with `status = 'Present'` and `day_start > LATE_START_AFTER`, per person and in total. | V_KPI_ATTENDANCE.late_start, then V_KPI_ATTENDANCE_MTD.late_days. VERIFIED (sql/04_kpi_views.sql:372-373, 395); card VERIFIED (pages/8_Dashboard.py:275-279) | LATE_START_AFTER | tests/test_a8b.py:287; tests/test_dashboard.py:149 |
| K27 | **Escalations by holder (chart)** | Per holder (`to_persona`), all time: open and resolved-while-held. "Resolved" means the cause was cleared, not who cleared it. | V_KPI_ESCALATION_COUNTS. VERIFIED (sql/04_kpi_views.sql:423, 444-468); chart VERIFIED (core/charts.py:68-84) | none | tests/test_dashboard.py:205; tests/test_a8b.py:303 |
| K28 | **Escalation tables** | The latest 10 received by the viewer, and the latest 10 held by direct reports: about, reason, from, holder, state, age in hours. Age is to now if open, to resolved_at if resolved. | V_KPI_ESCALATIONS. VERIFIED (sql/04_kpi_views.sql:425-441, engine/kpi.py:205-229, pages/8_Dashboard.py:340-360) | none | tests/test_dashboard.py:189 |

### 3.4 Graphs

| ID | Graph | What it plots | Source | Target line / colours | Validated by |
|---|---|---|---|---|---|
| C1 | **Daily completion** (trend line) | K7 per completed day, values printed | kpi_daily (V_KPI_DAILY). VERIFIED (core/charts.py:35-46) | dashed line at `score_target_pct` (0.66) | tests/test_dashboard.py:138, 178 |
| C2 | **Score bars** (ranking or side by side) | K1 or K2 per person, with "N of M days" or "average of N" and the trend | V_KPI_SUMMARY. VERIFIED (core/charts.py:22-32, pages/8_Dashboard.py:424-436) | dashed line at `score_target_pct`; bars coloured by K3 band | tests/test_dashboard.py:138, 178, 244 |
| C3 | **Completion by DSR and day** (heat map) | K7 per DSR and completed day; Leave and Absent written out | V_KPI_DAILY (day_status, completion_pct). VERIFIED (core/charts.py:49-65) | cells banded against `score_target_pct` and 0.50 | tests/test_dashboard.py:138, 178 |
| C4 | **Escalations by holder** | K27 | VERIFIED (core/charts.py:68-84) | red open, blue resolved | tests/test_dashboard.py:205 |
| C5 | **Today tables** (DSR table and units table) | per report: genuine, target, planned, invalid today, pace or DSRs at target | V_KPI_TODAY + K10. VERIFIED (pages/8_Dashboard.py:242-249, 332-337) | none | tests/test_dashboard.py:127, 189 |
| C6 | **Breakdown: ASM, TSE, DSR** (RSM table) | role, person, reports to, K1/K2 score, basis, trend | VERIFIED (pages/8_Dashboard.py:492-507) | none | tests/test_dashboard.py:250 |

---

## 4. Per persona: what each one sees

Role to page sections: VERIFIED (pages/8_Dashboard.py:542-543). Each persona sees "Today so far" above "This month". VERIFIED (pages/8_Dashboard.py:546-556). The intended reader of each card is the persona whose Dashboard shows it; every figure is scoped to that persona's team (G11).

### 4.1 DSR (8 people: DS001 to DS008)

| Section | Card / graph | KPI | Evidence |
|---|---|---|---|
| Today | Today's target | K8 | VERIFIED (pages/8_Dashboard.py:122) |
| Today | Pending outlets | K13 | VERIFIED (pages/8_Dashboard.py:122) |
| Today | Plan | K14 | VERIFIED (pages/8_Dashboard.py:122) |
| Today | Open tasks (assigned to me) | K17 | VERIFIED (pages/8_Dashboard.py:120, 123) |
| Today | Checklist | K15 | VERIFIED (pages/8_Dashboard.py:123) |
| Today | Lists: outlets still to visit, my open tasks | K13, K17 | VERIFIED (pages/8_Dashboard.py:92-111) |
| Today | On a Leave or Absent day only "Not a working day" is shown, no cards | G4 | VERIFIED (pages/8_Dashboard.py:117-119); test tests/test_dashboard.py:71 |
| Month | My score | K1, K3, K4, K5 | VERIFIED (pages/8_Dashboard.py:199) |
| Month | Genuine of planned visits | K6 | VERIFIED (pages/8_Dashboard.py:199) |
| Month | Invalid visits (own) | K22 | VERIFIED (pages/8_Dashboard.py:199) |
| Month | Sales vs target (own) | K23 | VERIFIED (pages/8_Dashboard.py:200) |
| Month | Pace today ("N genuine", "about X are usual by now") | K9, K10 | VERIFIED (pages/8_Dashboard.py:186-193, 200) |
| Month | Daily completion, finished days | C1 | VERIFIED (pages/8_Dashboard.py:201-203) |

My Day also shows K8 as a progress bar and says "Target met" or "Target missed" after the day is closed. VERIFIED (pages/1_My_Day.py:40-61); test tests/test_my_day.py:297, 304.

### 4.2 TSE (4 people: TS001 to TS004)

| Section | Card / graph | KPI | Evidence |
|---|---|---|---|
| Today | My market day today | K12 | VERIFIED (pages/8_Dashboard.py:257) |
| Today | Behind the usual pace | K10 | VERIFIED (pages/8_Dashboard.py:257) |
| Today | Absent or on leave today | K20 | VERIFIED (pages/8_Dashboard.py:258) |
| Today | Plans waiting (for my approval) | K18 | VERIFIED (pages/8_Dashboard.py:259) |
| Today | Tasks I assigned | K17 | VERIFIED (pages/8_Dashboard.py:260) |
| Today | Team checklist | K16 | VERIFIED (pages/8_Dashboard.py:260) |
| Today | DSR table today | C5 | VERIFIED (pages/8_Dashboard.py:261) |
| Month | Team score | K2 (average of their 2 DSRs) | VERIFIED (pages/8_Dashboard.py:304) |
| Month | My market days | K24 | VERIFIED (pages/8_Dashboard.py:305) |
| Month | Invalid visits (their DSRs' visits) | K22 | VERIFIED (pages/8_Dashboard.py:306) |
| Month | Sales vs target (DSR total) | K23 | VERIFIED (pages/8_Dashboard.py:306) |
| Month | Absent this month | K25 | VERIFIED (pages/8_Dashboard.py:307) |
| Month | Late starts this month | K26 | VERIFIED (pages/8_Dashboard.py:307) |
| Month | My DSRs: score; each DSR's daily completion; Completion by DSR and day | C2, C1, C3 | VERIFIED (pages/8_Dashboard.py:282-298, 308-310) |

### 4.3 ASM (4 people: AS001 to AS004)

| Section | Card / graph | KPI | Evidence |
|---|---|---|---|
| Today | Approval queue | K18 | VERIFIED (pages/8_Dashboard.py:404) |
| Today | Behind the usual pace | K10 | VERIFIED (pages/8_Dashboard.py:404) |
| Today | Absent or on leave today | K20 | VERIFIED (pages/8_Dashboard.py:405) |
| Today | Open escalations with me | K21 | VERIFIED (pages/8_Dashboard.py:406) |
| Today | Team checklist | K16 | VERIFIED (pages/8_Dashboard.py:407) |
| Today | Tasks I assigned | K17 | VERIFIED (pages/8_Dashboard.py:407) |
| Today | "<TSE>'s DSRs today" table per TSE | C5 | VERIFIED (pages/8_Dashboard.py:410-412) |
| Today | Escalations by holder; to me; held by my direct reports | C4, K28 | VERIFIED (pages/8_Dashboard.py:413) |
| Month | Area score | K2 | VERIFIED (pages/8_Dashboard.py:534) |
| Month | Invalid visits, Sales vs target, Absent this month, Late starts | K22, K23, K25, K26 | VERIFIED (pages/8_Dashboard.py:461-466) |
| Month | My TSE and DSRs (score bars); Completion by DSR and day | C2, C3 | VERIFIED (pages/8_Dashboard.py:535-538) |

### 4.4 RSM (4 people: RS001 to RS004)

| Section | Card / graph | KPI | Evidence |
|---|---|---|---|
| Today | DSRs at target so far | K11 | VERIFIED (pages/8_Dashboard.py:371) |
| Today | Behind the usual pace | K10 | VERIFIED (pages/8_Dashboard.py:371) |
| Today | Absent or on leave today | K20 | VERIFIED (pages/8_Dashboard.py:372) |
| Today | DSR plans pending today | K19 | VERIFIED (pages/8_Dashboard.py:372) |
| Today | Open escalations with me | K21 | VERIFIED (pages/8_Dashboard.py:373) |
| Today | Team checklist, Tasks I assigned | K16, K17 | VERIFIED (pages/8_Dashboard.py:374) |
| Today | Units table (heading "ASM") | C5 | VERIFIED (pages/8_Dashboard.py:375, 391) |
| Today | Escalations section with "held by my direct reports" | C4, K28 | VERIFIED (pages/8_Dashboard.py:376, 391) |
| Month | Region score, Invalid visits, Sales vs target, Absent this month, Late starts | K2, K22, K23, K25, K26 | VERIFIED (pages/8_Dashboard.py:526) |
| Month | Region: daily completion | C1 | VERIFIED (pages/8_Dashboard.py:527) |
| Month | Breakdown: ASM, TSE, DSR | C6 | VERIFIED (pages/8_Dashboard.py:528) |
| Month | DSR ranking, best first; Completion by DSR and day | C2, C3 | VERIFIED (pages/8_Dashboard.py:476-481, 529) |

### 4.5 Cluster Head (2 people: CH001, CH002)

Today: the same cards as the RSM. The units table heading is "Region" and "held by my direct reports" is shown. VERIFIED (pages/8_Dashboard.py:384-386).
Month: Cluster score, Invalid visits, Sales vs target, Absent this month, Late starts (K2, K22, K23, K25, K26). Then "My regions" score bars with each region's daily completion (C2, C1), the DSR ranking and the heat map (C2, C3). VERIFIED (pages/8_Dashboard.py:517-521, 484-489).

### 4.6 Head of GT (1 person: GT001)

Today: the same cards as the RSM. The units table heading is "Cluster", without "held by my direct reports". VERIFIED (pages/8_Dashboard.py:379-381).
Month: All clusters score, Invalid visits, Sales vs target, Absent this month, Late starts (K2, K22, K23, K25, K26). Then "Clusters side by side" (C2, C1), the DSR ranking and the heat map (C2, C3). VERIFIED (pages/8_Dashboard.py:510-514).

---

## 5. AI executive summary figures

**Reader.** The AI page opens for GT, CH and RSM only. VERIFIED (pages/6_AI.py:12, core/auth.py:18). The engine also accepts an ASM. VERIFIED (ai/summary.py:18); see inconsistency I8.
**How the figures are made.** Code computes every number and writes every fact bullet. The model writes only up to 3 action lines with no digits, codes or names. VERIFIED (ai/summary.py:1-5, 173-187, 206-216).
**Number guard.** The fact bullets must pass `guard.unknown_pairs` against the numbers, else an error. VERIFIED (ai/summary.py:301-303).
**Cache.** One row per (viewer, demo day) in AI_SUMMARY. If the AI fails, a labelled template with the facts only is stored. VERIFIED (ai/summary.py:262-311).

| Figure (key in `numbers`) | Definition | Source | Same as Dashboard? | Evidence |
|---|---|---|---|---|
| `team.score_pct`, `score_trend`, `score_trend_pts`, `score_trend_abs`, `completion_done_pct` | K2 / K4 / K6 of the viewer, in percent with 1 decimal | engine/kpi.py kpi_summary | yes | VERIFIED (ai/summary.py:43-52, 90, 103) |
| `team.scored_reports` | K2 score_from | V_KPI_SUMMARY | yes | VERIFIED (ai/summary.py:104) |
| `team.dsr_count` | DSRs in scope | V_KPI_SUMMARY.dsr_count | n/a | VERIFIED (ai/summary.py:104, sql/04_kpi_views.sql:55) |
| `team.dsrs_below_target`, `dsrs_scored` | DSRs with a score below the 66% target; DSRs with a score | kpi_people(viewer, "DSR") | derived | VERIFIED (ai/summary.py:105-107) |
| `team.visits`, `invalid_visits`, `invalid_pct`, `mock_gps_visits` | Sum over the team's DSRs, month to date (today included). `invalid_pct` is a whole percent. | V_VISIT_QUALITY (role DSR) | same population and window as K22; K22 prints `:.0%` too | VERIFIED (ai/summary.py:55-64, 101-109) |
| `team.dsrs_behind_pace` | K10 count | kpi.behind_pace | yes | VERIFIED (ai/summary.py:97, 110) |
| `team.plans_pending` | Every `Pending` PLAN_HEADER of anyone in scope, any date | V_KPI_OPEN.pending_plans | **no**, differs from K18 and K19 (I1) | VERIFIED (ai/summary.py:111-112, sql/04_kpi_views.sql:327-329) |
| `team.open_escalations` | Open escalations whose subject is in scope | V_KPI_OPEN.open_escalations | **no**, differs from K21 (I2) | VERIFIED (sql/04_kpi_views.sql:324-326) |
| `reports.<code>.*` | K1/K2 fields of each direct report | kpi_by_report | yes | VERIFIED (ai/summary.py:96) |
| `dsrs.<code>.*` | K1 fields, invalid figures, `sales_achievement_pct` (whole percent of the month's target) | kpi_people, V_VISIT_QUALITY, V_SALES_MTD | yes (K23 prints 1 decimal, this is rounded to whole) | VERIFIED (ai/summary.py:67-71, 93-95) |
| `dsrs.<code>.visits_today`, `expected_visits_today` | only for DSRs behind pace | kpi.behind_pace | yes | VERIFIED (ai/summary.py:98-100) |
| `tses.<code>.working_days`, `market_days`, `market_day_pct` | Each TSE's own figures, month to date (today included) | V_TSE_DAY | same as K24 except K24 is V_KPI_SUMMARY | VERIFIED (ai/summary.py:74-83) |
| `period`, `score_through`, `score_target_pct` | Month start to demo date; K5; 66 | | yes | VERIFIED (ai/summary.py:113-115) |

Fact bullets, in order (3 to 5): the team score vs the target; the lowest direct report and the lowest DSR; invalid visits with the worst DSR; open items (plans pending, open escalations); the first DSR behind pace. VERIFIED (ai/summary.py:123-187). The `tses` figures are computed but no bullet uses them. VERIFIED (ai/summary.py:173-187).
"Numbers used" on the AI page shows only the `dsrs` part. VERIFIED (pages/6_AI.py:23-25, 35-36).

**AI page charts** (live numbers, the DSRs in scope): Score bars (K1, dashed line at the score target), Attendance (present, absent and leave days this month, with late days), Escalations by holder (K27), Sales (K23 per DSR, dashed line at 100% of the month's target). VERIFIED (core/charts.py:96-144, pages/6_AI.py:40-60). Validated by tests/test_b_ai_charts.py:52, 65, 71, 76, 85, 93, 99. The summary figures are checked by tests/test_a10.py:46, 59, 76, 84 and tests/test_ai.py:175, 193, 200, 210.

---

## 6. Inconsistencies found (docs vs code, and code vs code)

| # | Finding | Evidence |
|---|---|---|
| I1 | **Three different "pending plans" numbers.** The summary bullet counts every Pending plan in scope, any date, the viewer included. TSE "Plans waiting" and ASM "Approval queue" count plans the viewer can act on. "DSR plans pending today" counts today's plans only. A leader can read three different numbers under similar labels. | VERIFIED (sql/04_kpi_views.sql:327-329; engine/plans.py:41-47; engine/team.py:19, 25) |
| I2 | **Two "open escalations" numbers.** The summary counts escalations *about* people in the team (`subject_persona`). The Dashboard card counts escalations *held by* the viewer (`to_persona`). | VERIFIED (sql/04_kpi_views.sql:325; engine/kpi.py:209) |
| I3 | **The TSE period rule is not implemented.** CLAUDE.md, PROJECT_BRIEF.md:47 and CONTRACT.md:227 say market days on >= 66% of working days (`MIN_MARKET_DAY_PCT`). No code reads that key. The card shows the share without a pass/fail. | VERIFIED (data/config_threshold.csv:6; core/ui.py:51-62; grep found no reader) |
| I4 | **Daily charts use the score target, not the daily target.** C1 and C3 plot daily completion (G6) but draw the line and bands at `KPI_SCORE_TARGET_PCT`. The daily rule uses `DSR_MIN_COMPLETION_PCT`. Both are 0.66 today; they diverge if only one is changed. | VERIFIED (pages/8_Dashboard.py:203, 296, 445, 457; sql/03_views.sql:59) |
| I5 | **Invalid-reason split misses one reason.** The engine can write `outcome not recorded`, but V_VISIT_QUALITY only splits geo-fence, too short and mock. Such a visit counts in `invalid` but in no reason. The kpi.py docstring mentions only the overlap case, where the reasons add up to more than the count. In the CSV data every invalid reason is geo-fence, too short or mock, so this happens only for visits made in the app. | VERIFIED (engine/visits.py:28-29; sql/03_views.sql:197-199; engine/kpi.py:143-144; data/visit.csv read-only count) |
| I6 | **"Invalid visits" for a TSE or above counts DSR visits only.** A TSE's own invalid visits are not on any Dashboard card. The card title does not say "DSRs". | VERIFIED (sql/04_kpi_views.sql:292; pages/8_Dashboard.py:166) |
| I7 | **"Team checklist" covers everyone below the viewer, not just DSRs.** The docstring says "my DSRs"; the function counts all people below, so for GT it includes CH, RSM, ASM and TSE items. | VERIFIED (pages/8_Dashboard.py:233; engine/checklist.py:124) |
| I8 | **Summary roles differ.** The engine allows an ASM; the page and the login table allow GT, CH and RSM only, so an ASM never sees it. | VERIFIED (ai/summary.py:18; pages/6_AI.py:12; core/auth.py:18) |
| I9 | **Different windows sit side by side.** Score cards use completed days only (today excluded until 19:00). Invalid visits, Absent this month and Late starts include today. The AI summary has the same mix. | VERIFIED (sql/04_kpi_views.sql:27, 281, 386) |
| I10 | **Sales are driven by TARGETS.** V_SALES_MTD starts from TARGETS rows with `role = 'DSR'`, so a DSR-month with sales but no target row has no sales row. The 16 TSE target rows are not used. Invoices with `source = 'Outside app'` are counted in `invoiced_value` (no filter on source). | VERIFIED (sql/03_views.sql:162-170, 183-186) |
| I11 | **No fallback for the daily target.** V_DSR_DAY reads `DSR_MIN_COMPLETION_PCT` with no default, while V_KPI_SUMMARY falls back to 0.66. If the key is missing, the daily target and target_met become NULL. | VERIFIED (sql/03_views.sql:59; sql/04_kpi_views.sql:21) |
| I12 | **Allowed AI views.** CONTRACT.md:608 says 18 views including V_KPI_OUTLETS, and CONTRACT.md:272 still says 3. The code allows 17; V_KPI_OUTLETS is read by an intent only. The test name `test_ai_whitelist_has_the_three_summary_views_only` is out of date with its own body. | VERIFIED (ai/ask.py:12-14; CONTRACT.md:272, 608; tests/test_a8.py:296-303) |
| I13 | **Missing source docs.** CLAUDE.md points to `docs/features_and_data_dictionary.md` and `docs/app_generated_data.md`; neither exists in `docs/`. | VERIFIED (ls docs/) |
| I14 | **Amber band at 50% is a code constant**, not a config cell, unlike the other thresholds. | VERIFIED (core/charts.py:6) |

## 7. UNKNOWN

| # | Item | Why it is unknown |
|---|---|---|
| U1 | Whether `MIN_MARKET_DAY_PCT` should drive a pass/fail on the TSE market-days card (I3). | No code reads it; whether that is deliberate is not written anywhere. |
| U2 | Whether the summary's "plans pending" and "open escalations" (I1, I2) are meant to differ from the Dashboard. | No document states which definition is intended. |
| U3 | Whether the 50% amber line (I14) is an agreed business threshold. | Not in CONTRACT.md, PROJECT_BRIEF.md or CONFIG_THRESHOLD. |
| U4 | Whether `DATEDIFF('minute', ...)` in V_KPI_ESCALATIONS runs unchanged on Snowflake. | sql/04_kpi_views.sql:435-436 is not ANSI and Snowflake was not tested here. |
| U5 | Whether the R1 to R6 values and the TSE market-day rule are final. | CONTRACT.md and sql/02_app_tables.sql:147 say "proposed values, awaiting manager confirmation". |
| U6 | The intended reader of each card beyond "the persona whose Dashboard shows it". | The code gives a docstring per card but no stated audience or decision for each figure. |
| U7 | Live numbers. | This document gives formulas, not values; the database file was not opened. The tests listed run on a throw-away copy (tests/conftest.py:1). |

**Test run.** On 2026-12-10, `pytest -q` passed on tests/test_views.py, test_a8.py, test_a8b.py, test_dashboard.py, test_a10.py, test_b_ai_charts.py, test_a12.py and test_visits.py: 585 passed, 0 failed, run with Python 3.14 from the sibling `srtm_poc/.venv`, because this folder has no `.venv`.
