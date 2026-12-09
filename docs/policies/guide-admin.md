# App guide: Admin page
Written from: pages/7_Admin.py, engine/jobs.py, engine/clock.py

## What the Admin page does
Only the Head of GT has the Admin page. The app has no background timers, so the Admin page runs the daily jobs. It shows the Demo time now and these buttons: Run 07:30 job (builds the day's checklists and checks plan approval), Run 11:00 job (checks who has not checked in) and Run 19:00 job (marks open items Missed and re-plans missed outlets into the next day). Advance to next day moves the demo clock to the next day. Running a job twice does not create duplicates.

## Data source
The Data source section shows the current DB_MODE (duckdb or snowflake), has a Test Snowflake connection button, and lists the steps to switch to Snowflake.
