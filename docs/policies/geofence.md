# Geo-fence and visit time (genuine visit)

## What counts as a genuine visit
A visit is genuine only when all four conditions are true:
- The distance from the outlet is at most 100 m (the geo-fence).
- The visit lasts at least 3 minutes.
- Mock GPS was not used.
- An outcome is recorded.

## Notes
- The minimum visit time stays at 3 minutes. 5 minutes was discussed and rejected.
- A visit that fails any one condition is not genuine.
- The values (100 m and 3 minutes) are stored in CONFIG_THRESHOLD, not hard-coded.

## Checking in from far away
A check-in more than 100 m from the outlet (for example 300 m away) is flagged "outside geo-fence" and is not a genuine visit.
The check-in is still recorded, but it does not count toward the day's target. How close you must be: within 100 m of the outlet.
