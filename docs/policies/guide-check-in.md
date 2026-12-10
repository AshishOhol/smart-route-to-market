# App guide: check-in and the geo-fence
Written from: pages/1_My_Day.py, engine/visits.py, docs/policies/geofence.md

## How to check in
On My Day, each planned outlet has two demo buttons. Check in at outlet records a visit at the outlet. Check in 300 m away records a visit from 300 m away, to show what a bad check-in looks like. After checking in, choose the Outcome and press Check out. A genuine visit shows "Valid visit".

## What makes a visit genuine
A visit is genuine only when the distance from the outlet is at most 100 m, the visit lasts at least 3 minutes, no mock GPS was used, and an outcome is recorded. A visit that fails any one of these is an invalid visit: it is recorded but does not count toward the day's target. A check-in from 300 m away is flagged as outside the geo-fence.

## When you cannot check in
The buttons are disabled when the plan is Pending approval, when the day is closed, or when you already have an open visit: check out first.

## If you forget to check out
A visit stays open until you press Check out, even overnight. While it is open you cannot check in at another outlet or close the day: the app says "Check out of your open visit first". If it is still open when the 19:00 job runs, the job closes it as an invalid visit (outcome not recorded): it does not count toward the target, the outlet is Missed and its checklist item is Flagged.
