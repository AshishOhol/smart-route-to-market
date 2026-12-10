# Data quality report

Checks live in `tests/test_data_quality.py`. They open `data/srtm.duckdb` read-only and change nothing. Run: `pytest tests/test_data_quality.py -q`.

**Result on the current database: 118 checks, all pass.**

## What is checked
| Group | Checks |
|---|---|
| Row counts | fixed tables (23 people, 23 logins, 4 distributors, 40 beats, 1,000 outlets, 1,400 census rows, 30 SKUs, 122 calendar days); org shape 1 GT / 2 CH / 4 RSM / 4 ASM / 4 TSE / 8 DSR; the transaction tables are not empty |
| Nulls | key columns of 13 tables have no NULLs |
| Uniqueness | the primary key of 13 tables has no duplicates |
| Links | 41 foreign keys: every non-null child value exists in its parent (people, beats, outlets, distributors, SKUs, plans, visits, calendar) |
| Ranges | visit duration / distance / GPS inside Bangalore, quantities and values not negative, hours worked 0-24, weekday 1-5, plan sizes; scores and percentages in the KPI views between 0 and 1 (completion up to 1.5) |
| Dates | visits, plans, orders, invoices, attendance and carry-drops fall inside 1 Sep - 10 Dec 2026; the calendar covers the window |
| Rules | no genuine visit has mock GPS or a distance above `GEOFENCE_M`; every non-genuine visit has an invalid reason; no check-out before check-in |

## Findings
1. **One open visit, `is_genuine` is NULL (informational, not an error).** `VS0014072`: DS001, 10 Dec 2026 12:00, 300 m from the outlet, no check-out, no outcome. It is the "Check in 300 m away" demo visit still open at the demo clock. The test allows NULL only for one visit that is open at the demo date.
2. **The calendar runs to 31 Dec 2026**, past the 10 Dec data window. By design (the month is complete). The test checks that the calendar covers the window instead of sitting inside it.

No other issue found. Nothing was changed in the data.

## Notes
- A first draft of the visit-rule check read a config key that does not exist (`GEOFENCE_RADIUS_M`) and so passed without testing anything; the real key is `GEOFENCE_M`, and a test now asserts the key exists.
- The checks read the real database file, so they report the state of this copy of `srtm.duckdb`. If the file is rebuilt, re-run them.
