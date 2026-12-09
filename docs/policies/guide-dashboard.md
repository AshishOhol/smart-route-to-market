# App guide: Dashboard and its labels
Written from: pages/8_Dashboard.py, core/charts.py, engine/kpi.py

## What it shows
Everyone has a Dashboard. It has Today so far and This month. The cards change by role: a DSR sees Today's target, Pending outlets, Plan, open tasks and Checklist; a TSE adds My market day today; leaders see team cards such as DSRs at target so far, Behind the usual pace, Absent or on leave today, Plans waiting and Open escalations with me.

## What the labels mean
Score: the share of completed working days on which the 66% daily target was met; today is never counted. The colour band reads At target, 50% to target or Below 50%. Genuine of planned visits is completion: genuine visits divided by planned outlets on completed days. Invalid visits: visits that failed the geo-fence, the 3-minute rule or used mock GPS. Behind the usual pace: a DSR whose genuine visits so far today are more than 30% below what is expected by this time of day, counted from 09:40 to 15:30. Leave and absent days are not counted in the score.
