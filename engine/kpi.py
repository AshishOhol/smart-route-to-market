"""Scoped, read-only KPI functions for the role dashboards (CONTRACT 3.11, A8b). No Streamlit imports.

Every function takes the logged-in `viewer_code` first and joins V_SCOPE: a person outside the viewer's team raises
NotAllowed, an unknown code NotFound, a bad argument BadInput. Pages call these functions, never the views.
Score = days at target on COMPLETED days (Option B); the A8 columns that include the day in progress are legacy.
"""
from datetime import datetime

from engine import clock
from engine._util import config_value, fetch, fetch_one, parse_date
from engine.errors import BadInput, NotAllowed, NotFound

ROLE_ORDER = "CASE x.role WHEN 'GT' THEN 0 WHEN 'CH' THEN 1 WHEN 'RSM' THEN 2 WHEN 'ASM' THEN 3 WHEN 'TSE' THEN 4 ELSE 5 END"
SCORE_COLUMNS = ", ".join("x." + c for c in (
    "persona_code", "persona_name", "role", "reports_to", "score_pct", "score_days_met", "score_days", "score_from",
    "score_through", "score_target_pct", "score_on_target", "score_trend_pts", "planned_done", "genuine_done",
    "completion_done_pct", "invalid_visits", "dsr_count", "period_start", "tse_working_days", "tse_market_days"))


# ---------------------------------------------------------------- scope and small helpers
def _person(viewer_code: str, persona_code=None) -> str:
    """The person asked about (default: the viewer); NotFound if unknown, NotAllowed if outside the viewer's team."""
    persona = persona_code or viewer_code
    for code in (viewer_code, persona):
        if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code]) is None:
            raise NotFound(f"Unknown person {code}")
    if fetch_one("SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ?",
                 [viewer_code, persona]) is None:
        raise NotAllowed("That person is not in your team")
    return persona


def _date(value, name: str):
    """'YYYY-MM-DD' (or None) -> text; BadInput for anything else."""
    if value is None:
        return None
    try:
        return parse_date(value).isoformat()
    except ValueError as err:
        raise BadInput(f"{name} must be a date like 2026-12-10") from err


def _minutes(text: str) -> int:
    """'HH:MM' -> minutes since midnight."""
    hour, minute = str(text).split(":")[:2]
    return int(hour) * 60 + int(minute)


def _trend(points) -> str:
    """'up' | 'down' | 'flat' from a change in points (flat inside +/- KPI_TREND_FLAT_PTS); None without a change."""
    if points is None:
        return None
    flat = float(config_value("KPI_TREND_FLAT_PTS", "5"))
    return "flat" if abs(points) <= flat else ("up" if points > 0 else "down")


def _with_trend(row: dict) -> dict:
    row["score_trend"] = _trend(row.get("score_trend_pts"))
    if row.get("role") != "TSE":                      # the market-day count is the TSE's own; nobody else has one
        row["tse_working_days"] = row["tse_market_days"] = None
    return row


# ---------------------------------------------------------------- pace
def expected_genuine(target, at: str) -> float:
    """Genuine visits a DSR is expected to have by `at` ('HH:MM'): target * share of the PACE window gone (0..1)."""
    start, end = _minutes(config_value("PACE_START_TIME", "09:40")), _minutes(config_value("PACE_END_TIME", "15:30"))
    share = min(max((_minutes(at) - start) / (end - start), 0.0), 1.0)
    return float(target) * share


def is_behind_pace(genuine, target, at: str) -> bool:
    """True when genuine visits are below the expected number by more than PACE_TOLERANCE."""
    return float(genuine) < expected_genuine(target, at) * (1 - float(config_value("PACE_TOLERANCE", "0.30")))


def _at(at) -> str:
    """The 'HH:MM' pace time: `at` if given, else the demo clock."""
    if at is None:
        return clock.now_dt().strftime("%H:%M")
    try:
        return datetime.strptime(str(at)[-5:], "%H:%M").strftime("%H:%M")
    except ValueError as err:
        raise BadInput("at must look like 11:30") from err


# ---------------------------------------------------------------- score, by report, daily
def kpi_summary(viewer_code: str, persona_code=None) -> dict:
    """One person's score card (month to date, completed days); see CONTRACT 3.11 for the keys."""
    persona = _person(viewer_code, persona_code)
    row = fetch_one(f"SELECT {SCORE_COLUMNS} FROM APP.V_KPI_SUMMARY x WHERE x.persona_code = ?", [persona])
    return _with_trend(row)


def kpi_by_report(viewer_code: str, persona_code=None) -> list:
    """The direct reports of `persona_code` (default viewer) with their score card each, worst score first."""
    persona = _person(viewer_code, persona_code)
    rows = fetch(f"SELECT {SCORE_COLUMNS} FROM APP.V_KPI_SUMMARY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "WHERE s.viewer_code = ? AND x.reports_to = ? "
                 "ORDER BY CASE WHEN x.score_pct IS NULL THEN 1 ELSE 0 END, x.score_pct, x.persona_code",
                 [viewer_code, persona])
    return [_with_trend(r) for r in rows]


def kpi_people(viewer_code: str, role=None) -> list:
    """Everyone below the viewer (not the viewer) with their score card, optionally one role ('DSR', 'TSE', ...); worst score first."""
    _person(viewer_code)
    if role is not None and role not in ("CH", "RSM", "ASM", "TSE", "DSR"):
        raise BadInput("role must be CH, RSM, ASM, TSE or DSR")
    sql = (f"SELECT {SCORE_COLUMNS} FROM APP.V_KPI_SUMMARY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
           "WHERE s.viewer_code = ? AND x.persona_code <> ?")
    params = [viewer_code, viewer_code]
    if role:
        sql, params = sql + " AND x.role = ?", params + [role]
    sql += " ORDER BY CASE WHEN x.score_pct IS NULL THEN 1 ELSE 0 END, x.score_pct, x.persona_code"
    return [_with_trend(r) for r in fetch(sql, params)]


def kpi_daily(viewer_code: str, persona_code=None, start=None, end=None) -> list:
    """Per date for the person's team (default: this month up to the demo date); is_complete False for the day in progress."""
    persona = _person(viewer_code, persona_code)
    start, end = _date(start, "start"), _date(end, "end")
    today = clock.today()
    start, end = start or today[:8] + "01", end or today
    if start > end:
        raise BadInput("start is after end")
    return fetch("SELECT x.plan_date, x.dsrs_working, x.planned, x.genuine_visits, x.invalid_visits, x.completion_pct, "
                 "x.dsrs_on_target, x.day_status, x.target_met, x.target_visits, x.is_complete "
                 "FROM APP.V_KPI_DAILY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "WHERE s.viewer_code = ? AND x.persona_code = ? AND x.plan_date >= CAST(? AS DATE) "
                 "AND x.plan_date <= CAST(? AS DATE) ORDER BY x.plan_date", [viewer_code, persona, start, end])


# ---------------------------------------------------------------- invalid visits (V_KPI_QUALITY)
QUALITY_COLUMNS = ("persona_code", "persona_name", "role", "visits", "invalid", "invalid_pct", "invalid_geofence",
                   "invalid_mock", "invalid_too_short")


def kpi_quality(viewer_code: str, persona_code=None, role=None) -> list:
    """Invalid visits this month, one row per person in the viewer's team (the viewer included), worst rate first.

    A row covers the DSR visits of that person's own team (a DSR: their own visits). Filter by one person or one role
    (CH, RSM, ASM, TSE, DSR). The split columns add up: invalid = invalid_geofence + invalid_mock + invalid_too_short
    only when no visit has two reasons, so they are shown as counted by V_KPI_QUALITY (a visit can fail on more than one).
    """
    _person(viewer_code)
    if role is not None and role not in ("GT", "CH", "RSM", "ASM", "TSE", "DSR"):
        raise BadInput("role must be GT, CH, RSM, ASM, TSE or DSR")
    sql = (f"SELECT {', '.join('x.' + c for c in QUALITY_COLUMNS)} FROM APP.V_KPI_QUALITY x "
           "JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?")
    params = [viewer_code]
    if persona_code is not None:
        sql, params = sql + " AND x.persona_code = ?", params + [_person(viewer_code, persona_code)]
    if role is not None:
        sql, params = sql + " AND x.role = ?", params + [role]
    sql += " ORDER BY CASE WHEN x.invalid_pct IS NULL THEN 1 ELSE 0 END, x.invalid_pct DESC, x.persona_code"
    return fetch(sql, params)


# ---------------------------------------------------------------- attendance
def attendance_today(viewer_code: str, persona_code=None, only_issues=False) -> list:
    """DSRs and TSEs below `persona_code` (default viewer): today's status, start time, late flag, and month counts.

    only_issues=True keeps people who are absent, on leave or late today.
    """
    persona = _person(viewer_code, persona_code)
    rows = fetch(
        "SELECT x.persona_code, x.persona_name, x.role, x.reports_to, x.status_today AS today_status, "
        "x.day_start_today AS day_start, x.late_today AS is_late_today, x.absent_today, x.leave_today, "
        "x.leave_type_today AS leave_type, x.present_days, x.absent_days, x.leave_days, x.late_days, "
        "x.last_absent_date "
        "FROM APP.V_KPI_ATTENDANCE_MTD x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
        "WHERE s.viewer_code = ? AND s.persona_code <> ? AND x.persona_code IN "
        "(SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?) "
        f"ORDER BY {ROLE_ORDER}, x.persona_code", [viewer_code, persona, persona])
    if only_issues:
        rows = [r for r in rows if r["absent_today"] or r["leave_today"] or r["is_late_today"]]
    return rows


def attendance_days(viewer_code: str, persona_code: str, start=None, end=None) -> list:
    """One person's days (default: this month): status, start time, late flag, leave type."""
    persona = _person(viewer_code, persona_code)
    start, end = _date(start, "start"), _date(end, "end")
    today = clock.today()
    start, end = start or today[:8] + "01", end or today
    if start > end:
        raise BadInput("start is after end")
    return fetch("SELECT x.att_date, x.status, x.day_start, x.day_end, x.late_start, x.leave_type, x.is_today "
                 "FROM APP.V_KPI_ATTENDANCE x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "WHERE s.viewer_code = ? AND x.persona_code = ? AND x.att_date >= CAST(? AS DATE) "
                 "AND x.att_date <= CAST(? AS DATE) ORDER BY x.att_date", [viewer_code, persona, start, end])


# ---------------------------------------------------------------- escalations
def escalation_counts(viewer_code: str) -> list:
    """Per holder in the viewer's team (viewer included): received / open / resolved-while-held / forwarded onward."""
    _person(viewer_code)
    return fetch("SELECT x.persona_code, x.persona_name, x.role, x.reports_to, x.received_total, x.received_open, "
                 "x.received_resolved, x.forwarded_onward, x.oldest_open_hours "
                 "FROM APP.V_KPI_ESCALATION_COUNTS x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 f"WHERE s.viewer_code = ? ORDER BY {ROLE_ORDER}, x.persona_code", [viewer_code])


def escalation_list(viewer_code: str, which="received", status=None, limit=None) -> list:
    """Escalations about people in the viewer's team. which: 'received' (to the viewer), 'held_by_reports' (to a
    direct report) or 'forwarded' (passed on by the viewer). 'Resolved' means the cause was cleared, not who did it."""
    _person(viewer_code)
    where = {"received": "x.to_persona = ?",
             "held_by_reports": "x.to_persona IN (SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE reports_to = ?)",
             "forwarded": "x.from_persona = ? AND x.from_persona <> x.persona_code"}
    if which not in where:
        raise BadInput("which must be received, held_by_reports or forwarded")
    if status not in (None, "Open", "Resolved"):
        raise BadInput("status must be Open or Resolved")
    if limit is not None and (not isinstance(limit, int) or limit < 1):
        raise BadInput("limit must be 1 or more")
    sql = ("SELECT x.escalation_id, x.rule_code, x.escalated_at, x.step, x.reason, x.status, x.resolved_at, "
           "x.persona_code AS subject_persona, x.persona_name AS subject_name, x.from_persona, x.from_name, "
           "x.to_persona, x.to_name, x.age_hours "
           "FROM APP.V_KPI_ESCALATIONS x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
           f"WHERE s.viewer_code = ? AND {where[which]}")
    params = [viewer_code, viewer_code]
    if status:
        sql, params = sql + " AND x.status = ?", params + [status]
    sql += " ORDER BY x.escalated_at DESC, x.escalation_id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return fetch(sql, params)


# ---------------------------------------------------------------- today
def _today_row(row: dict, at: str) -> dict:
    """Add the pace fields: expected_genuine and behind_pace for a DSR's own row."""
    row["as_of"] = clock.now()
    row["expected_genuine"] = row["behind_pace"] = None
    if row["role"] == "DSR" and row["dsrs_working"]:
        row["expected_genuine"] = round(expected_genuine(row["target_today"], at), 1)
        row["behind_pace"] = is_behind_pace(row["genuine_today"], row["target_today"], at)
    return row


def today_progress(viewer_code: str, persona_code=None, at=None) -> dict:
    """Today for one person's team: planned, genuine, target, remaining, TSE own visits vs 10, pace (DSR row)."""
    persona = _person(viewer_code, persona_code)
    row = fetch_one("SELECT x.* FROM APP.V_KPI_TODAY x WHERE x.persona_code = ?", [persona])
    row = _today_row(row, _at(at))
    row["behind_pace_dsrs"] = len(behind_pace(viewer_code, at, persona)) if row["role"] != "DSR" else None
    return row


def today_by_report(viewer_code: str, persona_code=None, at=None) -> list:
    """Today for each direct report of `persona_code` (default viewer)."""
    persona = _person(viewer_code, persona_code)
    rows = fetch("SELECT x.* FROM APP.V_KPI_TODAY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 f"WHERE s.viewer_code = ? AND x.reports_to = ? ORDER BY {ROLE_ORDER}, x.persona_code",
                 [viewer_code, persona])
    when = _at(at)
    return [_today_row(r, when) for r in rows]


def behind_pace(viewer_code: str, at=None, persona_code=None) -> list:
    """DSRs below `persona_code` (default viewer) who are behind the usual pace at `at` ('HH:MM', default: demo clock)."""
    persona = _person(viewer_code, persona_code)
    when = _at(at)
    rows = fetch("SELECT d.persona_code, s.persona_name, d.tse_code, d.planned, d.target, d.genuine_visits, d.first_check_in "
                 "FROM APP.V_DSR_DAY d JOIN APP.V_SCOPE s ON s.persona_code = d.persona_code "
                 "WHERE s.viewer_code = ? AND s.persona_code <> ? AND d.plan_date = ? AND d.is_working_day AND d.planned > 0 "
                 "AND d.persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?) "
                 "ORDER BY d.persona_code", [viewer_code, persona, clock.today(), persona])
    out = []
    for r in rows:
        if is_behind_pace(r["genuine_visits"], r["target"], when):
            out.append({"persona_code": r["persona_code"], "persona_name": r["persona_name"], "tse_code": r["tse_code"],
                        "planned": r["planned"], "target": r["target"], "genuine_visits": r["genuine_visits"],
                        "expected_genuine": round(expected_genuine(r["target"], when), 1),
                        "first_check_in": r["first_check_in"], "as_of": clock.now()})
    return out


# ---------------------------------------------------------------- A10c: leave counts, sales by person, beats
def attendance_counts(viewer_code: str, whole_window=False, persona_codes=None) -> list:
    """Absent / leave / late-start days of the DSRs and TSEs in scope up to the demo date (this month, or the whole window).

    The viewer is left out when somebody else is in scope. `persona_codes` keeps only those people (viewer allowed).
    """
    _person(viewer_code)
    where, params = "s.viewer_code = ? AND x.att_date <= CAST(? AS DATE)", [viewer_code, clock.today()]
    if not whole_window:
        where += " AND x.att_date >= CAST(? AS DATE)"
        params.append(clock.today()[:8] + "01")
    rows = fetch(
        "SELECT x.persona_code, x.persona_name, x.role, CAST(SUM(CASE WHEN x.status = 'Absent' THEN 1 ELSE 0 END) AS INTEGER) AS absent_days, "
        "CAST(SUM(CASE WHEN x.status = 'Leave' THEN 1 ELSE 0 END) AS INTEGER) AS leave_days, "
        "CAST(SUM(CASE WHEN x.late_start THEN 1 ELSE 0 END) AS INTEGER) AS late_days, MIN(x.att_date) AS first_date "
        f"FROM APP.V_KPI_ATTENDANCE x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE {where} "
        f"GROUP BY x.persona_code, x.persona_name, x.role ORDER BY MIN({ROLE_ORDER}), x.persona_code", params)
    if persona_codes is not None:
        return [r for r in rows if r["persona_code"] in set(persona_codes)]
    others = [r for r in rows if r["persona_code"] != viewer_code]
    return others or rows


def sales_by_person(viewer_code: str, who="dsr") -> list:
    """This month's sales per person in scope: who='dsr' (the DSRs), 'reports' (the viewer's direct reports) or 'all'.

    Row of a manager = the team's totals. Values: ordered_value, invoiced_value, target_value, achievement_pct (a fraction), bills.
    """
    _person(viewer_code)
    extra = {"dsr": " AND x.role = 'DSR'", "reports": " AND x.reports_to = ?", "all": ""}[who]
    params = [viewer_code] + ([viewer_code] if who == "reports" else [])
    return fetch(
        "SELECT x.persona_code, x.persona_name, x.role, x.reports_to, x.ordered_value, x.invoiced_value, x.target_value, "
        "x.achievement_pct, x.bills, x.billed_outlets FROM APP.V_KPI_SALES x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
        f"WHERE s.viewer_code = ? AND x.is_current_month{extra} ORDER BY x.invoiced_value DESC, x.persona_code", params)


def area_rows(viewer_code: str) -> list:
    """Beats of the DSRs in scope (V_KPI_AREA): code, name, locality, area, weekday, owner DSR, TSE, planned outlets."""
    _person(viewer_code)
    return fetch(
        "SELECT x.persona_code, x.persona_name, x.tse_code, x.tse_name, x.beat_code, x.beat_name, x.locality, x.area, "
        "x.weekday_iso, x.weekday_name, x.planned_outlets FROM APP.V_KPI_AREA x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
        "WHERE s.viewer_code = ? ORDER BY x.persona_code, x.weekday_iso, x.beat_code", [viewer_code])


# ---------------------------------------------------------------- hierarchy drill-down
LEVEL_NAMES = {"GT": "Head of GT", "CH": "Cluster Head", "RSM": "Regional Sales Manager", "ASM": "Area Sales Manager",
               "TSE": "Territory Sales Executive", "DSR": "DSR"}


def _breadcrumb(viewer_code: str, person_code: str) -> list:
    """People from the viewer down to `person_code` (both included), following reports_to upwards."""
    path, code = [], person_code
    while code is not None:
        row = fetch_one("SELECT persona_code, persona_name, role, reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code])
        path.append({"persona_code": row["persona_code"], "name": row["persona_name"], "role": row["role"],
                     "level": LEVEL_NAMES[row["role"]]})
        if code == viewer_code:
            break
        code = row["reports_to"]
    return path[::-1]


def kpi_children(viewer_code: str, person_code=None) -> list:
    """Direct reports of `person_code` (default the viewer), one level down, worst score first (no score last).

    Each row: persona_code, name, role, level, score_pct (a fraction or None), target_pct (KPI_SCORE_TARGET_PCT from
    CONFIG_THRESHOLD), on_target, has_children, path (breadcrumb viewer -> person_code, each {persona_code, name, role, level}).
    Score = the V_KPI_SUMMARY score_pct, the same number kpi_summary gives; a leaf DSR returns [].
    """
    person = _person(viewer_code, person_code)
    path = _breadcrumb(viewer_code, person)
    rows = kpi_by_report(viewer_code, person)
    counts = {r["reports_to"]: r["n"] for r in fetch(
        "SELECT reports_to, COUNT(*) AS n FROM CORE.HIERARCHY_MASTER WHERE reports_to IS NOT NULL GROUP BY reports_to")}
    return [{"persona_code": r["persona_code"], "name": r["persona_name"], "role": r["role"], "level": LEVEL_NAMES[r["role"]],
             "score_pct": r["score_pct"], "target_pct": r["score_target_pct"], "on_target": r["score_on_target"],
             "has_children": counts.get(r["persona_code"], 0) > 0, "path": path} for r in rows]
