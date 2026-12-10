"""Plain-language questions (A10 add-on): ~26 intents with trigger phrases, each answered by a vetted read.

No LLM and no text-to-SQL: every intent calls engine/kpi.py or reads an allowed view joined to V_SCOPE, so the numbers
equal the dashboard and are scoped to the viewer. Questions that name a person code, a date, a month or a number are
left to the text-to-SQL path; definition questions ("what is a ...", "why is my ...") are left to the rule book.
"""
import difflib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from engine import clock, kpi
from engine._util import fetch, fetch_one

# A17: a definition question ("what is the cut-off for ...", "what counts as ...", "what does X mean") is answered from the
# glossary, the rule book or the guide, never by a data intent.
DEFINITION = (r"^what(?:'s| is| are) (?:the |a |an )?(?:cut-?offs?|thresholds?|definitions?|meaning|criteria|conditions?|rules?)\b|"
              r"\bwhat(?: \w+)? (?:counts?|is counted|qualifies|is classed|is treated) as\b|\bwhat is meant by\b|"
              r"\bwhat (?:does|do) .{1,60}\bmean\b|^define\b|\bdefinition of\b|\bmeaning of\b")
RULE_LEAD = (r"^(why|when|how long|how does|what happens|what if|can i)\b", r"^how far\b(?!.*\btarget)", r"^what (is|are) an?\b",
             r"what (does|do) .* mean", r"what does the \w+ do", r"who (approves|gets|can approve)", r"difference between",
             r"how many .* (make|makes|count as|counts as)\b", r"how many .* can (a|an|be|the)\b", DEFINITION)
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
    role = _role_in(q)
    if role and _role_gap(viewer, role, q):
        return _role_gap(viewer, role, q)
    rows = [r for r in (kpi.kpi_people(viewer, role) if role else kpi.kpi_people(viewer)) if r["score_on_target"] is False]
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
    role = _role_in(q)
    if role in ("CH", "RSM", "ASM", "TSE"):           # pace is a DSR measure; for a manager level "behind" is the score
        return below_target(viewer, q)
    rows = kpi.behind_pace(viewer)
    if not rows:
        return "Nobody is behind the usual pace right now.", []
    who = ", ".join(f"{r['persona_code']} ({r['genuine_visits']} visits, about {_g(r['expected_genuine'])} expected)" for r in rows)
    return f"{_n(len(rows), 'DSR')} {_is(len(rows))} behind the usual pace today: {who}.", [
        {k: r[k] for k in ("persona_code", "persona_name", "tse_code", "planned", "target", "genuine_visits", "expected_genuine")}
        for r in rows]


ROLE_RANK = {"GT": 0, "CH": 1, "RSM": 2, "ASM": 3, "TSE": 4, "DSR": 5}
ROLE_WORDS = ((r"\b(dsrs?|reps?|sales ?reps?|salesm[ae]n|salespeople|salespersons?)\b", "DSR"), (r"\btses?\b", "TSE"),
              (r"\b(asms?|area managers?)\b", "ASM"), (r"\b(rsms?|regional managers?|regions?)\b", "RSM"),
              (r"\b(clusters?|cluster heads?|chs?)\b", "CH"))


ROLE_LABEL = {"CH": "cluster", "RSM": "region", "ASM": "area", "TSE": "TSE", "DSR": "DSR"}


def _role_in(q: str):
    """The level a question is about (a cluster is a CH, a regional manager an RSM, an area manager an ASM), or None."""
    for pattern, role in ROLE_WORDS:
        if re.search(pattern, q):
            return role
    return None


def _role_gap(viewer: str, role: str, q: str):
    """(text, rows) when the question is about a level that is not below the viewer; None when it can be answered.

    'my cluster' asked by that cluster's head is a question about their own team; any other level at or above the viewer
    has nobody in scope.
    """
    mine = _role(viewer)
    if ROLE_RANK[role] > ROLE_RANK[mine]:
        return None
    if role == mine and re.search(r"\b(my|our)\b", q):
        return team_status(viewer, q)
    label = {"CH": "clusters", "RSM": "regional managers", "ASM": "area managers", "TSE": "TSEs", "DSR": "DSRs"}[role]
    return f"There are no {label} under you, so I can't answer for that level.", []


def _top_n(viewer, q, worst: bool, n: int):
    """'Top 3 performers': the DSRs (unless a level is named) with the n best or worst scores; everyone tied at the cut is shown."""
    role = _role_in(q) or "DSR"
    if _role_gap(viewer, role, q):
        return _role_gap(viewer, role, q)
    rows = [r for r in kpi.kpi_people(viewer, role) if r["score_pct"] is not None]
    if not rows:
        return "There is no score to rank yet.", []
    rows = rows if worst else list(reversed(rows))
    cut = rows[min(n, len(rows)) - 1]["score_pct"]
    shown = [r for r in rows if (r["score_pct"] <= cut if worst else r["score_pct"] >= cut)]
    names = "; ".join(f"{r['persona_code']} ({r['persona_name']}) {_pc(r['score_pct'])}%" for r in shown)
    tie = f" ({len(shown)} shown because they tie at the cut)" if len(shown) > n else ""
    return f"{'Bottom' if worst else 'Top'} {n} {role}s by score{tie}: {names}.", [_score_row(r) for r in shown]  # noqa


WHOLE_TEAM = re.compile(r"\b(my|our) (whole |entire |full )?(team|people|chain|staff|reports|org|organi[sz]ation)\b|\b(under|below) me\b|\bin my (team|chain)\b|"
                         r"\b(whole|entire|full) (company|organi[sz]ation|business|team|chain)\b|\b(company|org|organi[sz]ation)[- ]?wide\b|"
                         r"\b(everyone|everybody|overall|in total|across (the )?(company|organi[sz]ation|business))\b")


def _ranked(viewer, q, worst: bool):
    m = re.search(r"\b(top|bottom|best|worst|first|last) (\d+)\b|\b(\d+) (top|bottom|best|worst|lowest|highest)\b", q)
    if m:
        n, word = (int(m.group(2)), m.group(1)) if m.group(2) else (int(m.group(3)), m.group(4))
        if n > 0:
            return _top_n(viewer, q, word in ("bottom", "worst", "last", "lowest"), n)
    role = _role_in(q)
    if role and _role_gap(viewer, role, q):
        return _role_gap(viewer, role, q)
    whole = not role and bool(WHOLE_TEAM.search(q))                 # "my team" is everyone in scope, not only the direct reports
    rows = [r for r in (kpi.kpi_people(viewer, role) if (role or whole) else kpi.kpi_by_report(viewer)) if r["score_pct"] is not None]
    if not rows:
        return NO_TEAM if _role(viewer) == "DSR" else "There is no score to rank yet.", []
    rows = rows if worst else list(reversed(rows))
    ties = [r for r in rows if r["score_pct"] == rows[0]["score_pct"]]
    top = ties if len(ties) > 5 else rows[:max(5, len(ties))]
    label = "lowest" if worst else "highest"
    names = "; ".join(f"{r['persona_code']} ({r['persona_name']}) {_pc(r['score_pct'])}%" for r in top)
    where = "among " + role + "s" if role else ("among everyone in your team" if whole else "directly under you")
    return f"{label.capitalize()} scores {where}: {names}.", [_score_row(r) for r in top]


def worst(viewer, q):
    return _ranked(viewer, q, True)


def best(viewer, q):
    return _ranked(viewer, q, False)


def ranking(viewer, q):
    role = _role_in(q)
    if role and _role_gap(viewer, role, q):
        return _role_gap(viewer, role, q)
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
    own = int(mine) - sum(int(r["open_tasks"]) for r in rows)          # the viewer's own open tasks (the total includes them)
    if own > 0:
        rows = rows + [{"persona_code": viewer, "persona_name": "you", "role": _role(viewer), "open_tasks": own}]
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
    rows = [{k: (int(v) if k in ("visits", "invalid_visits", "mock_gps_visits") else v) for k, v in r.items()} for r in rows]
    if not rows:
        return "No invalid visits this month.", []
    for r in rows:
        r["invalid_pct"] = round(100 * r["invalid_visits"] / r["visits"]) if r["visits"] else None
    total, visits = sum(r["invalid_visits"] for r in rows), sum(r["visits"] for r in rows)
    top = rows[0]
    return (f"{total} invalid visits this month so far, most at {top['persona_code']} ({top['persona_name']}): "
            f"{top['invalid_visits']} of {top['visits']} visits."), rows[:8]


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


# ---------------------------------------------------------------- helpers for A10c: people, windows, dates
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SELF_WORDS = {"i", "me", "my", "mine", "myself"}


def _low(question: str) -> str:
    return " ".join(question.lower().replace("?", " ").replace("'s", " ").replace("'", "").replace(",", " ").split())


def _dm(day: str) -> str:
    """'2026-12-01' -> '1 Dec'."""
    d = datetime.strptime(day[:10], "%Y-%m-%d")
    return f"{d.day} {d:%b}"


def resolve_people(low: str, viewer: str) -> dict:
    """People named in a lower-case question: codes and first/last names inside the viewer's team.

    {codes: [in-scope codes in order], outside: n codes not in the team, ambiguous: [[codes]], rest: words left over}.
    """
    people = _scope_people(viewer)
    by_code = {p["persona_code"].lower(): p["persona_code"] for p in people}
    codes = re.findall(PERSON_CODE, low)
    found = [by_code[c] for c in dict.fromkeys(codes) if c in by_code]
    outside = len({c for c in codes if c not in by_code})
    rest, ambiguous = re.sub(PERSON_CODE, " ", low), []
    for word in dict.fromkeys(re.findall(r"[a-z]{3,}", rest)):
        if word in PERSON_FILLER or word in NOT_NAMES:
            continue
        owners = [p["persona_code"] for p in people if word in re.findall(r"[a-z]{3,}", p["persona_name"].lower())]
        if not owners:
            continue
        rest = re.sub(rf"\b{word}\b", " ", rest)
        if len(owners) == 1:
            found.append(owners[0]) if owners[0] not in found else None
        else:
            ambiguous.append(owners)
    return {"codes": found, "outside": outside, "ambiguous": ambiguous, "rest": re.findall(r"[a-z0-9]+", rest)}


# ---------------------------------------------------------------- no future leave data
NO_FUTURE_LEAVE = ("There is no future leave data: leave and absence are only recorded up to the demo date ({today}), so I "
                   "can't say who will be on leave or absent on a later day. Ask about today or a day that has passed.")
OFF_WORDS = r"\b(leaves?|holidays?|absen\w*|bunk\w*|vacation|time off|days? off|off tomorrow|off next|no[- ]shows?)\b"
FUTURE_WORDS = (r"\b(tomorrow|tomorow|tommorow|tmrw|tomoro|day after|upcoming|next (week|month|few days|monday|tuesday|wednesday|"
                r"thursday|friday|saturday|sunday)|coming (week|month|days|monday|tuesday|wednesday|thursday|friday)|"
                r"later this (week|month)|this weekend|who will|will be (on leave|absent|off)|will (take|go on) leave)\b")


def _future_date(low: str) -> bool:
    """True when the question names a day after the demo date ('15 dec', 'dec 15', '2026-12-15')."""
    today = clock.today()
    now = datetime.strptime(today, "%Y-%m-%d")
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?({'|'.join(MONTHS)})[a-z]*\b|\b({'|'.join(MONTHS)})[a-z]* (\d{{1,2}})\b", low):
        day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        try:
            if datetime(now.year, MONTHS.index(mon) + 1, int(day)) > now:
                return True
        except ValueError:
            continue
    return any(d > today for d in re.findall(r"\b20\d\d-\d\d-\d\d\b", low))


def future_leave(question: str) -> bool:
    """True for a leave/absence question about tomorrow or any later day (not for a rule question like 'can I take leave tomorrow')."""
    low = _low(question)
    if any(re.search(p, low) for p in RULE_LEAD) or re.search(r"\btarget\b", low) or not re.search(OFF_WORDS, low):
        return False
    return bool(re.search(FUTURE_WORDS, low) or _future_date(low))


def future_leave_text() -> str:
    return NO_FUTURE_LEAVE.format(today=_dm(clock.today()) + " " + clock.today()[:4])


# ---------------------------------------------------------------- most / least leave, absence, late starts
MORE = r"most|highest|maximum|max|top|biggest|largest|worst|frequent\w*|habitual\w*|repeat\w*|regular\w*|chronic"
LESS = r"fewest|least|lowest|minimum|smallest"
OFF_NOUN = r"leaves?|holidays?|absen\w+|bunk\w*|skipp?\w* (?:work|office|days?)|time off|days? off|off days|late(?: starts?)?|no[- ]shows?|truant\w*"
ALL_TIME = r"\b(overall|in total|all time|ever|since|till date|to date|altogether|entire|whole|so far)\b"
OFF_LABEL = {"leave": "leave days", "absent": "absent days", "late": "late starts", "both": "days off (leave plus absent)"}


def _off_kind(q: str) -> str:
    leave_w = re.search(r"\b(leaves?|holidays?|time off|days? off|off days|vacation)\b", q)
    absent_w = re.search(r"\b(absen\w+|bunk\w*|no[- ]shows?|truant\w*|skipp?\w* (work|office|days?))\b", q)
    if re.search(r"\blate\b", q) and not (leave_w or absent_w):
        return "late"
    return "both" if leave_w and absent_w else ("absent" if absent_w else "leave")


def _off_value(row: dict, kind: str) -> int:
    return row["leave_days"] + row["absent_days"] if kind == "both" else row[{"leave": "leave_days", "absent": "absent_days", "late": "late_days"}[kind]]


def _who(rows: list) -> str:
    names = [f"{r['persona_code']} ({r['persona_name']})" for r in rows[:5]]
    return ", ".join(names) + (f" and {len(rows) - 5} more" if len(rows) > 5 else "")


def _leaders(rows: list, kind: str, least: bool):
    """(people tied at the top or bottom, their value); ([], None) when nobody is listed."""
    if not rows:
        return [], None
    best = (min if least else max)(_off_value(r, kind) for r in rows)
    return [r for r in rows if _off_value(r, kind) == best], best


def leave_ranking(viewer, q):
    kind, least = _off_kind(q), bool(re.search(rf"\b({LESS})\b", q))
    month, whole = kpi.attendance_counts(viewer), kpi.attendance_counts(viewer, whole_window=True)
    if not month:
        return NO_TEAM, []
    label, today = OFF_LABEL[kind], clock.today()
    since = min(str(r["first_date"]) for r in whole)[:10]
    this_month = f"this month ({_dm(today[:8] + '01')} to {_dm(today)})"
    in_all = f"since {_dm(since)} (up to {_dm(today)})"
    all_time = bool(re.search(ALL_TIME, q)) and "this month" not in q
    rows, window = (whole, in_all) if all_time else (month, this_month)
    top, best = _leaders(rows, kind, least)
    word = "Fewest" if least else "Most"
    if len(rows) == 1:
        text = f"{_who(rows)}: {best} {label} {window}."
    elif best == 0 and not least:
        text = f"Nobody has any {label} {window}."
    else:
        text = f"{word} {label} {window}: {_who(top)} with {best}" + (" each." if len(top) > 1 else ".")
    if not all_time and len(rows) > 1:                    # the whole window too, when its answer differs
        top_all, best_all = _leaders(whole, kind, least)
        if {r["persona_code"] for r in top_all} != {r["persona_code"] for r in top} or best_all != best:
            text += f" {word} {label} {in_all}: {_who(top_all)} with {best_all}" + (" each." if len(top_all) > 1 else ".")
    month_by = {r["persona_code"]: r for r in month}
    name = {"leave": "leave_days", "absent": "absent_days", "late": "late_days", "both": "days_off"}[kind]
    table = [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
              f"{name}_this_month": _off_value(month_by[r["persona_code"]], kind) if r["persona_code"] in month_by else 0,
              f"{name}_since_start": _off_value(r, kind)} for r in whole]
    table.sort(key=lambda r: (r[f"{name}_this_month"] if not all_time else r[f"{name}_since_start"]) * (1 if least else -1))
    return text, table


# ---------------------------------------------------------------- sales: ranked by sales numbers, not by score
def _money(v) -> str:
    return f"{round(float(v or 0)):,}"


def sales(viewer, q):
    level = "ASM" if re.search(r"\b(asms?|area managers?|areas|(my|each|every|per|by) area)\b", q) else None
    own_level = bool(level) and level == _role(viewer) and bool(re.search(r"\b(my|our)\b", q))
    if own_level:                                                 # "sales of my area" by an area manager: their own team's roll-up row
        rows = [r for r in kpi.sales_by_person(viewer, "all") if r["persona_code"] == viewer]
    elif level:                                                   # "sales by area": the area managers' teams, not the DSRs
        if _role_gap(viewer, level, q):
            return _role_gap(viewer, level, q)
        rows = [r for r in kpi.sales_by_person(viewer, "all") if r["role"] == level and r["persona_code"] != viewer]
    else:
        team = bool(re.search(r"\b(clusters?|regions?|zones?|teams?|tses?|rsms?)\b", q)) and _role(viewer) not in ("DSR", "TSE")
        rows = (kpi.sales_by_person(viewer, "reports") if team else []) or kpi.sales_by_person(viewer, "dsr")
    rows = [r for r in rows if r["achievement_pct"] is not None]
    if not rows:
        return "There are no sales targets in your team this month.", []
    pct = bool(re.search(r"achiev|attain|target|percent|%|\bvs\b|against", q))
    key = "achievement_pct" if pct else ("ordered_value" if re.search(r"\borders?\b|\bordered\b", q) else "invoiced_value")
    least = bool(re.search(rf"\b({LESS}|lowest|worst|weakest|bottom|poorest)\b", q))
    rows.sort(key=lambda r: (float(r[key]), r["persona_code"]) if least else (-float(r[key]), r["persona_code"]))
    table = [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
              "invoiced_value": round(float(r["invoiced_value"])), "ordered_value": round(float(r["ordered_value"])),
              "target_value": round(float(r["target_value"])), "achievement_pct": round(100 * float(r["achievement_pct"])),
              "bills": int(r["bills"])} for r in rows]
    if level and len(table) == 1 and re.search(r"\b(compar\w*|versus|vs|against each other|between)\b", q):
        r = table[0]
        return (f"You have only one {ROLE_LABEL[level]} below you, {r['persona_code']} ({r['persona_name']}), so there is nothing to compare: "
                f"{_money(r['invoiced_value'])} invoiced against a target of {_money(r['target_value'])}."), table
    show = (lambda r: f"{r['achievement_pct']}% of target") if pct else (lambda r: _money(r[key]))
    label = {"achievement_pct": "sales against target", "ordered_value": "order value", "invoiced_value": "invoiced value"}[key]
    if len(table) == 1 and table[0]["persona_code"] == viewer:
        r = table[0]
        whose = "Your" if _role(viewer) == "DSR" else "Your team's"
        return (f"{whose} invoiced value this month is {_money(r['invoiced_value'])} against a target of {_money(r['target_value'])} "
                f"({r['achievement_pct']}% of target), {r['bills']} bills."), table
    ranked = bool(re.search(rf"\b({MORE}|{LESS}|best|lowest|worst|weakest|bottom|poorest|sold|seller|sellers|rank\w*)\b", q))
    head = "Lowest" if least else "Highest"
    k = 3 if ranked else min(5, len(table))
    noun = "people" if any(r["role"] != "DSR" for r in table) else "DSRs"
    text = (f"{head} {label} this month: " + "; ".join(f"{r['persona_code']} ({r['persona_name']}) {show(r)}" for r in table[:k]) + "."
            + (f" {len(table)} {noun} in all." if len(table) > k else ""))
    total, target = sum(r["invoiced_value"] for r in table), sum(r["target_value"] for r in table)
    if key != "achievement_pct" and not ranked:
        text += f" Together {_money(total)} invoiced against a target of {_money(target)}."
    return text, table


# ---------------------------------------------------------------- two or more named people (compare)
COMPARE = (r"\bcompare\b|\bcomparison\b|\bversus\b|\bvs\b|difference between|who('s| is) (doing )?better|\bbetter than\b|"
           r"\bor\b.*\b(better|best|worse|worst)\b")


def compare_match(question: str, viewer: str):
    """('found', [codes]) | ('missing', None) | ('ambiguous', [codes]) | None: a compare question naming two or more people."""
    low = _low(question)
    if not re.search(COMPARE, low) or re.search(SPECIFIC_MONTH, low) or re.search(r"\d", re.sub(PERSON_CODE, " ", low)):
        return None
    r = resolve_people(low, viewer)
    named = len(r["codes"]) + r["outside"] + len(r["ambiguous"])
    if named < 2:
        return None
    if r["outside"]:
        return ("missing", None)
    if r["ambiguous"]:
        return ("ambiguous", sorted({c for group in r["ambiguous"] for c in group}))
    return ("found", r["codes"][:4])


def _better(values: list, codes: list, high=True) -> str:
    """' (DS007 higher)' for the best of the numbers, ' (level)' when tied or missing."""
    nums = [v for v in values if v is not None]
    if len(nums) < 2 or len(set(nums)) == 1:
        return ""
    best = (max if high else min)(nums)
    return f" ({codes[values.index(best)]} {'higher' if high else 'lower'})"


def compare_answer(viewer: str, codes: list) -> dict:
    """Score, completion, sales, absence and invalid visits of two to four people side by side, from kpi.py."""
    summ = {c: kpi.kpi_summary(viewer, c) for c in codes}
    sales_by = {r["persona_code"]: r for r in kpi.sales_by_person(viewer, "all")}
    att = {r["persona_code"]: r for r in kpi.attendance_counts(viewer, persona_codes=codes)}
    inv = lambda c: None if sales_by.get(c) is None else round(float(sales_by[c]["invoiced_value"]))
    ach = lambda c: None if sales_by.get(c) is None or sales_by[c]["achievement_pct"] is None else round(100 * float(sales_by[c]["achievement_pct"]))
    items = [("score %", [_pc(summ[c]["score_pct"]) for c in codes], True),
             ("visit completion %", [_pc(summ[c]["completion_done_pct"]) for c in codes], True),
             ("invoiced value", [inv(c) for c in codes], True), ("sales against target %", [ach(c) for c in codes], True),
             ("absent days this month", [att[c]["absent_days"] if c in att else None for c in codes], False),
             ("leave days this month", [att[c]["leave_days"] if c in att else None for c in codes], None),
             ("late starts this month", [att[c]["late_days"] if c in att else None for c in codes], False),
             ("invalid visits this month", [summ[c]["invalid_visits"] for c in codes], False)]
    shown = lambda v: "n/a" if v is None else (_money(v) if isinstance(v, int) and abs(v) >= 1000 else _g(v))
    parts = [f"{label} " + " vs ".join(shown(v) for v in vals) + ("" if high is None else _better(vals, codes, high))
             for label, vals, high in items if any(v is not None for v in vals)]
    title = " vs ".join(f"{c} ({summ[c]['persona_name']})" for c in codes)
    table = [{"measure": label, **{c: v for c, v in zip(codes, vals)}} for label, vals, _ in items]
    return {"answer": f"{title}: " + "; ".join(parts) + ".", "table": table, "sql": None, "source": "intent:compare"}


# ---------------------------------------------------------------- one person, one fact (leaves taken, late starts, sales)
FACTS = {"leave": r"\b(leaves?|holidays?|time off|days? off)\b", "absent": r"\b(absen\w+|bunk\w*)\b", "late": r"\blate\b",
         "sales": r"\b(sales|sold|sell\w*|revenue|invoic\w*|billed|billing)\b", "plan": r"\bplans?\b"}
FACT_FILLER = PERSON_FILLER | set("""approved approve approval pending ready status how many much number count total taken took take taking has have had times days day in all overall so far
month this since until till date start started starts been was were i me my mine myself""".split())


def person_fact_match(question: str, viewer: str):
    """('found', code, fact) | ('missing', None, None) | None: a question that is only one person plus one fact."""
    low = _low(question)
    facts = [f for f, p in FACTS.items() if re.search(p, low)]
    if len(facts) != 1 or re.search(SPECIFIC_MONTH, low) or re.search(r"\d", re.sub(PERSON_CODE, " ", low)):
        return None
    if re.search(rf"\b({MORE}|{LESS})\b", low) or any(re.search(p, low) for p in RULE_LEAD):
        return None
    if future_leave(question) or re.search(r"\b(compare|versus|vs|who|which|everyone|anyone|team|all dsrs)\b", low):
        return None
    r = resolve_people(low, viewer)
    named = len(r["codes"]) + r["outside"] + len(r["ambiguous"])
    me = bool(set(re.sub(r"\b(show|give|tell|get|let|send|list|find) me\b", " ", low).split()) & SELF_WORDS)
    if named > 1 or r["ambiguous"] or (named == 0 and not me):
        return None
    left = [w for w in r["rest"] if w not in FACT_FILLER and not re.search(FACTS[facts[0]], w)]
    if left:
        return None
    if r["outside"]:
        return ("missing", None, None)
    return ("found", r["codes"][0] if r["codes"] else viewer, facts[0])


PLAN_STATUS = {"Pending": "Pending: waiting for the TSE to approve it", "Approved": "Approved",
               "Auto": "Auto: the standard beat plan, no approval needed"}


def _plan_answer(viewer: str, code: str, who: str, name: str) -> dict:
    """The latest plan of one DSR: its date and status (V_DSR_DAY, scoped)."""
    row = fetch_one("SELECT x.plan_date, x.plan_status, x.planned FROM APP.V_DSR_DAY x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                    "WHERE s.viewer_code = ? AND x.persona_code = ? ORDER BY x.plan_date DESC LIMIT 1", [viewer, code])
    if row is None:
        return {"answer": f"{who}: plans are made for DSRs, and there is no plan on record.", "table": [], "sql": None, "source": "intent:person_fact"}
    status = PLAN_STATUS.get(row["plan_status"], row["plan_status"])
    head = "Your plan" if who == "You" else f"{who}: the plan"
    return {"answer": f"{head} for {_dm(str(row['plan_date'])[:10])} ({row['planned']} outlets) is {status}.",
            "table": [{"persona_code": code, "persona_name": name, "plan_date": str(row["plan_date"])[:10],
                       "plan_status": row["plan_status"], "planned": row["planned"]}], "sql": None, "source": "intent:person_fact"}


def _times(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def person_fact_answer(viewer: str, code: str, fact: str) -> dict:
    """'Venkat Swamy (DS007) took 1 leave day this month and 1 since 1 Sep' / sales numbers of one person."""
    s = kpi.kpi_summary(viewer, code)
    who = "You" if code == viewer else f"{code} ({s['persona_name']})"
    today = clock.today()
    if fact == "plan":
        return _plan_answer(viewer, code, who, s["persona_name"])
    if fact == "sales":
        r = next((x for x in kpi.sales_by_person(viewer, "all") if x["persona_code"] == code), None)
        if r is None or r["achievement_pct"] is None:
            return {"answer": f"{'You have' if who == 'You' else who + ' has'} no sales target or sales this month.", "table": [], "sql": None, "source": "intent:person_fact"}
        row = {"persona_code": code, "persona_name": s["persona_name"], "invoiced_value": round(float(r["invoiced_value"])),
               "target_value": round(float(r["target_value"])), "achievement_pct": round(100 * float(r["achievement_pct"])), "bills": int(r["bills"])}
        head = "Your invoiced value this month is" if who == "You" else f"{who}: invoiced value this month is"
        return {"answer": (f"{head} {_money(r['invoiced_value'])} against a target of {_money(r['target_value'])} "
                           f"({row['achievement_pct']}% of target), {row['bills']} bills."), "table": [row], "sql": None, "source": "intent:person_fact"}
    month = kpi.attendance_counts(viewer, persona_codes=[code])
    whole = kpi.attendance_counts(viewer, whole_window=True, persona_codes=[code])
    if not month:
        return {"answer": f"{who}: attendance is only recorded for DSRs and TSEs.", "table": [], "sql": None, "source": "intent:person_fact"}
    key = {"leave": "leave_days", "absent": "absent_days", "late": "late_days"}[fact]
    n, total, since = month[0][key], whole[0][key], _dm(str(whole[0]["first_date"]))
    phrase = {"leave": lambda k: f"took {_times(k, 'leave day')}", "absent": lambda k: f"{'were' if who == 'You' else 'was'} absent {_times(k, 'day')}",
              "late": lambda k: f"started late {_times(k, 'time')}"}[fact]
    text = f"{who} {phrase(n)} this month ({_dm(today[:8] + '01')} to {_dm(today)}) and {total} in all since {since}."
    row = {"persona_code": code, "persona_name": s["persona_name"], f"{key}_this_month": n, f"{key}_since_start": total}
    return {"answer": text, "table": [row], "sql": None, "source": "intent:person_fact"}


# ---------------------------------------------------------------- areas and beats (V_KPI_AREA)
NO_AREA = "I can't find that area in your team."
AREA_TRIGGER = (r"\bcover(s|ed|ing)?\b|\bworking (in|at|on|around)\b|\bareas?\b|\blocalit(y|ies)\b|\bbeats?\b|\bterritor(y|ies)\b|"
                r"\bwho (handles?|looks after|manages|owns|serves|is responsible for|takes care of|is in charge of)\b|\bpatch\b")
AREA_BLOCK = (r"\b(plans?|approv\w*|visit\w*|outlets?|shops?|stores?|sales?|sold|sell\w*|invoic\w*|revenue|escalat\w*|tasks?|leaves?|"
              r"absen\w*|late|scores?|targets?|check\w*|complain\w*|orders?|nudges?|messages?|rules?|geo\w*|performance|performing|best|"
              r"worst|per|by|each|distributors?|skus?)\b")
AREA_NOUN = r"\b(beats?|areas?|localit(y|ies)|territor(y|ies))\b"
AREA_STOP = set("""who whose whom which what is are was were am be been does do did has have had the a an of in on at for to from under over
within around my me i our us we you your all any every each list show give tell name please can could would should will now currently
cover covers covered covering working work works area areas locality localities beat beats territory territories handle handles looks
look after manages manage owns own serves serve responsible takes take care charge patch fall falls come comes belong belongs located
situated there here team teams dsr dsrs tse tses rep reps person people one anyone someone covers also and or this that these those
today tomorrow tomorow yesterday week month ones where how many much so far whos""".split()) | set(DAY_NAMES)
AREA_GENERIC = set("layout road main cross stage nagar beat colony extension block junction circle street market".split())


def _beat_words(row: dict) -> set:
    return set(re.findall(r"[a-z]{3,}", f"{row['beat_name']} {row['locality']} {row['area']}".lower()))


def _weekday_of(low: str):
    """The weekday number a question asks about (today / tomorrow / yesterday / a day name) or None."""
    today = datetime.strptime(clock.today(), "%Y-%m-%d")
    for word, shift in (("today", 0), ("tomorrow", 1), ("tomorow", 1), ("yesterday", -1)):
        if re.search(rf"\b{word}\b", low):
            return (today.weekday() + shift) % 7 + 1, word
    for i, day in enumerate(DAY_NAMES):
        if re.search(rf"\b{day}s?\b", low):
            return i + 1, day
    return None


def area_answer(question: str, viewer: str):
    """A beat/area question answered from V_KPI_AREA, or {'missing': 'area'|'person'}, or None when it is not an area question."""
    low = _low(question)
    if not re.search(AREA_TRIGGER, low) or re.search(AREA_BLOCK, low) or re.search(SPECIFIC_MONTH, low) \
            or re.search(r"\d", re.sub(r"\b\d+(st|nd|rd|th)\b", " ", re.sub(PERSON_CODE, " ", low))) or any(re.search(p, low) for p in RULE_LEAD):
        return None
    people = resolve_people(low, viewer)
    named = bool(people["codes"] or people["outside"])
    if people["outside"] and not people["codes"]:
        return {"missing": "person"}
    rows = kpi.area_rows(viewer)
    vocab = set().union(*[_beat_words(r) for r in rows]) if rows else set()
    me = bool(set(low.split()) & SELF_WORDS)
    day = _weekday_of(low)
    terms = [w for w in re.findall(r"[a-z]{3,}", " ".join(people["rest"]) if people["rest"] else "")
             if w not in AREA_STOP and w not in PERSON_FILLER and w not in NOT_NAMES]
    matched = []
    for w in terms:
        hit = w if w in vocab else next(iter(difflib.get_close_matches(w, vocab, 1, 0.82)), None) if len(w) >= 5 else None
        if hit and (hit not in AREA_GENERIC or hit == w):
            matched.append(hit)
    specific = [w for w in matched if w not in AREA_GENERIC]
    explicit = bool(re.search(AREA_NOUN, low))
    if terms and not specific:
        return {"missing": "area"}
    if not (terms or named or me or explicit):
        return None
    pick = rows
    if specific:
        pick = [r for r in pick if set(specific) & _beat_words(r)]
    if people["codes"]:
        pick = [r for r in pick if r["persona_code"] in people["codes"]]
    elif me and len(rows) and not specific:
        pick = [r for r in pick if r["persona_code"] == viewer] or pick
    if day:
        pick = [r for r in pick if r["weekday_iso"] == day[0]]
    if not pick:
        return {"answer": f"No beat matches {'on ' + day[1] if day else 'that'}. Beats run Monday to Friday.", "table": [], "sql": None,
                "source": "intent:area"}
    return _area_result(pick, people, viewer, day)


def _area_result(pick: list, people: dict, viewer: str, day) -> dict:
    """The sentence and the table for the matching beats."""
    table = [{"beat_code": r["beat_code"], "beat_name": r["beat_name"], "locality": r["locality"], "area": r["area"],
              "weekday": r["weekday_name"], "persona_code": r["persona_code"], "persona_name": r["persona_name"],
              "tse_code": r["tse_code"], "tse_name": r["tse_name"], "planned_outlets": r["planned_outlets"]} for r in pick]
    owners = list(dict.fromkeys(r["persona_code"] for r in pick))
    one = lambda r: f"{r['beat_name']} ({r['beat_code']}, {r['area']}, {r['weekday_name']})"
    if len(pick) == 1:
        r = pick[0]
        who = "you" if r["persona_code"] == viewer else f"{r['persona_name']} ({r['persona_code']})"
        text = (f"{one(r)} is covered by {who}, under TSE {r['tse_name']} ({r['tse_code']}); {r['planned_outlets']} outlets planned.")
    elif len(owners) == 1:
        r = pick[0]
        who = "You cover" if owners[0] == viewer else f"{r['persona_name']} ({r['persona_code']}) covers"
        text = f"{who} {len(pick)} beats: " + "; ".join(one(x) for x in pick[:6]) + (f"; {len(pick) - 6} more." if len(pick) > 6 else ".")
    else:
        text = (f"{len(pick)} beats from {len(owners)} DSRs: " + "; ".join(f"{one(x)} by {x['persona_name']} ({x['persona_code']})" for x in pick[:5])
                + ("." if len(pick) <= 5 else f"; {len(pick) - 5} more, see the table."))
    return {"answer": text, "table": table, "sql": None, "source": "intent:area"}


def _unreachable(viewer, q):
    raise AssertionError("this intent is answered by its own function, not by the intent table")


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
    Intent("behind", (r"who('s| is| are) (running |falling |lagging )?behind", r"which \w+( \w+)? (is|are) (running |falling |lagging )?behind", r"behind (the )?(usual )?(pace|schedule)", r"falling behind",
                      r"\blagging\b", r"running slow", r"who is slow"), behind, True, "DSRs behind the usual pace now"),
    Intent("worst", (r"\b(lowest|worst|weakest|bottom|poorest|least)\b", r"who is (the )?(worst|weakest|lowest)",
                     r"needs? (help|coaching)", r"slack", r"not performing", r"struggl",
                     r"who should i (call|coach|talk to|check|help|visit) first", r"\b(furthest|farthest|most) (away |below |off |short )?(from )?(the )?target"), worst, True, "lowest scores"),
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
    Intent("leave_ranking", (rf"\b({MORE}|{LESS})\b.{{0,30}}\b({OFF_NOUN})\b", rf"\b({OFF_NOUN})\b.{{0,25}}\b({MORE}|{LESS})\b"),
           leave_ranking, False, "who took the most or fewest leave days, absent days or late starts"),
    Intent("absent", (r"anyone (off|away|missing)", r"\babsent\b", r"\babsentees?\b", r"\bno[- ]show", r"(did not|didn'?t|not) (come|turn up|show up)",
                      r"\babsence"), absent, False, "absent days and absent today"),
    Intent("leave", (r"\bon leave\b", r"\bleaves?\b", r"\bholiday"), leave, False, "leave days and on leave today"),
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
                             r"(waiting|awaiting) (for )?(my )?approval", r"plans? .*approv", r"pending (for|on|to) (my )?approval",
                             r"anything pending", r"needs? (my )?approval"), pending_plans, False, "plans waiting for approval"),
    Intent("open_tasks", (r"open tasks?", r"overdue tasks?", r"tasks? (are )?(pending|due|overdue|open)", r"\bmy tasks\b", r"\btasks\b"),
           open_tasks, False, "open tasks"),
    Intent("what_today", (r"what should i (do|focus)", r"what do i (need|have) to do", r"what needs (my )?attention", r"\bpriorit",
                          r"to-?do", r"what('s| is) (urgent|important|pending)", r"where should i focus", r"what (can|should) i do",
                          r"any problems", r"anything (wrong|urgent|to worry)"),
           what_today, False, "what needs attention now"),
    Intent("invalid_visits", (r"invalid visits?", r"mock gps", r"fake gps", r"bad visits", r"flagged visits", r"outside the geo-?fence",
                              r"visits? (that )?(did not|didn'?t) count"), invalid_visits, False, "invalid visits this month"),
    Intent("sales", (r"\bsales\b", r"achievement", r"invoic", r"revenue", r"\bsell\w*", r"\bsold\b", r"\bseller", r"\b(earn|earned|brought in|billed)\b",
                     r"turnover", r"billing"), sales, False, "sales this month: invoiced value, orders, target"),
    Intent("market_day", (r"how many market days?", r"market days? (so far|this month|did)", r"market days?\b.*\btse", r"\btse\b.*market days?"),
           market_day, True, "market days of the TSEs"),
    Intent("person", (), _person_unreachable, False, "one named person: score, absence, visits, escalations"),
    Intent("area", (), _unreachable, False, "which DSR covers which beat or area"),
    Intent("compare", (), _unreachable, True, "two or more named people side by side"),
    Intent("team_size", (r"how many (dsrs|tses|asms|rsms|people|persons|members|reports|salespeople)(?! (were|was|had|have|came|come|turned|showed|are (absent|late|behind|below)))(?!.*\b(target|behind|absent|late|leave|invalid|missed|pending|overdue|escalat\w*)\b)",
                         r"who('s| is| are) in my team", r"my team members?", r"list my team"), team_size, True, "who is in the team"),
)


def _eligible(q: str) -> bool:
    """False for definition questions (rule book) and for questions that name a person, a date, a month or a number."""
    if any(re.search(p, q) for p in RULE_LEAD) or re.search(OTHER_TOPIC, q) or re.search(PAST_WINDOW, q):
        return False
    flat = re.sub(r"\b(top|bottom|best|worst|first|last) \d+\b|\b\d+ (top|bottom|best|worst|lowest|highest)\b", " ", q)
    return not (re.search(r"\b[a-z]{2}\d{3}\b", flat) or re.search(r"\d", flat) or re.search(SPECIFIC_MONTH, q))


SOFT = ("pending_plans", "headline", "attention", "overdue_tasks", "tasks_by_me", "outlet_counts", "my_manager", "plan_tomorrow", "outlets_left")


def _soft_ok(q: str) -> bool:
    """The A12 intents may mention beats, products or a past window, but never a person code, a number or a month."""
    if any(re.search(p, q) for p in RULE_LEAD):
        return False
    return not (re.search(r"\b[a-z]{2}\d{3}\b", q) or re.search(r"\d", q) or re.search(SPECIFIC_MONTH, q))


FIRST = ("pending_plans", "headline", "attention", "overdue_tasks", "tasks_by_me", "escalations_resolved", "oldest_escalation", "invalid_by_reason",
         "invalid_ranking", "at_target_count", "outlet_counts", "my_manager", "plan_tomorrow", "outlets_left", "leave_ranking", "sales")        # specific intents win over the general ones ("highest number of leaves" is not "best")


def match(question: str):
    """The intent whose phrases match the question best (most phrases; ties keep table order), or None."""
    q = " ".join(question.lower().replace("?", " ").split())
    eligible = _eligible(q)
    if not eligible and not _soft_ok(q):
        return None
    for name in FIRST:
        if not eligible and name not in SOFT:
            continue
        intent = next(i for i in INTENTS if i.name == name)
        if any(re.search(p, q) for p in intent.patterns):
            return intent
    if not eligible:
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


# ---------------------------------------------------------------- A12 intents (ai/intents_more.py)
from ai import intents_more  # noqa: E402  (needs the helpers above)

INTENTS = INTENTS + tuple(Intent(n, p, h, t, d) for n, p, h, t, d in intents_more.EXTRA)
