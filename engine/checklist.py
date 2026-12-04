"""Daily checklist (CONTRACT 1.1): build at 07:30, tick live, team completion. No Streamlit imports.

Closing at 19:00 (open items -> Missed) is visits.close_day, run for everyone by jobs.py.
"""
from core import db
from engine import clock
from engine._util import bump, fetch, fetch_one, insert_once, next_id

SKIP_REASONS = ("Shop closed", "Owner not available", "Ran out of time", "Office / review work")


def tick(persona_code: str, item_type: str, ref_id: str, status: str, note=None, date=None):
    """Set one checklist item's status/note (no row = checklist not built yet, nothing to do).

    Updates only status columns, never the unique-key columns. Returns checklist_id or None.
    """
    day = date or clock.today()
    where = "checklist_date = ? AND persona_code = ? AND item_type = ? AND ref_id = ?"
    row = fetch_one(f"SELECT checklist_id FROM APP.DAILY_CHECKLIST WHERE {where}",
                    [day, persona_code, item_type, ref_id])
    if row is None:
        return None
    db.execute(f"UPDATE APP.DAILY_CHECKLIST SET status = ?, status_note = ?, updated_at = ? WHERE {where}",
               [status, note, clock.now(), day, persona_code, item_type, ref_id])
    return row["checklist_id"]


def _count(day, persona=None) -> int:
    sql, params = "SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE checklist_date = ?", [day]
    if persona:
        sql, params = sql + " AND persona_code = ?", params + [persona]
    return fetch_one(sql, params)["n"]


def _insert_visit_items(day: str, persona=None) -> int:
    """Insert the missing Visit items for the day (one set-based INSERT ... WHERE NOT EXISTS); returns created."""
    marks = ", ".join("?" for _ in SKIP_REASONS)
    who = " AND j.persona_code = ?" if persona else ""
    start = fetch_one("SELECT MAX(CAST(SUBSTR(checklist_id, 3) AS INTEGER)) AS n FROM APP.DAILY_CHECKLIST")["n"] or 0
    before = _count(day)
    db.execute(f"""
        INSERT INTO APP.DAILY_CHECKLIST (checklist_id, checklist_date, persona_code, item_type, ref_id, title,
               outlet_code, plan_seq, is_carry_over, due_at, status, status_note, updated_at)
        SELECT 'CK' || LPAD(CAST(? + ROW_NUMBER() OVER (ORDER BY j.persona_code, j.plan_seq, j.plan_id) AS VARCHAR), 6, '0'),
               j.plan_date, j.persona_code, 'Visit', j.plan_id, o.outlet_name, j.outlet_code, j.plan_seq,
               (j.source = 'Carry-over'), NULL,
               CASE WHEN j.visit_status = 'Visited' THEN 'Done'
                    WHEN j.visit_status = 'Missed' AND j.miss_reason LIKE 'Invalid visit%' THEN 'Flagged'
                    WHEN j.visit_status = 'Missed' AND j.miss_reason IN ({marks}) THEN 'Skipped'
                    WHEN j.visit_status = 'Missed' THEN 'Missed' ELSE 'Open' END,
               CASE WHEN j.visit_status = 'Missed' AND (j.miss_reason LIKE 'Invalid visit%'
                         OR j.miss_reason IN ({marks})) THEN j.miss_reason ELSE NULL END,
               ?
        FROM CORE.JOURNEY_PLAN j JOIN CORE.OUTLET_MASTER o ON o.outlet_code = j.outlet_code
        WHERE j.plan_date = ? AND j.visit_status <> 'Removed'{who}
          AND NOT EXISTS (SELECT 1 FROM APP.DAILY_CHECKLIST c WHERE c.checklist_date = j.plan_date
                          AND c.persona_code = j.persona_code AND c.item_type = 'Visit' AND c.ref_id = j.plan_id)
        """, [start, *SKIP_REASONS, *SKIP_REASONS, clock.now(), day] + ([persona] if persona else []))
    return _count(day) - before


def add_approval_item(persona_code, day, plan_header_id, title) -> bool:
    """Approval item for a Pending plan (TSE at build time, ASM after R6)."""
    return insert_once("APP.DAILY_CHECKLIST", _item(persona_code, day, "Approval", plan_header_id, title, None),
                       ["checklist_date", "persona_code", "item_type", "ref_id"])


def add_task_item(task: dict) -> bool:
    """Task item on the checklist of the assignee for the task's due day."""
    status = "Done" if task["status"] == "Done" else "Open"
    row = _item(task["assigned_to"], str(task["due_at"])[:10], "Task", task["task_id"], task["title"], task["due_at"])
    row["status"] = status
    return insert_once("APP.DAILY_CHECKLIST", row, ["checklist_date", "persona_code", "item_type", "ref_id"])


def _item(persona, day, item_type, ref_id, title, due_at) -> dict:
    """A DAILY_CHECKLIST row dict (non-visit items), status Open."""
    return {"checklist_id": next_id("CK", "APP.DAILY_CHECKLIST", "checklist_id"), "checklist_date": day,
            "persona_code": persona, "item_type": item_type, "ref_id": ref_id, "title": title,
            "outlet_code": None, "plan_seq": None, "is_carry_over": None, "due_at": due_at,
            "status": "Open", "status_note": None, "updated_at": clock.now()}


def build(day=None) -> int:
    """07:30 job: build the day's checklist for everyone (visits, approvals, tasks). Safe to run twice."""
    day = day or clock.today()
    candidates = fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE plan_date = ? "
                           "AND visit_status <> 'Removed'", [day])["n"]
    created = _insert_visit_items(day)
    bump("duplicates_skipped", candidates - created)
    for p in fetch("SELECT p.plan_header_id, p.needs_approval_from, h.persona_name FROM CORE.PLAN_HEADER p "
                     "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code "
                     "WHERE p.plan_date = ? AND p.plan_status = 'Pending' AND p.needs_approval_from IS NOT NULL", [day]):
        created += add_approval_item(p["needs_approval_from"], day, p["plan_header_id"],
                                     f"Approve plan for {p['persona_name']}")
    for t in fetch("SELECT task_id, title, assigned_to, due_at, status FROM APP.TASKS "
                     "WHERE CAST(due_at AS DATE) = ?", [day]):
        created += add_task_item(t)
    bump("checklist_items_created", created)
    return created


def sync_visits(persona_code: str, day: str) -> None:
    """After a plan edit: drop items of Removed outlets, add items for new ones and copy the new plan_seq onto the
    items (only if the day is built)."""
    if not _count(day, persona_code):
        return
    db.execute("DELETE FROM APP.DAILY_CHECKLIST WHERE checklist_date = ? AND persona_code = ? "
               "AND item_type = 'Visit' AND ref_id IN (SELECT plan_id FROM CORE.JOURNEY_PLAN "
               "WHERE plan_date = ? AND persona_code = ? AND visit_status = 'Removed')",
               [day, persona_code, day, persona_code])
    _insert_visit_items(day, persona_code)
    db.execute("UPDATE APP.DAILY_CHECKLIST SET plan_seq = (SELECT j.plan_seq FROM CORE.JOURNEY_PLAN j "
               "WHERE j.plan_id = ref_id) WHERE checklist_date = ? AND persona_code = ? "
               "AND item_type = 'Visit' AND ref_id IN (SELECT plan_id FROM CORE.JOURNEY_PLAN WHERE plan_date = ? "
               "AND persona_code = ?)", [day, persona_code, day, persona_code])


def team_completion(viewer_code: str, date=None) -> dict:
    """Leaders: items done / items total over everyone below the viewer for the day."""
    day = date or clock.today()
    r = fetch_one("SELECT COALESCE(SUM(k.items_total), 0) AS total, COALESCE(SUM(k.items_done), 0) AS done "
                  "FROM APP.V_TEAM_CHECKLIST k JOIN APP.V_SCOPE s ON s.persona_code = k.persona_code "
                  "WHERE s.viewer_code = ? AND s.persona_code <> s.viewer_code AND k.checklist_date = ?",
                  [viewer_code, day])
    pct = round(r["done"] / r["total"], 2) if r["total"] else None
    return {"date": day, "items_total": int(r["total"]), "items_done": int(r["done"]), "completion_pct": pct}
