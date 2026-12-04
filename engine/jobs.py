"""The three demo-clock jobs, run from the Head of GT admin page (CONTRACT 3.9). Idempotent."""
from engine import checklist, clock, escalation, plans, visits
from engine._util import TALLY, fetch, reset_tally
from engine.errors import BadInput, InvalidState, NotAllowed

JOB_TIMES = {"0730": (7, 30), "1100": (11, 0), "1900": (19, 0)}


def _close_everyone() -> list:
    """19:00: open items -> Missed for every person. Returns the people skipped because a visit is still open."""
    skipped = []
    for p in fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER ORDER BY persona_code"):
        try:
            visits.close_day(p["persona_code"])
        except InvalidState:
            skipped.append(p["persona_code"])
    return skipped


def run_job(job: str, viewer_code: str) -> dict:
    """Run '0730' | '1100' | '1900' (GT001 only); the clock moves forward to that time of today, never back."""
    if viewer_code != "GT001":
        raise NotAllowed("Only the Head of GT can run jobs")
    if job not in JOB_TIMES:
        raise BadInput("job must be '0730', '1100' or '1900'")
    clock.advance_to(*JOB_TIMES[job])
    reset_tally()
    day, not_closed = clock.today(), []
    if job == "0730":
        checklist.build(day)
        plans.notify_pending(day)
        escalation.rule_r6()
    elif job == "1100":
        escalation.rule_r4()
    else:
        escalation.rule_r5_day()
        not_closed = _close_everyone()
        plans.replan_all()
    escalation.sweep_common()
    return {"job": job, "ran_at": clock.now(),
            "checklist_items_created": TALLY["checklist_items_created"],
            "escalations_created": TALLY["escalations_created"],
            "emails": {k: TALLY[f"email_{k}"] for k in ("Sent", "Skipped", "Failed")},
            "notifications_created": TALLY["notifications_created"],
            "duplicates_skipped": TALLY["duplicates_skipped"], "not_closed": not_closed}
