"""Reset the saved actions only (A18): python -m loader.reset_actions

Removes the tasks that were created from an action (task_id listed in APP.ACTION_ITEM), then empties APP.ACTION_EVENT and
APP.ACTION_ITEM. Seed tasks are never listed in ACTION_ITEM, so they stay. The table names are fixed below: no argument
takes a table name, and nothing else is touched (no CORE row, no other APP table).
Rows that point at a removed task (notifications, checklist items, escalations) are NOT removed: they are counted and printed.
"""
from core import db

ACTION_TABLES = ("APP.ACTION_EVENT", "APP.ACTION_ITEM")                 # emptied in this order
_FROM_ACTIONS = "(SELECT task_id FROM APP.ACTION_ITEM WHERE task_id IS NOT NULL)"


def _count(sql: str) -> int:
    """One COUNT(*) value."""
    return int(db.query(sql).iloc[0, 0])


def counts() -> dict:
    """Row counts of the two action tables and of the tasks that came from an action."""
    out = {t: _count(f"SELECT COUNT(*) FROM {t}") for t in ACTION_TABLES}
    out["APP.TASKS (from actions)"] = _count(f"SELECT COUNT(*) FROM APP.TASKS WHERE task_id IN {_FROM_ACTIONS}")
    return out


def left_behind() -> dict:
    """Rows that point at a task that the reset removes (they stay, as orphans)."""
    return {
        "notifications": _count(f"SELECT COUNT(*) FROM APP.NOTIFICATIONS WHERE ref_type = 'Task' AND ref_id IN {_FROM_ACTIONS}"),
        "checklist items": _count(f"SELECT COUNT(*) FROM APP.DAILY_CHECKLIST WHERE item_type = 'Task' AND ref_id IN {_FROM_ACTIONS}"),
        "escalations": _count(f"SELECT COUNT(*) FROM APP.ESCALATION_LOG WHERE subject_type = 'Task' AND subject_id IN {_FROM_ACTIONS}"),
    }


def reset() -> dict:
    """Do the reset; return {'before': counts, 'after': counts, 'tasks_removed': n, 'left_behind': {...}}."""
    before, orphans = counts(), left_behind()
    removed = before["APP.TASKS (from actions)"]
    db.execute(f"DELETE FROM APP.TASKS WHERE task_id IN {_FROM_ACTIONS}")
    for table in ACTION_TABLES:
        db.execute(f"DELETE FROM {table}")
    return {"before": before, "after": counts(), "tasks_removed": removed, "left_behind": orphans}


if __name__ == "__main__":
    res = reset()
    print(f"Tasks removed (created from actions): {res['tasks_removed']}")
    for table in ACTION_TABLES:
        print(f"{table}: {res['before'][table]} rows before, {res['after'][table]} after")
    print("Left in place, pointing at a removed task: " + ", ".join(f"{k} {v}" for k, v in res["left_behind"].items()))
    print(f"DB_MODE={db.get_mode()}")
