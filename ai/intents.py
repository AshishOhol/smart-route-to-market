"""Plain-language questions (A10 add-on): ~26 intents with trigger phrases, each answered by a vetted read.

No LLM and no text-to-SQL: every intent calls engine/kpi.py or reads an allowed view joined to V_SCOPE, so the numbers
equal the dashboard and are scoped to the viewer. Questions that name a person code, a date, a month or a number are
left to the text-to-SQL path; definition questions ("what is a ...", "why is my ...") are left to the rule book.
"""
import re
from dataclasses import dataclass
from typing import Callable

from engine import clock, kpi
from engine._util import fetch, fetch_one

RULE_LEAD = (r"^(why|when|how long|how does|what happens|what if|can i)\b", r"^how far\b(?!.*\btarget)", r"^what (is|are) an?\b",
             r"what (does|do) .* mean", r"what does the \w+ do", r"who (approves|gets|can approve)", r"difference between",
             r"how many .* (make|makes|count as|counts as)\b", r"how many .* can (a|an|be|the)\b")
SPECIFIC_MONTH = r"\b(january|february|march|april|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b"
PAST_WINDOW = r"\b(last|previous|past) (week|month|\d+)\b"       # a window the intents do not cover: SQL path
OTHER_TOPIC = r"\b(beats?|distributors?|skus?|products?|routes?)\b"       # not about people: left to the SQL path
NO_TEAM = "You have nobody under you, so this question has no answer for your role. Try one of the suggestions."


def _pc(x):
    """A fraction as percent with one decimal; None stays None."""
    return None if x is None else round(100 * float(x), 1)


def _g(x) -> str:
    return f"{x:g}"


def _role(viewer: str) -> str:
    return fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])["role"]


def _n(count, word: str) -> str:
    """'1 DSR', '2 DSRs'."""
    return f"{count} {word}" + ("" if count == 1 else "s")


def _is(count) -> str:
    return "is" if count == 1 else "are"


def _score_row(r: dict) -> dict:
    out = {"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
           "score_pct": _pc(r["score_pct"])}
    if r.get("score_days") is not None:
        out["days_at_target"], out["completed_days"] = r["score_days_met"], r["score_days"]
    out["on_target"] = r["score_on_target"]
    out["trend_points"] = None if r["score_trend_pts"] is None else round(float(r["score_trend_pts"]), 1)
    return out


def _trend_text(r: dict) -> str:
    pts = r["score_trend_pts"]
    if pts is None or r.get("score_trend") is None:
        return ""
    if r["score_trend"] == "flat":
        return f", about flat ({_g(round(abs(pts), 1))} points) since the previous day"
    return f", {r['score_trend']} {_g(round(abs(pts), 1))} points since the previous day"


# ---------------------------------------------------------------- handlers: (viewer, question) -> (answer, rows)
def team_status(viewer, q):
    s, t = kpi.kpi_summary(viewer), kpi.today_progress(viewer)
    if s["score_pct"] is None:
        text = "No completed working day yet, so there is no score."
    else:
        text = (f"Score {_pc(s['score_pct'])}% of days at target, {'above' if s['score_on_target'] else 'below'} the "
                f"{_g(_pc(s['score_target_pct']))}% target{_trend_text(s)}. Visit completion on completed days "
                f"{_pc(s['completion_done_pct'])}%.")
    text += (f" Today so far: {t['genuine_today']} genuine visits of {t['planned_today']} planned, target "
             f"{t['target_today']}, {t['remaining_to_target']} to go.")
    row = _score_row(s)
    row.update(completion_done_pct=_pc(s["completion_done_pct"]), genuine_today=t["genuine_today"],
               planned_today=t["planned_today"], target_today=t["target_today"], remaining_to_target=t["remaining_to_target"])
    return text, [row]


def my_score(viewer, q):
    s = kpi.kpi_summary(viewer)
    if s["score_pct"] is None:
        return "No completed working day yet, so there is no score.", []
    days = f" ({s['score_days_met']} of {s['score_days']} completed working days)" if s.get("score_days") else ""
    return (f"Score {_pc(s['score_pct'])}%{days}, {'above' if s['score_on_target'] else 'below'} the "
            f"{_g(_pc(s['score_target_pct']))}% target{_trend_text(s)}."), [_score_row(s)]


def score_trend(viewer, q):
    s = kpi.kpi_summary(viewer)
    if s["score_trend_pts"] is None:
        return "There is no previous completed day to compare with.", [_score_row(s)]
    word = {"up": "improving", "down": "getting worse", "flat": "steady"}[s["score_trend"]]
    return (f"The score is {word}: {_pc(s['score_pct'])}%{_trend_text(s)} "
            f"(through {s['score_through']})."), [_score_row(s)]


def below_target(viewer, q):
    rows = [r for r in kpi.kpi_people(viewer) if r["score_on_target"] is False]
    if not rows:
        return "Nobody under you is below the score target.", []
    s = kpi.kpi_summary(viewer)
    names = ", ".join(f"{r['persona_code']} ({_pc(r['score_pct'])}%)" for r in rows[:8])
    return (f"{_n(len(rows), 'person')} under you {_is(len(rows))} below the {_g(_pc(s['score_target_pct']))}% score target: {names}."), \
        [_score_row(r) for r in rows]


def _week_start() -> str:
    from datetime import date, timedelta
    today = date.fromisoformat(clock.today())
    return (today - timedelta(days=today.weekday())).isoformat()


def _missed_window(q: str, last_done: str):
    """(label, start, end) for the question: yesterday | this month | last completed day span of this week (default)."""
    today = clock.today()
    if "yesterday" in q or "last day" in q:
        return "yesterday", last_done, last_done
    if "month" in q:
        return "this month", today[:8] + "01", last_done
    return "this week", _week_start(), last_done


def missed_target(viewer, q):
    s = kpi.kpi_summary(viewer)
    if s["score_through"] is None:
        return "No working day has been completed yet.", []
    target = _g(_pc(s["score_target_pct"]))
    label, start, end = _missed_window(q, s["score_through"])
    if start > end:
        return f"No completed working day in {label} yet. Today is still in progress.", []
    rows = fetch(
        "SELECT d.persona_code, sc.persona_name, d.plan_date, d.planned, d.genuine_visits, d.target, d.completion_pct "
        "FROM APP.V_DSR_DAY d JOIN APP.V_SCOPE sc ON sc.persona_code = d.persona_code "
        "WHERE sc.viewer_code = ? AND sc.role = 'DSR' AND sc.persona_code <> ? AND d.is_working_day AND d.planned > 0 "
        "AND NOT d.target_met AND d.plan_date >= CAST(? AS DATE) AND d.plan_date <= CAST(? AS DATE) "
        "ORDER BY d.plan_date, d.persona_code", [viewer, viewer, start, end])
    for r in rows:
        r["completion_pct"] = _pc(r["completion_pct"])
        r["plan_date"] = str(r["plan_date"])[:10]
    if not rows:
        return f"Every DSR under you met the {target}% daily target on completed days {label} ({start} to {end}).", []
    per = {}
    for r in rows:
        per.setdefault(r["persona_code"], []).append(r["plan_date"])
    who = ", ".join(f"{c} ({len(d)} day{'s' if len(d) > 1 else ''})" for c, d in per.items())
    return (f"{_n(len(per), 'DSR')} missed the {target}% daily target on completed days {label} ({start} to {end}): {who}. "
            "Today is still in progress and is not counted."), rows


def behind(viewer, q):
    rows = kpi.behind_pace(viewer)
    if not rows:
        return "Nobody is behind the usual pace right now.", []
    who = ", ".join(f"{r['persona_code']} ({r['genuine_visits']} visits, about {_g(r['expected_genuine'])} expected)" for r in rows)
    return f"{_n(len(rows), 'DSR')} {_is(len(rows))} behind the usual pace today: {who}.", [
        {k: r[k] for k in ("persona_code", "persona_name", "tse_code", "planned", "target", "genuine_visits", "expected_genuine")}
        for r in rows]


def _role_in(q: str):
    for word, role in (("dsr", "DSR"), ("tse", "TSE"), ("asm", "ASM"), ("rsm", "RSM"), ("cluster", "CH")):
        if re.search(rf"\b{word}s?\b", q):
            return role
    return None


def _ranked(viewer, q, worst: bool):
    role = _role_in(q)
    rows = [r for r in (kpi.kpi_people(viewer, role) if role else kpi.kpi_by_report(viewer)) if r["score_pct"] is not None]
    if not rows:
        return NO_TEAM if _role(viewer) == "DSR" else "There is no score to rank yet.", []
    rows = rows if worst else list(reversed(rows))
    top = rows[:5]
    label = "lowest" if worst else "highest"
    names = "; ".join(f"{r['persona_code']} ({r['persona_name']}) {_pc(r['score_pct'])}%" for r in top)
    return f"{label.capitalize()} scores {'among ' + role + 's' if role else 'directly under you'}: {names}.", [_score_row(r) for r in top]


def worst(viewer, q):
    return _ranked(viewer, q, True)


def best(viewer, q):
    return _ranked(viewer, q, False)


def ranking(viewer, q):
    role = _role_in(q)
    rows = kpi.kpi_people(viewer, role) if role else kpi.kpi_by_report(viewer)
    if not rows:
        return NO_TEAM, []
    return f"Scores of {_n(len(rows), role or 'person')}{'' if role else ' directly under you'}, lowest first.", \
        [_score_row(r) for r in rows]


def _attendance(viewer: str) -> list:
    """Attendance rows of the people below the viewer; for a DSR (nobody below) their own row from their days."""
    people = kpi.attendance_today(viewer)
    if people or _role(viewer) != "DSR":
        return people
    s, days = kpi.kpi_summary(viewer), kpi.attendance_days(viewer, viewer)
    today = next((d for d in days if d["is_today"]), None)
    gone = [str(d["att_date"])[:10] for d in days if d["status"] == "Absent"]
    return [{"persona_code": viewer, "persona_name": s["persona_name"], "role": "DSR",
             "absent_days": len(gone), "leave_days": sum(d["status"] == "Leave" for d in days),
             "late_days": sum(bool(d["late_start"]) for d in days), "last_absent_date": gone[-1] if gone else None,
             "absent_today": bool(today and today["status"] == "Absent"), "leave_today": bool(today and today["status"] == "Leave"),
             "is_late_today": bool(today and today["late_start"])}]


def absent(viewer, q):
    people = _attendance(viewer)
    if not people:
        return NO_TEAM, []
    today = [p["persona_code"] for p in people if p["absent_today"]]
    rows = [{"persona_code": p["persona_code"], "persona_name": p["persona_name"], "role": p["role"],
             "absent_days": p["absent_days"], "last_absent_date": None if p["last_absent_date"] is None else str(p["last_absent_date"])[:10],
             "absent_today": bool(p["absent_today"])} for p in people if p["absent_days"] or p["absent_today"]]
    now = "Absent today: " + (", ".join(today) if today else "nobody") + ". "
    if not rows:
        return now + "Nobody has been absent this month.", []
    who = ", ".join(f"{r['persona_code']} ({r['absent_days']} day{'s' if r['absent_days'] > 1 else ''})" for r in rows)
    return now + f"Absent days this month: {who}.", rows


def leave(viewer, q):
    people = _attendance(viewer)
    if not people:
        return NO_TEAM, []
    today = [p["persona_code"] for p in people if p["leave_today"]]
    rows = [{"persona_code": p["persona_code"], "persona_name": p["persona_name"], "role": p["role"],
             "leave_days": p["leave_days"], "leave_today": bool(p["leave_today"])} for p in people if p["leave_days"]]
    now = "On leave today: " + (", ".join(today) if today else "nobody") + ". "
    if not rows:
        return now + "Nobody has taken leave this month.", []
    return now + "Leave days this month: " + ", ".join(f"{r['persona_code']} ({r['leave_days']})" for r in rows) + ".", rows


def late(viewer, q):
    people = _attendance(viewer)
    if not people:
        return NO_TEAM, []
    rows = [{"persona_code": p["persona_code"], "persona_name": p["persona_name"], "role": p["role"],
             "late_days": p["late_days"], "late_today": bool(p["is_late_today"])} for p in people if p["late_days"]]
    today = [r["persona_code"] for r in rows if r["late_today"]]
    now = "Started late today: " + (", ".join(today) if today else "nobody") + ". "
    if not rows:
        return now + "Nobody has started late this month.", []
    return now + "Late starts this month: " + ", ".join(f"{r['persona_code']} ({r['late_days']})" for r in rows) + ".", rows


def not_checked_in(viewer, q):
    rows = kpi.today_by_report(viewer) or [kpi.today_progress(viewer)]
    rows = [r for r in rows if r["dsrs_not_checked_in"]]
    if not rows:
        return "Every working DSR has checked in.", []
    total = sum(r["dsrs_not_checked_in"] for r in rows)
    who = ", ".join(f"{r['persona_code']} ({r['dsrs_not_checked_in']})" for r in rows)
    return f"{_n(total, 'working DSR')} {'has' if total == 1 else 'have'} not checked in yet: {who}.", [
        {"persona_code": r["persona_code"], "persona_name": r["persona_name"], "dsrs_working": r["dsrs_working"],
         "dsrs_not_checked_in": r["dsrs_not_checked_in"]} for r in rows]


def open_escalations(viewer, q):
    rows = [r for r in kpi.escalation_counts(viewer) if r["received_open"]]
    if not rows:
        return "There are no open escalations in your team.", []
    total = sum(r["received_open"] for r in rows)
    who = ", ".join(f"{r['persona_code']} ({r['received_open']})" for r in rows)
    return f"{_n(total, 'open escalation')}, held by: {who}.", [
        {k: r[k] for k in ("persona_code", "persona_name", "role", "received_open", "oldest_open_hours")} for r in rows]


def escalations_to_me(viewer, q):
    rows = kpi.escalation_list(viewer, "received", "Open")
    if not rows:
        return "No open escalation is waiting for you.", []
    return f"{_n(len(rows), 'open escalation')} {_is(len(rows))} waiting for you.", [
        {"escalation_id": r["escalation_id"], "rule_code": r["rule_code"], "subject": r["subject_name"],
         "reason": r["reason"], "age_hours": r["age_hours"]} for r in rows]


def _today_text(t: dict, who: str) -> str:
    return (f"{who} {t['genuine_today']} genuine visits of {t['planned_today']} planned so far today; target "
            f"{t['target_today']}, {t['remaining_to_target']} still to go.")


def _today_row(t: dict) -> dict:
    return {k: t[k] for k in ("persona_code", "persona_name", "planned_today", "genuine_today", "invalid_today",
                              "target_today", "remaining_to_target")}


def visits_today(viewer, q):
    t = kpi.today_progress(viewer)
    return _today_text(t, "Your team has" if t["role"] != "DSR" else "You have"), [_today_row(t)]


def target_gap_today(viewer, q):
    t = kpi.today_progress(viewer)
    return (f"{t['remaining_to_target']} more genuine visits are needed to reach today's target of {t['target_today']} "
            f"({t['genuine_today']} done)."), [_today_row(t)]


def present_today(viewer, q):
    t = kpi.today_progress(viewer)
    return (f"{t['dsrs_working']} DSRs are working today, {t['dsrs_absent']} absent, {t['dsrs_on_leave']} on leave."), [
        {k: t[k] for k in ("persona_code", "dsr_count", "dsrs_working", "dsrs_absent", "dsrs_on_leave")}]


def _open_rows(viewer: str, column: str) -> list:
    """V_KPI_OPEN rows of the viewer and the people directly under them where `column` is above 0."""
    return fetch(f"SELECT x.persona_code, x.persona_name, x.role, x.{column} FROM APP.V_KPI_OPEN x "
                 "JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code WHERE s.viewer_code = ? "
                 f"AND (x.persona_code = ? OR x.reports_to = ?) AND x.{column} > 0 ORDER BY x.persona_code",
                 [viewer, viewer, viewer])


def pending_plans(viewer, q):
    mine = fetch_one("SELECT pending_plans FROM APP.V_KPI_OPEN WHERE persona_code = ?", [viewer])["pending_plans"]
    rows = [r for r in _open_rows(viewer, "pending_plans") if r["persona_code"] != viewer]
    if not mine:
        return "No plan is waiting for approval.", []
    return f"{_n(mine, 'plan')} {_is(mine)} waiting for approval" + (": " + ", ".join(f"{r['persona_code']} ({r['pending_plans']})" for r in rows) if rows else "") + ".", rows


def open_tasks(viewer, q):
    mine = fetch_one("SELECT open_tasks FROM APP.V_KPI_OPEN WHERE persona_code = ?", [viewer])["open_tasks"]
    rows = [r for r in _open_rows(viewer, "open_tasks") if r["persona_code"] != viewer]
    if not mine:
        return "There are no open tasks.", []
    return f"{_n(mine, 'task')} {_is(mine)} open" + (": " + ", ".join(f"{r['persona_code']} ({r['open_tasks']})" for r in rows) if rows else "") + ".", rows


def _lower_first(text: str) -> str:
    """'Open tasks' -> 'open tasks', but 'DSRs absent' stays."""
    return text if text[:2].isupper() else text[0].lower() + text[1:]


def what_today(viewer, q):
    open_row = fetch_one("SELECT pending_plans, open_escalations, open_tasks FROM APP.V_KPI_OPEN WHERE persona_code = ?", [viewer])
    t = kpi.today_progress(viewer)
    items = [("Plans waiting for approval", open_row["pending_plans"]), ("Open escalations", open_row["open_escalations"]),
             ("Open tasks", open_row["open_tasks"]), ("DSRs not checked in", t["dsrs_not_checked_in"]),
             ("DSRs behind the usual pace", t["behind_pace_dsrs"] or 0), ("DSRs absent today", t["dsrs_absent"])]
    rows = [{"item": k, "count": int(v or 0)} for k, v in items]
    todo = [r for r in rows if r["count"]]
    if not todo:
        return "Nothing needs your attention right now.", rows
    return "Needs your attention: " + "; ".join(f"{_lower_first(r['item'])} {r['count']}" for r in todo) + ".", rows


def invalid_visits(viewer, q):
    rows = fetch(
        "SELECT x.persona_code, sc.persona_name, SUM(x.visits) AS visits, SUM(x.invalid) AS invalid_visits, "
        "SUM(x.invalid_mock) AS mock_gps_visits FROM APP.V_VISIT_QUALITY x JOIN APP.V_SCOPE sc ON sc.persona_code = x.persona_code "
        "WHERE sc.viewer_code = ? AND x.role = 'DSR' AND x.visit_date >= CAST(? AS DATE) AND x.visit_date <= CAST(? AS DATE) "
        "GROUP BY x.persona_code, sc.persona_name HAVING SUM(x.invalid) > 0 ORDER BY SUM(x.invalid) DESC, x.persona_code",
        [viewer, clock.today()[:8] + "01", clock.today()])
    if not rows:
        return "No invalid visits this month.", []
    for r in rows:
        r["invalid_pct"] = round(100 * r["invalid_visits"] / r["visits"]) if r["visits"] else None
    total, visits = sum(r["invalid_visits"] for r in rows), sum(r["visits"] for r in rows)
    top = rows[0]
    return (f"{total} invalid visits this month so far, most at {top['persona_code']} ({top['persona_name']}): "
            f"{top['invalid_visits']} of {top['visits']} visits."), rows[:8]


def sales(viewer, q):
    rows = fetch(
        "SELECT m.persona_code, sc.persona_name, m.invoiced_value, m.target_value, m.achievement_pct FROM APP.V_SALES_MTD m "
        "JOIN APP.V_SCOPE sc ON sc.persona_code = m.persona_code WHERE sc.viewer_code = ? AND m.month_start = CAST(? AS DATE) "
        "AND m.achievement_pct IS NOT NULL ORDER BY m.achievement_pct, m.persona_code", [viewer, clock.today()[:8] + "01"])
    if not rows:
        return "There are no sales targets in your team this month.", []
    for r in rows:
        r["achievement_pct"] = round(100 * float(r["achievement_pct"]))
    most = bool(re.search(r"\b(most|top|best|highest)\b", q))
    rows = rows[::-1] if most else rows
    first = rows[0]
    return (f"Sales achievement this month for {len(rows)} DSRs; {'highest' if most else 'lowest'} {first['persona_code']} "
            f"({first['persona_name']}) at {first['achievement_pct']}%."), rows


def market_day(viewer, q):
    rows = fetch(
        "SELECT t.persona_code, sc.persona_name, CAST(SUM(CASE WHEN t.market_day THEN 1 ELSE 0 END) AS INTEGER) AS market_days, "
        "CAST(SUM(CASE WHEN t.is_working_day THEN 1 ELSE 0 END) AS INTEGER) AS working_days FROM APP.V_TSE_DAY t "
        "JOIN APP.V_SCOPE sc ON sc.persona_code = t.persona_code WHERE sc.viewer_code = ? AND t.plan_date >= CAST(? AS DATE) "
        "AND t.plan_date <= CAST(? AS DATE) GROUP BY t.persona_code, sc.persona_name ORDER BY t.persona_code",
        [viewer, clock.today()[:8] + "01", clock.today()])
    if not rows:
        return "There is no TSE in your team.", []
    return "Market days this month: " + ", ".join(f"{r['persona_code']} {r['market_days']} of {r['working_days']} working days" for r in rows) + ".", rows


def team_size(viewer, q):
    rows = fetch("SELECT s.role, COUNT(*) AS people FROM APP.V_SCOPE s WHERE s.viewer_code = ? AND s.persona_code <> ? "
                 "GROUP BY s.role ORDER BY MIN(CASE s.role WHEN 'CH' THEN 1 WHEN 'RSM' THEN 2 WHEN 'ASM' THEN 3 WHEN 'TSE' THEN 4 ELSE 5 END)",
                 [viewer, viewer])
    if not rows:
        return NO_TEAM, []
    return "Your team: " + ", ".join(f"{r['people']} {r['role']}" for r in rows) + ".", rows


def completion(viewer, q):
    s = kpi.kpi_summary(viewer)
    if s["completion_done_pct"] is None:
        return "No completed working day yet, so there is no visit completion.", []
    return (f"Visit completion on completed days: {_pc(s['completion_done_pct'])}% "
            f"({s['genuine_done']} genuine visits of {s['planned_done']} planned)."), [
        {"persona_code": s["persona_code"], "genuine_done": s["genuine_done"], "planned_done": s["planned_done"],
         "completion_done_pct": _pc(s["completion_done_pct"])}]


# ---------------------------------------------------------------- a named person (A10b)
NO_PERSON = "I can't find that person in your team."
PERSON_FILLER = set("""how is are was were doing do does did why what about whats the a an of and tell me show info status update
performing perform performance score scores low lower lowest high bad weak behind going been so far today this month he she
they his her him them look looks looking numbers stats details report summary give please for with""".split())
NOT_NAMES = {"dsr", "tse", "asm", "rsm", "the", "what", "how", "why", "who", "which", "monday", "tuesday", "wednesday",
             "thursday", "friday", "saturday", "sunday", "today", "yesterday", "tomorrow"}


def _scope_people(viewer: str) -> list:
    return fetch("SELECT persona_code, persona_name, role FROM APP.V_SCOPE WHERE viewer_code = ? ORDER BY persona_code", [viewer])


PERSON_CODE = r"\b(?:ds|ts|as|rs|ch|gt)\d{3}\b"


def person_match(question: str, viewer: str):
    """The person a question is about: ('found', code) | ('ambiguous', [codes]) | ('missing', None) | None.

    Only a question that is just about that person ("how is DS008 doing", "why is DS008 low", "what about Ganesh") counts:
    any other content word, a number or a month leaves it to the other intents or to SQL. A code outside the viewer's team
    and an unknown name are both 'missing' (nothing is said about who exists elsewhere).
    """
    low = " ".join(question.lower().replace("?", " ").replace("'s", " ").replace("'", "").split())
    codes = re.findall(PERSON_CODE, low)
    if re.search(SPECIFIC_MONTH, low) or len(codes) > 1:
        return None
    people = _scope_people(viewer)
    by_code = {p["persona_code"].lower(): p["persona_code"] for p in people}
    rest = re.sub(PERSON_CODE, " ", low)
    names = {}
    for word in dict.fromkeys(re.findall(r"[a-z]{3,}", rest)):
        owners = [p["persona_code"] for p in people if word in re.findall(r"[a-z]{3,}", p["persona_name"].lower())]
        if owners and word not in PERSON_FILLER:
            names[word] = owners
    for word in names:
        rest = re.sub(rf"\b{word}\b", " ", rest)
    left = [w for w in re.findall(r"[a-z0-9]+", rest) if w not in PERSON_FILLER]
    if codes:
        if left:
            return None
        return ("found", by_code[codes[0]]) if codes[0] in by_code else ("missing", None)
    if names:
        common = set.intersection(*[set(v) for v in names.values()])
        if left or not common:
            return None
        return ("found", next(iter(common))) if len(common) == 1 else ("ambiguous", sorted(common))
    caps = {m.group().lower() for m in re.finditer(r"\b[A-Z][a-z]{2,}\b", question) if m.start() > 0}
    unknown = caps - NOT_NAMES - PERSON_FILLER
    if unknown and not [w for w in left if w not in unknown]:
        return ("missing", None)
    return None


def _count(days: list, key) -> int:
    return sum(1 for d in days if key(d))


def person_answer(viewer: str, code: str, question: str = "") -> dict:
    """Score, days at target, trend, completion, absent/late days, invalid visits, pace and escalations of one person."""
    s = kpi.kpi_summary(viewer, code)
    t = kpi.today_progress(viewer, code)
    days = kpi.attendance_days(viewer, code) if s["role"] in ("DSR", "TSE") else []
    absent, late = _count(days, lambda d: d["status"] == "Absent"), _count(days, lambda d: d["late_start"])
    esc = next((r for r in kpi.escalation_counts(viewer) if r["persona_code"] == code), None)
    pace = t["behind_pace"] if s["role"] == "DSR" else None
    parts = []
    if s["score_pct"] is None:
        parts.append("no score yet (no completed working day)")
    else:
        days_at = f" ({s['score_days_met']} of {s['score_days']} completed working days at target)" if s.get("score_days") else ""
        parts.append(f"score {_pc(s['score_pct'])}%{days_at}, {'above' if s['score_on_target'] else 'below'} the "
                     f"{_g(_pc(s['score_target_pct']))}% target{_trend_text(s)}")
    if s["completion_done_pct"] is not None:
        parts.append(f"visit completion {_pc(s['completion_done_pct'])}%")
    if days:
        parts.append(f"{_n(absent, 'absent day')} and {_n(late, 'late start')} this month")
    parts.append(f"{s['invalid_visits']} invalid visits this month")
    if pace is not None:
        parts.append("behind the usual pace today" if pace else "not behind the usual pace today")
    if esc is not None:
        parts.append(f"{esc['received_open']} open escalations held")
    why = " The data has no reasons, only these numbers." if question.lower().startswith("why") else ""
    row = {"persona_code": code, "persona_name": s["persona_name"], "role": s["role"], "score_pct": _pc(s["score_pct"]),
           "days_at_target": s.get("score_days_met"), "completed_days": s.get("score_days"),
           "trend_points": None if s["score_trend_pts"] is None else round(float(s["score_trend_pts"]), 1),
           "completion_done_pct": _pc(s["completion_done_pct"]), "absent_days": absent if days else None,
           "late_starts": late if days else None, "invalid_visits": s["invalid_visits"], "behind_pace": pace,
           "open_escalations": None if esc is None else esc["received_open"]}
    return {"answer": f"{code} ({s['persona_name']}): " + "; ".join(parts) + "." + why, "table": [row], "sql": None,
            "source": "intent:person"}


def person_ambiguous(codes: list, viewer: str) -> dict:
    """Several people share that name: list them and ask for the code."""
    people = [p for p in _scope_people(viewer) if p["persona_code"] in codes]
    return {"answer": "More than one person matches: " + ", ".join(f"{p['persona_code']} ({p['persona_name']})" for p in people)
                      + ". Ask again with the code.", "table": [{"persona_code": p["persona_code"], "persona_name": p["persona_name"],
                                                                 "role": p["role"]} for p in people], "sql": None, "source": "intent:person"}


def _person_unreachable(viewer, q):
    raise AssertionError("the person intent is answered by person_answer")


# ---------------------------------------------------------------- the table
@dataclass(frozen=True)
class Intent:
    name: str
    patterns: tuple
    handler: Callable
    needs_team: bool = False      # a DSR has nobody under them: the handler answers NO_TEAM itself where it matters
    doc: str = ""


INTENTS = (
    Intent("missed_target", (r"\bmiss(ed|es)?\b.*\btarget", r"\bfail(ed|s)?\b.*\btarget", r"(didn'?t|did not|not) (meet|hit|reach|make)\b.*\btarget",
                             r"\btarget\b.*\bmiss", r"who (missed|failed)"), missed_target, True, "completed days below the 66% target"),
    Intent("below_target", (r"\b(below|under|off|not on|short of) (the )?target", r"not (meeting|hitting|reaching) (the )?target",
                            r"who is (not )?on target", r"underperform", r"(hasn'?t|haven'?t|not|never) (reached|met|hit|made) (the )?target"), below_target, True, "people whose score is below target"),
    Intent("behind", (r"who('s| is| are) (running |falling |lagging )?behind", r"behind (the )?(usual )?(pace|schedule)", r"falling behind",
                      r"\blagging\b", r"running slow", r"who is slow"), behind, True, "DSRs behind the usual pace now"),
    Intent("worst", (r"\b(lowest|worst|weakest|bottom|poorest|least)\b", r"who is (the )?(worst|weakest|lowest)",
                     r"needs? (help|coaching)", r"slack", r"not performing", r"struggl",
                     r"who should i (call|coach|talk to|check|help|visit) first"), worst, True, "lowest scores"),
    Intent("best", (r"\b(best|top|highest|strongest|star)\b", r"top performers?", r"doing (the )?best"), best, True, "highest scores"),
    Intent("ranking", (r"\brank(ing|ings)?\b", r"leader ?board", r"score ?card", r"scores? (of|for) (my|each|all|every)",
                       r"(show|list|give) (me )?(the )?(team )?scores?"), ranking, True, "scores of everyone under you"),
    Intent("team_status", (r"how (is|are) (my|the|our) (team|teams|people|dsrs)", r"how am i doing", r"how('s| is) everyone",
                           r"(team|overall) (status|performance|progress|summary)", r"how are we doing", r"(overview|status update)", r"on track"),
           team_status, False, "score, completion and today in one answer"),
    Intent("score_trend", (r"\bimprov", r"\btrend", r"getting (better|worse)", r"going (up|down)", r"\b(better|worse) than"),
           score_trend, False, "is the score going up or down"),
    Intent("my_score", (r"\b(my|our|team) score\b", r"days at target", r"^what('s| is) (the )?score", r"\bhow is the score"), my_score, False, "the score"),
    Intent("completion", (r"visit completion", r"completion", r"outlets? (did we|have we|were) visit(?!.*today)", r"how many outlets .*visit(?!.*today)",
                          r"visited so far"), completion, False, "visit completion on completed days"),
    Intent("absent", (r"anyone (off|away|missing)", r"\babsent\b", r"\babsentees?\b", r"\bno[- ]show", r"(did not|didn'?t|not) (come|turn up|show up)",
                      r"\babsence"), absent, False, "absent days and absent today"),
    Intent("leave", (r"\bon leave\b", r"\bleave\b", r"\bholiday"), leave, False, "leave days and on leave today"),
    Intent("late", (r"\blate\b", r"started late", r"late start"), late, False, "late starts"),
    Intent("not_checked_in", (r"(not|n'?t|yet to) (have )?check(ed)?[- ]?in", r"haven'?t checked", r"no check-?ins?", r"not (started|begun)",
                              r"who has not started"), not_checked_in, True, "working DSRs with no check-in today"),
    Intent("escalations_to_me", (r"escalations? (waiting|pending|for me|to me|assigned to me)", r"escalated to me",
                                 r"(my|waiting) escalations?"), escalations_to_me, False, "open escalations held by you"),
    Intent("open_escalations", (r"open escalations?", r"escalations? (are |is )?(open|pending|waiting|unresolved|outstanding)",
                                r"who has (any |an )?(open )?escalations?", r"how many (open )?escalations?", r"(any|unresolved) escalations?"),
           open_escalations, False, "open escalations by holder"),
    Intent("target_gap_today", (r"(how many|how much).*(left|more|remaining|short|to go|needed)", r"remaining (to|for) (the )?target",
                                r"how far (are we|is .*|am i) from (the |today'?s )?target", r"to reach (the |today'?s )?target"),
           target_gap_today, False, "visits still needed for today's target"),
    Intent("visits_today", (r"visits? today", r"today'?s visits", r"(visits?|outlets?|check-?ins?) (so far )?today", r"progress today",
                            r"how many (outlets|visits|check-?ins|orders|calls) .*today", r"today so far",
                            r"outlets? (were |have been |did we )?visit(ed)?.*today"), visits_today, False, "today's visits against plan"),
    Intent("present_today", (r"(present|working|in) today", r"attendance today", r"who is (in|working) today",
                              r"how many (are |people |dsrs |of us )?(present|working|in)\b", r"(came|come|coming|turned up|showed up) (to|for) work",
                              r"who (is|are) (here|at work)"), present_today, False,
           "DSRs working, absent and on leave today"),
    Intent("pending_plans", (r"pending plans?", r"plans? (are )?(waiting|pending|awaiting|not approved|to approve)",
                             r"(waiting|awaiting) (for )?(my )?approval", r"plans? .*approv"), pending_plans, False, "plans waiting for approval"),
    Intent("open_tasks", (r"open tasks?", r"overdue tasks?", r"tasks? (are )?(pending|due|overdue|open)", r"\bmy tasks\b", r"\btasks\b"),
           open_tasks, False, "open tasks"),
    Intent("what_today", (r"what should i (do|focus)", r"what do i (need|have) to do", r"what needs (my )?attention", r"\bpriorit",
                          r"to-?do", r"what('s| is) (urgent|important|pending)", r"where should i focus", r"what (can|should) i do",
                          r"any problems", r"anything (wrong|urgent|to worry)"),
           what_today, False, "what needs attention now"),
    Intent("invalid_visits", (r"invalid visits?", r"mock gps", r"fake gps", r"bad visits", r"flagged visits", r"outside the geo-?fence",
                              r"visits? (that )?(did not|didn'?t) count"), invalid_visits, False, "invalid visits this month"),
    Intent("sales", (r"\bsales\b", r"achievement", r"invoic", r"revenue", r"selling", r"who sold", r"sold the most"), sales, False, "sales achievement this month"),
    Intent("market_day", (r"how many market days?", r"market days? (so far|this month|did)", r"market days?\b.*\btse", r"\btse\b.*market days?"),
           market_day, True, "market days of the TSEs"),
    Intent("person", (), _person_unreachable, False, "one named person: score, absence, visits, escalations"),
    Intent("team_size", (r"how many (dsrs|tses|asms|rsms|people|persons|members|reports|salespeople)(?! (were|was|had|have|came|come|turned|showed|are (absent|late|behind|below)))",
                         r"who('s| is| are) in my team", r"my team members?", r"list my team"), team_size, True, "who is in the team"),
)


def _eligible(q: str) -> bool:
    """False for definition questions (rule book) and for questions that name a person, a date, a month or a number."""
    if any(re.search(p, q) for p in RULE_LEAD) or re.search(OTHER_TOPIC, q) or re.search(PAST_WINDOW, q):
        return False
    return not (re.search(r"\b[a-z]{2}\d{3}\b", q) or re.search(r"\d", q) or re.search(SPECIFIC_MONTH, q))


def match(question: str):
    """The intent whose phrases match the question best (most phrases; ties keep table order), or None."""
    q = " ".join(question.lower().replace("?", " ").split())
    if not _eligible(q):
        return None
    best_intent, best_hits = None, 0
    for intent in INTENTS:
        hits = sum(bool(re.search(p, q)) for p in intent.patterns)
        if hits > best_hits:
            best_intent, best_hits = intent, hits
    return best_intent


def answer(intent: Intent, viewer: str, question: str) -> dict:
    """Run the intent for the viewer: {answer, table, sql: None, source: 'intent:<name>'}."""
    if intent.needs_team and _role(viewer) == "DSR":
        return {"answer": NO_TEAM, "table": [], "sql": None, "source": f"intent:{intent.name}"}
    text, rows = intent.handler(viewer, " ".join(question.lower().split()))
    return {"answer": text, "table": rows, "sql": None, "source": f"intent:{intent.name}"}


# ---------------------------------------------------------------- suggested questions per role
SUGGESTIONS = {
    "GT": ["How is my team doing?", "Who missed their target this week?", "Which cluster has the lowest score?",
           "What should I do today?", "Who has open escalations?"],
    "CH": ["How is my team doing?", "Who missed their target this week?", "Which DSR is worst?",
           "Who was absent?", "What should I do today?"],
    "RSM": ["How is my team doing?", "Who is behind today?", "Who missed their target this week?",
            "Which DSR is worst?", "Which plans are waiting for approval?"],
    "ASM": ["How is my team doing?", "Who is behind today?", "Who was absent?", "Which plans are waiting for approval?"],
    "TSE": ["How many visits today?", "Who is behind today?", "Who has not checked in?", "Who missed their target this week?"],
    "DSR": ["How am I doing?", "How many visits today?", "What should I do today?", "Is my score improving?"],
}


def suggestions(role: str, limit: int = 4) -> list:
    """Up to `limit` clickable questions for the role; each one is answered by an intent."""
    return list(SUGGESTIONS.get(role, SUGGESTIONS["GT"]))[:limit]
