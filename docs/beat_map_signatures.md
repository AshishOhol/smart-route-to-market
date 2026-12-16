# Beat map data: signature

Written for: Ashish (Lane B), who builds the beat map screen; and the manager who confirms the open items at the end.

The same text is appended as section 3.16 at the end of `CONTRACT.md`. Implemented in `engine/beat_map.py`; tests in `tests/test_beat_map.py`; a real return value is in `docs/samples/beat_map_DS001.json` (produced by the function on the CSV-built test database, not a stand-in).

```python
beat_map(viewer_code: str, person_code: str | None = None) -> dict    # engine/beat_map.py
```

**What it returns.** The plan lines of the demo date (`clock.today()`, 2026-12-10 in the demo) grouped into beats, each outlet with `latitude`, `longitude` and a status. There is no `as_of` parameter and no other day. Read-only: it writes nothing.

**Who may ask for whom.** `person_code` (default the viewer) must be the viewer or below the viewer in `APP.V_SCOPE`, checked through `kpi._person`; every plan line is also joined to `V_SCOPE` for the viewer. Errors: `BadInput` (viewer code missing or blank), `NotFound` (unknown person), `NotAllowed` (person not in the viewer's team).

**Whose beats.**
- A DSR or a TSE as `person_code`: their own plan lines only (a TSE does not get the DSRs below).
- A manager (ASM, RSM, CH, GT): the beats of every DSR and TSE below them. Each beat appears once. A TSE's joint lines on a beat that a DSR in the result also plans are left out (the DSR's list is the beat; on 10 Dec every TSE beat is one of its DSR's). A TSE beat that no DSR in the result plans is listed under the TSE.
- Lines with `visit_status = 'Removed'` are left out. A person with no plan today gets `beats: []` and all counts 0.
- Carry-overs are listed under the plan's beat, with `source = "Carry-over"` and `carry_from_beat`.

**Status** (from the plan line, the way `engine/visits.py` writes it): `visited` = `Visited`; `invalid` = `Missed` with a `miss_reason` that starts with `Invalid visit`; `missed` = any other `Missed`; `pending` = `Open` or `Awaiting approval`. Any other `visit_status` raises `InvalidState`.

**Return value**
```json
{"role": "DSR", "persona_code": "DS001", "persona_name": "...", "as_of": "2026-12-10",
 "counts": {"visited": 0, "missed": 0, "invalid": 0, "pending": 0, "outlets": 0, "without_location": 0},
 "beats": [{"beat_code": "BT004", "beat_name": "...", "locality": "...", "area": "...", "centre_lat": 13.03, "centre_lon": 77.58,
            "owner_code": "DS001", "owner_name": "...", "owner_role": "DSR",
            "counts": {"visited": 0, "missed": 0, "invalid": 0, "pending": 0, "outlets": 0, "without_location": 0},
            "outlets": [{"outlet_code": "OL000076", "outlet_name": "...", "outlet_class": "B", "latitude": 13.03, "longitude": 77.58,
                         "status": "visited", "miss_reason": null, "source": "Beat", "carry_from_beat": null,
                         "plan_seq": 1, "permanently_closed": false}]}]}
```
- `visited + missed + invalid + pending = outlets`, per beat and in total; the top-level counts are the sums of the beats.
- Order: beats by `owner_code`, then `beat_code`; outlets by `plan_seq`, then `outlet_code`.
- Coordinates come from `OUTLET_MASTER.latitude` and `longitude`. If an outlet has none they stay `null` and the outlet is counted in `without_location`; nothing is invented. In the data all 1,000 outlets have coordinates.
- `permanently_closed` is returned as a flag, the outlet is not hidden.
- `owner_role` is an addition to the keys asked for.

**Cost.** About 5 small reads for scope and the person, and one read of the plan lines joined to `HIERARCHY_MASTER`, `OUTLET_MASTER` and `BEAT_MASTER`. For the Head of GT on 10 Dec: 8 beats and 215 outlets (the 8 DSRs' lines), not 1,000 outlets, because only the people working that day have plan lines.

**Open items (not confirmed by the manager)**
1. `pending` for `Open` and `Awaiting approval` was decided by Ashish. After the 19:00 close the job turns them into `Missed` (`Not visited`), so the map changes after the job.
2. Visits with no plan line (264 in the data) are not on the map.
3. On 10 Dec no outlet is `invalid` for DS001; `invalid` is covered in the tests by the engine rule and by `V_VISIT_QUALITY`.
