"""Next-day plans: pending list, approve / edit / reject, and the 19:00 re-plan (CONTRACT 3.4)."""
from collections import defaultdict

from core import db
from engine import checklist, clock, notifications, replan
from engine._util import (bump, config_float, fetch, fetch_one, haversine_m, insert_once, next_id, parse_date)
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound


# ---------------------------------------------------------------- lookups
def _header(plan_header_id: str) -> dict:
    row = fetch_one("SELECT p.*, h.persona_name AS dsr_name FROM CORE.PLAN_HEADER p "
                    "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code "
                    "WHERE p.plan_header_id = ?", [plan_header_id])
    if row is None:
        raise NotFound(f"Unknown plan {plan_header_id}")
    return row


def _escalated_to(plan_header_id: str):
    r = fetch_one("SELECT to_persona FROM APP.ESCALATION_LOG WHERE rule_code = 'R6' AND subject_type = 'Plan' "
                  "AND subject_id = ?", [plan_header_id])
    return r["to_persona"] if r else None


def _outlets(plan_header_id: str) -> list:
    return fetch("SELECT j.plan_id, j.outlet_code, o.outlet_name, o.outlet_class, j.plan_seq, j.source, "
                 "j.carry_from_beat, j.priority_score, j.visit_status FROM CORE.JOURNEY_PLAN j "
                 "JOIN CORE.OUTLET_MASTER o ON o.outlet_code = j.outlet_code "
                 "WHERE j.plan_header_id = ? AND j.visit_status <> 'Removed' ORDER BY j.plan_seq", [plan_header_id])


def _assert_can_act(plan: dict, who: str) -> None:
    """Pending plan only; the plan's TSE, or the ASM it was escalated to."""
    if plan["plan_status"] != "Pending":
        raise InvalidState(f"Plan is already {plan['plan_status']}")
    if who not in (plan["needs_approval_from"], _escalated_to(plan["plan_header_id"])):
        raise NotAllowed("You cannot approve this plan")


def pending_plans(viewer_code: str) -> list:
    """Pending plans in the viewer's scope that the viewer can act on (TSE, or ASM after R6), outlets included."""
    rows = fetch("SELECT p.plan_header_id FROM CORE.PLAN_HEADER p JOIN APP.V_SCOPE s ON s.persona_code = p.persona_code "
                 "AND s.viewer_code = ? WHERE p.plan_status = 'Pending' AND (p.needs_approval_from = ? OR EXISTS "
                 "(SELECT 1 FROM APP.ESCALATION_LOG e WHERE e.rule_code = 'R6' AND e.subject_type = 'Plan' "
                 "AND e.subject_id = p.plan_header_id AND e.to_persona = ?)) ORDER BY p.plan_date, p.persona_code",
                 [viewer_code, viewer_code, viewer_code])
    out = []
    for r in rows:
        p = _header(r["plan_header_id"])
        out.append({"plan_header_id": p["plan_header_id"], "plan_date": p["plan_date"][:10],
                    "dsr_code": p["persona_code"], "dsr_name": p["dsr_name"], "beat_code": p["beat_code"],
                    "total_outlets": p["total_outlets"], "carry_outlets": p["carry_outlets"],
                    "needs_approval_from": p["needs_approval_from"],
                    "escalated_to": _escalated_to(p["plan_header_id"]), "outlets": _outlets(p["plan_header_id"])})
    return out


def _assert_in_scope(plan: dict, viewer_code: str, allow_self=True) -> None:
    ok = fetch_one("SELECT is_self FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ?",
                   [viewer_code, plan["persona_code"]])
    if ok is None or (ok["is_self"] and not allow_self):
        raise NotAllowed("This plan is outside your team")


def plan_detail(plan_header_id: str, viewer_code: str) -> dict:
    """Read-only view of one plan for anyone in scope (the DSR themself or a leader above): header + outlets
    with source, carry_from_beat, priority_score and outlet_class. Out of scope -> NotAllowed."""
    p = _header(plan_header_id)
    _assert_in_scope(p, viewer_code)
    return {"plan_header_id": p["plan_header_id"], "plan_date": str(p["plan_date"])[:10], "dsr_code": p["persona_code"],
            "dsr_name": p["dsr_name"], "beat_code": p["beat_code"], "status": p["plan_status"],
            "total_outlets": p["total_outlets"], "carry_outlets": p["carry_outlets"],
            "needs_approval_from": p["needs_approval_from"], "escalated_to": _escalated_to(plan_header_id),
            "outlets": _outlets(plan_header_id)}


def addable_outlets(plan_header_id: str, viewer_code: str) -> list:
    """Outlets an approver may add: the DSR's own outlets (OUTLET_MASTER.dsr_code), not closed for good and not
    already in the plan. Viewer must be above the DSR (V_SCOPE, not self)."""
    p = _header(plan_header_id)
    _assert_in_scope(p, viewer_code, allow_self=False)
    return fetch("SELECT o.outlet_code, o.outlet_name, o.outlet_class, o.beat_code FROM CORE.OUTLET_MASTER o "
                 "WHERE o.dsr_code = ? AND o.permanently_closed = FALSE AND o.outlet_code NOT IN "
                 "(SELECT j.outlet_code FROM CORE.JOURNEY_PLAN j WHERE j.plan_header_id = ? AND j.visit_status <> 'Removed') "
                 "ORDER BY o.beat_code, o.route_seq", [p["persona_code"], plan_header_id])


# ---------------------------------------------------------------- actions
def _log(plan: dict, action: str, by: str, note=None) -> None:
    """One PLAN_APPROVAL_LOG row."""
    insert_once("APP.PLAN_APPROVAL_LOG", {
        "approval_id": next_id("AP", "APP.PLAN_APPROVAL_LOG", "approval_id"), "plan_header_id": plan["plan_header_id"],
        "plan_date": str(plan["plan_date"])[:10], "dsr_code": plan["persona_code"], "action": action,
        "acted_by": by, "acted_at": clock.now(), "note": note},
        ["plan_header_id", "action", "acted_by", "acted_at"])


def _tick_approvals(plan: dict, approver: str, status_note: str) -> None:
    """Approval checklist items of everyone who could act -> Done."""
    for who in {plan["needs_approval_from"], _escalated_to(plan["plan_header_id"]), approver} - {None}:
        checklist.tick(who, "Approval", plan["plan_header_id"], "Done", status_note, str(plan["plan_date"])[:10])


def _recount(plan_header_id: str) -> int:
    """Recompute total / beat / carry counts on the header from the live rows; returns total."""
    c = fetch_one("SELECT COUNT(*) AS total, "
                  "SUM(CASE WHEN source = 'Carry-over' THEN 1 ELSE 0 END) AS carry, "
                  "SUM(CASE WHEN source = 'Beat' THEN 1 ELSE 0 END) AS beat FROM CORE.JOURNEY_PLAN "
                  "WHERE plan_header_id = ? AND visit_status <> 'Removed'", [plan_header_id])
    db.execute("UPDATE CORE.PLAN_HEADER SET total_outlets = ?, carry_outlets = ?, beat_outlets = ? "
               "WHERE plan_header_id = ?", [c["total"], c["carry"] or 0, c["beat"] or 0, plan_header_id])
    return c["total"]


def _activate(plan: dict, approver: str, action: str, note=None) -> dict:
    """Approve the plan (shared by approve and edit): status, rows Open, log, DSR notification, checklist."""
    stamp = clock.now()
    db.execute("UPDATE CORE.PLAN_HEADER SET plan_status = 'Approved', approved_by = ?, approved_at = ? "
               "WHERE plan_header_id = ?", [approver, stamp, plan["plan_header_id"]])
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Open', miss_reason = NULL "
               "WHERE plan_header_id = ? AND visit_status = 'Awaiting approval'", [plan["plan_header_id"]])
    _log(plan, action, approver, note)
    notifications.add(plan["persona_code"], "Plan", "Your plan is approved",
                      f"{approver} {action.lower()} your plan for {str(plan['plan_date'])[:10]}. You can check in now.",
                      "Plan", plan["plan_header_id"])
    _tick_approvals(plan, approver, action)
    return {"plan_header_id": plan["plan_header_id"], "status": "Approved", "approved_by": approver,
            "approved_at": stamp}


def approve_plan(plan_header_id, approver_code, note=None) -> dict:
    """Approve as it is: status Approved, rows Awaiting approval -> Open, log, DSR notified, DSR unlocked."""
    plan = _header(plan_header_id)
    _assert_can_act(plan, approver_code)
    return _activate(plan, approver_code, "Approved", note)


def edit_plan(plan_header_id, approver_code, remove=(), add=(), order=None, note=None) -> dict:
    """Remove / add / reorder outlets, then approve (action Edited). Cap = REPLAN_CAP."""
    plan = _header(plan_header_id)
    _assert_can_act(plan, approver_code)
    remove, add = list(remove or []), list(add or [])
    rows = _outlets(plan_header_id)
    current = {r["outlet_code"]: r for r in rows}
    _validate_edit(current, remove, add, order, plan["persona_code"])
    for code in remove:
        db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Removed' WHERE plan_header_id = ? "
                   "AND outlet_code = ? AND visit_status <> 'Removed'", [plan_header_id, code])
    seq = max([r["plan_seq"] for r in rows] + [0])
    for code in add:
        seq += 1
        insert_once("CORE.JOURNEY_PLAN", {
            "plan_id": next_id("JP", "CORE.JOURNEY_PLAN", "plan_id", 7), "plan_header_id": plan_header_id,
            "plan_date": str(plan["plan_date"])[:10], "persona_code": plan["persona_code"], "role": "DSR",
            "beat_code": plan["beat_code"], "outlet_code": code, "plan_seq": seq, "source": "Approver add",
            "carry_from_beat": None, "priority_score": None, "visit_status": "Open", "miss_reason": None,
            "visit_id": None, "joint_with": None}, ["plan_id"])
    _renumber(plan_header_id, order)
    total = _recount(plan_header_id)
    summary = f"removed={','.join(remove)}; added={','.join(add)}" + (f"; {note}" if note else "")
    _activate(plan, approver_code, "Edited", summary)
    checklist.sync_visits(plan["persona_code"], str(plan["plan_date"])[:10])
    return {"plan_header_id": plan_header_id, "status": "Approved", "total_outlets": total, "action": "Edited"}


def _renumber(plan_header_id: str, order) -> None:
    """Give the live rows plan_seq 1..n: in `order` if given, else in their current sequence (closes gaps)."""
    live = fetch("SELECT outlet_code FROM CORE.JOURNEY_PLAN WHERE plan_header_id = ? AND visit_status <> 'Removed' "
                 "ORDER BY plan_seq, plan_id", [plan_header_id])
    codes = [r["outlet_code"] for r in live]
    if order:
        codes = list(order)
    for i, code in enumerate(codes, 1):
        db.execute("UPDATE CORE.JOURNEY_PLAN SET plan_seq = ? WHERE plan_header_id = ? AND outlet_code = ? "
                   "AND visit_status <> 'Removed'", [i, plan_header_id, code])


def _validate_edit(current: dict, remove: list, add: list, order, dsr_code: str) -> None:
    """Check an edit (cap, own outlets only, no duplicates); raise BadInput if wrong."""
    for code in remove:
        if code not in current:
            raise BadInput(f"{code} is not in this plan")
        if current[code]["visit_status"] in ("Visited", "Missed"):
            raise BadInput(f"{code} was already visited or closed and cannot be removed")
    for code in add:
        known = fetch_one("SELECT permanently_closed, dsr_code FROM CORE.OUTLET_MASTER WHERE outlet_code = ?", [code])
        if known is None:
            raise BadInput(f"Unknown outlet {code}")
        if known["dsr_code"] != dsr_code:
            raise BadInput(f"{code} does not belong to {dsr_code}'s beats")
        if known["permanently_closed"]:
            raise BadInput(f"{code} is permanently closed")
        if code in current and code not in remove:
            raise BadInput(f"{code} is already in this plan")
    if len(set(add)) != len(add):
        raise BadInput("An outlet was added twice")
    final = [c for c in current if c not in remove] + add
    cap = int(config_float("REPLAN_CAP"))
    if len(final) > cap:
        raise BadInput(f"A plan can have at most {cap} outlets (this one would have {len(final)})")
    if order is not None and sorted(order) != sorted(final):
        raise BadInput("order must list exactly the outlets of the edited plan")


def reject_plan(plan_header_id, approver_code, note) -> dict:
    """Reject: carry-overs removed, plan falls back to the original beat, status Rejected, DSR can check in."""
    if not note or not str(note).strip():
        raise BadInput("A reject note is required")
    plan = _header(plan_header_id)
    _assert_can_act(plan, approver_code)
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Removed' WHERE plan_header_id = ? "
               "AND source <> 'Beat' AND visit_status IN ('Awaiting approval', 'Open')", [plan_header_id])
    db.execute("UPDATE CORE.JOURNEY_PLAN SET visit_status = 'Open', miss_reason = NULL WHERE plan_header_id = ? "
               "AND visit_status = 'Awaiting approval'", [plan_header_id])
    db.execute("UPDATE CORE.PLAN_HEADER SET plan_status = 'Rejected' WHERE plan_header_id = ?", [plan_header_id])
    total = _recount(plan_header_id)
    _log(plan, "Rejected", approver_code, note)
    notifications.add(plan["persona_code"], "Plan", "Your plan was rejected",
                      f"{approver_code} sent you back to your original beat: {note}", "Plan", plan_header_id)
    _tick_approvals(plan, approver_code, "Rejected")
    checklist.sync_visits(plan["persona_code"], str(plan["plan_date"])[:10])
    return {"plan_header_id": plan_header_id, "status": "Rejected", "total_outlets": total}


def notify_pending(day: str) -> None:
    """07:30 job: tell each approver about Pending plans for the day (or earlier)."""
    for p in fetch("SELECT p.plan_header_id, p.needs_approval_from, h.persona_name FROM CORE.PLAN_HEADER p "
                   "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code WHERE p.plan_date <= ? "
                   "AND p.plan_status = 'Pending' AND p.needs_approval_from IS NOT NULL", [day]):
        notifications.add(p["needs_approval_from"], "Plan", "Plan waiting for your approval",
                          f"Plan for {p['persona_name']} needs your approval before they can check in.",
                          "Plan", p["plan_header_id"])


# ---------------------------------------------------------------- 19:00 re-plan
def _history(fallback):
    """last_valid / last_bill dicts for engine.replan (date objects; fallback for outlets never seen)."""
    last_valid, last_bill = defaultdict(lambda: fallback), defaultdict(lambda: fallback)
    for r in fetch("SELECT outlet_code, MAX(visit_date) AS d FROM CORE.VISIT_LOG WHERE is_genuine = TRUE "
                   "GROUP BY outlet_code"):
        last_valid[r["outlet_code"]] = parse_date(r["d"])
    for r in fetch("SELECT outlet_code, MAX(invoice_date) AS d FROM CORE.INVOICE_LINE GROUP BY outlet_code"):
        last_bill[r["outlet_code"]] = parse_date(r["d"])
    return last_valid, last_bill


def _missed_month(today, nxt) -> dict:
    """Times each outlet was Missed this month (cleared when tomorrow starts a new month, like the generator)."""
    if nxt.month != today.month:
        return {}
    rows = fetch("SELECT outlet_code, COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE visit_status = 'Missed' "
                 "AND role = 'DSR' AND plan_date >= ? AND plan_date <= ? GROUP BY outlet_code",
                 [today.replace(day=1).isoformat(), today.isoformat()])
    return {r["outlet_code"]: r["n"] for r in rows}


def _thresholds() -> dict:
    """The CONFIG_THRESHOLD values engine.replan needs."""
    t = {k: config_float(k) for k in ("SCORE_W_CLASS_A", "SCORE_W_CLASS_B", "SCORE_W_CLASS_C", "CARRY_RADIUS_KM")}
    t["REPLAN_CAP"] = int(config_float("REPLAN_CAP"))
    return t


def replan_all() -> int:
    """19:00: build tomorrow's plan for every DSR (carry-overs first, cap, radius); returns plans created."""
    today = parse_date(clock.today())
    nxt_row = fetch_one("SELECT MIN(cal_date) AS d FROM CORE.CALENDAR WHERE is_working_day = TRUE AND cal_date > ?",
                        [today.isoformat()])
    if nxt_row is None or nxt_row["d"] is None:
        return 0
    nxt = parse_date(nxt_row["d"])
    outlets = {o["outlet_code"]: o for o in fetch(
        "SELECT outlet_code, outlet_class, beat_code, route_seq, latitude, longitude, permanently_closed "
        "FROM CORE.OUTLET_MASTER")}
    excluded = {c for c, o in outlets.items() if o["permanently_closed"]}
    last_valid, last_bill = _history(parse_date(fetch_one("SELECT MIN(cal_date) AS d FROM CORE.CALENDAR")["d"]))
    ctx = {"outlets": outlets, "excluded": excluded, "last_valid": last_valid, "last_bill": last_bill,
           "missed_month": _missed_month(today, nxt), "T": _thresholds()}
    created = 0
    for dsr in fetch("SELECT persona_code, tse_code FROM CORE.HIERARCHY_MASTER WHERE role = 'DSR' "
                     "ORDER BY persona_code"):
        created += _replan_one(dsr, today, nxt, ctx)
    bump("plans_created", created)
    return created


def _replan_one(dsr: dict, today, nxt, ctx: dict) -> int:
    """Create tomorrow's plan for one DSR unless it already exists; returns 1 if created."""
    code = dsr["persona_code"]
    if fetch_one("SELECT 1 AS ok FROM CORE.PLAN_HEADER WHERE persona_code = ? AND plan_date = ?",
                 [code, nxt.isoformat()]):
        bump("duplicates_skipped")
        return 0
    beat = fetch_one("SELECT beat_code, centre_lat, centre_lon FROM CORE.BEAT_MASTER WHERE dsr_code = ? "
                     "AND weekday_iso = ?", [code, nxt.isoweekday()])
    if beat is None:
        return 0
    missed = [r["outlet_code"] for r in fetch(
        "SELECT outlet_code FROM CORE.JOURNEY_PLAN WHERE persona_code = ? AND plan_date = ? "
        "AND visit_status = 'Missed' ORDER BY plan_seq", [code, today.isoformat()])]
    beat_outlets = [o for o in ctx["outlets"].values() if o["beat_code"] == beat["beat_code"]]
    rows, status, dropped = replan.build_next_plan(
        beat, beat_outlets, missed, ctx["outlets"], nxt, ctx["last_valid"], ctx["last_bill"], ctx["missed_month"],
        ctx["excluded"], T=ctx["T"], haversine_m=haversine_m)
    header = _write_plan(code, dsr["tse_code"], nxt, beat["beat_code"], rows, status)
    for out_code, why in dropped:
        insert_once("CORE.CARRY_DROPPED", {"close_date": today.isoformat(), "dsr_code": code,
                                           "outlet_code": out_code, "reason": why},
                    ["close_date", "dsr_code", "outlet_code"])
    if status == "Pending":
        notifications.add(dsr["tse_code"], "Plan", "Plan waiting for your approval",
                          f"{code}'s plan for {nxt.isoformat()} has carry-over outlets and needs your approval.",
                          "Plan", header)
    return 1


def _write_plan(dsr: str, tse: str, day, beat_code: str, rows: list, status: str) -> str:
    """Insert PLAN_HEADER, JOURNEY_PLAN rows and the 'Submitted' log row; returns plan_header_id."""
    pending = status == "Pending"
    header = next_id("PH", "CORE.PLAN_HEADER", "plan_header_id", 6)
    insert_once("CORE.PLAN_HEADER", {
        "plan_header_id": header, "plan_date": day.isoformat(), "persona_code": dsr, "role": "DSR",
        "beat_code": beat_code, "total_outlets": len(rows),
        "beat_outlets": sum(r["source"] == "Beat" for r in rows),
        "carry_outlets": sum(r["source"] == "Carry-over" for r in rows), "plan_status": status,
        "needs_approval_from": tse if pending else None, "approved_by": None, "approved_at": None,
        "created_at": clock.now()}, ["persona_code", "plan_date"])
    first_id = int(next_id("JP", "CORE.JOURNEY_PLAN", "plan_id", 7)[2:])
    for i, r in enumerate(rows, 1):
        waiting = pending and r["source"] == "Carry-over"
        insert_once("CORE.JOURNEY_PLAN", {
            "plan_id": f"JP{first_id + i - 1:07d}", "plan_header_id": header, "plan_date": day.isoformat(),
            "persona_code": dsr, "role": "DSR", "beat_code": beat_code, "outlet_code": r["outlet_code"],
            "plan_seq": i, "source": r["source"], "carry_from_beat": r["carry_from_beat"],
            "priority_score": r["priority_score"],
            "visit_status": "Awaiting approval" if waiting else "Open",
            "miss_reason": "Carry-over awaiting TSE approval" if waiting else None,
            "visit_id": None, "joint_with": None}, ["plan_id"])
    _log({"plan_header_id": header, "plan_date": day.isoformat(), "persona_code": dsr}, "Submitted", "SYSTEM",
         f"{len(rows)} outlets, status {status}")
    return header
