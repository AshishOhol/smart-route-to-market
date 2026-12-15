"""Saved actions and their events (APP.ACTION_ITEM, APP.ACTION_EVENT) and the task-side calls (CONTRACT 3.12 blocks C and D).

Leaf module: it imports tasks, messages, clock and _util, never engine.actions (engine.actions imports this one and re-exports
remind_task, comment_task and accept_task, so core/exec_blocks.py keeps calling engine.actions).
All times come from engine.clock (the demo clock), never the laptop clock.
"""
from datetime import timedelta

from core import db
from engine import clock, messages, tasks
from engine._util import TS_FMT, config_value, fetch, fetch_one, insert_once, next_id, parse_ts
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

REMINDER_SETTING = "ACTION_REMINDER_HOURS"        # not in CONFIG_THRESHOLD: read with a code fallback, no settings row added
REMINDER_FALLBACK = "24"                          # working assumption: one reminder per task per 24 h
ITEM_DONE = ("Done", "Dismissed")                 # saved statuses that leave the Top 5


def full_ts(value) -> str:
    """A stored TIMESTAMP as 'YYYY-MM-DD HH:MM:SS' (to_py shows midnight as a bare date)."""
    text = str(value)
    return text + " 00:00:00" if len(text) == 10 else text


def clean_body(body) -> str:
    """The comment text, trimmed; BadInput when empty."""
    if body is None or not str(body).strip():
        raise BadInput("A comment needs text")
    return str(body).strip()


# ---------------------------------------------------------------- saved items
def saved_latest() -> dict:
    """{(rule_code, entity_code): ACTION_ITEM row}, any action_date; the latest row (updated_at, created_at, id) decides."""
    rows = fetch("SELECT * FROM APP.ACTION_ITEM ORDER BY updated_at, created_at, action_id")
    return {(r["rule_code"], r["entity_code"]): r for r in rows}


def saved_by_id(action_id: str):
    """The ACTION_ITEM row with that id (any date), or None."""
    return fetch_one("SELECT * FROM APP.ACTION_ITEM WHERE action_id = ?", [action_id])


def save_open(action_date: str, row: dict) -> dict:
    """Insert the item as Open on first save (unique on date, rule, entity); returns the stored row."""
    stamp = clock.now()
    new = {"action_id": row["action_id"], "action_date": action_date, "rule_code": row["rule_code"],
           "entity_code": row["entity_code"], "title": row["title"], "owner_code": row["owner_code"], "kpi": row["kpi"],
           "status": "Open", "assigned_by": None, "assigned_to": None, "due_at": None, "task_id": None,
           "created_at": stamp, "updated_at": stamp, "completed_at": None}
    insert_once("APP.ACTION_ITEM", new, ["action_date", "rule_code", "entity_code"])
    return saved_by_id(row["action_id"])


def update_item(action_id: str, **cols) -> None:
    """Set columns on one ACTION_ITEM row and stamp updated_at."""
    cols["updated_at"] = clock.now()
    sets = ", ".join(f"{c} = ?" for c in cols)
    db.execute(f"UPDATE APP.ACTION_ITEM SET {sets} WHERE action_id = ?", list(cols.values()) + [action_id])


# ---------------------------------------------------------------- events
def add_event(ref_type: str, ref_id: str, event_type: str, actor: str, body=None, related_ref=None) -> dict:
    """Write one ACTION_EVENT row stamped with the demo clock; two events in one demo second get later seconds."""
    when = parse_ts(clock.now())
    while True:
        stamp = when.strftime(TS_FMT)
        row = {"event_id": next_id("AV", "APP.ACTION_EVENT", "event_id"), "ref_type": ref_type, "ref_id": ref_id,
               "event_type": event_type, "actor": actor, "body": body, "related_ref": related_ref, "created_at": stamp}
        if insert_once("APP.ACTION_EVENT", row, ["ref_type", "ref_id", "event_type", "actor", "created_at"]):
            return row
        when += timedelta(seconds=1)


def events(ref_type: str, ref_id: str, event_type: str) -> list:
    """Events of one kind on one action or task, oldest first (ties by event_id)."""
    return fetch("SELECT e.*, h.persona_name AS actor_name FROM APP.ACTION_EVENT e "
                 "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = e.actor "
                 "WHERE e.ref_type = ? AND e.ref_id = ? AND e.event_type = ? ORDER BY e.created_at, e.event_id",
                 [ref_type, ref_id, event_type])


def comment_row(e: dict) -> dict:
    """The public comment shape of block C (`action_comments`)."""
    return {"event_id": e["event_id"], "by": e["actor"], "by_name": e["actor_name"], "at": full_ts(e["created_at"]),
            "body": e["body"]}


def latest_comments(task_ids: list) -> dict:
    """{task_id: {"text","author","author_name","at"}} of the latest Comment event per task (one query for all ids)."""
    if not task_ids:
        return {}
    marks = ", ".join("?" for _ in task_ids)
    rows = fetch(f"SELECT e.*, h.persona_name AS actor_name FROM APP.ACTION_EVENT e "
                 f"JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = e.actor WHERE e.ref_type = 'Task' "
                 f"AND e.event_type = 'Comment' AND e.ref_id IN ({marks}) ORDER BY e.created_at, e.event_id", list(task_ids))
    return {r["ref_id"]: {"text": r["body"], "author": r["actor"], "author_name": r["actor_name"],
                          "at": full_ts(r["created_at"])} for r in rows}          # later rows overwrite earlier ones


def accepted_task_ids(task_ids: list) -> set:
    """Ids of tasks with an Accepted event."""
    if not task_ids:
        return set()
    marks = ", ".join("?" for _ in task_ids)
    rows = fetch(f"SELECT DISTINCT ref_id FROM APP.ACTION_EVENT WHERE ref_type = 'Task' AND event_type = 'Accepted' "
                 f"AND ref_id IN ({marks})", list(task_ids))
    return {r["ref_id"] for r in rows}


# ---------------------------------------------------------------- task side: remind, comment, accept
def reminder_hours() -> float:
    """Hours that must pass between two reminders of one task (setting ACTION_REMINDER_HOURS, fallback 24)."""
    return float(config_value(REMINDER_SETTING, REMINDER_FALLBACK))


def remind_task(task_id: str, actor_code: str) -> dict:
    """The assigner reminds the assignee: a nudge plus a Reminder event; refused when done or reminded inside the window."""
    task = tasks._task(task_id)
    if actor_code != task["assigned_by"]:
        raise NotAllowed("Only the person who assigned the task can remind about it")
    if task["status"] == "Done":
        raise InvalidState("Task is already done")
    now, hours = parse_ts(clock.now()), reminder_hours()
    last = fetch_one("SELECT MAX(created_at) AS at FROM APP.ACTION_EVENT WHERE ref_type = 'Task' AND ref_id = ? "
                     "AND event_type = 'Reminder'", [task_id])["at"]
    if last is not None and now - parse_ts(full_ts(last)) < timedelta(hours=hours):
        raise InvalidState(f"A reminder was already sent at {full_ts(last)}; wait {hours:g} hours between reminders")
    with db.transaction():                      # the nudge and the Reminder event together
        nudge = messages.send_nudge(actor_code, task["assigned_to"], f"Reminder: task '{task['title']}' is due {task['due_at']}.")
        event = add_event("Task", task_id, "Reminder", actor_code, None, nudge["message_id"])
    return {"task_id": task_id, "reminded": task["assigned_to"], "message_id": nudge["message_id"],
            "at": event["created_at"]}


def comment_task(task_id: str, actor_code: str, body: str) -> dict:
    """The assignee, assigner or current holder adds a comment to the task."""
    text = clean_body(body)
    tasks._assert_actor(tasks._task(task_id), actor_code)
    event = add_event("Task", task_id, "Comment", actor_code, text)
    return {"task_id": task_id, "event_id": event["event_id"], "by": actor_code, "at": event["created_at"], "body": text}


def accept_task(task_id: str, actor_code: str) -> dict:
    """The assignee accepts the task (the stored status stays Open; the display status becomes Accepted). Repeating is harmless."""
    task = tasks._task(task_id)
    if actor_code != task["assigned_to"]:
        raise NotAllowed("Only the person the task is assigned to can accept it")
    if task["status"] == "Done":
        raise InvalidState("Task is already done")
    if task_id in accepted_task_ids([task_id]):
        return {"task_id": task_id, "status": "Accepted", "at": events("Task", task_id, "Accepted")[0]["created_at"]}
    event = add_event("Task", task_id, "Accepted", actor_code)
    return {"task_id": task_id, "status": "Accepted", "at": event["created_at"]}
