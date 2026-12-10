# What the AI page can answer

Taken from the code at commit `ddf3cd0` (`ai/ask.py`, `ai/intents.py`, `ai/intents_more.py`, `ai/suggest.py`,
`ai/guide_questions.py`, `docs/policies/`). Every example below was run through the code on a throwaway database at the
demo time (10 Dec 2026 12:00) with **no language model** and no embedding model (keyword search only). What a question
gives with a language model switched on is marked as such and was not tested here.

## How a question is handled

Words one slip away from a known word are corrected first, for matching only ("wat is my scor"). Then, in this order:

1. **Honest no-data reply.** Questions the data cannot answer get a plain reply saying so (section 6): small talk,
   forecasts, live location, another year, products and SKUs, distributors and claims, reasons for an absence, and similar.
2. **App guide.** "How do I ...", "where do I see ...", "what does X show / mean" about the app are answered from
   `docs/policies/guide-*.md` (12 files), citing the file (section 4).
3. **Time windows.** Absence, leave and late starts for "last week", "this week" or "yesterday", and missed outlets.
4. **Future leave.** "Who is on leave tomorrow / next week" gets: there is no future leave data.
5. **A named person** (score card), **a comparison** of two or more people, **one fact about a person**
   (leave, absent, late, sales, plan), or **an area / beat** question.
6. **The intent table** (section 1). A "who / which" question that an intent answers only with a total is dropped
   and goes on to step 8.
7. **An earlier answer** to the same question, if one is stored.
8. **The router.** A rule question goes to the rule book (section 3). A data question goes to text-to-SQL on the
   18 allowed views (needs the language model; if the model says the question is not about the data, the rule book
   is tried). If nothing answers, the page says so and offers up to 4 related questions (section 5).

Intents are skipped (the question moves on) when it starts like a definition ("what is a ...", "why ...",
"how long ...", "what happens ..."), contains a number, a person code or a month name, asks about "last week" or
"previous month", or mentions beats, distributors, SKUs, products or routes. Some of the newer intents (headline,
attention, tasks, outlets, manager, tomorrow's plan, outlets left, pending plans) may still mention beats, products
or a past window.

## 1. Intents (40 in the table, plus person, compare and area)

Answers are limited to the asker's own team. **Team only** means a DSR asking it is told they have nobody under them.
`V_...` names are views in the `APP` schema; `kpi.` means `engine/kpi.py`. The example phrasings are the questions the
page itself suggests; each was checked to reach its intent unless the last column says otherwise.

### Score

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `team_status` | "How is my team doing?", "Give me an overview" | Score, visit completion and today in one answer | `kpi.kpi_summary`, `kpi.today_progress` | no |
| `headline` | "How are things?", "Any issues I should know about?" | Score, today and what needs attention | `team_status` + `what_today` | no |
| `my_score` | "What is my score?" | The score against the 66% target, with trend | `kpi.kpi_summary` | no |
| `score_trend` | "Is my score improving?" | Whether the score is going up, down or is steady | `kpi.kpi_summary` | no |
| `below_target` | "Who is below target?", "Who has not reached the target?" | People under you below the score target | `kpi.kpi_people`, `kpi.kpi_summary` | yes |
| `missed_target` | "Who missed their target this week?", "Who missed the target yesterday?" | DSRs below the 66% daily target on completed days | `kpi.kpi_summary`, `V_DSR_DAY` | yes |
| `at_target_count` | "How many people are at the score target?" | How many people under you are at or above target | `kpi.kpi_people`, `kpi.kpi_summary` | yes |
| `worst` | "Which DSR is worst?", "Who needs coaching?" | Lowest scores: of the role named, else of direct reports | `kpi.kpi_people` / `kpi.kpi_by_report` | yes |
| `best` | "Who is the best?" | Highest scores, same rule as `worst` | `kpi.kpi_people` / `kpi.kpi_by_report` | yes |
| `ranking` | "Show me the ranking" | All scores, lowest first | `kpi.kpi_people` / `kpi.kpi_by_report` | yes |
| `attention` | "Who needs attention?" | People with a reason to look at them (score, pace, absence, escalations, check-in) | `kpi.kpi_people`, `kpi.behind_pace`, `kpi.attendance_today`, `V_KPI_ESCALATION_COUNTS`, `kpi.today_by_report` | no (a DSR gets the headline) |

### Visits

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `completion` | "What is the visit completion?" | Genuine visits against planned on completed days | `kpi.kpi_summary` | no |
| `visits_today` | "How many visits today?", "How many outlets were visited today?" | Today's genuine visits against plan | `kpi.today_progress` | no |
| `target_gap_today` | "How many more visits do we need today?", "How far are we from today's target?" | Visits still needed for today's target | `kpi.today_progress` | no |
| `outlets_left` | "How many outlets are left today?" | Planned outlets still to visit today | `kpi.today_progress` | no |
| `behind` | "Who is behind today?", "Who is falling behind the usual pace?" | DSRs behind the usual pace now | `kpi.behind_pace` | yes |
| `not_checked_in` | "Who has not checked in yet?" | Working DSRs with no check-in today | `kpi.today_by_report`, `kpi.today_progress` | yes |
| `market_day` | "How many market days did the TSEs have?" | TSE market days and working days this month | `V_TSE_DAY` | yes |

### Visit quality

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `invalid_visits` | "Any invalid visits this month?", "Who has fake GPS visits?", "Who has the most bad visits?" | Invalid visits this month (a total, with the people) | `V_VISIT_QUALITY` | no |
| `invalid_by_reason` | "How many visits were invalid because of mock GPS?" | Invalid visits split by reason (geo-fence, too short, mock GPS) | `kpi.kpi_quality` | no |
| `invalid_ranking` | "Who has the most invalid visits?" | People ranked by invalid visits | `kpi.kpi_quality` | yes |

### Attendance

For a DSR, these answer about the DSR themselves.

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `absent` | "Who was absent?", "Who didn't turn up?" | Absent today and absent days this month | `kpi.attendance_today` / `kpi.attendance_days` | no |
| `leave` | "Who is on leave?" | On leave today and leave days this month | `kpi.attendance_today` / `kpi.attendance_days` | no |
| `late` | "Who started late?" | Late today and late starts this month | `kpi.attendance_today` / `kpi.attendance_days` | no |
| `present_today` | "How many are working today?" | DSRs working, absent and on leave today (counts) | `kpi.today_progress` | no |
| `leave_ranking` | "Who took the most leaves?", "Who was absent the most?", "Who took the fewest leaves?" | Most or fewest leave days, absent days or late starts | `kpi.attendance_counts` | no |

### Open work

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `what_today` | "What should I do today?", "What needs my attention?" | Plans, escalations, tasks and DSR issues needing attention | `V_KPI_OPEN`, `kpi.today_progress` | no |
| `escalations_to_me` | "Escalations waiting for me" | Open escalations you hold, with reason and age | `kpi.escalation_list` | no |
| `open_escalations` | "Who has open escalations?", "Any open escalations?", "How many escalations are open?" | Open escalations by holder | `kpi.escalation_counts` | no |
| `escalations_resolved` | "How many escalations were resolved?" | Resolved escalations by holder | `V_KPI_ESCALATION_COUNTS` | no |
| `oldest_escalation` | "Which escalation has waited longest?" | The open escalation waiting longest | `V_KPI_ESCALATION_COUNTS` | no |
| `pending_plans` | "Which plans are waiting for approval?", "Are there any pending plans?", "How many plans are waiting for approval?" | Plans waiting for approval | `V_KPI_OPEN` | no |
| `plan_tomorrow` | "What is my plan for tomorrow?" | Tomorrow's plan and its status | `V_DSR_DAY` | no (**see note**) |
| `open_tasks` | "What are my open tasks?", "How many tasks are pending?" | Open tasks by person | `V_KPI_OPEN` | no |
| `overdue_tasks` | "Which tasks are overdue?" | Tasks past their due time | `APP.TASKS` (scoped) | no |
| `tasks_by_me` | "Which tasks did I assign?" | Open tasks you assigned | `APP.TASKS` (scoped) | yes |

Note: "What is my plan for tomorrow?" is the page's own suggestion for `plan_tomorrow`, but in this run it was taken by
the app guide first (step 2) and answered from `guide-beat-plan-and-approval.md` (how plans work), not with the plan.

### Sales, outlets and people

| Intent | Example phrasings | What it answers | Source | Team only |
|---|---|---|---|---|
| `sales` | "Show me the sales", "Who sold the most?", "How are the sales this month?" | Invoiced value, orders and target this month | `kpi.sales_by_person` | no |
| `outlet_counts` | "How many outlets do we cover?", "How many outlets do we have?" | Outlets in your scope (active and closed), by type, class or beat | `V_KPI_OUTLETS` | no |
| `team_size` | "How many DSRs do I have?" | Number of people under you by role | `V_SCOPE` | yes |
| `my_manager` | "Who is my manager?", "Who do I report to?" | Your manager | `HIERARCHY_MASTER` | no |
| `person` | "How is DS008 doing?", "What about Basava?" | One person's score card: score, completion, absence, late starts, invalid visits, pace, escalations | `kpi.kpi_summary`, `kpi.today_progress`, `kpi.attendance_days`, `kpi.escalation_counts` | no (a DSR: only themselves) |
| person fact | "Is DS005's plan approved?", "How many leaves has DS008 taken?" | One fact: leave, absent, late, sales or plan | `kpi.attendance_counts`, `kpi.sales_by_person`, `V_DSR_DAY` | no |
| `compare` | "Compare DS005 and DS006" | Two or more named people side by side | `kpi.kpi_summary`, `kpi.attendance_counts`, `kpi.sales_by_person` | yes |
| `area` | "Who covers Jayanagar?", "Which beats does DS005 have?", "Which beats are on Monday?" | Which DSR covers which beat, area or weekday | `kpi.area_rows` (`V_KPI_AREA`) | no |

Checked with no language model, these need one or did not reach the intent:

| Question | What happened |
|---|---|
| "Who is in my team?" (as GT001) | `team_size` gives only counts, so the "who" answer is dropped and the question goes to text-to-SQL (needs the language model) |
| "Compare two DSRs" | Names nobody, so it goes to text-to-SQL. The page offers a filled-in version instead ("Compare DS008 and DS006") |
| "Who has fake GPS visits?", "Who has the most bad visits?" | Reach `invalid_visits` (the total with people), not `invalid_ranking` |

## 2. Time windows

| Example | Source label | What it answers |
|---|---|---|
| "Who was absent last week?" | `intent:absent_window` | Absent days in the window, by person (last week = Monday to Sunday before this week) |
| "Who took leave this week?" | `intent:leave_window` | Leave days this week so far |
| "Who started late yesterday?" | `intent:late_window` | Late starts yesterday |
| "How many outlets were missed last week?" | `intent:missed_outlets` | Missed planned outlets on completed working days, by person (or by area when asked) |
| "Who will be on leave next week?" | `intent:future_leave` | Says there is no future leave data (recorded only up to the demo date) |

Sources: `V_KPI_ATTENDANCE`, `V_DSR_DAY`, `V_KPI_AREA`.

## 3. Rule-book questions (7)

The rule questions the page can suggest. Each was answered directly from the file with no language model.

| Question | File that answered |
|---|---|
| What is the geo-fence rule? | `docs/policies/geofence.md` |
| How long must a visit last? | `docs/policies/geofence.md` |
| What is a genuine visit? | `docs/policies/geofence.md` |
| What is the DSR daily target? | `docs/policies/dsr-daily-target.md` |
| Who approves a plan? | `docs/policies/replan-and-approval.md` |
| What is an invalid visit? | `docs/policies/glossary.md` |
| What does mock GPS mean? | `docs/policies/guide-check-in.md` (the app guide now answers it; it was `glossary.md` before) |

The rule book also has pages on escalation rules, move-day suggestions, TSE market days and roles.

## 4. App guide (how-to questions)

12 guide files in `docs/policies/guide-*.md`. Questions shaped like "how do I", "where do I see", "what does X show"
are answered from them, citing the file. Checked as TS003:

| Question | File that answered |
|---|---|
| How do I check in? | `guide-check-in.md` |
| How do I close my day? | `guide-my-day.md` |
| Where do I see my checklist? | `guide-checklist.md` |
| How do I approve a plan? | `guide-beat-plan-and-approval.md` |
| How do I send a nudge? | `guide-nudges-and-bell.md` |
| What does the bell show? | `guide-nudges-and-bell.md` |
| How do I assign a task? | `guide-tasks.md` |
| How do I mention someone in chat? | `guide-messages-and-chat.md` |
| How do I reply to an escalation? | `guide-escalations.md` |
| What does the Dashboard show? | `guide-dashboard.md` |
| How is the score worked out? | `guide-dashboard.md` |
| How do I run the 07:30 job? | `guide-admin.md` |

The other guide files are `guide-ai-page.md` and `guide-team.md`. `ai/guide_questions.py` holds extra
phrasings that help matching; they are never shown to the user.

## 5. Relevance of the suggested questions

When nothing answers, the page offers 4 suggestions. Each test question has an expected topic.
**Relevant = yes** means at least 3 of the 4 suggestions are in that topic. It measures the topic of the
suggestions only, not whether an answer is correct. The two sets are in `tests/test_a10b.py`, run again on this code.

| Set | Questions | Suggestions in the expected topic | Questions relevant |
|---|---|---|---|
| Set 1 (written by Claude) | 44 | 166/176 = 94.3% | 44/44 = 100.0% |
| Set 2 (written by the user) | 25 | 96/100 = 96.0% | 25/25 = 100.0% |
| Combined | 69 | 262/276 = 94.9% | 69/69 = 100.0% |

Set 2 is not a blind test: `NOTES.md` records that its questions were seen before the ranking was tuned.

### Set 1 (written by Claude)

| Asker | Question | Expected topic | Matching | Relevant |
|---|---|---|---|---|
| GT001 | which team sold the most | sales | 3/4 | yes |
| GT001 | total revenue this month | sales | 3/4 | yes |
| GT001 | who was missing from work | absence | 4/4 | yes |
| GT001 | are there any unresolved complaints | escalations | 4/4 | yes |
| GT001 | how many outlets were covered | visits | 4/4 | yes |
| GT001 | which rep has the worst performance | score | 4/4 | yes |
| GT001 | plans awaiting approval | plans | 4/4 | yes |
| GT001 | any suspicious check-ins | quality | 4/4 | yes |
| GT001 | how many people report to me | people | 3/4 | yes |
| GT001 | what tasks are pending | tasks | 4/4 | yes |
| GT001 | explain the geo-fence limit | rules | 4/4 | yes |
| CH002 | sales achievement of my reps | sales | 3/4 | yes |
| CH002 | who took leave | absence | 4/4 | yes |
| CH002 | complaints raised to me | escalations | 4/4 | yes |
| CH002 | how many visits have been made | visits | 4/4 | yes |
| CH002 | who is underperforming | score | 4/4 | yes |
| CH002 | plans that need my approval | plans | 4/4 | yes |
| CH002 | fake gps visits | quality | 4/4 | yes |
| CH002 | list my team members | people | 3/4 | yes |
| CH002 | my open tasks | tasks | 4/4 | yes |
| CH002 | what is the minimum duration of a visit | rules | 4/4 | yes |
| CH002 | how many invoices were billed | sales | 3/4 | yes |
| TS003 | sales of my reps this month | sales | 3/4 | yes |
| TS003 | who is off today | absence | 4/4 | yes |
| TS003 | any open escalations | escalations | 4/4 | yes |
| TS003 | how many outlets did we visit today | visits | 4/4 | yes |
| TS003 | who has the best score | score | 4/4 | yes |
| TS003 | which plans need approval | plans | 4/4 | yes |
| TS003 | mock gps visits | quality | 4/4 | yes |
| TS003 | who works under me | people | 3/4 | yes |
| TS003 | what should I do first | tasks | 4/4 | yes |
| TS003 | what is a valid visit | rules | 4/4 | yes |
| TS003 | who started late | absence | 4/4 | yes |
| DS006 | how are my sales | sales | 3/4 | yes |
| DS006 | was I marked absent | absence | 4/4 | yes |
| DS006 | any escalations about me | escalations | 4/4 | yes |
| DS006 | how many visits do I have left | visits | 4/4 | yes |
| DS006 | what is my score | score | 4/4 | yes |
| DS006 | is my plan approved | plans | 4/4 | yes |
| DS006 | were my visits flagged | quality | 4/4 | yes |
| DS006 | how am I doing | score | 3/4 | yes |
| DS006 | what work is pending | tasks | 4/4 | yes |
| DS006 | how long should I stay at a shop | rules | 4/4 | yes |
| DS006 | what counts as a genuine visit | rules | 4/4 | yes |

### Set 2 (written by the user)

| Asker | Question | Expected topic | Matching | Relevant |
|---|---|---|---|---|
| GT001 | which region sold the least | sales | 3/4 | yes |
| GT001 | anyone bunking work | absence | 4/4 | yes |
| GT001 | any complaints pending with seniors | escalations | 4/4 | yes |
| GT001 | outlets covered so far | visits | 4/4 | yes |
| GT001 | who is dragging the team down | score | 4/4 | yes |
| GT001 | approvals stuck | plans | 4/4 | yes |
| GT001 | dodgy check-ins | quality | 4/4 | yes |
| GT001 | who reports to me | people | 3/4 | yes |
| GT001 | pending to-dos | tasks | 4/4 | yes |
| CH002 | revenue by rep | sales | 3/4 | yes |
| CH002 | who skipped work this week | absence | 4/4 | yes |
| CH002 | unresolved issues escalated | escalations | 4/4 | yes |
| CH002 | how many calls made | visits | 4/4 | yes |
| CH002 | weakest performer | score | 4/4 | yes |
| CH002 | waiting for sign off | plans | 4/4 | yes |
| CH002 | gps cheating | quality | 4/4 | yes |
| TS003 | who is not showing up | absence | 4/4 | yes |
| TS003 | sales numbers of my reps | sales | 3/4 | yes |
| TS003 | my pending actions | tasks | 4/4 | yes |
| TS003 | today's progress | visits | 4/4 | yes |
| DS006 | how many shops left today | visits | 4/4 | yes |
| DS006 | am I on track | score | 4/4 | yes |
| DS006 | my pending work | tasks | 4/4 | yes |
| DS006 | what is the minimum visit time | rules | 4/4 | yes |
| DS006 | what counts as a real visit | rules | 4/4 | yes |

## 6. Honest "no data" replies

These questions get a fixed reply explaining what the data does not hold (source `no_data`), checked as GT001:

| Example | Reply says |
|---|---|
| "Tell me a joke", "hello", "What is the weather today?" | Outside what the page helps with: team numbers and how the app works |
| "What will sales be next month?" | The app has no forecast |
| "Where is DS005 right now?" | No live locations, only the distance at each check-in |
| "Sales last year" | The data covers 1 Sep to 10 Dec 2026 only |
| "Which SKU sells most?" | No product or SKU level sales |
| "Which distributor has pending claims?" | No sales by distributor and no claims |
| "Why was DS008 absent?" | Absence reasons are not recorded |
| "Which outlets were skipped?" | Missed outlets can be counted per person, not listed one by one |

The code has a few more of these: invoices raised outside the app, outlets of a class not visited since a date,
orders per day, and claim eligibility.

## 7. Still not covered

Checked as GT001 with no language model:

| Question | What comes back |
|---|---|
| "Where is Suresh?" | The no-answer text with suggestions |
| "Tell me about outlet OL0001" | The no-answer text (no question about a single outlet) |
| "Which areas are not covered?" | "I can't find that area in your team" |
| "Why did sales drop?" | Goes to text-to-SQL (needs the language model; the data has no reasons) |

**Answered, but not what was asked:**

| Question | What comes back |
|---|---|
| "Show checklist completion" | Visit completion, not checklist completion (`completion`) |
| "What messages did I get?" | The glossary entry on nudges, not your messages |
| "What is my plan for tomorrow?" | How plans work (app guide), not the plan itself |

**Now covered** (they were in this list in the `19d2786` version): number of outlets (`outlet_counts`), forecasts,
future leave, live location, products and SKUs, distributors and claims, and the weather (honest no-data replies).

**No intent, but possible through text-to-SQL** (needs the language model; not tested here): checklist completion
(`V_TEAM_CHECKLIST`), average visit duration (`V_VISIT_QUALITY`), bills and billed outlets (`V_SALES_MTD`).
