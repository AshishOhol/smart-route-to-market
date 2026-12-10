"""Certified metrics layer (OFF by default; flag METRICS_LAYER).

The model does not write SQL here. It picks a metric from the catalogue below and returns JSON
    {"metric": "missed_outlets", "group_by": ["person"], "filters": {"persona_code": ["DS008"]}, "window": "this_month"}
and this module builds the SQL from the catalogue (fixed text, values bound as parameters), wraps it in V_SCOPE with
ai.ask.scope_sql (the same shadow-view scoping as the free path), runs it, and RECONCILES the numbers against an
independent query on the raw CORE tables. Only then is the answer tier "certified". When no metric fits, the plan is
None and the caller keeps today's free-SQL path ("model" tier).

Every metric entry holds: definition, formula, grain, allowed group-bys, allowed filters, window kind, and its
reconciliation (a function that recomputes the parts from CORE.*, not from the views).
Demo clock only (engine.clock), never the real date.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from core import db
from engine import clock
from engine._util import fetch
from engine.errors import AIError

log = logging.getLogger("ai.metrics")
FLAG = "METRICS_LAYER"
ROW_LIMIT = 200
TIER_CERTIFIED, TIER_MODEL = "certified", "model"
CODE = re.compile(r"^[A-Z]{2}\d{3}$")
ROLES = ("GT", "CH", "RSM", "ASM", "TSE", "DSR")
PRESETS = ("today", "yesterday", "this_week", "last_week", "this_month", "last_month", "last_7_days")
OPEN_TASK = ("Open", "Escalated", "Snoozed")


class MetricRejected(Exception):
    """The model's JSON is not a valid use of the catalogue; the message says why."""


def enabled() -> bool:
    """True when the metrics layer is switched on (secret or environment variable METRICS_LAYER = on). Default off."""
    return str(db.get_secret(FLAG, "off") or "off").strip().lower() in ("on", "1", "true", "yes")


# ---------------------------------------------------------------- the catalogue
@dataclass(frozen=True)
class Metric:
    """One certified metric (see the module docstring)."""
    name: str
    label: str
    definition: str
    formula: str
    grain: str
    source: str                       # the view read (alias x); DSR-grain views only, so leader roll-ups are never summed
    cols: tuple                       # ((alias, sql), ...): the first is the value, the rest are its parts
    window: str = "day"               # day | month | now
    date_col: str = ""
    where: tuple = ()                 # fixed predicates (alias x)
    complete: bool = False            # completed working days only (join V_KPI_DAILY.is_complete)
    dims: tuple = ("person",)
    filters: tuple = ("persona_code",)
    aggregate: bool = True            # False: one row per person, no SUM (the score)
    person_col: str = "x.persona_code"
    recon: str = ""                   # key in RECONCILERS
    ratio: tuple = ()                 # (numerator part, denominator part, scale): value = scale * num / den
    unit: str = "count"
    notes: str = ""


DSR_DAY = dict(source="V_DSR_DAY", date_col="plan_date", dims=("person", "date", "tse_code", "asm_code", "area"),
               filters=("persona_code", "tse_code", "asm_code"))
VISITS = dict(source="V_VISIT_QUALITY", date_col="visit_date", dims=("person", "date", "role"), filters=("persona_code", "role"))
ATTEND = dict(source="V_KPI_ATTENDANCE", date_col="att_date", dims=("person", "date", "role"), filters=("persona_code", "role"))
SALES = dict(source="V_SALES_MTD", date_col="month_start", window="month", dims=("person", "month"), filters=("persona_code",))

CATALOGUE = {m.name: m for m in (
    Metric("score", "Score (days at target, completed days, month to date)",
           "The share of completed working days on which a DSR met the daily target (genuine visits >= DSR_MIN_COMPLETION_PCT of planned); "
           "a leader's score is the average of the scores of the people directly under them.",
           "DSR: days_met / days_done, completed working days with a plan, 1st of the month to the last completed day. Leader: mean of direct reports.",
           "person, month to date", "V_KPI_SUMMARY",
           (("score_pct", "ROUND(100.0 * x.score_pct, 1)"), ("score_days_met", "x.score_days_met"), ("score_days", "x.score_days")),
           window="now", where=("x.score_pct IS NOT NULL",), aggregate=False, filters=("persona_code", "role"), recon="score", unit="percent",
           notes="No group_by = the asker's own score. group_by person = everyone in the team."),
    Metric("completion_pct", "Visit completion",
           "Genuine visits divided by planned outlets, on completed working days.",
           "100 * SUM(genuine_visits) / SUM(planned) over V_DSR_DAY rows with is_working_day and a completed day.",
           "DSR-day", complete=True, where=("x.is_working_day = TRUE",), recon="dsr_days", unit="percent",
           cols=(("completion_pct", "ROUND(100.0 * SUM(x.genuine_visits) / NULLIF(SUM(x.planned), 0), 1)"),
                 ("planned", "SUM(x.planned)"), ("genuine", "SUM(x.genuine_visits)")),
           ratio=("genuine", "planned", 100.0), **DSR_DAY),
    Metric("missed_outlets", "Missed outlets",
           "Planned outlets without a genuine visit, on completed working days (leave, absent and today in progress are excluded).",
           "SUM(planned - genuine_visits) over V_DSR_DAY rows with is_working_day and a completed day.",
           "DSR-day", complete=True, where=("x.is_working_day = TRUE",), recon="dsr_days",
           cols=(("missed_outlets", "SUM(x.planned - x.genuine_visits)"), ("planned", "SUM(x.planned)"), ("genuine", "SUM(x.genuine_visits)")),
           **DSR_DAY),
    Metric("outlets_left", "Outlets still to visit today",
           "Today's planned outlets that have no genuine visit yet, for DSRs working today.",
           "SUM(max(planned - genuine_visits, 0)) over today's V_DSR_DAY rows with is_working_day.",
           "DSR, today", window="now", where=("x.is_working_day = TRUE",), recon="outlets_left",
           cols=(("outlets_left", "SUM(CASE WHEN x.planned > x.genuine_visits THEN x.planned - x.genuine_visits ELSE 0 END)"),
                 ("planned", "SUM(x.planned)"), ("genuine", "SUM(x.genuine_visits)")), **DSR_DAY),
    Metric("visits", "Visits",
           "All recorded check-ins (genuine and invalid) of the people in scope.", "SUM(visits) over V_VISIT_QUALITY.",
           "person-day", recon="visits", cols=(("visits", "SUM(x.visits)"),), **VISITS),
    Metric("genuine_visits", "Genuine visits",
           "Check-ins that passed every rule (100 m, 3 minutes, no mock GPS, outcome recorded).", "SUM(genuine) over V_VISIT_QUALITY.",
           "person-day", recon="visits", cols=(("genuine_visits", "SUM(x.genuine)"), ("visits", "SUM(x.visits)")), **VISITS),
    Metric("invalid_visits", "Invalid visits",
           "Check-ins that failed a rule (outside the geo-fence, too short, mock GPS).", "SUM(invalid) over V_VISIT_QUALITY.",
           "person-day", recon="visits", cols=(("invalid_visits", "SUM(x.invalid)"), ("visits", "SUM(x.visits)")), **VISITS),
    Metric("invalid_pct", "Invalid visit rate",
           "Invalid check-ins as a share of all check-ins.", "100 * SUM(invalid) / SUM(visits) over V_VISIT_QUALITY.",
           "person-day", recon="visits", unit="percent",
           cols=(("invalid_pct", "ROUND(100.0 * SUM(x.invalid) / NULLIF(SUM(x.visits), 0), 1)"), ("invalid_visits", "SUM(x.invalid)"),
                 ("visits", "SUM(x.visits)")), ratio=("invalid_visits", "visits", 100.0), **VISITS),
    Metric("late_starts", "Late starts",
           "Present days on which the day started after LATE_START_AFTER (CONFIG_THRESHOLD, 10:30).",
           "COUNT of V_KPI_ATTENDANCE rows with late_start = TRUE.", "person-day", recon="attendance",
           cols=(("late_starts", "SUM(CASE WHEN x.late_start = TRUE THEN 1 ELSE 0 END)"),), **ATTEND),
    Metric("absent_days", "Absent days", "Days with attendance status Absent (up to the demo date).",
           "COUNT of V_KPI_ATTENDANCE rows with status = 'Absent'.", "person-day", recon="attendance",
           cols=(("absent_days", "SUM(CASE WHEN x.status = 'Absent' THEN 1 ELSE 0 END)"),), **ATTEND),
    Metric("leave_days", "Leave days", "Days with attendance status Leave (up to the demo date).",
           "COUNT of V_KPI_ATTENDANCE rows with status = 'Leave'.", "person-day", recon="attendance",
           cols=(("leave_days", "SUM(CASE WHEN x.status = 'Leave' THEN 1 ELSE 0 END)"),), **ATTEND),
    Metric("invoiced_value", "Invoiced value", "Value of invoice lines of the DSRs in scope, by calendar month.",
           "SUM(invoiced_value) over V_SALES_MTD (one row per DSR per month).", "DSR-month", recon="sales", unit="money",
           cols=(("invoiced_value", "ROUND(SUM(x.invoiced_value), 0)"),), **SALES),
    Metric("bills", "Bills", "Distinct invoices of the DSRs in scope, by calendar month.",
           "SUM(bills) over V_SALES_MTD (distinct invoices per DSR per month).", "DSR-month", recon="sales",
           cols=(("bills", "SUM(x.bills)"),), **SALES),
    Metric("overdue_tasks", "Overdue tasks",
           "Tasks assigned to people in scope that are not done and past their due time (a snoozed task counts again once its snooze has run out).",
           "COUNT of APP.TASKS with status Open/Escalated/Snoozed and due_at before now.", "task", window="now",
           source="APP.TASKS", dims=("person",), filters=("persona_code",), person_col="x.assigned_to", recon="tasks",
           cols=(("overdue_tasks", "COUNT(*)"),)),
)}


def tier_of(source) -> str:
    """The tier shown for an answer's `source`: intent:* and metric:* = certified, sql = model (not certified), rag:* = guide."""
    text = str(source or "")
    if text.startswith(("intent:", "metric:")):
        return TIER_CERTIFIED
    return {"sql": TIER_MODEL}.get(text, "guide" if text.startswith("rag:") else "none")


# ---------------------------------------------------------------- plan: the JSON from the model
@dataclass
class Spec:
    """A validated request: metric + group_by + filters + the resolved window."""
    metric: str
    group_by: tuple = ()
    filters: dict = field(default_factory=dict)
    window: str = "this_month"
    label: str = ""
    start: str = ""
    end: str = ""

    def as_json(self) -> dict:
        return {"metric": self.metric, "group_by": list(self.group_by), "filters": self.filters, "window": self.label or self.window,
                "from": self.start, "to": self.end}


def _today() -> date:
    return date.fromisoformat(clock.today())


def _month_bounds(day: date) -> tuple:
    first = day.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return first, nxt - timedelta(days=1)


def _preset(name: str, today: date) -> tuple:
    """(start, end) of a named window; week = Monday to the demo day, last week = the Monday to Sunday before it."""
    monday = today - timedelta(days=today.weekday())
    if name == "today":
        return today, today
    if name == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if name == "this_week":
        return monday, today
    if name == "last_week":
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if name == "this_month":
        return today.replace(day=1), today
    if name == "last_month":
        return _month_bounds(today.replace(day=1) - timedelta(days=1))
    return today - timedelta(days=6), today                        # last_7_days


def _iso(text, what: str) -> date:
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise MetricRejected(f"{what} must be a date written YYYY-MM-DD") from None


def resolve_window(window, kind: str) -> tuple:
    """(label, start, end) for a window value: None, a preset name, {"from","to"} or {"month": "YYYY-MM"}. Raises MetricRejected."""
    today = _today()
    name = re.sub(r"[\s-]+", "_", window.strip().lower()) if isinstance(window, str) else window
    if kind == "now":
        if name in (None, "", "now", "today") or (name == "this_month" and window is not None):
            return ("today" if name != "this_month" else "this_month"), today, today
        raise MetricRejected("this metric is a current figure (today / month to date); it has no other window")
    if name in (None, ""):
        name = "this_month"
    if isinstance(name, dict):
        if "month" in name:
            first = _iso(f"{name['month']}-01", "month")
            start, end = _month_bounds(first)
            label = str(name["month"])
        elif "from" in name and "to" in name:
            start, end, label = _iso(name["from"], "from"), _iso(name["to"], "to"), f"{name['from']} to {name['to']}"
        else:
            raise MetricRejected('a window object needs {"month": "YYYY-MM"} or {"from": ..., "to": ...}')
    elif name in PRESETS:
        start, end = _preset(name, today)
        label = name.replace("_", " ")
    else:
        raise MetricRejected(f"window must be one of {', '.join(PRESETS)}, a month or a from/to pair")
    if start > end:
        raise MetricRejected("the window starts after it ends")
    if kind == "month":
        if not (isinstance(name, dict) and "month" in name or name in ("this_month", "last_month")):
            raise MetricRejected("this metric is by calendar month: use this_month, last_month or a month")
    return label, start, end


def _clean_filter(key: str, value) -> list:
    values = value if isinstance(value, list) else [value]
    if not values or len(values) > 20:
        raise MetricRejected(f"filter {key} needs 1 to 20 values")
    out = []
    for v in values:
        v = str(v).strip().upper()
        ok = (CODE.match(v) if key in ("persona_code", "tse_code", "asm_code") else v in ROLES)
        if not ok:
            raise MetricRejected(f"{v!r} is not a valid {key}")
        out.append(v)
    return out


def validate_spec(raw: dict) -> Spec:
    """Check the model's JSON against the catalogue and resolve the window. Raises MetricRejected."""
    if not isinstance(raw, dict):
        raise MetricRejected("the plan must be a JSON object")
    metric = CATALOGUE.get(str(raw.get("metric") or ""))
    if metric is None:
        raise MetricRejected(f"unknown metric {raw.get('metric')!r}")
    group_by = raw.get("group_by") or []
    group_by = [group_by] if isinstance(group_by, str) else group_by
    if not isinstance(group_by, list) or len(group_by) > 2 or len(set(group_by)) != len(group_by):
        raise MetricRejected("group_by is a list of at most 2 different names")
    for g in group_by:
        if g not in metric.dims:
            raise MetricRejected(f"{metric.name} cannot be grouped by {g!r} (allowed: {', '.join(metric.dims)})")
    group_by = ["date" if (g == "month" and metric.window == "day") else g for g in group_by]
    filters = raw.get("filters") or {}
    if not isinstance(filters, dict):
        raise MetricRejected("filters is an object")
    clean = {}
    for key, value in filters.items():
        if key not in metric.filters:
            raise MetricRejected(f"{metric.name} cannot be filtered by {key!r} (allowed: {', '.join(metric.filters)})")
        clean[key] = _clean_filter(key, value)
    window = raw.get("window")
    if metric.name == "score" and window not in (None, "", "this_month", "this month", "now"):
        raise MetricRejected("the score is month to date only")
    label, start, end = resolve_window(window, metric.window)
    return Spec(metric.name, tuple(group_by), clean, str(window) if window else "this_month", label, start.isoformat(), end.isoformat())


# ---------------------------------------------------------------- SQL from the catalogue (fixed text; values are bound)
def _dim_parts(metric: Metric, name: str) -> tuple:
    """(select list, group list, extra join) of one group_by name."""
    if name == "person":
        return [f"{metric.person_col} AS persona_code", "n.persona_name AS persona_name"], [metric.person_col, "n.persona_name"], ""
    if name == "role":
        return ["n.role AS role"], ["n.role"], ""
    if name in ("date", "month"):
        alias = "month_start" if metric.window == "month" else "day_date"
        return [f"x.{metric.date_col} AS {alias}"], [f"x.{metric.date_col}"], ""
    if name in ("tse_code", "asm_code"):
        return [f"x.{name} AS {name}"], [f"x.{name}"], ""
    if name == "area":
        join = ("JOIN (SELECT DISTINCT persona_code, beat_code, area FROM V_KPI_AREA) ar "
                "ON ar.persona_code = x.persona_code AND ar.beat_code = x.beat_code")
        return ["ar.area AS area"], ["ar.area"], join
    raise MetricRejected(f"unknown group_by {name!r}")


def build_sql(spec: Spec, viewer: str) -> tuple:
    """(unscoped_sql, params) for a validated spec. Table text is fixed; values (dates, codes) are `?` parameters."""
    m = CATALOGUE[spec.metric]
    selects, groups, joins, jparams, where, wparams = [], [], [], [], list(m.where), []
    need_n = bool({"person", "role"} & set(spec.group_by)) or "role" in spec.filters or not m.aggregate or m.name == "overdue_tasks"
    for g in spec.group_by:
        s, grp, j = _dim_parts(m, g)
        selects += s
        groups += grp
        joins += [j] if j else []
    if need_n:
        joins.insert(0, f"JOIN V_SCOPE n ON n.persona_code = {m.person_col}")
    if m.complete:
        joins.append("JOIN V_KPI_DAILY k ON k.persona_code = x.persona_code AND k.plan_date = x.plan_date AND k.is_complete = TRUE")
    if m.name == "outlets_left":
        joins.append("JOIN V_KPI_TODAY t ON t.persona_code = ? AND x.plan_date = t.today")
        jparams.append(viewer)
    if m.window in ("day", "month"):
        where += [f"x.{m.date_col} >= CAST(? AS DATE)", f"x.{m.date_col} <= CAST(? AS DATE)"]
        wparams += [spec.start, spec.end]
    if m.name == "overdue_tasks":
        where += ["x.status IN ('Open', 'Escalated', 'Snoozed')", "x.due_at < CAST(? AS TIMESTAMP)",
                  "NOT (x.status = 'Snoozed' AND x.snoozed_until IS NOT NULL AND x.snoozed_until > CAST(? AS TIMESTAMP))"]
        wparams += [_now_minute(), _now_minute()]
    for key, values in spec.filters.items():
        col = {"role": "n.role"}.get(key, m.person_col if key == "persona_code" else f"x.{key}")
        where.append(f"{col} IN ({', '.join('?' * len(values))})")
        wparams += values
    if not m.aggregate and not spec.group_by:
        where.append("x.persona_code = ?")
        wparams.append(viewer)
    value_cols = [f"{sql} AS {alias}" for alias, sql in m.cols]
    sql = f"SELECT {', '.join(selects + value_cols)} FROM {m.source} x " + " ".join(joins)
    sql += " WHERE " + " AND ".join(where) if where else ""
    if groups and m.aggregate:
        sql += " GROUP BY " + ", ".join(groups)
    elif m.aggregate:
        sql += " HAVING COUNT(*) > 0"                                 # no rows in scope = no row (not a row of NULLs)
    order = "ORDER BY 1" if ("date" in spec.group_by or "month" in spec.group_by) else (
        f"ORDER BY {m.cols[0][0]} DESC" + (f", {groups[0]}" if groups else "") if m.aggregate or spec.group_by else "")
    return f"{sql} {order} LIMIT {ROW_LIMIT}", jparams + wparams


def _now_minute() -> str:
    return clock.now()[:16] + ":00"


# ---------------------------------------------------------------- reconciliation against the raw CORE tables
def _config(name: str, default: str) -> str:
    rows = fetch("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?", [name])
    return str(rows[0]["value"]) if rows else default


def complete_through() -> date:
    """The last completed day: today once the day-close time has passed, else yesterday (independent of V_KPI_DAILY)."""
    close = _config("KPI_DAY_CLOSE_TIME", "19:00")
    return _today() if clock.now()[11:16] >= close else _today() - timedelta(days=1)


def _raw_scope(spec: Spec, viewer: str, role_col: str = "s.role") -> tuple:
    """(extra WHERE text, params, extra join) for the filters, on alias s = V_SCOPE and h = HIERARCHY_MASTER."""
    parts, params, join = "", [], ""
    for key, values in spec.filters.items():
        marks = ", ".join("?" * len(values))
        if key == "persona_code":
            parts += f" AND s.persona_code IN ({marks})"
        elif key == "role":
            parts += f" AND {role_col} IN ({marks})"
        else:
            join = " JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = s.persona_code"
            parts += f" AND h.{key} IN ({marks})"
        params += values
    return parts, params, join


def _by_person(sql: str, params: list, parts: tuple) -> dict:
    return {r["persona_code"]: {p: float(r[p] or 0) for p in parts} for r in fetch(sql, params)}


def _raw_dsr_days(spec: Spec, viewer: str, through=None, only_today=False) -> dict:
    """planned and genuine visits per DSR on Present days, from JOURNEY_PLAN, VISIT_LOG and ATTENDANCE_LOG."""
    extra, params, join = _raw_scope(spec, viewer)
    last = min(date.fromisoformat(spec.end), through or date.fromisoformat(spec.end))
    sql = ("SELECT s.persona_code AS persona_code, SUM(COALESCE(p.planned, 0)) AS planned, SUM(COALESCE(g.genuine, 0)) AS genuine, "
           "SUM(CASE WHEN COALESCE(p.planned, 0) > COALESCE(g.genuine, 0) THEN COALESCE(p.planned, 0) - COALESCE(g.genuine, 0) ELSE 0 END) AS left_over "
           "FROM APP.V_SCOPE s" + join + " JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = s.persona_code AND a.role = 'DSR' AND a.status = 'Present' "
           "LEFT JOIN (SELECT persona_code, plan_date, COUNT(*) AS planned FROM CORE.JOURNEY_PLAN WHERE role = 'DSR' AND visit_status <> 'Removed' "
           "GROUP BY persona_code, plan_date) p ON p.persona_code = a.persona_code AND p.plan_date = a.att_date "
           "LEFT JOIN (SELECT persona_code, visit_date, COUNT(*) AS genuine FROM CORE.VISIT_LOG WHERE role = 'DSR' AND is_genuine = TRUE "
           "GROUP BY persona_code, visit_date) g ON g.persona_code = a.persona_code AND g.visit_date = a.att_date "
           "WHERE s.viewer_code = ? AND s.role = 'DSR' AND a.att_date >= CAST(? AS DATE) AND a.att_date <= CAST(? AS DATE)" + extra +
           " GROUP BY s.persona_code")
    return _by_person(sql, [viewer, spec.start, last.isoformat()] + params, ("planned", "genuine", "left_over"))


def _recon_dsr_days(spec: Spec, viewer: str) -> dict:
    raw = _raw_dsr_days(spec, viewer, through=complete_through())
    return {c: {**v, "missed_outlets": v["planned"] - v["genuine"]} for c, v in raw.items()}


def _recon_outlets_left(spec: Spec, viewer: str) -> dict:
    raw = _raw_dsr_days(spec, viewer)
    return {c: {"planned": v["planned"], "genuine": v["genuine"], "outlets_left": v["left_over"]} for c, v in raw.items()}


def _recon_visits(spec: Spec, viewer: str) -> dict:
    extra, params, join = _raw_scope(spec, viewer)
    sql = ("SELECT s.persona_code AS persona_code, COUNT(*) AS visits, SUM(CASE WHEN v.is_genuine = TRUE THEN 1 ELSE 0 END) AS genuine_visits, "
           "SUM(CASE WHEN v.is_genuine = FALSE THEN 1 ELSE 0 END) AS invalid_visits FROM APP.V_SCOPE s" + join +
           " JOIN CORE.VISIT_LOG v ON v.persona_code = s.persona_code WHERE s.viewer_code = ? AND v.visit_date >= CAST(? AS DATE) "
           "AND v.visit_date <= CAST(? AS DATE)" + extra + " GROUP BY s.persona_code")
    return _by_person(sql, [viewer, spec.start, spec.end] + params, ("visits", "genuine_visits", "invalid_visits"))


def _recon_attendance(spec: Spec, viewer: str) -> dict:
    extra, params, join = _raw_scope(spec, viewer)
    late_after = _config("LATE_START_AFTER", "10:30")
    sql = ("SELECT s.persona_code AS persona_code, "
           "SUM(CASE WHEN a.status = 'Present' AND a.day_start IS NOT NULL AND CAST(a.day_start AS TIME) > CAST(? AS TIME) THEN 1 ELSE 0 END) AS late_starts, "
           "SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_days, SUM(CASE WHEN a.status = 'Leave' THEN 1 ELSE 0 END) AS leave_days "
           "FROM APP.V_SCOPE s" + join + " JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = s.persona_code WHERE s.viewer_code = ? "
           "AND a.att_date >= CAST(? AS DATE) AND a.att_date <= CAST(? AS DATE)" + extra + " GROUP BY s.persona_code")
    return _by_person(sql, [late_after, viewer, spec.start, spec.end] + params, ("late_starts", "absent_days", "leave_days"))


def _recon_sales(spec: Spec, viewer: str) -> dict:
    extra, params, join = _raw_scope(spec, viewer)
    last = _month_bounds(date.fromisoformat(spec.end))[1]
    sql = ("SELECT s.persona_code AS persona_code, SUM(i.line_value) AS invoiced_value, COUNT(DISTINCT i.invoice_id) AS bills "
           "FROM APP.V_SCOPE s" + join + " JOIN CORE.INVOICE_LINE i ON i.dsr_code = s.persona_code WHERE s.viewer_code = ? "
           "AND i.invoice_date >= CAST(? AS DATE) AND i.invoice_date <= CAST(? AS DATE)" + extra + " GROUP BY s.persona_code")
    return _by_person(sql, [viewer, spec.start, last.isoformat()] + params, ("invoiced_value", "bills"))


def _recon_tasks(spec: Spec, viewer: str) -> dict:
    """Overdue tasks counted by the intent's own Python rule (ai.intents_more), per assignee."""
    from ai import intents_more
    now, out = clock.now()[:16], {}
    wanted = set(spec.filters.get("persona_code", []))
    for t in intents_more._task_rows(viewer, False):
        if intents_more._is_overdue(t, now) and (not wanted or t["assigned_to"] in wanted):
            out.setdefault(t["assigned_to"], {"overdue_tasks": 0.0})["overdue_tasks"] += 1
    return out


def _recon_score(spec: Spec, viewer: str) -> dict:
    """Score per person from the raw tables: DSR = days met / days done; a leader = mean of the people directly under them."""
    first = _today().replace(day=1)
    through = complete_through()
    target = float(_config("DSR_MIN_COMPLETION_PCT", "0.66"))
    scope = {r["persona_code"]: r["role"] for r in fetch("SELECT persona_code, role FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}
    probe = Spec("completion_pct", (), {}, "this_month", "this month", first.isoformat(), through.isoformat())
    days = fetch("SELECT a.persona_code AS persona_code, a.att_date AS d, COALESCE(p.planned, 0) AS planned, COALESCE(g.genuine, 0) AS genuine "
                 "FROM CORE.ATTENDANCE_LOG a LEFT JOIN (SELECT persona_code, plan_date, COUNT(*) AS planned FROM CORE.JOURNEY_PLAN WHERE role = 'DSR' "
                 "AND visit_status <> 'Removed' GROUP BY persona_code, plan_date) p ON p.persona_code = a.persona_code AND p.plan_date = a.att_date "
                 "LEFT JOIN (SELECT persona_code, visit_date, COUNT(*) AS genuine FROM CORE.VISIT_LOG WHERE role = 'DSR' AND is_genuine = TRUE "
                 "GROUP BY persona_code, visit_date) g ON g.persona_code = a.persona_code AND g.visit_date = a.att_date "
                 "WHERE a.role = 'DSR' AND a.status = 'Present' AND a.att_date >= CAST(? AS DATE) AND a.att_date <= CAST(? AS DATE)",
                 [probe.start, probe.end])
    done, met = {}, {}
    for r in days:
        if r["planned"] > 0:
            done[r["persona_code"]] = done.get(r["persona_code"], 0) + 1
            met[r["persona_code"]] = met.get(r["persona_code"], 0) + (1 if r["genuine"] / r["planned"] >= target else 0)
    kids = {}
    for r in fetch("SELECT persona_code, reports_to, role FROM CORE.HIERARCHY_MASTER"):
        kids.setdefault(r["reports_to"], []).append(r)
    memo = {}

    def score(code, role):
        if code not in memo:
            if role == "DSR":
                memo[code] = met.get(code, 0) / done[code] if done.get(code) else None
            else:
                got = [s for s in (score(k["persona_code"], k["role"]) for k in kids.get(code, [])) if s is not None]
                memo[code] = sum(got) / len(got) if got else None
        return memo[code]

    wanted = set(spec.filters.get("persona_code", [])) or (set(scope) if spec.group_by else {viewer})
    roles = set(spec.filters.get("role", []))
    return {c: {"score_pct": round(100 * score(c, scope[c]), 1)} for c in scope
            if c in wanted and (not roles or scope[c] in roles) and score(c, scope[c]) is not None}


RECONCILERS = {"dsr_days": _recon_dsr_days, "outlets_left": _recon_outlets_left, "visits": _recon_visits, "attendance": _recon_attendance,
               "sales": _recon_sales, "tasks": _recon_tasks, "score": _recon_score}


def _rollup(rows: list, parts: list, by_person: bool) -> dict:
    """Sum the result rows' part columns per person (when the person is a group_by) and in total."""
    out = {"*": {p: 0.0 for p in parts}}
    for r in rows:
        key = r.get("persona_code") if by_person else None
        for p in parts:
            v = float(r.get(p) or 0)
            out["*"][p] += v
            if key:
                out.setdefault(key, {q: 0.0 for q in parts})[p] += v
    return out


def _close(a: float, b: float, money: bool, pct: bool = False, rows: int = 1) -> bool:
    """Counts must be equal; a percent within 0.1 point; money within 0.5 per rounded row (the view rounds each row)."""
    return abs(a - b) <= (0.55 * max(rows, 1) if money else 0.11 if pct else 1e-6)


def _ratio_checks(m: Metric, rows: list) -> list:
    """For a percent metric: every row's printed percent must equal its own parts (scale * numerator / denominator)."""
    num, den, scale = m.ratio
    bad = [r for r in rows if r.get(den) and abs(float(r.get(m.name) or 0) - round(scale * float(r[num] or 0) / float(r[den]), 1)) > 0.11]
    return [{"scope": "every row", "part": f"{m.name} = {num} / {den}", "metric_value": len(rows) - len(bad), "raw_value": len(rows), "ok": not bad}]


def reconcile(spec: Spec, viewer: str, rows: list) -> dict:
    """Compare the result rows with the raw-table recomputation. {ok, checks[], source}; each check names what was compared."""
    m = CATALOGUE[spec.metric]
    parts = [alias for alias, _ in m.cols if alias not in ("score_days_met", "score_days") and not (m.ratio and alias == m.name)]
    raw = RECONCILERS[m.recon](spec, viewer)
    by_person = "person" in spec.group_by or not m.aggregate
    mine = _rollup(rows, parts, by_person)
    theirs = {"*": {p: sum(v.get(p, 0.0) for v in raw.values()) for p in parts}}
    if by_person:
        theirs.update({code: {p: v.get(p, 0.0) for p in parts} for code, v in raw.items()})
    if not m.aggregate and not spec.group_by:                        # the asker's own score: the one row is the whole result
        own = raw.get(viewer, {p: 0.0 for p in parts})
        theirs = {"*": own, viewer: own}
        mine[viewer] = mine["*"]
    checks = []
    for key in sorted(set(mine) | set(theirs), key=lambda k: (k != "*", k)):
        for p in parts:
            av, bv = mine.get(key, {}).get(p, 0.0), theirs.get(key, {}).get(p, 0.0)
            checks.append({"scope": "total" if key == "*" else key, "part": p, "metric_value": av, "raw_value": bv,
                           "ok": _close(av, bv, m.unit == "money", m.unit == "percent" and p == m.name,
                                                             len(rows) if key == "*" else 1)})
    if m.ratio:
        checks += _ratio_checks(m, rows)
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "source": f"CORE tables ({m.recon})"}


# ---------------------------------------------------------------- run, and the model call
def _run(spec: Spec, viewer: str) -> tuple:
    """(rows, scoped_sql_shown). The unscoped query is wrapped with the same V_SCOPE shadows as the free path."""
    from ai import ask
    sql, params = build_sql(spec, viewer)
    scoped, shadow_params = ask.scope_sql(sql, viewer)
    rows = ask._run(scoped, shadow_params + params)
    for r in rows:
        for k in ("day_date", "month_start"):
            if isinstance(r.get(k), str):
                r[k] = r[k][:10]
    return rows, ask.shown_sql(scoped, viewer)


def run_spec(spec: Spec, viewer: str) -> dict:
    """Execute a validated spec and reconcile it. Returns the answer dict; tier is certified only if the reconciliation holds."""
    from ai import ask
    rows, shown = _run(spec, viewer)
    recon = reconcile(spec, viewer, rows)
    m = CATALOGUE[spec.metric]
    span = spec.label if m.window == "now" else f"{spec.label} ({spec.start} to {spec.end})"
    answer = f"{m.label}, {span}: " + ask.answer_from_rows(rows) if rows else f"No data for {m.label.lower()}, {span}."
    return {"answer": answer, "table": rows, "sql": shown, "source": f"metric:{spec.metric}",
            "tier": TIER_CERTIFIED if recon["ok"] else TIER_MODEL, "metric": spec.as_json(), "reconciliation": recon}


@dataclass
class Plan:
    """What the model said: `spec` when it is usable, else `reason` (no_metric | bad_json | rejected | llm_error)."""
    spec: Spec = None
    reason: str = ""
    detail: str = ""
    raw: str = ""


def catalogue_text() -> str:
    """The catalogue as the prompt shows it to the model (names, meaning, allowed group_by / filters / window)."""
    lines = []
    for m in CATALOGUE.values():
        window = {"day": "any day window", "month": "this_month | last_month | a month", "now": "current figure"}[m.window]
        lines.append(f"- {m.name}: {m.definition} | group_by: {', '.join(m.dims)} | filters: {', '.join(m.filters)} | window: {window}")
    return "\n".join(lines)


def _prompt(question: str, viewer: str) -> str:
    return (f"Pick the ONE metric that answers the question, or null if none fits. Today is {clock.today()} (demo date). The asker is {viewer}.\n"
            f"Metrics:\n{catalogue_text()}\n\n"
            'Reply with JSON only: {"metric": <name or null>, "group_by": [<names>], "filters": {"persona_code": ["DS008"], "role": ["DSR"]}, '
            f'"window": <one of {", ".join(PRESETS)}, or {{"month": "YYYY-MM"}}, or {{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}}>}}.\n'
            'Use group_by ["person"] for "who / which people / each person / ranking". No group_by = one total. '
            'Leave window out for "this month". Person codes look like DS008 (DSR), TS003 (TSE), AS003 (ASM). '
            f"Do not add anything not asked for. If the question is not about one of these metrics answer {{\"metric\": null}}.\n\nQuestion: {question}")


def parse_plan(text: str) -> dict:
    """The first JSON object in the model's text (code fences and chatter around it are ignored). Raises MetricRejected."""
    body = re.sub(r"(?is)```(?:json)?", "", text or "")
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        raise MetricRejected("no JSON object in the reply")
    try:
        return json.loads(body[start:end + 1])
    except json.JSONDecodeError as err:
        raise MetricRejected(f"the JSON does not parse ({err.msg})") from None


def plan_metric(question: str, viewer: str) -> Plan:
    """Ask the model for the JSON plan; never raises for a bad reply (the caller falls back to free SQL)."""
    from ai import llm
    try:
        raw = llm.complete(_prompt(question, viewer), "You choose a metric from a fixed catalogue. Reply with JSON only.")
    except AIError as err:
        return Plan(reason="llm_error", detail=str(err))
    try:
        data = parse_plan(raw)
    except MetricRejected as err:
        return Plan(reason="bad_json", detail=str(err), raw=raw)
    if data.get("metric") in (None, "", "null", "none"):
        return Plan(reason="no_metric", raw=raw)
    try:
        return Plan(spec=validate_spec(data), raw=raw)
    except MetricRejected as err:
        return Plan(reason="rejected", detail=str(err), raw=raw)


def answer(viewer: str, question: str, fallback_on_mismatch: bool = True):
    """The metric path for one question: an answer dict, or None when the caller should use the free-SQL path.

    None when the layer is off, the model picked no metric or gave unusable JSON, the query failed, or (by default)
    the numbers did not reconcile with the raw tables. A certified answer has tier "certified" and source "metric:<name>".
    """
    if not enabled():
        return None
    plan = plan_metric(question, viewer)
    if plan.spec is None:
        log.info("metrics: no metric path (%s %s)", plan.reason, plan.detail)
        return None
    try:
        result = run_spec(plan.spec, viewer)
    except AIError as err:
        log.warning("metrics: query failed (%s), falling back", err)
        return None
    if result["tier"] != TIER_CERTIFIED and fallback_on_mismatch:
        log.warning("metrics: %s did not reconcile: %s", plan.spec.metric, [c for c in result["reconciliation"]["checks"] if not c["ok"]][:3])
        return None
    return result
