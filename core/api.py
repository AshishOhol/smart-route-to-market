"""The one place pages import data and actions from.

Everything comes from Lane A's engine/ (CONTRACT.md), except the functions in the
"TEMPORARY read-only queries" section: remove each one when the engine provides it.
"""
import logging

import duckdb

from core import db
from engine import accounts, clock, messages, notifications as _notifications, plans, tasks, team, visits
from engine.errors import (  # noqa: F401
    BadInput, ContractError, InvalidState, NotAllowed, NotFound, PlanLocked)

check_login = accounts.check_login
scope = accounts.scope
chat_contacts = accounts.chat_contacts
demo_now = clock.now_dt
unread_count = _notifications.unread_count
list_notifications = _notifications.list_notifications
mark_read = _notifications.mark_read
my_day = visits.my_day
check_in = visits.check_in
check_out = visits.check_out
skip_outlet = visits.skip_outlet
close_day = visits.close_day
OUTCOMES = visits.OUTCOMES
SKIP_REASONS = visits.SKIP_REASONS
TSE_ONLY_SKIP = visits.TSE_ONLY_SKIP
pending_plans = plans.pending_plans
approve_plan = plans.approve_plan
edit_plan = plans.edit_plan
reject_plan = plans.reject_plan
create_task = tasks.create_task
list_tasks = tasks.list_tasks
update_task = tasks.update_task
escalate_task = tasks.escalate_task
send_nudge = messages.send_nudge
send_message = messages.send_message
chat_threads = messages.chat_threads
list_messages = messages.list_messages
team_table = team.team_table

DB_HELP = ("The database isn't ready or is in use by another program. "
           "Run: python -m loader.build_duckdb, then python -m loader.apply_sql")


def database_problem() -> str | None:
    """A message for the user if the database can't be used, else None."""
    try:
        clock.now_dt()
        accounts.scope("GT001")
    except db.DbError as error:
        return str(error)
    except (duckdb.Error, KeyError, ContractError):
        logging.exception("Database check failed")
        return DB_HELP
    return None


def people_below(persona_code: str) -> list[dict]:
    """Everyone strictly below the persona."""
    return [p for p in accounts.scope(persona_code) if not p["is_self"]]


def dm_thread(first: str, second: str) -> str:
    """Thread id of a direct chat (CONTRACT 1.5 format)."""
    return "DM:" + "|".join(sorted((first, second)))


# ================================================================ TEMPORARY read-only queries
# SELECT only, through core/db.py, scoped by APP.V_SCOPE, parameterised.

def _rows(sql: str, params: list) -> list[dict]:
    """TEMPORARY helper for the queries below: rows as dicts, missing values as None."""
    frame = db.query(sql, params).astype(object)
    return frame.where(frame.notna(), None).to_dict("records")


def open_visit(viewer_code: str, persona_code: str) -> dict | None:
    """TEMPORARY: today's visit without a check-out (my_day returns no open visit_id)."""
    rows = _rows(
        "SELECT v.visit_id, v.outlet_code, v.distance_m FROM CORE.VISIT_LOG v "
        "JOIN APP.V_SCOPE s ON s.persona_code = v.persona_code AND s.viewer_code = ? "
        "WHERE v.persona_code = ? AND v.visit_date = ? AND v.check_out IS NULL ORDER BY v.visit_id",
        [viewer_code, persona_code, clock.today()])
    return rows[0] if rows else None


def attendance_today(viewer_code: str, persona_code: str) -> dict:
    """TEMPORARY: attendance status and 'day closed' (my_day returns neither)."""
    rows = _rows(
        "SELECT a.status, (a.day_end IS NOT NULL) AS closed FROM CORE.ATTENDANCE_LOG a "
        "JOIN APP.V_SCOPE s ON s.persona_code = a.persona_code AND s.viewer_code = ? "
        "WHERE a.persona_code = ? AND a.att_date = ?", [viewer_code, persona_code, clock.today()])
    if not rows:
        return {"status": None, "closed": False}
    return {"status": rows[0]["status"], "closed": bool(rows[0]["closed"])}


def no_order_reasons(persona_code: str) -> list[str]:
    """TEMPORARY: No order reasons in the person's own visits (the engine has no list)."""
    rows = _rows(
        "SELECT DISTINCT v.no_order_reason AS reason FROM CORE.VISIT_LOG v "
        "JOIN APP.V_SCOPE s ON s.persona_code = v.persona_code AND s.viewer_code = ? "
        "WHERE v.persona_code = ? AND v.outcome = 'No order' AND v.no_order_reason IS NOT NULL "
        "ORDER BY 1", [persona_code, persona_code])
    return [r["reason"] for r in rows]


def plan_outlets(viewer_code: str, persona_code: str) -> list[dict]:
    """TEMPORARY: today's planned outlets with class, source and score (not in my_day or team)."""
    return _rows(
        "SELECT j.plan_id, j.outlet_code, o.outlet_name, o.outlet_class, j.plan_seq, j.source, "
        "j.carry_from_beat, j.priority_score, j.visit_status FROM CORE.JOURNEY_PLAN j "
        "JOIN APP.V_SCOPE s ON s.persona_code = j.persona_code AND s.viewer_code = ? "
        "JOIN CORE.OUTLET_MASTER o ON o.outlet_code = j.outlet_code "
        "WHERE j.persona_code = ? AND j.plan_date = ? AND j.visit_status <> 'Removed' "
        "ORDER BY j.plan_seq", [viewer_code, persona_code, clock.today()])


def addable_outlets(viewer_code: str, dsr_code: str, plan_header_id: str) -> list[dict]:
    """TEMPORARY: the DSR's open outlets that are not on the plan (the engine has no list)."""
    return _rows(
        "SELECT o.outlet_code, o.outlet_name, o.outlet_class, o.beat_code FROM CORE.OUTLET_MASTER o "
        "JOIN APP.V_SCOPE s ON s.persona_code = o.dsr_code AND s.viewer_code = ? "
        "WHERE o.dsr_code = ? AND COALESCE(o.permanently_closed, FALSE) = FALSE AND NOT EXISTS "
        "(SELECT 1 FROM CORE.JOURNEY_PLAN j WHERE j.plan_header_id = ? "
        "AND j.outlet_code = o.outlet_code AND j.visit_status <> 'Removed') ORDER BY o.outlet_code",
        [viewer_code, dsr_code, plan_header_id])


def team_members(viewer_code: str, manager_code: str) -> dict:
    """TEMPORARY: {code: name} of a team chat, only for its members (the engine returns codes)."""
    rows = _rows(
        "SELECT s.persona_code, s.persona_name FROM APP.V_SCOPE s "
        "JOIN APP.V_SCOPE me ON me.viewer_code = s.viewer_code AND me.persona_code = ? "
        "AND (me.is_self OR me.reports_to = me.viewer_code) "
        "WHERE s.viewer_code = ? AND (s.is_self OR s.reports_to = s.viewer_code) "
        "ORDER BY s.persona_code", [viewer_code, manager_code])
    return {r["persona_code"]: r["persona_name"] for r in rows}
