"""Rule-based message drafts (A11, CONTRACT 3.12). No Streamlit imports, no LLM.

Rules decide the facts (engine/kpi.py and the app tables) and write the base text, which is never empty. A draft is
only text: it is never sent. The optional AI polish is ai/polish.py. Scope: a performance draft is only for a person
below the sender; a manager or a peer gets a neutral draft; a nudge or an escalation counterpart gets a reply draft.
"""
from datetime import date

from engine import accounts, clock, kpi
from engine._util import config_value, fetch, fetch_one, parse_ts
from engine.errors import BadInput, NotAllowed, NotFound
from engine.messages import dm_thread, escalation_pair

CONTEXTS = ("chat", "nudge", "nudge_reply", "escalation_reply")
LATE_DAYS_ALERT = 1                    # decision: a late start (after LATE_START_AFTER) once or more, no config cell
# Proposed, pending manager (CONTRACT 1.11): used from CONFIG_THRESHOLD, these are only the defaults when a key is absent.
DEFAULTS = {"INVALID_PCT_ALERT": "0.05", "ABSENT_DAYS_ALERT": "2", "UNCHECKED_ITEMS_ALERT": "3",
            "PLAN_PENDING_ALERT_HOURS": "12", "KPI_SCORE_TARGET_PCT": "0.66", "LATE_START_AFTER": "10:30"}


def _cfg(name: str) -> float:
    return float(config_value(name, DEFAULTS[name]))


def _g(x) -> str:
    return f"{x:g}"


def _day(value) -> str:
    """A date as shown in a draft: '9 Dec' (no leading zero, no year, no ISO date)."""
    d = date.fromisoformat(str(value)[:10])
    return f"{d.day} {d:%b}"


def _pc(x):
    return None if x is None else round(100 * float(x), 1)


def _person(code: str) -> dict:
    row = fetch_one("SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code])
    if row is None:
        raise NotFound(f"Unknown person {code}")
    return row


def _first(name: str) -> str:
    return name.split()[0]


def _greet(person: dict) -> str:
    return "Hi" if person["persona_code"] == "SYSTEM" else f"Hi {_first(person['persona_name'])}"


def _below(sender: str, recipient: str) -> bool:
    return fetch_one("SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ? AND persona_code <> viewer_code",
                     [sender, recipient]) is not None


# ---------------------------------------------------------------- the facts about one person (scoped to the sender)
def _invalid_share(sender: str, person: str) -> dict:
    """Visits and invalid visits this month of the person (a manager: the team), only people in the sender's scope."""
    start = clock.today()[:8] + "01"
    row = fetch_one(
        "SELECT SUM(x.visits) AS v, SUM(x.invalid) AS i FROM APP.V_VISIT_QUALITY x "
        "WHERE x.persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?) "
        "AND x.persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?) "
        "AND x.visit_date >= CAST(? AS DATE) AND x.visit_date <= CAST(? AS DATE)", [sender, person, start, clock.today()])
    visits, invalid = int(row["v"] or 0), int(row["i"] or 0)
    return {"visits": visits, "invalid_visits": invalid, "invalid_pct": round(100 * invalid / visits, 1) if visits else None}


def _pending_plan(sender: str, person: str):
    """The person's oldest Pending plan: {date ('9 Dec'), hours, approver}, or None."""
    row = fetch_one(
        "SELECT p.plan_date, p.created_at, p.needs_approval_from FROM CORE.PLAN_HEADER p "
        "JOIN APP.V_SCOPE s ON s.persona_code = p.persona_code AND s.viewer_code = ? "
        "WHERE p.persona_code = ? AND p.plan_status = 'Pending' ORDER BY p.created_at LIMIT 1", [sender, person])
    if row is None:
        return None
    hours = (clock.now_dt() - parse_ts(row["created_at"])).total_seconds() / 3600
    return {"date": _day(row["plan_date"]), "hours": int(max(hours, 0)), "approver": row["needs_approval_from"]}


def _unchecked_last_day(person: str):
    """Checklist items left unchecked (Missed) on the last completed day that had some: {date ('9 Dec'), n}, or None."""
    row = fetch_one("SELECT checklist_date, COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE persona_code = ? AND status = 'Missed' "
                    "AND checklist_date < CAST(? AS DATE) GROUP BY checklist_date ORDER BY checklist_date DESC LIMIT 1",
                    [person, clock.today()])
    return None if row is None else {"date": _day(row["checklist_date"]), "n": int(row["n"])}


def person_facts(sender: str, person: str) -> dict:
    """Facts about a person below the sender: score, absence, late starts, invalid visits, plan, unchecked items, pace."""
    s = kpi.kpi_summary(sender, person)
    facts = {"recipient_code": person, "recipient_name": s["persona_name"], "role": s["role"],
             "score_pct": _pc(s["score_pct"]), "target_pct": _pc(s["score_target_pct"] if s["score_target_pct"] is not None
                                                                else _cfg("KPI_SCORE_TARGET_PCT")),
             "days_at_target": s.get("score_days_met"), "completed_days": s.get("score_days"),
             "score_on_target": s["score_on_target"], "late_after": config_value("LATE_START_AFTER", DEFAULTS["LATE_START_AFTER"])}
    facts.update(_invalid_share(sender, person))
    if s["role"] in ("DSR", "TSE"):
        att = kpi.attendance_counts(sender, persona_codes=[person])
        facts.update(absent_days=att[0]["absent_days"] if att else 0, late_days=att[0]["late_days"] if att else 0)
        plan, unchecked = _pending_plan(sender, person), _unchecked_last_day(person)
        if plan:
            facts.update(plan_date=plan["date"], plan_pending_hours=plan["hours"], plan_approver=plan["approver"])
        if unchecked:
            facts.update(unchecked_items=unchecked["n"], unchecked_date=unchecked["date"])
    if s["role"] == "DSR":
        t = kpi.today_progress(sender, person)
        facts.update(behind_pace=bool(t["behind_pace"]), genuine_today=t["genuine_today"], target_today=t["target_today"])
    return facts


# ---------------------------------------------------------------- the rules (first fired = rule_id, all fired are listed)
def _alerts(f: dict, sender: str) -> list:
    """[(rule_id, sentence)] for every rule that fires on these facts, in rule order."""
    team = f["role"] not in ("DSR", "TSE")
    my = "your team's" if team else "your"
    out = []
    if f["score_pct"] is not None and f["target_pct"] is not None and f["score_pct"] < f["target_pct"]:
        days = f" ({f['days_at_target']} of {f['completed_days']} completed days at target)" if f.get("completed_days") else ""
        out.append(("D1_SHORTFALL_SCORE", f"{my} score is {_g(f['score_pct'])}%{days}, below the {_g(f['target_pct'])}% target"))
    if f.get("absent_days", 0) >= _cfg("ABSENT_DAYS_ALERT"):
        out.append(("D2_ABSENCE", f"you have been absent {f['absent_days']} days this month"))
    if f.get("late_days", 0) >= LATE_DAYS_ALERT:
        n = f["late_days"]
        out.append(("D3_LATE", f"you started after {f['late_after']} on {n} day{'' if n == 1 else 's'} this month"))
    if f["invalid_pct"] is not None and f["invalid_pct"] >= 100 * _cfg("INVALID_PCT_ALERT"):
        out.append(("D4_INVALID", f"{f['invalid_visits']} of {my} {f['visits']} visits this month ({_g(f['invalid_pct'])}%) were invalid"))
    if f.get("plan_pending_hours", -1) >= _cfg("PLAN_PENDING_ALERT_HOURS"):
        who = "my approval" if f.get("plan_approver") == sender else "approval"
        out.append(("D5_PLAN_PENDING", f"your plan for {f['plan_date']} has been waiting {f['plan_pending_hours']} hours for {who}"))
    if f.get("unchecked_items", 0) >= _cfg("UNCHECKED_ITEMS_ALERT"):
        out.append(("D6_UNCHECKED", f"{f['unchecked_items']} checklist items were left unchecked on {f['unchecked_date']}"))
    if f.get("behind_pace"):
        out.append(("D7_BEHIND_PACE", f"you are behind the usual pace today ({f['genuine_today']} genuine visits so far, target {f['target_today']})"))
    return out


def _shortfall_text(person: dict, alerts: list) -> str:
    items = [a[1] for a in alerts]
    if len(items) == 1:
        body = f"I noticed that {items[0]}."
    else:
        body = "I noticed a few things: " + "; ".join(items) + "."
    return f"{_greet(person)}, {body} Can we talk about what is getting in the way and how I can help?"


def _ok_text(person: dict, f: dict) -> str:
    if f["score_pct"] is None:
        return f"{_greet(person)}, thank you for the steady work. Tell me if you need anything from me."
    return (f"{_greet(person)}, your score is {_g(f['score_pct'])}%, above the {_g(f['target_pct'])}% target. "
            "Thank you, keep it up.")


def _performance_draft(sender: str, person: dict, thread: str, extra_lead: str = "") -> dict:
    """Shortfall or on-target draft for a person below the sender."""
    facts = person_facts(sender, person["persona_code"])
    alerts = _alerts(facts, sender)
    facts["alerts"] = [a[0] for a in alerts]
    if alerts:
        return {"text": extra_lead + _shortfall_text(person, alerts), "rule_id": alerts[0][0], "kind": "shortfall", "facts": facts,
                "recipient_code": person["persona_code"], "thread_id": thread}
    return {"text": extra_lead + _ok_text(person, facts), "rule_id": "D0_OK", "kind": "ok", "facts": facts,
            "recipient_code": person["persona_code"], "thread_id": thread}


def _neutral_draft(person: dict, thread: str) -> dict:
    """A manager or a peer: a plain check-in, no performance facts about that person."""
    facts = {"recipient_code": person["persona_code"], "recipient_name": person["persona_name"], "role": person["role"]}
    text = f"{_greet(person)}, do you have a few minutes today? I would like to check in with you."
    return {"text": text, "rule_id": "D8_NEUTRAL", "kind": "ok", "facts": facts, "recipient_code": person["persona_code"],
            "thread_id": thread}


# ---------------------------------------------------------------- replies
def _own_open(person: str) -> int:
    row = fetch_one("SELECT unchecked_items FROM APP.V_KPI_OPEN WHERE persona_code = ?", [person])
    return int(row["unchecked_items"]) if row else 0


def _status_line(person: str) -> tuple:
    """(sentence, {open_items_today}) about the replier's own checklist today."""
    n = _own_open(person)
    return (f"I have {n} checklist items still open today and will work through them." if n
            else "All my checklist items for today are done."), {"open_items_today": n}


def _nudge_reply(sender: str, recipient, nudge_id) -> dict:
    if not nudge_id:
        raise BadInput("A nudge reply needs the nudge_id")
    n = fetch_one("SELECT * FROM APP.MESSAGES WHERE message_id = ? AND msg_type = 'Nudge'", [nudge_id])
    if n is None:
        raise NotFound(f"Unknown nudge {nudge_id}")
    if sender not in (n["sender"], n["recipient"]):
        raise NotAllowed("Only the two people of a nudge can reply to it")
    other = n["recipient"] if sender == n["sender"] else n["sender"]
    if recipient not in (None, other):
        raise NotAllowed("A nudge reply goes to the other person of the nudge")
    person = _person(other) if other != "SYSTEM" else {"persona_code": "SYSTEM", "persona_name": "System", "role": "SYSTEM"}
    facts = {"recipient_code": other, "recipient_name": person["persona_name"], "nudge_id": nudge_id, "nudge_text": n["body"],
             "acknowledged": n["acknowledged_at"] is not None}
    if sender == n["recipient"]:
        line, extra = _status_line(sender)
        facts.update(extra)
        text, rule = f"{_greet(person)}, noted: \"{n['body']}\". {line}", "R1_NUDGE_REPLY"
    else:
        state = "I can see you have seen it." if facts["acknowledged"] else "I have not seen a reply yet."
        text, rule = (f"{_greet(person)}, following up on my nudge: \"{n['body']}\". {state} Please tell me where you stand."), "R1_NUDGE_FOLLOWUP"
    return {"text": text, "rule_id": rule, "kind": "reply", "facts": facts, "recipient_code": other,
            "thread_id": dm_thread(sender, other)}


def _escalation_reply(sender: str, recipient, escalation_id) -> dict:
    if not escalation_id:
        raise BadInput("An escalation reply needs the escalation_id")
    pair = escalation_pair(escalation_id)
    if sender not in (pair["holder"], pair["subject"]):
        raise NotAllowed("Only the holder and the subject of an escalation can reply to it")
    other = pair["subject"] if sender == pair["holder"] else pair["holder"]
    if recipient not in (None, other):
        raise NotAllowed("An escalation reply goes to the other person of the escalation")
    person = _person(other)
    facts = {"recipient_code": other, "recipient_name": person["persona_name"], "escalation_id": escalation_id,
             "rule_code": pair["rule_code"], "escalation_status": pair["status"], "escalation_reason": pair["reason"]}
    if sender == pair["holder"]:
        text = f"{_greet(person)}, I have seen the escalation: \"{pair['reason']}\". "
        if _below(sender, other):
            more = _alerts(person_facts(sender, other), sender)
            facts["alerts"] = [a[0] for a in more]
            text += ("My concern is that " + "; ".join(a[1] for a in more) + ". ") if more else ""
        text += "Let's talk today about how to put it right."
        rule = "R2_ESC_HOLDER"
    else:
        line, extra = _status_line(sender)
        facts.update(extra)
        text, rule = f"{_greet(person)}, thank you for flagging: \"{pair['reason']}\". {line}", "R2_ESC_SUBJECT"
    return {"text": text, "rule_id": rule, "kind": "reply", "facts": facts, "recipient_code": other,
            "thread_id": dm_thread(sender, other)}


# ---------------------------------------------------------------- public
def suggest_draft(sender_code, recipient_code, context, nudge_id=None, escalation_id=None) -> dict:
    """{text, rule_id, kind: shortfall|ok|reply, facts, recipient_code, thread_id} for a message the sender may write.

    chat: a person below gets a performance draft, a manager or a peer a neutral one. nudge: strictly below only.
    nudge_reply / escalation_reply: the other person of that nudge / escalation. Anything else raises NotAllowed.
    """
    if context not in CONTEXTS:
        raise BadInput(f"context must be one of {', '.join(CONTEXTS)}")
    _person(sender_code)
    if context == "nudge_reply":
        return _nudge_reply(sender_code, recipient_code, nudge_id)
    if context == "escalation_reply":
        return _escalation_reply(sender_code, recipient_code, escalation_id)
    person = _person(recipient_code)
    if recipient_code == sender_code:
        raise BadInput("Choose someone else")
    thread = dm_thread(sender_code, recipient_code)
    if _below(sender_code, recipient_code):
        return _performance_draft(sender_code, person, thread)
    if context == "nudge":
        raise NotAllowed("You can only nudge people below you")
    if recipient_code not in {c["persona_code"] for c in accounts.chat_contacts(sender_code)}:
        raise NotAllowed("You cannot chat with this person")
    return _neutral_draft(person, thread)
