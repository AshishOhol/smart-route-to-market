"""Geotag visits, my-day view, skip and close day (CONTRACT 3.3). No Streamlit imports."""
import math
import random
from datetime import timedelta

from core import db
from engine import checklist, clock
from engine._util import (TS_FMT, config_float, destination, fetch, fetch_one, haversine_m,
                          insert_once, next_id, parse_date, parse_ts)
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound, PlanLocked

OUTCOMES = ("Order", "No order", "Shop closed")
SKIP_REASONS = checklist.SKIP_REASONS[:3]
TSE_ONLY_SKIP = checklist.SKIP_REASONS[3]
WEEKDAYS = ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------------------------------------------------------------- rule check
def validate_visit(distance_m, duration_min, mock_gps, outcome) -> dict:
    """Pure rule check: genuine = within GEOFENCE_M AND >= MIN_VISIT_MIN AND not mock AND outcome recorded."""
    reasons = []
    if distance_m is not None and distance_m > config_float("GEOFENCE_M"):
        reasons.append(f"outside geo-fence ({distance_m:.0f} m)")
    if duration_min is not None and duration_min < config_float("MIN_VISIT_MIN"):
        reasons.append(f"too short ({duration_min:.1f} min)")
    if mock_gps:
        reasons.append("mock location")
    if not outcome:
        reasons.append("outcome not recorded")
    return {"is_genuine": not reasons, "reasons": reasons, "invalid_reason": "; ".join(reasons) or None}


def _miss_reason(distance_m, mock_gps, reasons) -> str:
    """JOURNEY_PLAN.miss_reason in the CSV convention: 'Invalid visit - <main reason>'."""
    if mock_gps:
        return "Invalid visit - mock location"
    if distance_m is not None and distance_m > config_float("GEOFENCE_M"):
        return "Invalid visit - outside geo-fence"
    if any(r.startswith("too short") for r in reasons):
        return "Invalid visit - too short"
    return "Invalid visit - outcome not recorded"


# ---------------------------------------------------------------- lookups
def _person(persona_code: str) -> dict:
    row = fetch_one("SELECT persona_code, role, reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?",
                    [persona_code])
    if row is None:
        raise NotFound(f"Unknown person {persona_code}")
    return row


def _plan_header(persona_code: str, day: str):
    return fetch_one("SELECT plan_header_id, plan_status, needs_approval_from, beat_code "
                     "FROM CORE.PLAN_HEADER WHERE persona_code = ? AND plan_date = ?", [persona_code, day])


def _progress(persona_code: str, role: str, day: str):
    """Progress block of my_day / check_out: DSR target (66%) or TSE market day; leaders None."""
    if role == "DSR":
        r = fetch_one("SELECT planned, genuine_visits, completion_pct, target_pct, target, target_met, "
                      "is_working_day FROM APP.V_DSR_DAY WHERE persona_code = ? AND plan_date = ?",
                      [persona_code, day])
        if r is None:
            return None
        pct = None if r["completion_pct"] is None else round(r["completion_pct"], 2)
        return {"planned": r["planned"], "genuine": r["genuine_visits"], "completion_pct": pct,
                "target_pct": r["target_pct"], "target": r["target"], "target_met": r["target_met"],
                "is_working_day": bool(r["is_working_day"])}
    if role == "TSE":
        r = fetch_one("SELECT planned, genuine_visits, min_visits, market_day, is_working_day "
                      "FROM APP.V_TSE_DAY WHERE persona_code = ? AND plan_date = ?", [persona_code, day])
        if r is None:
            return None
        return {"planned": r["planned"], "genuine": r["genuine_visits"], "min_visits": r["min_visits"],
                "market_day": r["market_day"], "is_working_day": bool(r["is_working_day"])}
    return None


# ---------------------------------------------------------------- day state
def day_closed(persona_code, date=None) -> bool:
    """True once close_day has set ATTENDANCE_LOG.day_end for that person and day (default today)."""
    row = fetch_one("SELECT day_end FROM CORE.ATTENDANCE_LOG WHERE persona_code = ? AND att_date = ?",
                    [persona_code, date or clock.today()])
    return bool(row and row["day_end"])


def _attendance(persona_code, day):
    """{status, day_start, day_end, hours_worked} from ATTENDANCE_LOG for that day, or None (no row)."""
    return fetch_one("SELECT status, day_start, day_end, hours_worked FROM CORE.ATTENDANCE_LOG "
                     "WHERE persona_code = ? AND att_date = ?", [persona_code, day])


def open_visit(persona_code, date=None):
    """{visit_id, visit_date, outlet_code, distance_m} of the person's visit with check_out NULL, else None.

    date=None: the latest open visit on or before today, so one left open overnight is still found (A3f).
    date given: only that day's open visit.
    """
    cond, param = ("visit_date = ?", date) if date else ("visit_date <= ?", clock.today())
    return fetch_one("SELECT visit_id, visit_date, outlet_code, distance_m FROM CORE.VISIT_LOG WHERE persona_code = ? "
                     f"AND check_out IS NULL AND {cond} ORDER BY visit_date DESC, check_in DESC, visit_id DESC LIMIT 1",
                     [persona_code, param])


def no_order_reasons(role="DSR") -> list:
    """The 'No order' reasons recorded in the data for that role (DSR or TSE), sorted; other roles get none."""
    rows = fetch("SELECT DISTINCT no_order_reason AS r FROM CORE.VISIT_LOG WHERE role = ? "
                 "AND no_order_reason IS NOT NULL ORDER BY no_order_reason", [role])
    return [r["r"] for r in rows]


def open_visit_id(persona_code, date=None):
    """visit_id of the person's open (not checked out) visit, else None; date=None also finds an earlier day's."""
    row = open_visit(persona_code, date)
    return row["visit_id"] if row else None


# ---------------------------------------------------------------- my day
def my_day(persona_code, date=None, viewer_code=None) -> dict:
    """Checklist and progress for one person and day; viewer_code (drill-down) must have them in scope."""
    person = _person(persona_code)
    if viewer_code and viewer_code != persona_code:
        ok = fetch_one("SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ?",
                       [viewer_code, persona_code])
        if ok is None:
            raise NotAllowed("This person is outside your team")
    day = date or clock.today()
    items = fetch("SELECT c.checklist_id, c.item_type, c.ref_id, c.outlet_code, o.outlet_class, c.title, c.plan_seq, "
                  "c.is_carry_over, c.due_at, c.status, c.status_note FROM APP.DAILY_CHECKLIST c "
                  "LEFT JOIN CORE.OUTLET_MASTER o ON o.outlet_code = c.outlet_code "
                  "WHERE c.persona_code = ? AND c.checklist_date = ? "
                  "ORDER BY CASE c.item_type WHEN 'Visit' THEN 0 WHEN 'Approval' THEN 1 ELSE 2 END, "
                  "CASE WHEN c.is_carry_over THEN 0 ELSE 1 END, c.plan_seq, c.checklist_id", [persona_code, day])
    header = _plan_header(persona_code, day)
    ov = open_visit(persona_code) if day == clock.today() else open_visit(persona_code, day)
    plan = None
    if header:
        locked = header["plan_status"] == "Pending"
        plan = {"plan_header_id": header["plan_header_id"], "status": header["plan_status"],
                "approver": header["needs_approval_from"], "locked": locked,
                "lock_message": "Waiting for TSE approval" if locked else None}
    return {"persona_code": persona_code, "date": day, "role": person["role"], "plan": plan,
            "progress": _progress(persona_code, person["role"], day), "items": items,
            "built": bool(items), "open_visit_id": ov["visit_id"] if ov else None,
            "open_visit_date": ov["visit_date"] if ov else None,
            "day_closed": day_closed(persona_code, day), "attendance": _attendance(persona_code, day)}


# ---------------------------------------------------------------- check in
def _position(outlet: dict, mode, lat, lon):
    """GPS fix: explicit lat/lon wins; at_outlet = 20-40 m off; away_300m = exactly 300 m off."""
    if lat is not None and lon is not None:
        return lat, lon
    if mode == "at_outlet":
        dist = random.uniform(20, 40)
    elif mode == "away_300m":
        dist = 300.0
    else:
        raise BadInput("mode must be 'at_outlet' or 'away_300m'")
    return destination(outlet["latitude"], outlet["longitude"], dist, random.uniform(0, 2 * math.pi))


def check_in(persona_code, outlet_code, mode="at_outlet", lat=None, lon=None, mock_gps=False) -> dict:
    """Insert a VISIT_LOG row for today's planned outlet; flag at once if outside the geo-fence or mock GPS."""
    person = _person(persona_code)
    if person["role"] not in ("DSR", "TSE"):
        raise NotAllowed("Only DSR and TSE check in at outlets")
    day = clock.today()
    header = _plan_header(persona_code, day)
    if header is None:
        raise NotFound("No plan for today")
    if header["plan_status"] == "Pending":
        raise PlanLocked("Waiting for TSE approval")
    if open_visit(persona_code):
        raise InvalidState("Already checked in - check out first")
    row = fetch_one("SELECT plan_id, visit_status FROM CORE.JOURNEY_PLAN WHERE persona_code = ? "
                    "AND plan_date = ? AND outlet_code = ? AND visit_status <> 'Removed'",
                    [persona_code, day, outlet_code])
    if row is None:
        raise NotFound(f"{outlet_code} is not in today's plan")
    if row["visit_status"] != "Open":
        raise InvalidState(f"{outlet_code} is already {row['visit_status']}")
    outlet = fetch_one("SELECT latitude, longitude FROM CORE.OUTLET_MASTER WHERE outlet_code = ?", [outlet_code])
    glat, glon = _position(outlet, mode, lat, lon)
    dist = round(haversine_m(outlet["latitude"], outlet["longitude"], glat, glon), 1)
    return _record_check_in(persona_code, person["role"], header, row["plan_id"], outlet_code,
                            glat, glon, dist, bool(mock_gps), day)


def _record_check_in(persona_code, role, header, plan_id, outlet_code, glat, glon, dist, mock, day):
    """Write the VISIT_LOG row and flag the checklist item when already invalid."""
    visit_id = next_id("VS", "CORE.VISIT_LOG", "visit_id", 7)
    when = clock.now()
    insert_once("CORE.VISIT_LOG", {
        "visit_id": visit_id, "visit_date": day, "persona_code": persona_code, "role": role,
        "outlet_code": outlet_code, "beat_code": header["beat_code"], "plan_id": plan_id,
        "check_in": when, "check_out": None, "duration_min": None, "gps_lat": round(glat, 6),
        "gps_lon": round(glon, 6), "distance_m": dist, "mock_location": mock, "outcome": None,
        "no_order_reason": None, "is_genuine": None, "invalid_reason": None, "joint_with": None},
        ["visit_id"])
    within = dist <= config_float("GEOFENCE_M")
    reasons = validate_visit(dist, None, mock, "x")["reasons"]
    status, reason = ("Flagged", "; ".join(reasons)) if reasons else ("Open", None)
    if status == "Flagged":
        checklist.tick(persona_code, "Visit", plan_id, "Flagged", reason, day)
    return {"visit_id": visit_id, "outlet_code": outlet_code, "check_in": when, "distance_m": dist,
            "within_geofence": within, "status": status, "reason": reason}


# ---------------------------------------------------------------- check out
def _assert_can_close(visit: dict, caller_code) -> None:
    """Only the visit's owner, or the owner's TSE (reports_to) for a DSR visit, may check it out."""
    if not caller_code:
        raise BadInput("caller_code is required")
    if caller_code == visit["persona_code"]:
        return
    boss = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [visit["persona_code"]])
    if visit["role"] == "DSR" and boss and boss["reports_to"] == caller_code:
        return
    raise NotAllowed("This visit is not yours")


def check_out(visit_id, outcome, no_order_reason=None, demo_minutes=None, *, caller_code) -> dict:
    """Close a visit: duration, validation, then VISIT_LOG + JOURNEY_PLAN + checklist (Done or Flagged).

    caller_code (required) must be the visit's owner or the owner's TSE, else NotAllowed. After close_day -> InvalidState.
    """
    visit = fetch_one("SELECT * FROM CORE.VISIT_LOG WHERE visit_id = ?", [visit_id])
    if visit is None:
        raise NotFound(f"Unknown visit {visit_id}")
    _assert_can_close(visit, caller_code)
    if day_closed(visit["persona_code"], visit["visit_date"]):
        raise InvalidState("The day is closed")
    if visit["check_out"] is not None:
        raise InvalidState("Visit is already checked out")
    if outcome not in OUTCOMES:
        raise BadInput(f"outcome must be one of {', '.join(OUTCOMES)}")
    if outcome == "No order" and not no_order_reason:
        raise BadInput("No order needs a reason")
    if demo_minutes is not None and demo_minutes < 0:
        raise BadInput("demo_minutes cannot be negative")
    check_in_at = parse_ts(visit["check_in"])
    out_at = check_in_at + timedelta(minutes=demo_minutes) if demo_minutes is not None \
        else max(clock.now_dt(), check_in_at)
    duration = round((out_at - check_in_at).total_seconds() / 60, 1)
    result = validate_visit(visit["distance_m"], duration, visit["mock_location"], outcome)
    _store_check_out(visit, outcome, no_order_reason, out_at, duration, result)
    if outcome == "Shop closed" and visit["role"] == "DSR":
        _maybe_suggest_move(visit)
    status = "Done" if result["is_genuine"] else "Flagged"
    checklist.tick(visit["persona_code"], "Visit", visit["plan_id"], status, result["invalid_reason"],
                   visit["visit_date"])
    progress = _progress(visit["persona_code"], visit["role"], visit["visit_date"])
    keep = ("planned", "genuine", "completion_pct", "target", "target_met") if visit["role"] == "DSR" \
        else ("planned", "genuine", "min_visits", "market_day")
    return {"visit_id": visit_id, "duration_min": duration, "is_genuine": result["is_genuine"],
            "invalid_reason": result["invalid_reason"], "status": status,
            "progress": {k: progress[k] for k in keep} if progress else None}


def _store_check_out(visit, outcome, reason, out_at, duration, result, miss=None):
    """UPDATE VISIT_LOG and the JOURNEY_PLAN row (Visited, or Missed with the CSV-style reason or `miss`)."""
    db.execute("UPDATE CORE.VISIT_LOG SET check_out = ?, duration_min = ?, outcome = ?, no_order_reason = ?, "
               "is_genuine = ?, invalid_reason = ? WHERE visit_id = ?",
               [out_at.strftime(TS_FMT), duration, outcome, reason if outcome == "No order" else None,
                result["is_genuine"], result["invalid_reason"], visit["visit_id"]])
    if result["is_genuine"]:
        db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Visited', miss_reason = NULL, visit_id = ? "
                   "WHERE plan_id = ?", [visit["visit_id"], visit["plan_id"]])
    else:
        miss = miss or _miss_reason(visit["distance_m"], visit["mock_location"], result["reasons"])
        db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Missed', miss_reason = ?, visit_id = ? "
                   "WHERE plan_id = ?", [miss, visit["visit_id"], visit["plan_id"]])


def _maybe_suggest_move(visit):
    """Second 'Shop closed' on the same weekday -> MOVE_DAY_SUGGESTION to the nearest other beat of the DSR."""
    n = fetch_one("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG v JOIN CORE.CALENDAR c ON c.cal_date = v.visit_date "
                  "WHERE v.outlet_code = ? AND v.role = 'DSR' AND v.outcome = 'Shop closed' "
                  "AND c.iso_weekday = (SELECT iso_weekday FROM CORE.CALENDAR WHERE cal_date = ?)",
                  [visit["outlet_code"], visit["visit_date"]])["n"]
    if n != 2:
        return
    o = fetch_one("SELECT latitude, longitude, beat_code, dsr_code FROM CORE.OUTLET_MASTER WHERE outlet_code = ?",
                  [visit["outlet_code"]])
    beats = fetch("SELECT beat_code, weekday_iso, centre_lat, centre_lon FROM CORE.BEAT_MASTER WHERE dsr_code = ?",
                  [o["dsr_code"]])
    own = next(b for b in beats if b["beat_code"] == o["beat_code"])
    best = min((b for b in beats if b["beat_code"] != own["beat_code"]),
               key=lambda b: haversine_m(o["latitude"], o["longitude"], b["centre_lat"], b["centre_lon"]))
    day = parse_date(visit["visit_date"]).isoweekday()
    reason = f"Shop closed on {WEEKDAYS[day]} twice"
    insert_once("CORE.MOVE_DAY_SUGGESTION", {
        "suggestion_id": next_id("SG", "CORE.MOVE_DAY_SUGGESTION", "suggestion_id", 5),
        "created_at": clock.now(), "outlet_code": visit["outlet_code"], "dsr_code": o["dsr_code"],
        "current_beat": own["beat_code"], "current_day": WEEKDAYS[int(own["weekday_iso"])],
        "suggested_beat": best["beat_code"], "suggested_day": WEEKDAYS[int(best["weekday_iso"])],
        "reason": reason, "status": "Open"}, ["outlet_code", "dsr_code", "reason"])


# ---------------------------------------------------------------- skip / close
def skip_outlet(persona_code, plan_id, reason) -> dict:
    """Checklist item -> Skipped; JOURNEY_PLAN row -> Missed with the reason. PlanLocked while today's plan is Pending."""
    person = _person(persona_code)
    header = _plan_header(persona_code, clock.today())
    if header and header["plan_status"] == "Pending":
        raise PlanLocked("Waiting for TSE approval")
    allowed = SKIP_REASONS + ((TSE_ONLY_SKIP,) if person["role"] == "TSE" else ())
    if reason not in allowed:
        raise BadInput(f"reason must be one of {', '.join(allowed)}")
    row = fetch_one("SELECT outlet_code, visit_status, plan_date FROM CORE.JOURNEY_PLAN "
                    "WHERE plan_id = ? AND persona_code = ?", [plan_id, persona_code])
    if row is None:
        raise NotFound(f"{plan_id} is not in your plan")
    if row["visit_status"] != "Open":
        raise InvalidState(f"Outlet is already {row['visit_status']}")
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Missed', miss_reason = ? WHERE plan_id = ?",
               [reason, plan_id])
    cid = checklist.tick(persona_code, "Visit", plan_id, "Skipped", reason, row["plan_date"])
    return {"checklist_id": cid, "outlet_code": row["outlet_code"], "status": "Skipped", "status_note": reason}


def force_close_open_visits(persona_code) -> list:
    """19:00: close each open visit (today or earlier) as 'outcome not recorded'; returns the visit ids closed."""
    rows = fetch("SELECT * FROM CORE.VISIT_LOG WHERE persona_code = ? AND check_out IS NULL AND visit_date <= ? "
                 "ORDER BY visit_id", [persona_code, clock.today()])
    for v in rows:
        in_at = parse_ts(v["check_in"])
        out_at = max(clock.now_dt(), in_at)
        duration = round((out_at - in_at).total_seconds() / 60, 1)
        result = validate_visit(v["distance_m"], duration, v["mock_location"], None)
        _store_check_out(v, None, None, out_at, duration, result, "Invalid visit - outcome not recorded")
        checklist.tick(persona_code, "Visit", v["plan_id"], "Flagged", result["invalid_reason"], v["visit_date"])
    return [v["visit_id"] for v in rows]


def close_day(persona_code) -> dict:
    """Open items -> Missed (checklist and plan rows); fill ATTENDANCE_LOG day_end / hours_worked (row created if missing).

    InvalidState while a visit is still open (check out first); the 19:00 job force-closes those instead.
    """
    person = _person(persona_code)
    day, stamp = clock.today(), clock.now()
    if open_visit_id(persona_code):
        raise InvalidState("Check out of your open visit first")
    open_items = fetch_one("SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE persona_code = ? "
                           "AND checklist_date = ? AND status = 'Open'", [persona_code, day])["n"]
    open_rows = fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = ? "
                          "AND plan_date = ? AND visit_status IN ('Open', 'Awaiting approval')", [persona_code, day])["n"]
    db.execute("UPDATE APP.DAILY_CHECKLIST SET status = 'Missed', updated_at = ? WHERE persona_code = ? "
               "AND checklist_date = ? AND status = 'Open'", [stamp, persona_code, day])
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Missed', miss_reason = 'Not visited' "
               "WHERE persona_code = ? AND plan_date = ? AND visit_status IN ('Open', 'Awaiting approval')",
               [persona_code, day])
    _close_attendance(persona_code, person["role"], day, parse_ts(stamp))
    prog = _progress(persona_code, person["role"], day) or {}
    return {"date": day, "marked_missed": open_items or open_rows, "planned": prog.get("planned"),
            "genuine": prog.get("genuine"), "completion_pct": prog.get("completion_pct"),
            "target_met": prog.get("target_met")}


def _hours(start, end):
    """Hours between a day_start text and the end datetime (2 decimals), None when there is no start."""
    return None if start is None else round(max((end - parse_ts(start)).total_seconds(), 0) / 3600, 2)


def _close_attendance(persona_code, role, day, end):
    """Set day_end / hours_worked once; with no ATTENDANCE_LOG row for the day, create a Present one (A3f)."""
    row = _attendance(persona_code, day)
    if row is None:
        first = fetch_one("SELECT MIN(check_in) AS t FROM CORE.VISIT_LOG WHERE persona_code = ? AND visit_date = ?",
                          [persona_code, day])["t"]
        insert_once("CORE.ATTENDANCE_LOG", {
            "attendance_id": next_id("AT", "CORE.ATTENDANCE_LOG", "attendance_id", 6), "persona_code": persona_code,
            "role": role, "att_date": day, "status": "Present", "day_start": first,
            "day_end": end.strftime(TS_FMT), "start_lat": None, "start_lon": None,
            "hours_worked": _hours(first, end)}, ["persona_code", "att_date"])
        return
    if row["day_end"] is not None or row["day_start"] is None:
        return
    db.execute("UPDATE CORE.ATTENDANCE_LOG SET day_end = ?, hours_worked = ? WHERE persona_code = ? "
               "AND att_date = ? AND day_end IS NULL", [end.strftime(TS_FMT), _hours(row["day_start"], end), persona_code, day])
