"""Automatic escalation R1-R6 (CONTRACT 1.6/1.7). Rules and delays come from ESCALATION_RULE / CONFIG_THRESHOLD.

Each escalation = ESCALATION_LOG row + NOTIFICATIONS for subject_persona and to_persona + EMAIL_LOG row
(only when the rule channel is Email; R4 is notification-only). Safe to run twice: the log key
(rule_code, subject_type, subject_id, step) stops duplicates.

"Resolved" (proposed, awaiting manager confirmation of R1-R6): task Done, plan no longer Pending,
nudge acknowledged, or - for day issues (R4/R5) - the holder has read the escalation notification.
"""
from datetime import datetime, time, timedelta

from core import db
from engine import checklist, clock, emailer, notifications
from engine._util import TS_FMT, bump, config_value, fetch, fetch_one, insert_once, next_id, parse_date

# R6 deadline: a next-day plan must be approved by 07:30. There is no CONFIG_THRESHOLD key for it yet.
APPROVAL_DEADLINE = time(7, 30)
NO_FOLLOW_UP = ("R4",)          # R3 never pushes R4 up (notification-only)


# ---------------------------------------------------------------- helpers
def _rule(code: str):
    """The active rule row, or None when missing or switched off."""
    r = fetch_one("SELECT rule_code, after_hours, channel, is_active FROM APP.ESCALATION_RULE WHERE rule_code = ?",
                  [code])
    return r if r and r["is_active"] else None


def _manager(persona_code: str):
    r = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [persona_code])
    return r["reports_to"] if r else None


def _name(persona_code: str) -> str:
    r = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [persona_code])
    return r["persona_name"] if r else persona_code


def _cutoff(hours: float) -> str:
    """Timestamp text of now minus `hours` (rows older than this are due)."""
    return (clock.now_dt() - timedelta(hours=hours)).strftime(TS_FMT)


def raise_escalation(rule_code, subject_type, subject_id, subject_persona, from_persona, to_persona,
                     step, reason, channel="Email", title=None) -> dict:
    """Write one escalation (log + notifications for both people + email if channel is Email).

    Returns {"created": False} when the same (rule, subject, step) was already escalated.
    """
    esc_id = next_id("ES", "APP.ESCALATION_LOG", "escalation_id")
    row = {"escalation_id": esc_id, "rule_code": rule_code, "escalated_at": clock.now(),
           "subject_type": subject_type, "subject_id": subject_id, "subject_persona": subject_persona,
           "from_persona": from_persona, "to_persona": to_persona, "step": step, "reason": reason,
           "status": "Open", "resolved_at": None, "email_id": None}
    if not insert_once("APP.ESCALATION_LOG", row, ["rule_code", "subject_type", "subject_id", "step"]):
        return {"created": False}
    bump("escalations_created")
    title = title or f"Escalation {rule_code}"
    for person in dict.fromkeys([subject_persona, to_persona]):
        notifications.add(person, "Escalation", title, reason, "Escalation", esc_id)
    email_id = None
    if channel == "Email":
        email_id = emailer.send_email("Escalation", esc_id, to_persona, title, reason)["email_id"]
        db.execute("UPDATE APP.ESCALATION_LOG SET email_id = ? WHERE escalation_id = ?", [email_id, esc_id])
    return {"created": True, "escalation_id": esc_id, "email_id": email_id}


# ---------------------------------------------------------------- resolution
def _escalation(esc_id: str):
    return fetch_one("SELECT * FROM APP.ESCALATION_LOG WHERE escalation_id = ?", [esc_id])


def _read_by_holder(esc: dict) -> bool:
    """True if the holder (to_persona) has read this escalation's notification."""
    r = fetch_one("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE persona_code = ? AND ref_type = 'Escalation' "
                  "AND ref_id = ? AND is_read = TRUE", [esc["to_persona"], esc["escalation_id"]])
    return r["n"] > 0


def _root(esc: dict) -> dict:
    """Follow R3 hops back to the first escalation."""
    while esc["subject_type"] == "Escalation":
        parent = _escalation(esc["subject_id"])
        if parent is None:
            break
        esc = parent
    return esc


def is_resolved(esc: dict) -> bool:
    """Task Done, plan no longer Pending, nudge acknowledged, or (DSR day issues) holder read it."""
    root = _root(esc)
    kind, sid = root["subject_type"], root["subject_id"]
    if kind == "Task":
        r = fetch_one("SELECT status FROM APP.TASKS WHERE task_id = ?", [sid])
        return r is None or r["status"] == "Done"
    if kind == "Nudge":
        r = fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [sid])
        return r is None or r["acknowledged_at"] is not None
    if kind == "Plan":
        r = fetch_one("SELECT plan_status FROM CORE.PLAN_HEADER WHERE plan_header_id = ?", [sid])
        return r is None or r["plan_status"] != "Pending"
    return _read_by_holder(esc)                      # DSR_Day


def refresh_resolved() -> int:
    """Mark Open escalations whose subject is fixed as Resolved; returns how many changed."""
    n = 0
    for esc in fetch("SELECT * FROM APP.ESCALATION_LOG WHERE status = 'Open'"):
        if is_resolved(esc):
            db.execute("UPDATE APP.ESCALATION_LOG SET status = 'Resolved', resolved_at = ? WHERE escalation_id = ?",
                       [clock.now(), esc["escalation_id"]])
            n += 1
    return n


# ---------------------------------------------------------------- rules
def rule_r1() -> None:
    """R1: task Open and past due (Snoozed: past snoozed_until) -> the assignee's manager."""
    rule = _rule("R1")
    if not rule:
        return
    cut = _cutoff(rule["after_hours"])
    for t in fetch("SELECT t.task_id, t.title, t.assigned_to, h.reports_to AS manager FROM APP.TASKS t "
                   "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = t.assigned_to "
                   "WHERE (t.status = 'Open' AND t.due_at <= ?) OR (t.status = 'Snoozed' AND t.snoozed_until <= ?)",
                   [cut, cut]):
        if not t["manager"]:
            continue
        res = raise_escalation("R1", "Task", t["task_id"], t["assigned_to"], t["assigned_to"], t["manager"], 1,
                               f"Task '{t['title']}' for {_name(t['assigned_to'])} is past its due time",
                               rule["channel"], "Task overdue")
        if res["created"]:
            db.execute("UPDATE APP.TASKS SET status = 'Escalated', escalated_to = ?, escalated_at = ?, "
                       "updated_at = ? WHERE task_id = ?", [t["manager"], clock.now(), clock.now(), t["task_id"]])


def rule_r2() -> None:
    """R2: nudge not acknowledged for after_hours -> one level up from the recipient."""
    rule = _rule("R2")
    if not rule:
        return
    for m in fetch("SELECT m.message_id, m.recipient, m.sender, h.reports_to AS manager FROM APP.MESSAGES m "
                   "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = m.recipient "
                   "WHERE m.msg_type = 'Nudge' AND m.acknowledged_at IS NULL AND m.created_at <= ?",
                   [_cutoff(rule["after_hours"])]):
        if m["manager"]:
            raise_escalation("R2", "Nudge", m["message_id"], m["recipient"], m["recipient"], m["manager"], 1,
                             f"{_name(m['recipient'])} has not acknowledged a nudge from {m['sender']}",
                             rule["channel"], "Nudge not acknowledged")


def rule_r3() -> None:
    """R3: an Open escalation (not R4) older than after_hours -> next level up via reports_to; stops at GT001."""
    rule = _rule("R3")
    if not rule:
        return
    skip = ", ".join("?" for _ in NO_FOLLOW_UP)
    for e in fetch(f"SELECT * FROM APP.ESCALATION_LOG e WHERE e.status = 'Open' AND e.rule_code NOT IN ({skip}) "
                   f"AND e.escalated_at <= ? AND NOT EXISTS (SELECT 1 FROM APP.ESCALATION_LOG c WHERE "
                   f"c.rule_code = 'R3' AND c.subject_type = 'Escalation' AND c.subject_id = e.escalation_id)",
                   [*NO_FOLLOW_UP, _cutoff(rule["after_hours"])]):
        up = _manager(e["to_persona"])
        if not up:
            continue
        res = raise_escalation("R3", "Escalation", e["escalation_id"], e["subject_persona"], e["to_persona"], up, 2,
                               f"Still open after {rule['after_hours']:g} h: {e['reason']}", rule["channel"],
                               "Escalation still open")
        root = _root(e)
        if res["created"] and root["subject_type"] == "Task":
            db.execute("UPDATE APP.TASKS SET escalated_to = ?, escalated_at = ?, updated_at = ? WHERE task_id = ?",
                       [up, clock.now(), clock.now(), root["subject_id"]])


def rule_r4() -> None:
    """R4: DSR working today with no check-in by DSR_IN_MARKET_BY (11:00) -> TSE, notification only."""
    rule = _rule("R4")
    if not rule:
        return
    now, day = clock.now_dt(), clock.today()
    hh, mm = config_value("DSR_IN_MARKET_BY").split(":")
    due = datetime.combine(parse_date(day), time(int(hh), int(mm))) + timedelta(hours=rule["after_hours"])
    if now < due:
        return
    for d in fetch("SELECT d.persona_code, d.tse_code, h.persona_name FROM APP.V_DSR_DAY d "
                   "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = d.persona_code "
                   "WHERE d.plan_date = ? AND d.is_working_day = TRUE AND d.first_check_in IS NULL", [day]):
        raise_escalation("R4", "DSR_Day", f"{d['persona_code']}|{day}", d["persona_code"], d["persona_code"],
                         d["tse_code"], 1, f"{d['persona_name']} has not checked in by {hh}:{mm}",
                         rule["channel"], f"Not checked in by {hh}:{mm}")


def rule_r5_day() -> None:
    """R5 step 1 (19:00 job): DSR below the daily target, or >= INVALID_VISITS_ESCALATE invalid visits -> TSE."""
    rule = _rule("R5")
    if not rule:
        return
    day = clock.today()
    limit = int(float(config_value("INVALID_VISITS_ESCALATE")))
    for d in fetch("SELECT d.persona_code, d.tse_code, d.planned, d.genuine_visits, d.invalid_visits, d.target, "
                   "h.persona_name FROM APP.V_DSR_DAY d "
                   "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = d.persona_code "
                   "WHERE d.plan_date = ? AND d.is_working_day = TRUE AND (d.target_met = FALSE "
                   "OR d.invalid_visits >= ?)", [day, limit]):
        why = (f"{d['persona_name']}: {d['genuine_visits']} of {d['planned']} planned outlets visited "
               f"genuinely (target {d['target']}), {d['invalid_visits']} invalid visits")
        raise_escalation("R5", "DSR_Day", f"{d['persona_code']}|{day}", d["persona_code"], d["persona_code"],
                         d["tse_code"], 1, why, rule["channel"], "Daily target missed")


def rule_r5_step2() -> None:
    """R5 step 2: step 1 still Open after after_hours -> the TSE's manager (ASM)."""
    rule = _rule("R5")
    if not rule:
        return
    for e in fetch("SELECT * FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' AND step = 1 AND status = 'Open' "
                   "AND escalated_at <= ?", [_cutoff(rule["after_hours"])]):
        asm = _manager(e["to_persona"])
        if asm:
            raise_escalation("R5", e["subject_type"], e["subject_id"], e["subject_persona"], e["to_persona"], asm, 2,
                             f"Not resolved after {rule['after_hours']:g} h: {e['reason']}", rule["channel"],
                             "Daily target missed - second level")


def rule_r6() -> None:
    """R6: Pending plan with plan_date today or earlier, past 07:30 (+after_hours) -> the TSE's ASM."""
    rule = _rule("R6")
    if not rule:
        return
    now = clock.now_dt()
    for p in fetch("SELECT p.plan_header_id, p.plan_date, p.persona_code, p.needs_approval_from, h.persona_name "
                   "FROM CORE.PLAN_HEADER p JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code "
                   "WHERE p.plan_status = 'Pending' AND p.needs_approval_from IS NOT NULL AND p.plan_date <= ?",
                   [clock.today()]):
        due = datetime.combine(parse_date(p["plan_date"]), APPROVAL_DEADLINE) + timedelta(hours=rule["after_hours"])
        asm = _manager(p["needs_approval_from"])
        if now < due or not asm:
            continue
        res = raise_escalation("R6", "Plan", p["plan_header_id"], p["needs_approval_from"], p["needs_approval_from"],
                               asm, 1, f"Plan for {p['persona_name']} ({p['plan_date'][:10]}) was not approved by "
                               f"{APPROVAL_DEADLINE:%H:%M}", rule["channel"], "Plan not approved")
        if res["created"]:
            _log_escalated_plan(p, asm)


def _log_escalated_plan(plan: dict, asm: str) -> None:
    """PLAN_APPROVAL_LOG 'Escalated' and an Approval item on the ASM's checklist."""
    insert_once("APP.PLAN_APPROVAL_LOG", {
        "approval_id": next_id("AP", "APP.PLAN_APPROVAL_LOG", "approval_id"),
        "plan_header_id": plan["plan_header_id"], "plan_date": plan["plan_date"], "dsr_code": plan["persona_code"],
        "action": "Escalated", "acted_by": "SYSTEM", "acted_at": clock.now(),
        "note": f"Not approved by {plan['needs_approval_from']}; escalated to {asm}"},
        ["plan_header_id", "action", "acted_by", "acted_at"])
    checklist.add_approval_item(asm, plan["plan_date"][:10], plan["plan_header_id"],
                                f"Approve plan for {plan['persona_name']}")


def sweep_common() -> None:
    """Every job: resolve fixed items, then R1, R2, R3 and the R5 second step."""
    refresh_resolved()
    rule_r1()
    rule_r2()
    rule_r3()
    rule_r5_step2()
