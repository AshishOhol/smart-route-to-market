"""Fit check for model-written SQL: does the query look like it answers the topic that was asked?

Model tier only. It compares the topic words of the question with the columns the SQL reads (late starts need a late_*
column, sales need a value or bills column, the score needs score_pct, missed outlets need planned and genuine visits on
working days) and requires a person column when the question asks "who / which person".

WHAT IT CAN CATCH (a pattern in the question that does not match the columns used):
  - the wrong topic or the wrong view (late starts asked, a visits view read),
  - the legacy target columns used for "score",
  - "missed outlets" without planned and genuine counts or without a working-day marker,
  - a who / which answer that returns no person (or area / beat / day) column,
  - a percentage asked, no ratio in the query,
  - SUM / COUNT / AVG over a team view that holds a row for every level (see ROLLUP_VIEWS) with no role, person or per-person
    grain: a leader's row already contains the team below it, so the total counts the same numbers several times.
WHAT IT CANNOT CATCH (the query reads the right columns but computes the wrong thing):
  - a wrong filter (another person, role or status), a wrong grain (per day instead of per person),
  - a wrong date window (last week instead of this month), a correct-looking wrong aggregate (SUM of a team roll-up),
  - double counting that is hidden (a roll-up view summed inside a CTE or sub-query whose guard sits elsewhere), a roll-up
    view that is not in ROLLUP_VIEWS, or a ranking that mixes leaders and DSRs in one list (no aggregate, so no flag).
A pass is NOT a certificate: the tier stays "model, not certified". Only ai/metrics.py can make an answer certified.
"""
import re
from dataclasses import dataclass, field

TIER = "model"                      # a fit check never raises the tier
LIMITS = ("A pass only means the query reads the columns the topic needs. It cannot see a wrong filter, grain or date window, "
          "or a correct-looking wrong aggregate, so the answer stays 'model, not certified'. It does flag one wrong aggregate: "
          "SUM / COUNT / AVG over a team view that has a row for every level, with no role or person filter, counts the same numbers "
          "several times (GT001's December invoiced value summed over V_KPI_SALES is 24,235,748 against the true 4,039,291).")


@dataclass(frozen=True)
class Topic:
    """One topic: when the question matches `ask`, the SQL must match every regex in `need` (and none of `forbid`)."""
    name: str
    ask: str                         # regex over the lower-cased question
    need: tuple                      # regexes over the lower-cased SQL: all must match
    label: str                       # what the SQL should have read, for the message
    forbid: str = ""                 # regex over the SQL: legacy columns that must not be the only source
    unless: str = ""                 # when this regex matches the SQL, `forbid` is waived


TOPICS = (
    Topic("late", r"\blate\b|late start|started late", (r"\blate_(start|days|today)\b",), "a late_start / late_days column (V_KPI_ATTENDANCE, V_KPI_ATTENDANCE_MTD)"),
    Topic("absent", r"\babsen|no[- ]show|bunk", (r"absent|day_status|\bstatus\b",), "absence (V_KPI_ATTENDANCE status / absent_days, or day_status)"),
    Topic("leave", r"\bleaves?\b|on leave|\bholidays?\b", (r"leave|day_status|\bstatus\b",), "leave (V_KPI_ATTENDANCE status / leave_days, or day_status)"),
    Topic("invalid", r"\binvalid\b|mock gps|geo-?fence|too short|fake gps", (r"invalid",), "an invalid_* column (V_VISIT_QUALITY, V_KPI_QUALITY, V_DSR_DAY)"),
    Topic("sales", r"\bsales\b|\bsold\b|invoic|revenue|\bbills?\b|\bbilled\b",
          (r"invoiced_value|ordered_value|\bbills\b|achievement_pct|billed_outlets|target_value|target_bills",), "a sales column (V_KPI_SALES, V_SALES_MTD)"),
    Topic("score", r"\bscores?\b|days at target", (r"score_",), "score_pct (V_KPI_SUMMARY / V_KPI_BY_REPORT)",
          forbid=r"\b(adherence_pct|days_target_pct|days_target_met|on_target|target_pct)\b", unless=r"score_"),
    Topic("missed_outlets", r"missed (outlets?|visits?)|(outlets?|visits?) (were |was |that were )?missed|not visited|unvisited",
          (r"\bplanned\b", r"genuine", r"is_working_day|is_complete|day_status|dsrs_working"),
          "planned and genuine_visits on working days (V_DSR_DAY)"),
    Topic("escalation", r"escalat", (r"escalat|received_(open|total|resolved)|forwarded_onward|oldest_open_hours",), "an escalation column (V_KPI_ESCALATION_COUNTS, V_KPI_OPEN)"),
    Topic("tasks", r"\btasks?\b", (r"open_tasks",), "open_tasks (V_KPI_OPEN)"),
    Topic("pending_plans", r"pending plans?|plans? (are |is )?(pending|waiting|awaiting|not approved)", (r"pending_plans|plan_status",), "pending_plans (V_KPI_OPEN) or plan_status (V_DSR_DAY)"),
    Topic("checklist", r"checklist", (r"v_team_checklist|items_(done|open|missed|total)",), "V_TEAM_CHECKLIST"),
    Topic("market_day", r"market days?", (r"market_day|tse_market_days|tses_market_day|v_tse_day",), "market_day (V_TSE_DAY) or tse_market_days (V_KPI_SUMMARY)"),
    Topic("area", r"\bareas?\b|\blocalit|\bbeats?\b|who covers|who is covering", (r"\b(area|locality|beat_code|beat_name)\b",), "an area / beat column (V_KPI_AREA, V_DSR_DAY.beat_code)"),
)
# Views with one row per person at EVERY level: a leader's row is the team below, so summing rows counts people several times.
# VERIFIED on the demo data (GT001, Dec 2026): V_KPI_SALES, V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_TODAY, V_KPI_DAILY, V_KPI_OPEN.
# The value is the way to get the same total. The audit of all 18 views is in docs/ai_logic.md (section 10).
ROLLUP_VIEWS = {
    "V_KPI_SALES": "add WHERE role = 'DSR', or sum V_SALES_MTD",
    "V_KPI_SUMMARY": "add WHERE role = 'DSR', or read one leader's row",
    "V_KPI_BY_REPORT": "add WHERE role = 'DSR', or read one leader's row",
    "V_KPI_QUALITY": "add WHERE role = 'DSR', or sum V_VISIT_QUALITY",
    "V_KPI_TODAY": "add WHERE role = 'DSR', or read one leader's row",
    "V_KPI_DAILY": "sum V_DSR_DAY instead (V_KPI_DAILY has no role column)",
    "V_KPI_OPEN": "read one leader's own row (WHERE persona_code = '<leader>'); summing DSR rows misses the leaders' own tasks and plans",
}
# V_KPI_OPEN rolls up the person AND everyone below, and leaders hold tasks of their own, so "role = 'DSR'" is NOT a fix there
# (VERIFIED GT001: open tasks 9 in the GT001 row, 5 over the DSR rows, 46 over all rows; the raw tasks not done in scope are 9).
NO_ROLE_FIX = {"V_KPI_OPEN"}
AGGREGATE = re.compile(r"\b(sum|count|avg)\s*\(", re.I)
# a real filter compares with a literal (masked to '') or a list / sub-select; "persona_code = x.persona_code" is a join, not a filter
GRAIN_FILTER = re.compile(r"\b(?:\w+\.)?(role|persona_code|reports_to)\s*(?:=\s*''|in\s*\(|like\s*'')", re.I)
GROUP_BY = re.compile(r"\bgroup\s+by\s+(.*?)(?=\border\s+by\b|\bhaving\b|\blimit\b|\)|$)", re.I | re.S)
ONE_PERSON = re.compile(r"\b(?:\w+\.)?(persona_code|reports_to)\s*=\s*''", re.I)      # a single person (or one manager's reports)
GRAIN_GROUP = re.compile(r"\b(persona_code|persona_name|role|reports_to)\b", re.I)
PERCENT_ASK = re.compile(r"\b(percent(age)?|rate|share|ratio)\b|%")
PERCENT_SQL = re.compile(r"_pct\b|/|\*\s*100|round\s*\(", re.I)
WHO = re.compile(r"^\s*(which|who)\b.{0,30}\b(dsrs?|tses?|asms?|rsms?|chs?|reps?|salespeople|people|persons?|team|members|"
                 r"performers?|staff|reports|managers?|salesm[ae]n)\b|^\s*who\b", re.I)
WHICH_AREA = re.compile(r"^\s*which\s+(area|areas|beat|beats|locality|localities)\b", re.I)
WHICH_DAY = re.compile(r"^\s*(which|what)\s+(day|days|date|dates|weekday)\b|^\s*on which (day|date)\b", re.I)
PERSON_COL = re.compile(r"persona|_name$|^name$|tse_code|asm_code|reports_to|^dsr$|^tse$|^asm$|^person|^rep$", re.I)
AREA_COL = re.compile(r"area|locality|beat", re.I)
DAY_COL = re.compile(r"date|day", re.I)


@dataclass
class Fit:
    """Result of a fit check. `ok` False = at least one problem; the tier is always 'model'."""
    ok: bool
    problems: list = field(default_factory=list)
    topics: list = field(default_factory=list)
    columns: list = field(default_factory=list)
    tier: str = TIER
    limits: str = LIMITS


# ---------------------------------------------------------------- the outer SELECT list
def _mask(sql: str) -> str:
    """The SQL with string literals blanked, so words and commas inside them are not read as code."""
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def outer_columns(sql: str):
    """Output column names of the outermost (first top-level) SELECT; None when they cannot be told (SELECT *)."""
    text = _mask(sql)
    depth, start = 0, None
    for m in re.finditer(r"\(|\)|\bselect\b|\bfrom\b", text, re.I):
        tok = m.group(0).lower()
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth -= 1
        elif depth == 0 and tok == "select" and start is None:
            start = m.end()
        elif depth == 0 and tok == "from" and start is not None:
            return _names(text[start:m.start()])
    return _names(text[start:]) if start is not None else None


def _names(select_list: str):
    """Split a select list on top-level commas and name each item (alias, or the last identifier)."""
    items, depth, cur = [], 0, ""
    for ch in select_list:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    names = []
    for item in (i.strip() for i in items if i.strip()):
        item = re.sub(r"^(distinct|all)\s+", "", item, flags=re.I)
        if item == "*" or item.endswith(".*"):
            return None
        alias = re.search(r"\bas\s+([A-Za-z_]\w*)\s*$", item, re.I)
        tail = re.search(r"([A-Za-z_]\w*)\s*$", item)
        names.append((alias or tail).group(1).lower() if (alias or tail) else item.lower())
    return names


# ---------------------------------------------------------------- the check
def _topic_problems(low_q: str, low_sql: str) -> tuple:
    """(problems, matched topic names) for the column topics."""
    problems, matched = [], []
    for t in TOPICS:
        if not re.search(t.ask, low_q):
            continue
        matched.append(t.name)
        if all(re.search(p, low_sql) for p in t.need):
            continue
        if t.forbid and re.search(t.forbid, low_sql) and not re.search(t.unless, low_sql):
            problems.append(f"The question asks for the {t.name} but the query uses the older target columns, not {t.label}.")
        else:
            problems.append(f"The question is about {t.name.replace('_', ' ')} but the query does not read {t.label}.")
    return problems, matched


def _shape_problems(question: str, low_sql: str, columns) -> list:
    """Who / which questions need a person (area, day) column; a percentage question needs a ratio."""
    out = []
    if columns is not None:
        if WHO.search(question) and not any(PERSON_COL.search(c) for c in columns):
            out.append("The question asks who or which person, but the result has no person column (persona_code / persona_name).")
        elif WHICH_AREA.search(question) and not any(AREA_COL.search(c) for c in columns):
            out.append("The question asks which area or beat, but the result has no area or beat column.")
        elif WHICH_DAY.search(question) and not any(DAY_COL.search(c) for c in columns):
            out.append("The question asks which day, but the result has no date column.")
    if PERCENT_ASK.search(question.lower()) and not PERCENT_SQL.search(low_sql):
        out.append("A percentage or rate was asked, but the query has no ratio (no *_pct column and no division).")
    return out


def rollup_problems(sql: str) -> list:
    """Flag SUM / COUNT / AVG over a ROLLUP_VIEWS view with no grain guard (role / person filter, or per-person grouping).

    For V_KPI_OPEN a role filter is not a guard (leaders hold items of their own): only one person's row, or grouping, passes."""
    low = _mask(sql or "")
    used = [v for v in ROLLUP_VIEWS if re.search(rf"\b{v}\b", low, re.I)]
    if not used or not AGGREGATE.search(low):
        return []
    grouped = any(GRAIN_GROUP.search(g) for g in GROUP_BY.findall(low))
    out = []
    for v in used:
        guarded = grouped or bool((ONE_PERSON if v in NO_ROLE_FIX else GRAIN_FILTER).search(low))
        if not guarded:
            out.append(f"The query adds up rows of {v}, which has a row for every level (a leader's row already contains the team below), "
                       f"so the total counts the same numbers several times. Fix: {ROLLUP_VIEWS[v]}.")
    return out


def check(question: str, sql: str, columns=None) -> Fit:
    """Fit-check one model answer. `columns` = the result's column names when known (else read from the SQL)."""
    low_q, low_sql = (question or "").lower(), _mask(sql or "").lower()
    cols = [c.lower() for c in columns] if columns is not None else outer_columns(sql or "")
    problems, matched = _topic_problems(low_q, low_sql)
    problems += _shape_problems(question or "", low_sql, cols)
    problems += rollup_problems(sql)
    return Fit(ok=not problems, problems=problems, topics=matched, columns=cols or [])


def check_result(question: str, sql: str, rows: list) -> Fit:
    """check() with the column names taken from the first result row (an empty result falls back to the SQL)."""
    return check(question, sql, list(rows[0].keys()) if rows else None)
