"""A12: more vetted intents (vague questions, tasks, escalations, invalid visits, outlets, plans, windows), the honest
no-data replies and the typo fixer. Same contract as ai/intents.py: (viewer, question) -> (answer, rows), no LLM,
every read joined to V_SCOPE (or an engine/kpi.py function that is)."""
import difflib
import re
from pathlib import Path
from datetime import date, timedelta

from ai import intents as base
from engine import clock, kpi
from engine._util import fetch, fetch_one

OPEN_TASK = "('Open', 'Escalated', 'Snoozed')"


def _day(d) -> str:
    return base._dm(str(d)[:10])


# ---------------------------------------------------------------- vague questions
def headline(viewer, q):
    """'How are things / any issues / what should I know': score, today, then everything that needs attention."""
    text, rows = base.team_status(viewer, q)
    more, items = base.what_today(viewer, q)
    if more.startswith("Nothing needs"):
        more = "Nothing needs your attention right now."
    return f"{text} {more}", rows + items


def _reasons(viewer: str) -> dict:
    """{person code: [reasons]} for the people below the viewer, from the same functions the dashboard uses."""
    out, name = {}, {}
    for r in kpi.kpi_people(viewer):
        name[r["persona_code"]] = r["persona_name"]
        if r["score_on_target"] is False:
            out.setdefault(r["persona_code"], []).append(f"score {base._pc(r['score_pct'])}% is below target")
    for r in kpi.behind_pace(viewer):
        out.setdefault(r["persona_code"], []).append("behind the usual pace today")
    for r in kpi.attendance_today(viewer):
        if r["absent_today"]:
            out.setdefault(r["persona_code"], []).append("absent today")
    rows = fetch("SELECT x.persona_code, x.received_open FROM APP.V_KPI_ESCALATION_COUNTS x JOIN APP.V_SCOPE s "
                 "ON s.persona_code = x.persona_code WHERE s.viewer_code = ? AND x.persona_code <> ? AND x.received_open > 0",
                 [viewer, viewer])
    for r in rows:
        out.setdefault(r["persona_code"], []).append(f"{base._n(int(r['received_open']), 'open escalation')}")
    for r in kpi.today_by_report(viewer):
        if r["dsrs_not_checked_in"] and r["role"] != "DSR":
            out.setdefault(r["persona_code"], []).append(f"{base._n(int(r['dsrs_not_checked_in']), 'DSR')} not checked in")
    return out


def attention(viewer, q):
    """'Who needs attention': the people below the viewer with at least one fact against them, most reasons first."""
    if base._role(viewer) == "DSR":
        return headline(viewer, q)
    names = {r["persona_code"]: r["persona_name"] for r in fetch(
        "SELECT persona_code, persona_name FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}
    found = sorted(_reasons(viewer).items(), key=lambda kv: (-len(kv[1]), kv[0]))
    if not found:
        return "Nobody needs attention: everyone below you is on target, nobody is absent or behind and no escalation is open.", []
    rows = [{"persona_code": c, "persona_name": names.get(c), "reasons": "; ".join(rs)} for c, rs in found[:8]]
    text = "; ".join(f"{r['persona_code']} ({r['persona_name']}): {r['reasons']}" for r in rows[:6])
    return f"{base._n(len(found), 'person')} need{'s' if len(found) == 1 else ''} attention. {text}.", rows


# ---------------------------------------------------------------- tasks
def _task_rows(viewer: str, by_me: bool) -> list:
    """Tasks not done, with their due time. by_me: tasks the viewer assigned (to people in their scope);
    otherwise tasks assigned to anyone in the viewer's scope (the viewer included)."""
    sql = ("SELECT t.task_id, t.title, t.assigned_to, s.persona_name AS assigned_to_name, t.assigned_by, t.due_at, t.status, "
           "t.snoozed_until FROM APP.TASKS t JOIN APP.V_SCOPE s ON s.persona_code = t.assigned_to "
           f"WHERE s.viewer_code = ? AND t.status IN {OPEN_TASK}")
    params = [viewer]
    if by_me:
        sql, params = sql + " AND t.assigned_by = ?", params + [viewer]
    return fetch(sql + " ORDER BY t.due_at, t.task_id", params)


def _is_overdue(t: dict, now: str) -> bool:
    if t["status"] == "Snoozed" and t["snoozed_until"] is not None and str(t["snoozed_until"])[:16] > now:
        return False
    return t["due_at"] is not None and str(t["due_at"])[:16] < now


def _who_count(rows: list) -> str:
    counts = {}
    for r in rows:
        counts[r["assigned_to"]] = counts.get(r["assigned_to"], 0) + 1
    return ", ".join(f"{c} ({n})" for c, n in sorted(counts.items()))


def _task_out(rows: list) -> list:
    return [{"task_id": r["task_id"], "title": r["title"], "assigned_to": r["assigned_to"], "assigned_by": r["assigned_by"],
             "due_at": str(r["due_at"])[:16], "status": r["status"]} for r in rows]


def overdue_tasks(viewer, q):
    """Tasks past their due time (a snoozed task counts again when its snooze has run out)."""
    now = clock.now()[:16]
    rows = [r for r in _task_rows(viewer, False) if _is_overdue(r, now)]
    if not rows:
        return f"No task is overdue (as of {_day(now)} {now[11:]}).", []
    return f"{base._n(len(rows), 'task')} {base._is(len(rows))} overdue: {_who_count(rows)}.", _task_out(rows)


def tasks_by_me(viewer, q):
    """Tasks the viewer assigned that are not done yet, and how many of them are overdue."""
    now = clock.now()[:16]
    rows = _task_rows(viewer, True)
    if not rows:
        return "You have no open task assigned to anyone below you.", []
    late = [r for r in rows if _is_overdue(r, now)]
    return (f"You assigned {base._n(len(rows), 'task')} that {base._is(len(rows))} still open: {_who_count(rows)}; "
            f"{len(late)} overdue."), _task_out(rows)


# ---------------------------------------------------------------- escalations
def _esc_counts(viewer: str) -> list:
    return fetch("SELECT x.persona_code, x.persona_name, x.role, x.received_total, x.received_open, x.received_resolved, "
                 "x.oldest_open_hours FROM APP.V_KPI_ESCALATION_COUNTS x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "WHERE s.viewer_code = ? ORDER BY x.persona_code", [viewer])


def escalations_resolved(viewer, q):
    """Escalations held by the viewer's team that are resolved."""
    rows = [r for r in _esc_counts(viewer) if r["received_resolved"]]
    total = sum(int(r["received_resolved"]) for r in rows)
    if not total:
        return "No escalation held in your team has been resolved yet.", []
    who = ", ".join(f"{r['persona_code']} ({int(r['received_resolved'])})" for r in rows)
    return f"{base._n(total, 'escalation')} held in your team {base._is(total)} resolved, by holder: {who}.", \
        [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "resolved": int(r["received_resolved"])} for r in rows]


def oldest_escalation(viewer, q):
    """The open escalation that has waited longest, with the person holding it."""
    rows = [r for r in _esc_counts(viewer) if r["received_open"] and r["oldest_open_hours"] is not None]
    if not rows:
        return "There is no open escalation in your team.", []
    rows.sort(key=lambda r: (-float(r["oldest_open_hours"]), r["persona_code"]))
    top, hours = rows[0], round(float(rows[0]["oldest_open_hours"]))
    tied = [r for r in rows if round(float(r["oldest_open_hours"])) == hours]
    who = ", ".join(f"{r['persona_code']} ({r['persona_name']})" for r in tied)
    return (f"The oldest open escalation has waited {hours} hours (about {round(hours / 24, 1):g} days), held by {who}."), \
        [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "open_escalations": int(r["received_open"]),
          "oldest_open_hours": round(float(r["oldest_open_hours"]))} for r in rows[:5]]


# ---------------------------------------------------------------- invalid visits
REASONS = (("invalid_geofence", "outside the geo-fence", r"geo-?fence|outside|distance|far"),
           ("invalid_mock", "mock GPS", r"mock|fake|spoof"), ("invalid_too_short", "too short", r"short|duration|minutes"))


def _quality_rows(viewer: str) -> list:
    """The DSR rows of kpi_quality (one per DSR in scope)."""
    return kpi.kpi_quality(viewer, role="DSR")


def invalid_by_reason(viewer, q):
    """Invalid visits this month split by reason (a visit can fail on two rules, so the reasons can add up to more)."""
    rows = _quality_rows(viewer)
    wanted = [(c, label) for c, label, p in REASONS if re.search(p, q)] or [(c, label) for c, label, _ in REASONS]
    total = sum(r["invalid"] for r in rows)
    parts = []
    for col, label in wanted:
        n = sum(r[col] for r in rows)
        top = max(rows, key=lambda r: (r[col], r["persona_code"]), default=None)
        most = "" if not n or top is None or top[col] == 0 else f", most at {top['persona_code']} ({top['persona_name']}: {top[col]})"
        parts.append(f"{n} {label}{most}")
    visits = sum(r["visits"] for r in rows)
    note = " A visit can fail on more than one rule." if len(wanted) > 1 else ""
    return (f"Invalid visits this month: {total} of {visits}. By reason: " + "; ".join(parts) + "." + note), \
        [{k: r[k] for k in ("persona_code", "persona_name", "visits", "invalid", "invalid_geofence", "invalid_mock", "invalid_too_short")}
         for r in rows if r["invalid"]]


def invalid_ranking(viewer, q):
    """Who has the most (or the highest share of) invalid visits this month; ties are all named.

    A cluster / regional manager / area manager is ranked by their team's roll-up; an area or beat has no invalid count
    of its own, so the answer says so and ranks the DSRs instead."""
    level = base._role_in(q) if not re.search(r"\bdsrs?\b|\breps?\b", q) else "DSR"
    if level and level != "DSR":
        gap = base._role_gap(viewer, level, q)
        if gap:
            return gap
    area = bool(re.search(r"\b(areas?|localit(y|ies)|beats?|territor(y|ies))\b", q))
    rows = [r for r in (kpi.kpi_quality(viewer, role=level) if level else _quality_rows(viewer)) if r["visits"]]
    prefix = "Invalid visits are not counted per area, so this is per DSR. " if area and not level else ""
    text, out = _invalid_top(rows, q)
    return prefix + text, out


def _invalid_top(rows: list, q: str):
    if not rows:
        return "No visits this month yet.", []
    by_rate = bool(re.search(r"rate|percent|%|share|ratio", q))
    least = bool(re.search(r"\b(least|fewest|lowest|best)\b", q))
    key = (lambda r: float(r["invalid_pct"] or 0)) if by_rate else (lambda r: r["invalid"])
    top_value = (min if least else max)(key(r) for r in rows)
    tied = [r for r in rows if key(r) == top_value]
    shown = ", ".join(f"{r['persona_code']} ({r['persona_name']}): {r['invalid']} of {r['visits']} visits ({base._pc(r['invalid_pct'])}%)"
                      for r in tied[:6])
    which = "lowest invalid share" if by_rate and least else "highest invalid share" if by_rate else "fewest invalid visits" if least else "most invalid visits"
    out = [{k: r[k] for k in ("persona_code", "persona_name", "visits", "invalid", "invalid_pct")} for r in sorted(rows, key=key, reverse=not least)[:8]]
    return f"{which.capitalize()} this month: {shown}.", out


# ---------------------------------------------------------------- outlets, manager, plans
def outlet_counts(viewer, q):
    """Outlets owned by the DSRs in the viewer's scope, split by class, type or closed as asked."""
    base_sql = ("FROM APP.V_KPI_OUTLETS x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ?")
    tot = fetch_one(f"SELECT SUM(x.outlets) AS outlets, SUM(x.active_outlets) AS active, SUM(x.closed_outlets) AS closed {base_sql}", [viewer])
    if not tot["outlets"]:
        return "There are no outlets in your scope.", []
    n, active, closed = int(tot["outlets"]), int(tot["active"]), int(tot["closed"])
    text = f"{n} outlets in your scope ({active} active, {closed} permanently closed)."
    if re.search(r"\bclass\b|\b[abc]\b", q):
        col = "outlet_class"
    elif re.search(r"\btype|kirana|chemist|bakery|supermarket|store|paan", q):
        col = "outlet_type"
    elif re.search(r"\bbeat\b|\bbeats\b", q):
        col = "beat_code"
    elif re.search(r"\bdsr|per (rep|person)|each (rep|person)", q):
        col = "persona_code"
    elif re.search(r"closed", q):
        col = "beat_code"
    else:
        return text, [{"outlets": n, "active_outlets": active, "closed_outlets": closed}]
    having = " HAVING SUM(x.closed_outlets) > 0" if col == "beat_code" and re.search(r"closed", q) else ""
    rows = fetch(f"SELECT x.{col} AS {col}, SUM(x.outlets) AS outlets, SUM(x.active_outlets) AS active_outlets, "
                 f"SUM(x.closed_outlets) AS closed_outlets {base_sql} GROUP BY x.{col}{having} ORDER BY x.{col}", [viewer])
    rows = [{k: (int(v) if k != col else v) for k, v in r.items()} for r in rows]
    if having:
        text += " Closed outlets by beat: " + ", ".join(f"{r['beat_code']} ({r['closed_outlets']})" for r in rows) + "."
    else:
        text += f" By {col.replace('outlet_', '').replace('persona_code', 'DSR').replace('_code', '')}: " + ", ".join(f"{r[col]} {r['outlets']}" for r in rows[:12]) + "."
    return text, rows[:40]


CHAIN = {"asm": "asm_code", "tse": "tse_code", "rsm": "rsm_code", "regional": "rsm_code", "cluster": "cluster_code"}


def my_manager(viewer, q):
    """The asker's own manager (or the named level of their own chain)."""
    me = fetch_one("SELECT persona_code, reports_to, asm_code, tse_code, rsm_code, cluster_code FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])
    code = me["reports_to"]
    for word, col in CHAIN.items():
        if re.search(rf"\bmy {word}\b", q) and me.get(col):
            code = me[col]
    if not code:
        return "You are at the top of the hierarchy: nobody above you.", []
    p = fetch_one("SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code])
    return f"{p['persona_name']} ({p['persona_code']}, {p['role']}).", [dict(p)]


STATUS_TEXT = {"Pending": "Pending: waiting for the TSE to approve it", "Approved": "Approved",
               "Auto": "Auto: the standard beat plan, no approval needed"}


def plan_tomorrow(viewer, q):
    """Tomorrow's plan: only reported when a plan exists for a date after today; otherwise an honest no."""
    today = clock.today()
    last = fetch_one("SELECT MAX(x.plan_date) AS d FROM APP.V_DSR_DAY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                     "WHERE s.viewer_code = ?", [viewer])["d"]
    if last is None or str(last)[:10] <= today:
        return (f"No plan has been created for tomorrow yet. The latest plan in your scope is for {_day(last or today)}."), []
    rows = fetch("SELECT x.persona_code, x.plan_date, x.plan_status, x.planned FROM APP.V_DSR_DAY x JOIN APP.V_SCOPE s "
                 "ON s.persona_code = x.persona_code WHERE s.viewer_code = ? AND x.plan_date > CAST(? AS DATE) "
                 "ORDER BY x.plan_date, x.persona_code", [viewer, today])
    return f"{len(rows)} plans exist after today; latest {_day(last)}.", [{k: str(v)[:10] if k == 'plan_date' else v for k, v in r.items()} for r in rows[:20]]


def at_target_count(viewer, q):
    """How many of the people below the viewer (one level when named) are at or above the score target, with their codes."""
    role = base._role_in(q)
    if role == base._role(viewer):                                # "my region" asked by the regional manager: the whole team
        role = None
    if role and base._role_gap(viewer, role, q):
        return base._role_gap(viewer, role, q)
    people = [r for r in (kpi.kpi_people(viewer, role) if role else kpi.kpi_people(viewer)) if r["score_pct"] is not None]
    if not people:
        return "Nobody under you has a completed working day yet, so there is no score.", []
    on = [r for r in people if r["score_on_target"]]
    target = kpi.kpi_summary(viewer)["score_target_pct"]
    names = ", ".join(f"{r['persona_code']} ({base._pc(r['score_pct'])}%)" for r in on[:8])
    text = f"{len(on)} of {len(people)} people under you are at or above the {base._g(base._pc(target))}% score target"
    return (text + (f": {names}." if on else ".")), [base._score_row(r) for r in people]


def outlets_left(viewer, q):
    """Today's planned outlets that are not yet genuinely visited (the team's or the DSR's own)."""
    t = kpi.today_progress(viewer)
    left = max(int(t["planned_today"]) - int(t["genuine_today"]), 0)
    who = "You have" if base._role(viewer) == "DSR" else "Your team has"
    text = (f"{who} {left} of {t['planned_today']} planned outlets still without a genuine visit today ({t['genuine_today']} done). "
            f"Today's target is {t['target_today']} genuine visits, {t['remaining_to_target']} to go.")
    return text, [{"planned_today": t["planned_today"], "genuine_today": t["genuine_today"], "still_to_visit": left,
                   "target_today": t["target_today"], "remaining_to_target": t["remaining_to_target"]}]


# ---------------------------------------------------------------- windows (last week / this week / yesterday)
def window_of(q: str, include_today: bool):
    """(label, start, end) as ISO dates: last week = the Monday to Sunday before this week."""
    today = date.fromisoformat(clock.today())
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\b(last|previous|past) week\b", q):
        return "last week", monday - timedelta(days=7), monday - timedelta(days=1)
    if "yesterday" in q:
        return "yesterday", today - timedelta(days=1), today - timedelta(days=1)
    end = today if include_today else today - timedelta(days=1)
    return "this week", monday, end


WINDOW_WORDS = r"\b(last week|previous week|past week|this week|yesterday)\b"
ATT_TOPIC = (("absent", r"\babsen\w+|\bno[- ]?show|\bbunk", "Absent"), ("leave", r"\bleaves?\b|\bon leave\b", "Leave"),
             ("late", r"\blate\b", "late"))
MISSED_OUTLETS = r"\b(miss|missed|skipped|skip|not visited|unvisited)\b.{0,25}\boutlets?\b|\boutlets?\b.{0,25}\b(miss|missed|skipped|skip|not visited|unvisited)\b"


def _attendance_window(viewer: str, q: str, topic: tuple):
    key, _, status = topic
    label, start, end = window_of(q, True)
    only_self = base._role(viewer) == "DSR"
    cond = "x.late_start = TRUE" if status == "late" else "x.status = ?"
    params = [viewer] + ([] if status == "late" else [status]) + [start.isoformat(), end.isoformat(), viewer]
    rows = fetch("SELECT x.persona_code, x.persona_name, x.role, x.att_date FROM APP.V_KPI_ATTENDANCE x JOIN APP.V_SCOPE s "
                 f"ON s.persona_code = x.persona_code WHERE s.viewer_code = ? AND {cond} AND x.att_date >= CAST(? AS DATE) "
                 "AND x.att_date <= CAST(? AS DATE) AND (x.persona_code <> ? OR " + ("TRUE" if only_self else "FALSE") + ") "
                 "ORDER BY x.persona_code, x.att_date", params)
    span = f"{_day(start)} to {_day(end)}" if start != end else _day(start)
    word = {"absent": "Absent", "leave": "On leave", "late": "Started late"}[key]
    if not rows:
        return {"answer": f"{word} {label} ({span}): nobody.", "table": [], "sql": None, "source": f"intent:{key}_window"}
    per = {}
    for r in rows:
        per.setdefault((r["persona_code"], r["persona_name"]), []).append(str(r["att_date"])[:10])
    out = [{"persona_code": c, "persona_name": n, "days": len(d), "dates": ", ".join(d)} for (c, n), d in per.items()]
    who = ", ".join(f"{r['persona_code']} ({r['persona_name']}, {r['days']})" for r in out)
    return {"answer": f"{word} {label} ({span}): {who}.", "table": out, "sql": None, "source": f"intent:{key}_window"}


AREA_WORDS = r"\b(areas?|localit(y|ies)|neighbou?rhoods?|zones?)\b"


def _missed_range(q: str):
    """(label, start, end) for missed outlets: yesterday, last week, this week, last month or this month (the default),
    always ending on the last completed day."""
    today = date.fromisoformat(clock.today())
    if re.search(r"\b(last|previous) month\b", q):
        end = today.replace(day=1) - timedelta(days=1)
        return "last month", end.replace(day=1), end
    if re.search(r"\bmonth\b", q) or not re.search(WINDOW_WORDS, q):
        return "this month", today.replace(day=1), today - timedelta(days=1)
    return window_of(q, False)


def _missed_by_area(viewer: str, label: str, start, end) -> dict:
    """Missed outlets (planned minus genuine on completed working days) per area, most first; both views are scoped."""
    rows = fetch("SELECT a.area, SUM(x.planned) AS planned, SUM(x.genuine_visits) AS genuine FROM APP.V_DSR_DAY x "
                 "JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                 "JOIN (SELECT DISTINCT k.persona_code, k.beat_code, k.area FROM APP.V_KPI_AREA k "
                 "JOIN APP.V_SCOPE s2 ON s2.persona_code = k.persona_code WHERE s2.viewer_code = ?) a "
                 "ON a.persona_code = x.persona_code AND a.beat_code = x.beat_code "
                 "WHERE s.viewer_code = ? AND x.is_working_day = TRUE AND x.plan_date >= CAST(? AS DATE) AND x.plan_date <= CAST(? AS DATE) "
                 "GROUP BY a.area ORDER BY a.area", [viewer, viewer, start.isoformat(), end.isoformat()])
    out = sorted(({"area": r["area"], "planned": int(r["planned"]), "genuine": int(r["genuine"]),
                   "missed": int(r["planned"]) - int(r["genuine"])} for r in rows), key=lambda r: (-r["missed"], r["area"]))
    span = f"{_day(start)} to {_day(end)}" if start != end else _day(start)
    if not out:
        return {"answer": f"No planned outlets on completed working days {label}.", "table": [], "sql": None, "source": "intent:missed_outlets"}
    top = [r for r in out if r["missed"] == out[0]["missed"]]
    lead = ("Most missed outlets " + label + f" ({span}): " + "; ".join(f"{r['area']} {r['missed']} of {r['planned']}" for r in top)
            + (" (tied)" if len(top) > 1 else "") + ".")
    rest = [r for r in out if r not in top]
    text = lead + (" Others: " + "; ".join(f"{r['area']} {r['missed']} of {r['planned']}" for r in rest[:5]) + "." if rest else "")
    return {"answer": text, "table": out, "sql": None, "source": "intent:missed_outlets"}


def _missed_outlets_window(viewer: str, q: str) -> dict:
    label, start, end = _missed_range(q)
    if re.search(AREA_WORDS, q) and not re.search(r"\b(my|our) area\b", q):
        return _missed_by_area(viewer, label, start, end)
    q_start = start.isoformat()
    rows = fetch("SELECT x.persona_code, s.persona_name, SUM(x.planned) AS planned, SUM(x.genuine_visits) AS genuine "
                 "FROM APP.V_DSR_DAY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ? "
                 "AND x.is_working_day = TRUE AND x.plan_date >= CAST(? AS DATE) AND x.plan_date <= CAST(? AS DATE) "
                 "GROUP BY x.persona_code, s.persona_name ORDER BY x.persona_code", [viewer, q_start, end.isoformat()])
    planned, genuine = sum(int(r["planned"]) for r in rows), sum(int(r["genuine"]) for r in rows)
    if not planned:
        return {"answer": f"No planned outlets on completed working days {label}.", "table": [], "sql": None, "source": "intent:missed_outlets"}
    missed = planned - genuine
    out = [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "planned": int(r["planned"]),
            "genuine": int(r["genuine"]), "missed": int(r["planned"]) - int(r["genuine"])} for r in rows]
    span = f"{_day(start)} to {_day(end)}" if start != end else _day(start)
    who = "You" if base._role(viewer) == "DSR" else "Your team"
    text = (f"{who} missed {missed} of {planned} planned outlets {label} ({span}, completed working days only; "
            f"{round(100 * missed / planned)}%): {genuine} had a genuine visit.")
    by_person = sorted((r for r in out if r["planned"]), key=lambda r: (-r["missed"], r["persona_code"]))
    if base._role(viewer) != "DSR" and by_person:
        text += " By person: " + "; ".join(f"{r['persona_code']} ({r['persona_name']}) {r['missed']} of {r['planned']}" for r in by_person[:5]) + "."
    return {"answer": text, "table": out[:20], "sql": None, "source": "intent:missed_outlets"}


def windowed(question: str, viewer: str):
    """A question about absence/leave/late starts or missed outlets in last week / this week / yesterday; None otherwise."""
    q = " ".join(question.lower().replace("?", " ").split())
    missed = bool(re.search(MISSED_OUTLETS, q)) and not re.search(r"\b(today|tomorrow|left|remaining)\b", q)
    if not (re.search(WINDOW_WORDS, q) or missed) or re.search(r"\b(compare|versus|vs)\b|\b[a-z]{2}\d{3}\b", q):
        return None
    if missed:
        return _missed_outlets_window(viewer, q)
    for topic in ATT_TOPIC:
        if re.search(topic[1], q) and "tomorrow" not in q and not re.search(r"\bnext\b", q):
            return _attendance_window(viewer, q, topic)
    return None


# ---------------------------------------------------------------- honest no-data replies
OUT_OF_SCOPE = ("That is outside what I can help with. I answer questions about your team's numbers and about how the app works.")
# A17: clearly off-topic subjects (sports, films, politics, stocks, recipes, celebrities, general knowledge), refused with no
# model call. Narrow on purpose: no word the app itself uses ("stock", "share", "score", "match", "team") is in this list.
OFF_TOPIC = (r"\b(cricket|football|soccer|tennis|hockey|badminton|ipl|olympics?|world cup|fifa|formula one)\b|"
             r"\b(movies?|films?|bollywood|hollywood|netflix|actors?|actress(es)?|celebrit(y|ies)|film stars?)\b|"
             r"\b(politics|political|elections?|prime minister|president|parliament|politicians?)\b|"
             r"\b(stock market|share prices?|sensex|nifty|bitcoin|crypto\w*|mutual funds?)\b|"
             r"\b(recipes?|cooking)\b|\bcapital (city )?of\b|\bwho (invented|discovered)\b")
# A17: nudges and their replies are not in any view the questions can read: an honest reply, never a guessed figure
NUDGE_REPLIES = (r"^(how many|which|who|list|show|count)\b.{0,40}\bnudges?\b.{0,40}\b(not|never|un|n'?t)[- ]?(been )?"
                 r"(answered|acknowledged|read|replied|seen)\b|"
                 r"^(how many|which|who|list|show|count)\b.{0,40}\b(unanswered|unread|unacknowledged|ignored)\b.{0,15}\bnudges?\b|"
                 r"^(how many|which|who|list|show|count)\b.{0,40}\b(not|never|n'?t)[- ]?(answered|acknowledged|read|replied|"
                 r"responded)\b.{0,25}\bnudges?\b")
NO_NUDGE_DATA = ("Nudges and their replies are not in the data I can query, so I can't count them here. Your bell and the "
                 "Messages page show them, and a nudge unread for 24 hours is escalated one level up automatically.")

NO_DATA = (
    (r"\b(jokes?|funny|riddles?|poems?|songs?|limericks?)\b|\b(weather|temperature|raining|sunny)\b|"
     r"\bwho are you\b|\bwhat('?s| is) your name\b|\bhow are you\b|"
     r"^(hi|hello|hey|hiya|thanks|thank you|thx|ok|okay|bye|good (morning|afternoon|evening))( there)?[ !.]*$",
     OUT_OF_SCOPE),
    (OFF_TOPIC, OUT_OF_SCOPE),
    (NUDGE_REPLIES, NO_NUDGE_DATA),
    (r"\b(will|would|going to|gonna)\b.{0,30}\b(sell|sales|visit|visits|score|earn|achieve|reach|hit|make)\b.{0,40}\b(next|tomorrow|coming|following|future|later)\b|"
     r"\b(next|coming|following) (week|month|quarter|year)\b.{0,30}\b(forecast|predict\w*|projection|expected|estimate\w*)\b|\b(forecast|predict\w*|projections?)\b",
     "The app has no forecast. It has the figures up to the demo date: this month so far against target, and the daily history."),
    (r"\bwhere (is|are)\b.*\b(right now|now|currently|at the moment|at present)\b|\b(live|current|real[- ]?time) location\b",
     "I don't have live locations. The data holds only the distance from the outlet at each check-in, so I can't say where someone is right now."),
    (r"\b(last|previous|next) year\b|\b(2025|2027|2024)\b",
     "The data covers 1 Sep to 10 Dec 2026 only, so there is no figure for another year."),
    (r"\b(skus?|products?|brands?|categor(y|ies)|items?)\b.{0,40}\b(sell|sells|sold|selling|sales|most|best|top|least|volume)\b|\bwhich (sku|product|brand)\b",
     "I don't have product or SKU level sales in the data I can read. I can show sales by person and team."),
    (r"\bdistributors?\b.{0,40}\b(sales?|sold|claims?|invoic\w*|billing|revenue)\b|\b(sales?|claims?)\b.{0,25}\bby distributor\b|\bdistributor claims?\b|\bclaims?\b.{0,30}\beligib",
     "Sales by distributor and distributor claims are not in the data I can read. I can show sales by person and team."),
    (r"\b(outside|off)[- ]?(the )?app\b|\binvoices?\b.{0,30}\boutside\b|\bnot (raised|billed|entered) (in|through|via) the app\b",
     "I can't tell which invoices were raised outside the app: the sales numbers I can read do not split invoices by where they were raised."),
    (r"\bclass[- ]?[abc]\b.{0,40}\b(not visited|unvisited|never visited|since|last visit)\b|\b(unvisited|not visited)\b.{0,40}\bclass[- ]?[abc]\b",
     "I can count outlets by class, but I don't have the last visit date of each outlet, so I can't list outlets by class that were not visited."),
    (r"\borders?\b.{0,40}\b(today|yesterday|daily|per day|each day|a day|on the \d)|\b(today|yesterday|daily|per day)\b.{0,25}\borders?\b",
     "The app has no per-day order count. It has invoiced value and bills this month by person, and visits today by team; ask for sales this month or visits today."),
    (r"\b(outlets?|shops?|stores?|customers?)\b.{0,50}\b(not|never|haven'?t|hasn'?t|yet to be|un)[- ]?(been )?visited\b.{0,40}"
     r"\b(since|for (more than |over )?\d+ (days?|weeks?|months?)|in (the )?(last|past) \d+ (days?|weeks?|months?))\b|"
     r"\b(unvisited|not visited|never visited)\b.{0,30}\bsince\b|\bsince\b.{0,30}\b(unvisited|not visited)\b",
     "I don't have the last visit date of each outlet, so I can't list outlets that were not visited since a date. "
     "I can show the outlets missed in a recent week, or the outlets still to visit today."),
    (r"\b(which|what|list|show|name)\b.{0,25}\b(outlets?|shops?|stores?)\b.{0,30}\b(skip\w*|missed|miss|not visited|unvisited|dropped)\b",
     "I can count the outlets missed and show them per person, but I can't list the individual outlets in the data I can read."),
    (r"\bclaim\w*\b.{0,40}\b(eligib\w*|entitle\w*|allowed|exceed\w*|above|more than|over the limit)\b|\b(eligib\w*|entitle\w*)\b.{0,30}\bclaim\w*",
     "Distributor claims and their eligibility are not in the data I can read. I can show sales by person and team."),
    (r"\bwhy (was|is|were|did)\b.{0,40}\b(absent|on leave|off|away)\b|\breasons? (for|of) (the )?(absence|leave|absent)\b",
     "Absence reasons are not recorded: an absent day has no reason, and a leave day carries a leave type only."),
)


def no_data(question: str):
    """The honest reply for a question the data cannot answer, or None."""
    q = " ".join(question.lower().replace("?", " ").split())
    for pattern, reply in NO_DATA:
        if re.search(pattern, q):
            return {"answer": reply, "table": [], "sql": None, "source": "no_data"}
    return None


# ---------------------------------------------------------------- typos
VOCAB = """what which who whom where when why how many much show list tell give score scores target targets visit visits visited
check checked checking checkin team teams missed miss absent absence leave leaves late started start behind pace pending plan plans
approval approvals approve approved rejected escalation escalations escalated open task tasks overdue sales sold invoiced invoice
revenue outlet outlets beat beats area areas today yesterday tomorrow week month last this completed complete completion checklist
invalid genuine mock geofence performing performance underperforming worst best lowest highest top bottom people person manager
report reports nudge nudges message messages notification notifications attendance present working market issues problems attention
status summary overview update doing double remaining mean means meaning does work works page tab button bell card cards
label labels column columns section badge press click chat people use used using find where here open close closed screen left covered cover people please about need needs should know anything
anyone everyone someone team average total count number percent percentage minimum maximum time duration far close distance
""".split()
STOP_WORDS = set("""the and for you are was were has have had can will not but all any from with that this they them then than when
into over under after before again here there their about does did done are our out off his her its who how why""".split())
SHORT_TYPOS = {"wat": "what", "wht": "what", "wich": "which", "whic": "which", "scor": "score", "scre": "score", "tody": "today",
               "vist": "visit", "taks": "task", "tsks": "tasks", "whos": "who", "hw": "how", "mant": "many", "mny": "many"}
_vocab_cache = {}


def _names() -> set:
    if "names" not in _vocab_cache:
        words = set()
        for r in fetch("SELECT persona_name, area FROM CORE.HIERARCHY_MASTER"):
            words |= set(re.findall(r"[a-z]+", f"{r['persona_name']} {r['area'] or ''}".lower()))
        for r in fetch("SELECT beat_name, locality, area FROM CORE.BEAT_MASTER"):
            words |= set(re.findall(r"[a-z]+", f"{r['beat_name']} {r['locality']} {r['area']}".lower()))
        _vocab_cache["names"] = words
    return _vocab_cache["names"]


def _known_words() -> set:
    """Every word the app itself uses (its code, the rule book and the guide): a word in this set is never 'corrected'."""
    if "known" not in _vocab_cache:
        root = Path(__file__).resolve().parent.parent
        files = [f for f in (root / "ai").glob("*.py") if f.name != "intents_more.py"] + list((root / "docs" / "policies").glob("*.md"))
        text = " ".join(f.read_text(encoding="utf-8", errors="ignore") for f in files)
        _vocab_cache["known"] = set(re.findall(r"[a-z]{3,}", text.lower()))
    return _vocab_cache["known"]


def fix_typos(question: str) -> str:
    """Replace words that are one slip away from a domain word (chekced -> checked); names, codes and known words stay."""
    vocab, names, known = set(VOCAB), _names(), _known_words()
    out = []
    for word in question.split():
        core = re.sub(r"[^A-Za-z]", "", word)
        low = core.lower()
        if len(low) < 3 or low in vocab or low in names or low in known or low in STOP_WORDS or re.search(r"\d", word) or low.endswith("s") and low[:-1] in vocab:
            out.append(word)
            continue
        fixed = SHORT_TYPOS.get(low)
        if fixed is None and len(low) >= 5:
            close = difflib.get_close_matches(low, VOCAB, 1, 0.82)
            fixed = close[0] if close and abs(len(close[0]) - len(low)) <= 2 and close[0][0] == low[0] else None
        out.append(word.replace(core, fixed) if fixed else word)
    return " ".join(out)


# ---------------------------------------------------------------- the table
EXTRA = (
    ("headline", (r"^(how are|how is) (things|everything|it going|the day)\b", r"\bwhat should i know\b",
                  r"anything (i should|to|that i should) (know|be aware|worry|flag)", r"\b(any|some) (issues?|problems?|concerns?)\b",
                  r"give me a (quick )?(update|summary|snapshot|rundown|picture)", r"what'?s (going on|happening|new|up)\b",
                  r"anything (important|wrong|urgent|new)", r"\bhow'?s it going\b"), headline, False,
     "score, today and what needs attention, in one answer"),
    ("attention", (r"who needs (my )?(attention|a look|follow[- ]?up|help)", r"who (should|do) i (look at|check on|follow up|watch)",
                   r"\bneeds? attention\b", r"who (is|are) (in trouble|at risk|a concern|a worry)", r"\bred flags?\b", r"who to watch"),
     attention, False, "people with a reason to look at them"),
    ("overdue_tasks", (r"\boverdue\b", r"\b(tasks?|to-?dos?)\b.{0,20}\b(late|past due)\b", r"\bpast due\b"), overdue_tasks, False, "tasks past due"),
    ("tasks_by_me", (r"tasks? (did )?(i|we)( did| do| have| had|'ve)? (assign|gave|give|given|set|delegat|creat)\w*",
                     r"(assigned|given|delegated) (by me|to my team)", r"what did i (assign|delegate|give)",
                     r"how many tasks did (i|we) (assign|give|set|delegate|create)"), tasks_by_me, True, "tasks you assigned"),
    ("escalations_resolved", (r"(resolved|closed|cleared|solved|settled) escalations?", r"escalations? (that )?(were |have been |are |got )?(resolved|closed|cleared|solved|settled)"),
     escalations_resolved, False, "resolved escalations"),
    ("oldest_escalation", (r"(oldest|longest|stuck|stale|longest[- ]waiting) (open |pending )?escalations?", r"escalations?.{0,25}(oldest|longest|stuck|waiting longest)"),
     oldest_escalation, False, "the escalation waiting longest"),
    ("invalid_by_reason", (r"\bmock\b", r"(outside|beyond|out of) (the )?geo-?fence", r"too short", r"short visits?",
                          r"\binvalid\b.{0,25}\b(by|per) (reason|cause|type|kind)\b", r"\b(reasons?|causes?) (for|of|behind) (the )?invalid\b",
                          r"(\b(not|non|never)|n'?t)[- ]?genuine\b"),          # A17: "not genuine" is "invalid"
     invalid_by_reason, False,
     "invalid visits by reason"),
    ("invalid_ranking", (r"\b(most|highest|worst|top|lowest|least|fewest|best)\b.{0,15}\binvalid\b", r"\binvalid (rate|percent|%|share|ratio)\b",
                         r"\binvalid\b.{0,15}\b(most|highest|worst)\b"), invalid_ranking, True,
     "who has the most invalid visits"),
    ("outlet_counts", (r"how many outlets\b(?!.*\b(visit|visited|plan|planned|bill|billed|order|today|missed|left|remaining|yesterday|week|did|were|per day))",
                       r"(number|count|total) of outlets", r"\bclosed outlets?\b", r"outlets? (by|per) (type|class|beat|dsr)",
                       r"outlets? (do )?we (have|cover)", r"outlets? (do )?(i|you) (have|cover)"), outlet_counts, False, "outlet counts"),
    ("my_manager", (r"who('s| is) my (manager|boss|supervisor|asm|tse|rsm|head|lead|regional manager|cluster head)", r"who do i report to",
                    r"who am i reporting to", r"my reporting (manager|line)"), my_manager, False, "your manager"),
    ("plan_tomorrow", (r"\b(plan|beat|route|schedule)\b.{0,25}\btomorrow\b", r"\btomorrow'?s? (plan|beat|route|schedule|visits?)\b",
                       r"\bvisits? (are )?(planned )?tomorrow\b"), plan_tomorrow, False, "tomorrow's plan"),
    ("at_target_count", (r"how many (\w+ ){0,2}(dsrs?|tses?|asms?|rsms?|chs?|people|persons|members|reps?|salespeople|reports|team)\b.{0,25}"
                         r"\b(at|on|above|meeting|met|reached|hit|achieved|achieving|making) (the )?(score )?target",
                         r"how many are (at|on|above|meeting) (the )?(score )?target"),
     at_target_count, True, "how many people are at the score target"),
    ("outlets_left", (r"outlets? (are |is )?(left|remaining|still to)", r"(left|remaining) (on|in|for) (my|the) (beat|plan|route|day)",
                      r"outlets? (do )?i (still )?(have )?(to|left)", r"how many outlets .*(left|remaining)", r"outlets? to (visit|cover) (today|now)"),
     outlets_left, False, "outlets still to visit today"),
)
