"""TEMPORARY stand-in for Lane A's engine/kpi.py (A8b): same function names, viewer_code first.

Swap: change the one import line in pages/8_Dashboard.py to `from engine import kpi`, then delete this file.
Real A8 data is read through APP.V_SCOPE. A field or function A8 has no data for returns None, so the page shows
"Waiting for data". None means "not available"; an empty list means "no rows".
UNKNOWN until CONTRACT.md lists them: any argument after viewer_code, the return shapes, and whether score_pct
is a fraction (assumed here, like every A8 ratio).
"""
from core import db
from engine import clock

SAMPLE = "sample values from Veeru's spec"
SAMPLE_SCORES = {"GT001": 0.815, "CH001": 1.0, "CH002": 0.631}  # score_pct: completed days only

# View names are fixed here, never taken from input.
OWN = ("SELECT x.* FROM APP.{view} x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
       "WHERE s.viewer_code = ? AND x.persona_code = ?")
REPORTS = ("SELECT x.* FROM APP.{view} x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
           "WHERE s.viewer_code = ? AND s.reports_to = ?")


def _rows(sql: str, params: list) -> list:
    frame = db.query(sql, params)
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def _own(view: str, viewer_code: str) -> dict | None:
    rows = _rows(OWN.format(view=view), [viewer_code, viewer_code])
    return rows[0] if rows else None


def _score_target() -> float:
    """The 66% rule as stored in the database (the same target for every role)."""
    return float(db.query("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?",
                          ["DSR_MIN_COMPLETION_PCT"]).iloc[0]["value"])


def _with_score(row: dict, target: float) -> dict:
    """Add the A8b score fields. Only the stated samples have a score_pct; nothing is calculated from A8."""
    score = SAMPLE_SCORES.get(row["persona_code"])
    row.update(score_pct=score, score_target_pct=target, score_trend_pts=None,
               score_on_target=None if score is None else score >= target,
               score_source=None if score is None else SAMPLE, provisional=row["role"] != "DSR")
    return row


def kpi_summary(viewer_code: str) -> dict | None:
    """The viewer's own V_KPI_SUMMARY row plus the score fields."""
    row = _own("V_KPI_SUMMARY", viewer_code)
    return _with_score(row, _score_target()) if row else None


def kpi_by_report(viewer_code: str) -> list:
    """V_KPI_BY_REPORT rows of the viewer's direct reports, plus the score fields."""
    target = _score_target()
    rows = _rows(REPORTS.format(view="V_KPI_BY_REPORT"), [viewer_code, viewer_code])
    return [_with_score(r, target) for r in rows]


def kpi_daily(viewer_code: str) -> list:
    """The viewer's own V_KPI_DAILY rows, month to date."""
    today = clock.today()
    return _rows(OWN.format(view="V_KPI_DAILY") + " AND x.plan_date >= CAST(? AS DATE) "
                 "AND x.plan_date <= CAST(? AS DATE) ORDER BY x.plan_date",
                 [viewer_code, viewer_code, today[:8] + "01", today])


def kpi_sales(viewer_code: str) -> list:
    """The viewer's own V_KPI_SALES rows, one per month."""
    return _rows(OWN.format(view="V_KPI_SALES") + " ORDER BY x.month_start", [viewer_code, viewer_code])


def kpi_quality(viewer_code: str) -> dict | None:
    """The viewer's own V_KPI_QUALITY row."""
    return _own("V_KPI_QUALITY", viewer_code)


def kpi_open(viewer_code: str) -> dict | None:
    """The viewer's own V_KPI_OPEN row."""
    return _own("V_KPI_OPEN", viewer_code)


def today_progress(viewer_code: str) -> dict | None:
    """The viewer's own V_KPI_DAILY row for today."""
    rows = _rows(OWN.format(view="V_KPI_DAILY") + " AND x.plan_date = CAST(? AS DATE)",
                 [viewer_code, viewer_code, clock.today()])
    return rows[0] if rows else None


def today_by_report(viewer_code: str) -> list:
    """Today's V_KPI_DAILY rows of the viewer's direct reports."""
    return _rows(REPORTS.format(view="V_KPI_DAILY") + " AND x.plan_date = CAST(? AS DATE) ORDER BY x.persona_code",
                 [viewer_code, viewer_code, clock.today()])


def attendance_today(viewer_code: str) -> list | None:
    """Not in A8 (today_status, day_start, is_late_today)."""
    return None


def attendance_days(viewer_code: str) -> list | None:
    """Not in A8 (present_days, absent_days, leave_days, late_days)."""
    return None


def escalation_counts(viewer_code: str) -> dict | None:
    """Not in A8."""
    return None


def escalation_list(viewer_code: str) -> list | None:
    """Not in A8."""
    return None


def behind_pace(viewer_code: str) -> list | None:
    """Not in A8."""
    return None
