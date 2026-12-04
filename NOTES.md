# NOTES – what is built

## A1 – CONTRACT.md (Lane A, 2026-12-04)
**Built:** `CONTRACT.md` v1.0 – the 10 APP tables (columns, types, keys, allowed values), the 6 views (V_SCOPE, V_DSR_DAY incl. `target = CEIL(0.66 × planned)`, V_TSE_DAY, V_TEAM_CHECKLIST, V_SALES_MTD, V_VISIT_QUALITY), and every engine/ai function the pages call, with a JSON-style example each (main example: DS005's Pending 10 Dec plan PH000800, approver TS003).
**Checked:** a script compared the contract with the CSVs: every OL/JP/PH code and every referenced CORE column exists; the three new CONFIG keys are not yet in `config_threshold.csv` (A2 adds them).
**How to use:** Lane B copies the Part 3 examples into `core/mock.py`; Lane A builds A2 (db + tables + views) and A3 (engine) to these names.

**Decisions recorded in CONTRACT.md**
- New CONFIG_THRESHOLD keys (A2): `DSR_MIN_COMPLETION_PCT=0.66`, `INVALID_VISITS_ESCALATE=2`, `DEMO_NOW=2026-12-10 12:00`.
- New CORE values: PLAN_HEADER `Rejected`; JOURNEY_PLAN `Removed`, source `Approver add`.
- `check_out(..., demo_minutes=)` because the demo clock does not move.
- Edit = edit + approve; reject = fall back to the original beat plan.
- Skip reasons (from the data): Shop closed, Owner not available, Ran out of time; Office / review work for TSE only.
- chat_contacts = manager, direct reports, own scope (no peers).
- Plan lock applies to new check-ins only; DS005's 7 existing visits on 10 Dec stay visible.
- R4 is notification-only (no EMAIL_LOG row) – accepted exception to "every escalation writes an email".
- `EMAIL_ROUTE_TO` comes from secrets; the placeholder row in `config_threshold.csv` is not used.

**Correction to `docs/LANE_A_VEERU.md` (A2 "Done when"):** V_SCOPE for AS003 returns **4 rows** (AS003, TS003, DS005, DS006) because scope includes the viewer's own code – not "TS003, DS005, DS006 only". (Lane file not edited; it is a shared doc – update it when convenient.)

**Left / open**
- Ashish has not yet acknowledged CONTRACT.md. R1–R6 still await manager confirmation (values are configurable).
- A0 (`loader/build_duckdb.py`, `tests/test_build_duckdb.py`, `data/srtm.duckdb`) were not visible in this working tree when A1 was written; not redone.
- `docs/features_and_data_dictionary.md` and `docs/app_generated_data.md` are not in the repo; APP columns were derived from the brief, decisions and CSV conventions.
- Next: A2 – `core/db.py`, `sql/02_app_tables.sql`, `sql/03_views.sql`, seed ESCALATION_RULE R1–R6 and the 3 CONFIG keys.
