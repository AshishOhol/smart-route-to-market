"""Tasks assigned downwards: create, list, done / snooze, manual escalate (CONTRACT 3.5)."""
from datetime import timedelta

from core import db
from engine import checklist, clock, escalation, notifications
from engine._util import TS_FMT, fetch, fetch_one, insert_once, next_id, parse_ts
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

VIEWS = {"assigned_to_me": "t.assigned_to", "assigned_by_me": "t.assigned_by", "escalated_to_me": "t.escalated_to"}


def _below(manager: str, person: str) -> bool:
    """True if `person` is strictly below `manager` in V_SCOPE."""
    return manager != person and fetch_one("SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? "
                                           "AND persona_code = ?", [manager, person]) is not None


def _task(task_id: str) -> dict:
    t = fetch_one("SELECT * FROM APP.TASKS WHERE task_id = ?", [task_id])
    if t is None:
        raise NotFound(f"Unknown task {task_id}")
    return t


def _assert_actor(task: dict, actor: str) -> None:
    if actor not in (task["assigned_to"], task["assigned_by"], task["escalated_to"]):
        raise NotAllowed("You are not part of this task")


def create_task(assigned_by, assigned_to, title, due_at, description=None) -> dict:
    """Create a task for someone strictly below; notifies them and adds a checklist item for the due day."""
    if not title or not str(title).strip():
        raise BadInput("A task needs a title")
    try:
        due = parse_ts(due_at).strftime(TS_FMT)
    except (ValueError, TypeError) as err:
        raise BadInput("due_at must look like 'YYYY-MM-DD HH:MM:SS'") from err
    if not _below(assigned_by, assigned_to):
        raise NotAllowed("You can only assign tasks to people below you")
    task_id = next_id("TK", "APP.TASKS", "task_id")
    stamp = clock.now()
    insert_once("APP.TASKS", {"task_id": task_id, "title": title.strip(), "description": description,
                              "assigned_by": assigned_by, "assigned_to": assigned_to, "created_at": stamp,
                              "due_at": due, "status": "Open", "snoozed_until": None, "completed_at": None,
                              "escalated_to": None, "escalated_at": None, "updated_at": stamp}, ["task_id"])
    notifications.add(assigned_to, "Task", f"New task: {title.strip()}", f"From {assigned_by}, due {due}.",
                      "Task", task_id)
    checklist.add_task_item(_task(task_id))
    return {"task_id": task_id, "status": "Open", "assigned_by": assigned_by, "assigned_to": assigned_to,
            "due_at": due, "escalated_to": None}


def list_tasks(persona_code, view="assigned_to_me", status=None) -> list:
    """Tasks for the person (view: assigned_to_me | assigned_by_me | escalated_to_me) with names and is_overdue."""
    if view not in VIEWS:
        raise BadInput(f"view must be one of {', '.join(VIEWS)}")
    sql = (f"SELECT t.*, a.persona_name AS assigned_to_name, b.persona_name AS assigned_by_name FROM APP.TASKS t "
           f"JOIN CORE.HIERARCHY_MASTER a ON a.persona_code = t.assigned_to "
           f"JOIN CORE.HIERARCHY_MASTER b ON b.persona_code = t.assigned_by WHERE {VIEWS[view]} = ?")
    params = [persona_code]
    if status:
        sql, params = sql + " AND t.status = ?", params + [status]
    rows = fetch(sql + " ORDER BY t.due_at, t.task_id", params)
    now = clock.now()
    for r in rows:
        due_for_check = r["snoozed_until"] if r["status"] == "Snoozed" else r["due_at"]
        r["is_overdue"] = r["status"] in ("Open", "Snoozed", "Escalated") and due_for_check < now
    return rows


def update_task(task_id, actor_code, action, hours=None) -> dict:
    """done | snooze (snoozed_until = max(now, due_at) + hours). Actor: assignee, assigner or current holder."""
    task = _task(task_id)
    _assert_actor(task, actor_code)
    if task["status"] == "Done":
        raise InvalidState("Task is already done")
    stamp = clock.now()
    if action == "done":
        db.execute("UPDATE APP.TASKS SET status = 'Done', completed_at = ?, updated_at = ? WHERE task_id = ?",
                   [stamp, stamp, task_id])
        checklist.tick(task["assigned_to"], "Task", task_id, "Done", None, task["due_at"][:10])
        return {"task_id": task_id, "status": "Done", "completed_at": stamp}
    if action == "snooze":
        if hours is None or hours <= 0:
            raise BadInput("Snooze needs hours greater than 0")
        base = max(parse_ts(stamp), parse_ts(task["due_at"]))
        until = (base + timedelta(hours=hours)).strftime(TS_FMT)
        db.execute("UPDATE APP.TASKS SET status = 'Snoozed', snoozed_until = ?, updated_at = ? WHERE task_id = ?",
                   [until, stamp, task_id])
        return {"task_id": task_id, "status": "Snoozed", "snoozed_until": until}
    raise BadInput("action must be 'done' or 'snooze'")


def escalate_task(task_id, actor_code, note=None) -> dict:
    """Manual escalation one level up from the current holder (escalated_to, else the assignee)."""
    task = _task(task_id)
    _assert_actor(task, actor_code)
    if task["status"] == "Done":
        raise InvalidState("Task is already done")
    holder = task["escalated_to"] or task["assigned_to"]
    up = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [holder])["reports_to"]
    if not up:
        raise InvalidState("Already at the top")
    step = fetch_one("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'MANUAL' "
                     "AND subject_type = 'Task' AND subject_id = ?", [task_id])["n"] + 1
    reason = note or f"{actor_code} escalated task '{task['title']}' manually"
    res = escalation.raise_escalation("MANUAL", "Task", task_id, task["assigned_to"], holder, up, step, reason,
                                      "Email", "Task escalated")
    stamp = clock.now()
    db.execute("UPDATE APP.TASKS SET status = 'Escalated', escalated_to = ?, escalated_at = ?, updated_at = ? "
               "WHERE task_id = ?", [up, stamp, stamp, task_id])
    return {"task_id": task_id, "status": "Escalated", "escalated_to": up, "escalation_id": res["escalation_id"]}
