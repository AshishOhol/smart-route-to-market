"""Team table for leaders (CONTRACT 3.8). Reads only the views, scoped by V_SCOPE."""
from engine import clock
from engine._util import fetch

ROLE_ORDER = "CASE s.role WHEN 'GT' THEN 0 WHEN 'CH' THEN 1 WHEN 'RSM' THEN 2 WHEN 'ASM' THEN 3 WHEN 'TSE' THEN 4 ELSE 5 END"


def team_table(viewer_code: str, date=None) -> list:
    """One row per person below the viewer for the day; nulls where a column does not apply to the role."""
    day = date or clock.today()
    return fetch(f"""
        SELECT s.persona_code, s.persona_name, s.role,
               COALESCE(d.day_status, t.day_status) AS day_status,
               k.completion_pct AS checklist_pct,
               COALESCE(d.planned, t.planned) AS planned,
               COALESCE(d.genuine_visits, t.genuine_visits) AS genuine_visits,
               d.completion_pct AS completion_pct, d.target_met AS target_met, t.market_day AS market_day,
               COALESCE(d.invalid_visits, t.invalid_visits) AS invalid_visits,
               d.plan_status AS plan_status,
               (SELECT COUNT(*) FROM APP.TASKS x WHERE x.assigned_to = s.persona_code
                  AND x.status <> 'Done') AS open_tasks,
               (SELECT COUNT(*) FROM APP.ESCALATION_LOG e WHERE e.subject_persona = s.persona_code
                  AND e.status = 'Open') AS open_escalations
        FROM APP.V_SCOPE s
        LEFT JOIN APP.V_DSR_DAY d ON d.persona_code = s.persona_code AND d.plan_date = ?
        LEFT JOIN APP.V_TSE_DAY t ON t.persona_code = s.persona_code AND t.plan_date = ?
        LEFT JOIN APP.V_TEAM_CHECKLIST k ON k.persona_code = s.persona_code AND k.checklist_date = ?
        WHERE s.viewer_code = ? AND s.persona_code <> s.viewer_code
        ORDER BY {ROLE_ORDER}, s.persona_code""", [day, day, day, viewer_code])
