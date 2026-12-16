"""Reset the saved actions only (A18): python -m loader.reset_actions

For the tasks that were created from an action (ACTION_ITEM.task_id, and every task named by an Assigned event of a saved
action, so all tasks of a multi-assigned action) it removes, in this order:
1. the rows that point at those task ids: APP.NOTIFICATIONS (ref_type 'Task'), APP.DAILY_CHECKLIST (item_type 'Task') and
   APP.ESCALATION_LOG (subject_type 'Task'), plus what hangs off those escalations by their own keys: later steps
   (subject_type 'Escalation', subject_id = an escalation id of the chain), their notifications (ref_type 'Escalation') and
   their emails (APP.EMAIL_LOG);
2. the tasks themselves (APP.TASKS);
3. APP.ACTION_EVENT and APP.ACTION_ITEM.
Seed tasks are never listed in ACTION_ITEM, so nothing that points at a seed task is touched. The table names are fixed
below: no argument takes a table name, and no CORE row and no other table is changed. Prints the count removed per table.
"""
from core import db

ACTION_TABLES = ("APP.ACTION_EVENT", "APP.ACTION_ITEM")                 # emptied last, in this order
MAX_CHAIN = 10                                                           # R3 hops stop at GT001, so a chain is short


def _marks(ids: list) -> str:
    """'(?, ?, ?)' for a non-empty list."""
    return "(" + ", ".join("?" for _ in ids) + ")"


def _count(sql: str, params=None) -> int:
    """One COUNT(*) value."""
    return int(db.query(sql, params).iloc[0, 0])


def _column(sql: str, params=None) -> list:
    """The first column of a query as a list."""
    return [r for r in db.query(sql, params).iloc[:, 0].tolist() if r is not None]


def action_task_ids() -> list:
    """Task ids made from actions: ACTION_ITEM.task_id plus every task named by an Assigned event of a saved action.

    The guard: an Assigned event counts only when its ref_id is an action present in ACTION_ITEM. Seed tasks are never listed.
    """
    first = _column("SELECT task_id FROM APP.ACTION_ITEM WHERE task_id IS NOT NULL")
    extra = _column("SELECT e.related_ref FROM APP.ACTION_EVENT e JOIN APP.ACTION_ITEM i ON i.action_id = e.ref_id "
                    "WHERE e.ref_type = 'Action' AND e.event_type = 'Assigned' AND e.related_ref IS NOT NULL")
    return sorted(set(first) | set(extra))


def escalation_chain(task_ids: list) -> list:
    """Escalation ids about those tasks and every later step of their chain (subject_type 'Escalation')."""
    if not task_ids:
        return []
    found = _column(f"SELECT escalation_id FROM APP.ESCALATION_LOG WHERE subject_type = 'Task' AND subject_id IN {_marks(task_ids)}", task_ids)
    frontier = list(found)
    for _ in range(MAX_CHAIN):
        if not frontier:
            return sorted(found)
        frontier = [e for e in _column("SELECT escalation_id FROM APP.ESCALATION_LOG WHERE subject_type = 'Escalation' "
                                       f"AND subject_id IN {_marks(frontier)}", frontier) if e not in found]
        found += frontier
    raise RuntimeError(f"escalation chain longer than {MAX_CHAIN} steps: nothing was deleted")


def email_ids(escalation_ids: list) -> list:
    """Emails of those escalations: the email_id on the log row, or an 'Escalation' email whose trigger_ref is the escalation id."""
    if not escalation_ids:
        return []
    marks = _marks(escalation_ids)
    got = _column(f"SELECT email_id FROM APP.ESCALATION_LOG WHERE escalation_id IN {marks}", escalation_ids)
    got += _column(f"SELECT email_id FROM APP.EMAIL_LOG WHERE trigger_type = 'Escalation' AND trigger_ref IN {marks}", escalation_ids)
    return sorted(set(got))


def dependents(task_ids: list) -> dict:
    """{table: (where clause, params)} of every row that goes with the tasks, from the collected ids."""
    esc = escalation_chain(task_ids)
    mails = email_ids(esc)
    out = {}
    if task_ids:
        out["APP.NOTIFICATIONS"] = [(f"ref_type = 'Task' AND ref_id IN {_marks(task_ids)}", task_ids)]
        out["APP.DAILY_CHECKLIST"] = [(f"item_type = 'Task' AND ref_id IN {_marks(task_ids)}", task_ids)]
        out["APP.TASKS"] = [(f"task_id IN {_marks(task_ids)}", task_ids)]
    if esc:
        out["APP.NOTIFICATIONS"].append((f"ref_type = 'Escalation' AND ref_id IN {_marks(esc)}", esc))
        out["APP.ESCALATION_LOG"] = [(f"escalation_id IN {_marks(esc)}", esc)]
    if mails:
        out["APP.EMAIL_LOG"] = [(f"email_id IN {_marks(mails)}", mails)]
    return out


def counts() -> dict:
    """Row counts of the two action tables."""
    return {t: _count(f"SELECT COUNT(*) FROM {t}") for t in ACTION_TABLES}


def reset() -> dict:
    """Do the reset; return {'before', 'after', 'removed': {table: n}, 'tasks_removed': n, 'left_behind': {...}}."""
    before, task_ids = counts(), action_task_ids()
    plan = dependents(task_ids)                                    # everything is collected before the first delete
    removed = {}
    for table in ("APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.ESCALATION_LOG", "APP.EMAIL_LOG", "APP.TASKS"):
        removed[table] = 0
        for where, params in plan.get(table, []):
            removed[table] += _count(f"SELECT COUNT(*) FROM {table} WHERE {where}", params)
    for table in ("APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.ESCALATION_LOG", "APP.EMAIL_LOG", "APP.TASKS"):
        for where, params in plan.get(table, []):
            db.execute(f"DELETE FROM {table} WHERE {where}", params)
    for table in ACTION_TABLES:
        removed[table] = before[table]
        db.execute(f"DELETE FROM {table}")
    left = {t: sum(_count(f"SELECT COUNT(*) FROM {t} WHERE {w}", p) for w, p in plan.get(t, []))
            for t in ("APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.ESCALATION_LOG", "APP.EMAIL_LOG", "APP.TASKS")}
    return {"before": before, "after": counts(), "removed": removed, "tasks_removed": removed["APP.TASKS"], "left_behind": left}


if __name__ == "__main__":
    res = reset()
    for table, n in res["removed"].items():
        print(f"{table}: {n} rows removed")
    print("Still pointing at a removed task: " + ", ".join(f"{k} {v}" for k, v in res["left_behind"].items()))
    print(f"DB_MODE={db.get_mode()}")
