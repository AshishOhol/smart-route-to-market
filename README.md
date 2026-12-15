# Smart RTM POC: synthetic dataset generator

> **New to Python?** Open `HOW_TO_RUN.txt` first, or just double-click `RUN_WINDOWS.bat` (Mac: `bash RUN_MAC.sh`).

The generator builds 21 CSV files covering 1 Sep to 10 Dec 2026. The data stops at 12:00 on 10 Dec, which is the "as-of" moment of the demo. The same seed always gives the same data.

## 1. Folder layout

```
srtm_poc/
├── README.md                 this file
├── requirements.txt          Python packages
├── config/
│   └── config.yaml           every input: dates, holidays, thresholds, personas, beats,
│                             DSR behaviour profiles, planted stories, seed
├── generator/
│   ├── common.py             config loader, the single random generator, geo and calendar helpers, CSV writer
│   ├── masters.py            calendar, hierarchy, distributors, beats, outlets, SKUs, universe, users, thresholds
│   ├── simulate.py           day-by-day loop: plan → attendance → visits → orders → TSE visits → day close → re-plan
│   ├── derived.py            invoices (incl. outside-app), targets, claims
│   └── run_all.py            entry point: runs everything and writes data/*.csv
├── engine/
│   └── replan.py             next-day re-plan rule (shared with the nightly engine later)
├── validate_csv.py           12 structural checks + 13 planted-story checks
└── data/                     OUTPUT: one CSV per table (overwritten on every run)
```

## 2. One-time setup (Windows, macOS or Linux)

1. Install Python 3.11 or newer. On Windows, tick "Add Python to PATH" during setup.
2. Unzip `srtm_poc.zip` to a folder, for example `C:\srtm_poc` or `~/srtm_poc`.
3. Open a terminal in that folder.
4. Create and activate a virtual environment:
   - Windows: `python -m venv .venv` then `.venv\Scripts\activate`
   - macOS or Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
5. Install the packages: `pip install -r requirements.txt`

## 3. Generate the data

```
python generator/run_all.py
```

The run takes about 3 seconds. It prints a row count for each table and writes the files to `data/`.

## 4. Validate the data

```
python validate_csv.py
```

All 25 checks should print `PASS`. The script exits with code 1 if any check fails.

## 5. Change something and regenerate

Edit only `config/config.yaml`, then repeat steps 3 and 4.

| To change… | Edit in config.yaml |
|---|---|
| Different random data | `seed` |
| Demo "today" | `as_of_date`, `as_of_time`, plus the story dates |
| Rules (geo-fence, 66%, cap 30, 2 km…) | `thresholds` |
| A DSR's behaviour | `dsr_profiles` [absent, late, skip, productivity, lines_mean, loc_mismatch, short_visit, mock] |
| TSE market-day share by month | `tse_market_share` |
| Planted problems | `stories` |

## 6. Output tables

| File | Rows | Grain |
|---|---|---|
| calendar | 122 | day, 1 Sep to 31 Dec |
| hierarchy_master | 23 | persona, with rsm/asm/tse ancestors resolved |
| distributor_master | 4 | distributor (one per TSE) |
| beat_master | 40 | beat; 5 per DSR, one per weekday |
| outlet_master | 1,000 | outlet; 25 per beat (A4/B9/C12) |
| sku_master | 30 | SKU; 6 must-sell |
| outlet_universe | 1,400 | census points; 400 not yet covered (white space) |
| user_account | 23 | login per persona, password `Demo@123` (bcrypt) |
| config_threshold | 35 | rule parameters |
| leave | ~20 | approved leave day |
| attendance | 816 | persona (DSR+TSE) × working day |
| plan_header | ~807 | one plan per persona per day, with Auto/Pending/Approved |
| journey_plan | ~17,300 | planned outlet; carries visit_status and miss_reason (the daily checklist) |
| visit | ~14,100 | check-in; GPS, distance, duration, is_genuine, invalid_reason |
| order_line | ~29,900 | SKU line on an app order |
| invoice_line | ~30,400 | distributor invoice line; `source` = App order / Outside app |
| targets | 48 | persona × month (8 DSR + 4 TSE) |
| claim | 24 | DSR × month scheme claim (Sep–Nov) |
| move_day_suggestion | ~6 | outlet closed twice on its beat day |
| carry_dropped | ~2,200 | missed outlets not carried (outside 2 km or over cap) |

## 7. Rules built into the data

- **Genuine visit:** within 100 m of the outlet, at least 3 minutes, no mock location, and an outcome recorded.
- **Market day (TSE):** 10 or more genuine visits by the TSE personally.
- **Next-day plan:** tomorrow's beat plus the top-scored missed outlets, capped at 30, carry-overs first.
  - Score = class weight (A=3, B=2, C=1) + days since valid visit ÷ 7 + days since bill ÷ 7 + times missed this month.
  - Carry-overs from another beat are taken only within 2 km of tomorrow's beat centre. A plan with such carry-overs is Pending until the TSE approves it, which happens at 19:30 in history. The DS005 plan for 10 Dec is left Pending on purpose.
- **10 Dec:** visits stop at 12:00. Rows planned after that are `Open`, `day_end` is empty, and no plan for 11 Dec exists yet.

## 8. Planted stories (what the demo should surface)

| Code | Story |
|---|---|
| S-1 | TS004 has zero market days in December |
| S-2 | TS002 is on leave on 4 Dec but has visits |
| S-3 | DS004 starts late from 7 to 10 Dec, and productivity falls to 50% in December |
| S-4 | DS006 is absent from 7 to 9 Dec |
| S-5 | DS005 skips 12 or more outlets on 3 Dec |
| S-6 | DS006 has 6 class C outlets with no visit since 1 Nov |
| S-7 | BT034 has 4 permanently closed outlets, leaving the beat below 25 |
| S-8 | DS002's lines per order drop from November |
| S-9 | DS008 has about 25% invalid visits (location mismatch) and 3 mock-location visits |
| S-10 | DS008's November claim is 1.25 times the eligible amount |
| S-11 | DB002 raises about 13% of its invoices outside the app from November |
| S-12 | DS005's Wednesday outlets are closed repeatedly, which triggers a move-day suggestion |
| S-13 | DS005's 10 Dec plan is Pending TSE approval |

## 9. Build the app database and the demo history (run order)

```
python -m loader.build_duckdb      # 1. CSVs -> data/srtm.duckdb (CORE tables)
python -m loader.apply_sql         # 2. APP tables and views (includes the action tables, sql/05)
python -m generator.workflow_seed  # 3. demo history for 1-10 Dec (checklists, tasks, chat, nudges, escalations)
```

To empty only the saved actions (the tasks made from actions, then `ACTION_EVENT` and `ACTION_ITEM`; seed tasks and CORE stay): `python -m loader.reset_actions`. It first removes the notifications, checklist items and escalations (with their later steps, notifications and emails) that point at those tasks, and prints the count removed per table.

Run them in this order. `workflow_seed` is safe to run twice (it adds nothing the second time) and refuses to run
if the demo clock is no longer 2026-12-10 12:00. It leaves DS005's 10 Dec plan Pending and does not fire rule R6
for it: run the 07:30 job from the Admin page to see that live. Seeded emails are logged as `Skipped`; no real mail
is sent.

**Rebuilding resets the demo.** Running `build_duckdb` again replaces `data/srtm.duckdb`, so every task, message,
approval and clock move made in the app is lost. Run steps 2 and 3 again afterwards.

## 10. Next step: load into Snowflake

Upload each CSV to the RAW schema, either with `write_pandas` or through Snowsight's Load Data. Table names are the file names in upper case. Timestamps are written as `YYYY-MM-DD HH:MM:SS`, and empty cells mean NULL.
