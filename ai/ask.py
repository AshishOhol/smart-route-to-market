"""ai_ask (CONTRACT 3.10): rule questions -> RAG, data questions -> validated, scoped text-to-SQL on the views."""
import json
import logging
import re

from ai import fit, functions, guard, intents, intents_more, llm, rag, suggest, why_parts
from core import db
from engine import clock
from engine._util import config_value, fetch_one, insert_once, next_id
from engine.errors import AIError, BadInput, NotFound

VIEWS = ["V_DSR_DAY", "V_TSE_DAY", "V_TEAM_CHECKLIST", "V_SALES_MTD", "V_VISIT_QUALITY", "V_KPI_SUMMARY",
         "V_KPI_BY_REPORT", "V_KPI_OPEN", "V_KPI_AREA", "V_KPI_QUALITY", "V_KPI_SALES", "V_KPI_TODAY", "V_KPI_DAILY",
         "V_KPI_ATTENDANCE", "V_KPI_ATTENDANCE_MTD", "V_KPI_ESCALATION_COUNTS", "V_SCOPE"]      # V_KPI_OUTLETS (outlet and closed counts) is read by the outlet_counts intent only
ROW_LIMIT = 200
log = logging.getLogger("ai.ask")
MODEL_BANNER = "Not certified: written by the AI model"      # CONTRACT 3.14 E: present only on the model-written SQL stage
CODE_RE = re.compile(r"^[A-Z]{2}\d{3}$")
NO_ANSWER = "I could not find an answer to that in the rule book, the standard team questions or your team's data."
NO_OUTLET_COUNT = (" The data I can read has no count of outlets in the territory, only outlets planned and outlets billed.")
OUTLET_COUNT = re.compile(r"how many (outlets|shops|stores)\b(?!.*\b(visit|plan|bill|order|cover|miss|today|did|were|have we|per|each))",
                          re.I)
LIST_START = re.compile(r"^\s*(how many|who|which|list)\b", re.I)

SCHEMA = """Views (read-only, already limited to the asker's team). Use these names exactly, no schema prefix:
V_DSR_DAY(persona_code, plan_date, tse_code, asm_code, beat_code, plan_header_id, plan_status, day_status, is_working_day, planned, visited, genuine_visits, invalid_visits, completion_pct, target_pct, target_met, target, first_check_in)  -- one row per DSR per day; day_status Present|Leave|Absent; planned = outlets planned; completion_pct = genuine_visits/planned (null when not working); target_met true/false
V_TSE_DAY(persona_code, plan_date, asm_code, day_status, is_working_day, planned, genuine_visits, invalid_visits, min_visits, market_day)
V_TEAM_CHECKLIST(persona_code, role, checklist_date, items_total, items_done, items_open, items_flagged, items_skipped, items_missed, completion_pct)
V_SALES_MTD(persona_code, month_start, ordered_value, invoiced_value, bills, billed_outlets, lines_per_bill, target_value, target_bills, target_billed_outlets, achievement_pct)  -- per DSR per month
V_VISIT_QUALITY(persona_code, role, visit_date, visits, genuine, invalid, invalid_pct, invalid_geofence, invalid_too_short, invalid_mock, avg_duration_min)  -- per person per day
V_KPI_SUMMARY(persona_code, persona_name, role, reports_to, period_start, period_end, dsr_count, planned, genuine_visits, adherence_pct, working_days, days_target_met, days_target_pct, invalid_visits, target_pct, on_target, score_pct, score_days_met, score_days, score_from, score_through, score_target_pct, score_on_target, score_trend_pts, planned_done, genuine_done, completion_done_pct)  -- one row per person = that person's whole team (a DSR: themselves), month to date. THE SCORE is score_pct (days at target on completed days; a manager = the average of the people directly under them), score_on_target true/false vs score_target_pct, score_trend_pts = change in points since the previous completed day. Use score_pct for any question about score, days at target or who is on target. completion_done_pct = genuine_visits/planned on completed days. LEGACY (they include the day in progress, do not use them for the score): adherence_pct, days_target_met, days_target_pct, working_days, on_target, target_pct. Use it for team-level KPI questions
V_KPI_BY_REPORT(persona_code, persona_name, role, reports_to, planned, genuine_visits, adherence_pct, working_days, days_target_met, days_target_pct, invalid_visits, target_pct, on_target, score_pct, score_days_met, score_days, score_from, score_through, score_target_pct, score_on_target, score_trend_pts, planned_done, genuine_done, completion_done_pct)  -- same numbers per person, for rankings: WHERE reports_to = <the asker> lists the asker's direct reports. Rank by score_pct (the score), not by the legacy days_target_pct
V_KPI_OPEN(persona_code, persona_name, role, reports_to, open_escalations, pending_plans, open_tasks, unchecked_items)  -- open items of the person's team right now
V_KPI_AREA(persona_code, persona_name, role, reports_to, beat_code, beat_name, locality, area, weekday_iso, weekday_name, tse_code, tse_name, planned_outlets)  -- one row per beat: persona_code = the DSR who owns the beat (Monday to Friday, weekday_iso 1 to 5), locality and area are the place names, tse_code the TSE above. Use it for "who covers <place>" and "which beats does <DSR> have"
V_KPI_QUALITY(persona_code, persona_name, role, reports_to, period_start, period_end, visits, genuine, invalid, invalid_pct, invalid_geofence, invalid_mock, invalid_too_short)  -- this month, one row per PERSON: the DSR visits of that person's team (a DSR: own visits). A visit can have two reasons, so the three invalid_* reasons may add up to more than invalid
V_KPI_SALES(persona_code, persona_name, role, reports_to, month_start, is_current_month, ordered_value, invoiced_value, target_value, achievement_pct, bills, target_bills, billed_outlets, target_billed_outlets)  -- one row per person per month (a leader row = the team)
V_KPI_TODAY(persona_code, persona_name, role, reports_to, today, dsr_count, dsrs_working, dsrs_absent, dsrs_on_leave, planned_today, genuine_today, invalid_today, target_today, remaining_to_target, completion_today, dsrs_on_target, dsrs_not_checked_in, tse_count, tse_planned_today, tse_genuine_today, tse_min_visits, tses_market_day)  -- today, one row per person (a leader row = the team)
V_KPI_DAILY(persona_code, plan_date, dsrs_working, planned, genuine_visits, invalid_visits, completion_pct, dsrs_on_target, day_status, target_met, target_visits, is_complete)  -- per person per day; is_complete false for today
V_KPI_ATTENDANCE(persona_code, persona_name, role, reports_to, att_date, status, day_start, day_end, leave_type, late_start, is_today, absent_today)  -- one row per DSR/TSE per date; status Present / Absent / Leave; late_start true or NULL
V_KPI_ATTENDANCE_MTD(persona_code, persona_name, role, reports_to, period_start, period_end, present_days, absent_days, leave_days, late_days, last_absent_date, status_today, absent_today, leave_today, late_today)  -- this month, one row per DSR/TSE
V_KPI_ESCALATION_COUNTS(persona_code, persona_name, role, reports_to, received_total, received_open, received_resolved, forwarded_onward, oldest_open_hours)  -- escalations HELD by that person
V_SCOPE(viewer_code, persona_code, persona_name, role, reports_to, is_self)  -- join it to get names: JOIN V_SCOPE n ON n.persona_code = x.persona_code
Persona codes look like DS005 (DSR), TS003 (TSE), AS003 (ASM). Dates are DATE columns: write DATE '2026-12-03'. Percent columns are fractions (0.66 = 66%)."""

# Router: weighted phrases. Policy words send a question to the rule book, counts / lists / people go to the data path.
RULE_STRONG = (r"what (does|do) .* mean", r"what is an?\b", r"who (approves|can approve|gets)", r"how long", r"how far",
               r"how many (minutes|metres|meters|hours)", r"what happens", r"when (is|does|do) ", r"what if", r"can i ",
               r"why is my", r"geo-?fence", r"genuine", r"invalid visit", r"market day", r"mock gps", r"escalat",
               r"approv", r"re-?plan", r"move[- ]day", r"\bdefin", r"\bpolic", r"\brules?\b", r"how does",
               r"what does the \w+ do", r"why (is|was) my", r"difference between")
# Wording that is a rule question even though it starts like a count ("how many outlets CAN a plan have").
RULE_DECISIVE = (r"how many .* can (a|an|be|the)\b", r"how many .* (make|makes|count as|counts as)\b")
RULE_WEAK = (r"what is the", r"explain", r"pending", r"\bcap\b", r"radius", r"\bnudge", r"carry-?over")
DATA_STRONG = (r"\b[a-z]{2}\d{3}\b", r"\b\d{1,2} (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", r"\b2026-\d\d",
               r"\b(january|february|march|april|june|july|august|september|october|november|december)\b",
               r"how many(?! (minutes|metres|meters|hours))", r"how much", r"\blist\b", r"\bwhich\b", r"\btop\b",
               r"lowest", r"highest", r"average", r"total", r"\bcount\b", r"compare", r"%", r"percent", r"sales",
               r"invoiced", r"who (missed|was|were|is|are|did|had|has|visited)", r"\bamong\b", r"\beach\b", r"\bper\b",
               r"\babsentees?\b", r"missed")
DATA_WEAK = (r"\bshow\b", r"this month", r"yesterday", r"last week", r"visited", r"\babsent\b")


# ---------------------------------------------------------------- router
def _weight(q: str, strong: tuple, weak: tuple, decisive: tuple = ()) -> int:
    """4 for every decisive phrase found in the question, 2 for every strong one, 1 for every weak one."""
    return (4 * sum(bool(re.search(p, q)) for p in decisive) + 2 * sum(bool(re.search(p, q)) for p in strong)
            + sum(bool(re.search(p, q)) for p in weak))


def _weights(question: str):
    """(rule weight, data weight) of a question."""
    q = question.lower()
    return _weight(q, RULE_STRONG, RULE_WEAK, RULE_DECISIVE), _weight(q, DATA_STRONG, DATA_WEAK)


def _route(question: str) -> str:
    """'rule' or 'data' when one side clearly weighs more, 'vague' when they weigh the same. No LLM call."""
    rule, data = _weights(question)
    return "vague" if rule == data else ("rule" if rule > data else "data")


def classify(question: str) -> str:
    """'rule' or 'data'. Phrase weights decide; the LLM is asked only when both sides weigh the same."""
    rule, data = _weights(question)
    if rule != data:
        return "rule" if rule > data else "data"
    try:
        reply = llm.complete("Is this question about a company RULE or POLICY (definitions, how the app works), "
                             "or about DATA NUMBERS (counts, percentages, who did what)? "
                             f"Answer with one word: rule or data.\n\nQuestion: {question}").lower()
        return "rule" if reply.strip().startswith("rule") else "data"
    except AIError:
        return "data"


# ---------------------------------------------------------------- SQL validation
FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|copy|pragma|call|grant|revoke|truncate|"
                       r"merge|replace|export|import|install|load|set|exec|execute|use|describe|show|explain|vacuum|"
                       r"read_\w+|\w+_scan|sniff_csv|glob|query|query_table|getenv|current_setting|getvariable|"
                       r"information_schema|duckdb_\w+|pg_\w+|sqlite_\w+)\b", re.I)
SCHEMA_REF = re.compile(r"\b(core|app)\s*\.", re.I)
TOKEN = re.compile(r"""\s+|'(?:[^']|'')*'|"[^"]*"|[A-Za-z_][\w$]*|\d+(?:\.\d+)?|.""", re.S)
FROM_STOP = {"where", "group", "order", "having", "limit", "qualify", "window", "union", "intersect", "except",
             "select", "offset", "fetch"}                 # a keyword that ends the FROM list at its nesting level
FROM_IN_FUNCTION = {"extract", "substring", "trim", "overlay", "position"}   # EXTRACT(x FROM d): not a table FROM
OWN_CTE = re.compile(r"(?:\bwith\s+(?:recursive\s+)?|,\s*)([A-Za-z_]\w*)\s+as\s*\(", re.I)
TRAILING_LIMIT = re.compile(r"\blimit\s+(\d+)\s*$", re.I)


class SqlRejected(Exception):
    """The generated SQL is not allowed; the message says why (it is sent back to the LLM for one repair)."""


def _tokens(text: str) -> list:
    """Split SQL into (kind, value): str | qid | word | num | p (one punctuation character). Rejects odd quoting."""
    out = []
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t.isspace():
            continue
        if t[0] == "'" and len(t) > 1:
            if m.start() and re.match(r"\w", text[m.start() - 1]):
                raise SqlRejected("prefixed strings (E'..', x'..') are not allowed")
            out.append(("str", t))
        elif t[0] == '"' and len(t) > 1:
            out.append(("qid", t))
        elif t in ("'", '"', "$", "\\"):
            raise SqlRejected("unbalanced quote or '$' / backslash is not allowed")
        else:
            out.append(("word" if re.match(r"[A-Za-z_]", t) else "num" if t[0].isdigit() else "p", t))
    return out


def _check_from_target(tokens: list, i: int, ctes: set) -> None:
    """The token(s) after FROM / JOIN must be a whitelisted view, a CTE of this query, or a ( SELECT subquery."""
    kind, val = tokens[i] if i < len(tokens) else ("end", "")
    if kind == "word":
        after = tokens[i + 1][1] if i + 1 < len(tokens) else ""
        if val.upper() not in VIEWS and val.upper() not in ctes:
            raise SqlRejected(f"'{val}' is not one of the allowed views")
        if after in ("(", "."):
            raise SqlRejected(f"'{val}' cannot be used like a function or with a prefix")
        return
    if (kind, val) == ("p", "("):
        while i < len(tokens) and tokens[i] == ("p", "("):
            i += 1
        if i < len(tokens) and tokens[i][0] == "word" and tokens[i][1].lower() in ("select", "with"):
            return
        raise SqlRejected("only a view, a CTE or a (SELECT ...) subquery may follow FROM or JOIN")
    raise SqlRejected("only a view, a CTE or a (SELECT ...) subquery may follow FROM or JOIN "
                      "(no quoted names, file paths or table functions)")


def _check_tables(tokens: list, ctes: set) -> None:
    """Walk every FROM / JOIN at any depth; reject a comma between tables and any non-whitelisted source."""
    frames = [["", False]]                       # per nesting level: [word before its '(', inside a FROM list]
    prev = ""
    for i, (kind, val) in enumerate(tokens):
        top, low = frames[-1], val.lower()
        if (kind, val) == ("p", "("):
            frames.append([prev, False])
        elif (kind, val) == ("p", ")"):
            if len(frames) > 1:
                frames.pop()
        elif (kind, val) == ("p", ",") and top[1]:
            raise SqlRejected("use JOIN ... ON instead of a comma between tables")
        elif kind == "word":
            if low in FROM_STOP:
                top[1] = False
            elif low in ("from", "join") and not (low == "from" and (prev == "distinct" or top[0] in FROM_IN_FUNCTION)):
                top[1] = True
                _check_from_target(tokens, i + 1, ctes)
        prev = low if kind == "word" else ""


def validate_sql(sql: str) -> str:
    """Check a generated query and return it cleaned (one SELECT, views only, LIMIT <= 200). Raises SqlRejected."""
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SqlRejected("empty query")
    if "--" in text or "/*" in text or ";" in text:
        raise SqlRejected("comments and multiple statements are not allowed")
    if not re.match(r"(?is)^(select|with)\b", text):
        raise SqlRejected("only a single SELECT is allowed")
    tokens = _tokens(text)
    masked = re.sub(r"'(?:[^']|'')*'", "''", text)             # words inside string literals are not code
    if '"' in masked:
        raise SqlRejected("double-quoted identifiers are not allowed")
    bad = FORBIDDEN.search(re.sub(r"(?i)\b(extract|substring|trim)\s*\(\s*\w+\s+from\s+", r"\1(", masked))
    if bad:
        raise SqlRejected(f"'{bad.group(0)}' is not allowed")
    if SCHEMA_REF.search(masked):
        raise SqlRejected("use the view names without a schema prefix")
    ctes = {c.upper() for c in OWN_CTE.findall(masked)}
    if ctes & set(VIEWS):
        raise SqlRejected("do not name a CTE like a view")
    _check_tables(tokens, ctes)
    m = TRAILING_LIMIT.search(masked)
    if m is None:
        return f"{text} LIMIT {ROW_LIMIT}"
    return TRAILING_LIMIT.sub(f"LIMIT {min(int(m.group(1)), ROW_LIMIT)}", text)


def scope_sql(sql: str, viewer: str):
    """Wrap a validated query so every view it names only shows the viewer's team. Returns (sql, params).

    Each view name is shadowed by a CTE: WITH V_DSR_DAY AS (SELECT x.* FROM APP.V_DSR_DAY x JOIN APP.V_SCOPE s ...).
    """
    used = [v for v in VIEWS if re.search(rf"\b{v}\b", sql, re.I)]
    shadows, params = [], []
    for v in used:
        if v == "V_SCOPE":
            shadows.append("V_SCOPE AS (SELECT * FROM APP.V_SCOPE WHERE viewer_code = ?)")
        else:
            shadows.append(f"{v} AS (SELECT x.* FROM APP.{v} x JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code "
                           "WHERE s.viewer_code = ?)")
        params.append(viewer)
    if not shadows:
        raise SqlRejected("the query must use one of the views")
    body = re.sub(r"(?is)^with\s+(recursive\s+)?", ", ", sql) if re.match(r"(?is)^with\b", sql) else " " + sql
    return "WITH " + ", ".join(shadows) + body, params


def shown_sql(sql: str, viewer: str) -> str:
    """The executed SQL with the viewer code written in (display only; execution uses a parameter)."""
    return sql.replace("viewer_code = ?", f"viewer_code = '{viewer}'") if CODE_RE.match(viewer) else sql


# ---------------------------------------------------------------- text-to-SQL
def _monday() -> str:
    """The Monday of the demo week (YYYY-MM-DD)."""
    from datetime import date, timedelta
    today = date.fromisoformat(clock.today())
    return (today - timedelta(days=today.weekday())).isoformat()


def _last_monday() -> str:
    """The Monday before the demo week (YYYY-MM-DD)."""
    from datetime import date, timedelta
    return (date.fromisoformat(_monday()) - timedelta(days=7)).isoformat()


def _monday_minus_one() -> str:
    """The Sunday before the demo week (YYYY-MM-DD)."""
    from datetime import date, timedelta
    return (date.fromisoformat(_monday()) - timedelta(days=1)).isoformat()


# the roll-up views (ai/fit.py ROLLUP_VIEWS): a leader's row already holds the team, so summing their rows double counts
ROLLUP_NOTE = ("V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_SALES, V_KPI_TODAY, V_KPI_DAILY and V_KPI_OPEN have a row for "
               "every level and a leader's row already includes the team below, so never SUM, COUNT or AVG over their rows: to read "
               "one team's total take that leader's own row (WHERE persona_code = <leader>); to total over DSRs add WHERE role = "
               "'DSR' on V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_SALES and V_KPI_TODAY (V_KPI_DAILY has no role column: "
               "sum V_DSR_DAY; for sales totals sum V_SALES_MTD) but NOT on V_KPI_OPEN, because a leader's own tasks and plans sit "
               "in no DSR row. ")


def _sql_prompt(question: str, viewer: str, problem=None) -> str:
    text =(f"{SCHEMA}\n\nToday is {clock.today()} (demo date). The asker is {viewer}. 'December' means "
            "2026-12-01 to today. Write ONE read-only SELECT (ANSI SQL, DuckDB compatible) that answers the question. "
            "When the question asks for a percentage, return it as a whole number: ROUND(fraction * 100). Never divide by a column or expression that can be 0: write x * 1.0 / NULLIF(y, 0), and prefer the ready columns (completion_pct, invalid_pct, target_met) over your own division. Do not add a schema prefix, do not filter by viewer (it is done for you), no comments. "
            "'This week' means Monday of the demo week, " + _monday() + " to the demo day. 'Last week' means the 7 days before that Monday (" + _last_monday() + " to " + _monday_minus_one() + "). A cluster is a CH, a region or regional manager is an RSM, an area manager is an ASM. When several people tie for a top or bottom place, show every tied person, not an arbitrary few. A DSR 'missed the target' or "
            "'was below target' on a completed working day (plan_date before today, is_working_day, target_met false): "
            "today is not finished, so leave it out. For a score or days at target use score_pct of V_KPI_SUMMARY / "
            "V_KPI_BY_REPORT. If the question is not about the team's numbers in these views, answer with exactly NOT_DATA. "
            "'My team', 'my people' and 'under me' mean EVERYONE in V_SCOPE for the asker at every level (not only the direct reports), "
            "without the asker's own row unless asked. "
            + (f"The asker is a DSR: 'my visits', 'my outlets' and 'my days' mean the asker's own rows, WHERE persona_code = "
               f"'{viewer}' (for example in V_VISIT_QUALITY or V_DSR_DAY), never rows WHERE reports_to = '{viewer}'. "
               if viewer.startswith("DS") else "") +
            "'Missed outlets' or 'missed visits' means planned minus genuine: SUM(planned - genuine_visits) from V_DSR_DAY where "
            "is_working_day is true and plan_date is before today (completed days only); group by V_DSR_DAY.beat_code joined to "
            "V_KPI_AREA (area) for an area breakdown. Closed outlets are not missed outlets. "
            + ROLLUP_NOTE +
            "Give every output column a short alias in plain words (for example AS market_days), never an unnamed expression. "
            "Return only the SQL, no explanation.\n\n"
            f"Question: {question}")
    if problem:
        text += f"\n\nYour last query was rejected: {problem}. Write a corrected query."
    return text


def _strip_fences(text: str) -> str:
    text = re.sub(r"(?is)^```(?:sql)?|```$", "", text.strip()).strip()
    return text


def generate_sql(question: str, viewer: str, problem=None, trace=None):
    """Ask the LLM for SQL (one repair attempt if it is rejected); return (validated_sql, scoped_sql, params).

    `problem` is an earlier error (for example the database message) to show the model; every rejected query is
    appended to `trace` as (sql, reason) so the caller can log it.
    """
    for _ in range(2):
        raw = _strip_fences(llm.complete(_sql_prompt(question, viewer, problem), "You write SQL for an analytics tool."))
        if re.search(r"\bNOT_DATA\b", raw, re.I):             # the marker is never run as a query or shown
            raise NotData("That is not a question about the numbers in your team's data.")
        try:
            clean = validate_sql(raw)
            scoped, params = scope_sql(clean, viewer)
            return clean, scoped, params
        except SqlRejected as err:
            problem = str(err)
            if trace is not None:
                trace.append((raw, f"SqlRejected: {problem}"))
    err = AIError("I could not turn that into a safe query. Try rephrasing the question or pick one of the suggestions.")
    err.detail = problem                     # the technical reason goes to CHAT_LOG and the log, not to the user
    log.warning("SQL writer gave no usable query: %s", problem)
    raise err


def _table(df) -> list:
    """Result rows as dicts; whole-number floats (SUM results) become ints."""
    rows = json.loads(df.to_json(orient="records", date_format="iso", double_precision=4))
    return [{k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in r.items()} for r in rows]


AGG_LABELS = (("count", "count"), ("sum", "total"), ("avg", "average"), ("mean", "average"), ("min", "lowest"), ("max", "highest"))


SQL_WORDS = re.compile(r"\b(case|when|then|else|end|select|from|coalesce|cast)\b")


def _label(column: str) -> str:
    """A plain-words name for a result column; an expression such as coalesce(sum(...)) becomes total / count / value."""
    lowered = column.lower()
    if lowered.startswith("count_star"):
        return "count"
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ ]*", column) and not SQL_WORDS.search(lowered):
        return column.replace("_", " ")
    for word, label in AGG_LABELS:
        if re.search(rf"\b{word}\s*\(", lowered):
            return label
    return "value"


def _row_text(row: dict) -> str:
    return ", ".join(f"{_label(k)} {v}" for k, v in row.items() if v is not None)


def _people_text(rows: list):
    """For a table of people with a number: a sentence naming the first rows with their numbers, in a truthful order
    label (Lowest / Highest / First). None for any other table or when the number guard objects."""
    if not rows or "persona_code" not in rows[0]:
        return None
    metrics = [k for k, v in rows[0].items() if isinstance(v, (int, float)) and not isinstance(v, bool) and not k.endswith("_id")]
    if not metrics:
        return None
    key, n = metrics[0], len(rows)
    if any(not isinstance(r.get(key), (int, float)) for r in rows):
        return None
    k = min(3, n)
    who = lambda r: r["persona_code"] + (f" ({r['persona_name']})" if r.get("persona_name") else "")
    parts = "; ".join(f"{who(r)} {r[key]}" for r in rows[:k])
    vals = [r[key] for r in rows]
    asc, desc = vals == sorted(vals), vals == sorted(vals, reverse=True)
    if n == 1:
        text = f"{who(rows[0])}: {_label(key)} {rows[0][key]}."
    else:
        label = "Lowest" if asc and not desc else ("Highest" if desc and not asc else "First")
        text = f"{label} {k} by {_label(key)}: {parts}." + (f" {n} rows in all." if n > k else "")
    return None if guard.unknown_numbers(text, guard.numbers_in(rows) + [n, k]) else text


NO_ROWS = "No data was found for that question."


def answer_from_rows(rows: list) -> str:
    """Answer sentence from a template (no LLM call). The number guard checks it against the rows.

    No rows, or rows with no value at all (an aggregate over nothing gives one all-NULL row), say so plainly."""
    n = len(rows)
    if not rows or all(v is None for r in rows for v in r.values()):
        return NO_ROWS
    people = _people_text(rows)
    if people:
        return people
    if n == 1:
        text = f"Result: {_row_text(rows[0])}."
    elif n <= 5:
        text = f"{n} rows found: " + "; ".join(_row_text(r) for r in rows) + "."
    else:
        text = f"{n} rows found. First: {_row_text(rows[0])}. See the table for the rest."
    if guard.unknown_numbers(text, guard.numbers_in(rows) + [n]):
        return f"{n} row(s) found. See the table below."
    return text


def _lock_external_access() -> None:
    """DuckDB: switch off file access for the whole instance before an AI query (irreversible until db.close())."""
    if db.get_mode() != "duckdb":
        return
    import duckdb
    try:
        if bool(db.query("SELECT current_setting('enable_external_access') AS v").iloc[0]["v"]):
            db.execute("SET enable_external_access = false")
    except duckdb.Error as err:
        log.warning("Could not disable external access (the SQL validator still applies): %s", err)


DIV_ZERO_MESSAGE = ("The question needs a division by zero (for example a percentage for a day with nothing planned). "
                    "Ask for counts instead, or exclude those rows.")


class NotData(AIError):
    """The model said the question is not about the numbers in the views (nothing to run, nothing to retry)."""


class QueryFailed(AIError):
    """A validated query that the database could not run. `detail` ('Type: message') goes to CHAT_LOG and to the retry."""

    def __init__(self, message: str, detail: str = "", sql=None):
        super().__init__(message)
        self.detail, self.sql = detail, sql


def _run(scoped: str, params: list) -> list:
    _lock_external_access()
    try:
        df = db.query(scoped, params)
    except Exception as err:            # engine errors (bad column, type) are logged; the user sees a clean message
        log.warning("Generated SQL failed: %s", err)
        detail = f"{type(err).__name__}: {' '.join(str(err).split())[:300]}"
        if "division by zero" in str(err).lower():
            raise QueryFailed(DIV_ZERO_MESSAGE, detail) from None
        raise QueryFailed("The query could not run. Try rephrasing the question.", detail) from None
    if any(df[c].isin([float("inf"), float("-inf")]).any() for c in df.columns if df[c].dtype.kind == "f"):
        log.warning("Generated SQL returned inf (division by zero)")    # DuckDB: x / 0 = inf; NaN cannot be told from NULL
        raise QueryFailed(DIV_ZERO_MESSAGE, "inf result (division by zero)")
    return _table(df)


NOT_RELIABLE = ("I could not answer this reliably: the query the AI wrote did not fit the question, even after one correction, "
                "so no figure is shown. Try rephrasing the question, or pick one of these:")


def _model_rows(viewer: str, question: str, problem=None, attempts: int = 2) -> tuple:
    """Model SQL, validated, scoped and run: (clean_sql, scoped_sql, rows). A database error is sent back to the model
    while attempts remain; every failed query is logged to CHAT_LOG."""
    for attempt in range(1, attempts + 1):
        trace = []
        try:
            clean, scoped, params = generate_sql(question, viewer, problem, trace)
        finally:
            for raw, reason in trace:
                _log(viewer, question, {"sql": raw[:2000]}, "Error", reason)
        try:
            return clean, scoped, _run(scoped, params)
        except QueryFailed as err:
            err.sql = shown_sql(scoped, viewer)
            if attempt == attempts:
                raise
            _log(viewer, question, {"sql": err.sql}, "Error", err.detail)
            problem = f"the database said: {err.detail}"


def _fit_verdict(verdict, retried: bool) -> dict:
    """The ai/fit.py verdict as plain data for the answer dict (a pass never raises the tier above 'model')."""
    return {"ok": verdict.ok, "problems": list(verdict.problems), "topics": list(verdict.topics), "retried": retried}


def _not_reliable(viewer: str, question: str, verdict) -> dict:
    """The repaired query still fails the fit check: say so, with suggestions; no table, no SQL, no figure."""
    return {"answer": NOT_RELIABLE, "table": [], "sql": None, "source": None, "tier": "model",
            "fit": _fit_verdict(verdict, True), "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _data_answer(viewer: str, question: str) -> dict:
    """One LLM call writes the SQL; the answer text is a template over the result rows.

    If the database rejects the query, the model is asked once more with the error message. The result then goes through
    the fit check (ai/fit.py): a flagged query is sent back ONCE with the fit message; if the repair is still flagged the
    answer is the honest NOT_RELIABLE text and the flagged figure is never shown. Every failed or flagged query is logged
    to CHAT_LOG with question, SQL and error.
    """
    clean, scoped, rows = _model_rows(viewer, question)
    verdict = fit.check_result(question, clean, rows)
    if verdict.ok:
        return {"answer": answer_from_rows(rows), "table": rows, "sql": shown_sql(scoped, viewer), "source": "sql",
                "tier": "model", "banner": MODEL_BANNER, "fit": _fit_verdict(verdict, False)}
    _log(viewer, question, {"sql": shown_sql(scoped, viewer)}, "Error", "FitCheck: " + " ".join(verdict.problems))
    problem = f"it does not fit the question ({' '.join(verdict.problems)}) The rejected query was: {clean}"
    clean, scoped, rows = _model_rows(viewer, question, problem, attempts=1)
    verdict = fit.check_result(question, clean, rows)
    if not verdict.ok:
        _log(viewer, question, {"sql": shown_sql(scoped, viewer)}, "Error", "FitCheck after retry: " + " ".join(verdict.problems))
        log.warning("ai_ask %s: the repaired query still fails the fit check: %s", viewer, verdict.problems)
        return _not_reliable(viewer, question, verdict)
    return {"answer": answer_from_rows(rows), "table": rows, "sql": shown_sql(scoped, viewer), "source": "sql",
            "tier": "model", "banner": MODEL_BANNER, "fit": _fit_verdict(verdict, True)}


def _rule_answer(question: str) -> dict:
    res = rag.answer(question)
    return {"answer": res["answer"], "table": [], "sql": None, "source": res["source"]}


def _role_of(viewer: str) -> str:
    return fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])["role"]


def _no_answer(viewer: str, question: str = "", note: str = "") -> dict:
    """Nothing matched: say what was not found and offer up to 4 questions about what was typed, for the asker's role."""
    if not note and OUTLET_COUNT.search(question):
        note = NO_OUTLET_COUNT
    return {"answer": NO_ANSWER + note + " Try one of these:", "table": [], "sql": None, "source": None,
            "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _no_person(viewer: str, question: str) -> dict:
    """A code outside the team and an unknown name get the same message."""
    return {"answer": intents.NO_PERSON + " Try one of these:", "table": [], "sql": None, "source": None,
            "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _no_area(viewer: str, question: str) -> dict:
    """An area (or a code) that is not in the asker's team: one plain message, then suggestions about the question."""
    return {"answer": intents.NO_AREA + " Try one of these:", "table": [], "sql": None, "source": None,
            "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _no_future(viewer: str, question: str) -> dict:
    """Leave or absence for tomorrow or a later day: there is no such data, say so (never today's list)."""
    return {"answer": intents.future_leave_text(), "table": [], "sql": None, "source": "intent:future_leave",
            "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _rule_shown(question: str, result: dict) -> bool:
    """A rule-book answer is shown for a count/who/which/list question only when it is confident and the passage's own
    topic words (its file title and heading) appear in the question."""
    if not result["source"]:
        return False
    if not LIST_START.match(question):
        return True
    hits = [h for h in rag.search(question) if h["file"] == result["source"].removeprefix("rag:")]
    if not hits or not hits[0]["confident"]:
        return False
    return bool(set(rag._tokens(question)) & set(rag._tokens(hits[0]["title"] + " " + hits[0]["file"])))


# ---------------------------------------------------------------- cache (CHAT_LOG)
SHADOW = (r"V_\w+ AS \(SELECT (?:x\.\* FROM APP\.V_\w+ x JOIN APP\.V_SCOPE s ON s\.persona_code = x\.persona_code "
          r"WHERE s\.viewer_code = '[A-Z0-9]+'|\* FROM APP\.V_SCOPE WHERE viewer_code = '[A-Z0-9]+')\)")
WRAPPED = re.compile(rf"WITH {SHADOW}(?:, {SHADOW})*")


def unwrap_sql(shown: str):
    """Recover the validated query from the logged SQL (strip the V_SCOPE shadows); None if it is not in our shape."""
    m = WRAPPED.match(shown or "")
    if m is None:
        return None
    rest = shown[m.end():]
    if rest.startswith(", "):
        return "WITH " + rest[2:]
    return rest[1:] if rest.startswith(" ") else None


def _cached(viewer: str, question: str):
    """Same user, same question, same demo day, answered OK before: return it without any LLM call, else None.

    The logged SQL is unwrapped, validated and scoped again for the viewer, then re-run to get the table.
    """
    row = fetch_one("SELECT answer, sql_text, source FROM APP.CHAT_LOG WHERE persona_code = ? AND LOWER(question) = ? "
                    "AND status = 'OK' AND CAST(asked_at AS DATE) = CAST(? AS DATE) "
                    "ORDER BY asked_at DESC, chat_id DESC LIMIT 1", [viewer, question.lower(), clock.today()])
    if row is None:
        return None
    if str(row["source"]).startswith(("intent:", "function:")):
        return None                                     # intents and functions are cheap and must show today's numbers: run again
    if row["source"] == "sql" and (functions.is_why(question) or not sql_fallback_on()):
        return None                                     # CONTRACT 3.14 E: no stored model answer for a why-question, or when the setting is 'off'
    if str(row["source"]).startswith("rag:"):
        return {"answer": row["answer"], "table": [], "sql": None, "source": row["source"]}
    if row["answer"].startswith((intents.NO_PERSON, intents.NO_AREA)):
        return None
    if row["answer"].startswith(NO_ANSWER):
        return _no_answer(viewer, question)
    inner = unwrap_sql(row["sql_text"])
    if row["source"] != "sql" or inner is None:
        return None
    try:
        clean = validate_sql(inner)
        scoped, params = scope_sql(clean, viewer)
        rows = _run(scoped, params)
    except (SqlRejected, AIError) as err:
        log.warning("Cached query not reused: %s", err)
        return None
    verdict = fit.check_result(question, clean, rows)      # an answer logged before the fit check existed is not replayed
    if not verdict.ok:
        log.warning("Cached query not reused: the fit check flags it: %s", verdict.problems)
        return None
    return {"answer": answer_from_rows(rows), "table": rows, "sql": shown_sql(scoped, viewer), "source": "sql",
            "tier": "model", "banner": MODEL_BANNER, "fit": _fit_verdict(verdict, False)}


# ---------------------------------------------------------------- provenance: sources and highlights (CONTRACT 3.10 A16)
INTENT_VIEW = {      # fixed-rule intent -> the view its rows come from (read off the handlers in intents.py / intents_more.py)
    **dict.fromkeys(("team_status", "headline", "my_score", "score_trend", "below_target", "worst", "best", "ranking",
                     "at_target_count", "person", "completion", "compare"), "V_KPI_SUMMARY"),
    **dict.fromkeys(("missed_target", "behind", "missed_outlets"), "V_DSR_DAY"),
    **dict.fromkeys(("visits_today", "target_gap_today", "outlets_left", "present_today", "not_checked_in"), "V_KPI_TODAY"),
    **dict.fromkeys(("absent", "leave", "late"), "V_KPI_ATTENDANCE_MTD"),
    **dict.fromkeys(("leave_ranking", "person_fact"), "V_KPI_ATTENDANCE"),
    **dict.fromkeys(("open_escalations", "escalations_resolved", "oldest_escalation"), "V_KPI_ESCALATION_COUNTS"),
    **dict.fromkeys(("pending_plans", "open_tasks"), "V_KPI_OPEN"), "invalid_visits": "V_VISIT_QUALITY",
    **dict.fromkeys(("invalid_by_reason", "invalid_ranking"), "V_KPI_QUALITY"), "market_day": "V_TSE_DAY",
    "sales": "V_KPI_SALES", "team_size": "V_SCOPE", "outlet_counts": "V_KPI_OUTLETS", "area": "V_KPI_AREA"}
NO_SOURCE = ("future_leave", "no_data")          # answers that state no figure of the data: no source is shown
SOURCE_ROWS = 6


def sql_views(sql: str) -> list:
    """The allowed views a validated query names, in order of first use (read from its tokens, never guessed)."""
    seen = []
    try:
        for kind, val in _tokens(sql):
            if kind == "word" and val.upper() in VIEWS and val.upper() not in seen:
                seen.append(val.upper())
    except SqlRejected:
        pass
    return seen


def _row_key(rows: list, keys=None) -> str:
    """The column that names a row: the intent's own key, else persona_code, else the first column."""
    if keys:
        return "|".join(keys)
    first = rows[0] if rows else {}
    return "persona_code" if "persona_code" in first else (next(iter(first), None) if first else None)


def _segment(answer: str, row_id: str, fallback: bool) -> str:
    """The part of the answer sentence that names the row (between ';' / '. ' marks); the whole answer for a one-row table."""
    for part in re.split(r"(?<=[.;]) ", answer or ""):
        if re.search(rf"(?<!\w){re.escape(str(row_id))}(?!\w)", part):
            return part.strip().rstrip(";")
    return (answer or "").strip() if fallback else ""


def highlight_status(statuses: list) -> str:
    """A18: 'mismatch' when a checked figure disagrees with the re-computation, 'not_verified' when the checker failed or
    nothing was re-computed, else 'ok'."""
    if "mismatch" in statuses:
        return "mismatch"
    return "ok" if statuses and all(s == "ok" for s in statuses) else "not_verified"


def _highlights(answer: str, rows: list, cells: list, source_id: str, keys) -> list:
    """One highlight per table row that has checked cells and a part of the answer that names it. A18: a cell that did not
    match is kept and its highlight carries status 'mismatch' (it was left out before)."""
    by_row, statuses = {}, {}
    for c in cells:
        by_row.setdefault(c["row"], []).append({"row": c["row"], "col": c["col"],
                                                 "verified": "not_verified" if c["status"] == "error" else c["kind"]})
        statuses.setdefault(c["row"], []).append(c["status"])
    out = []
    for row in rows:
        if len(out) >= SOURCE_ROWS:
            break
        row_id = "|".join(str(row.get(k)) for k in keys) if keys and keys != ("viewer",) else None
        if row_id is None:
            row_id = next(iter(by_row), None) if len(rows) == 1 else None
        if row_id in by_row:
            text = _segment(answer, str(row_id).split("|")[0], len(rows) == 1)
            if text:
                out.append({"text": text, "source_id": source_id, "cells": by_row[row_id],
                            "status": highlight_status(statuses[row_id])})
    return out


def _intent_source(viewer: str, question: str, result: dict):
    """(source, highlights) of a fixed-rule intent answer; every figure of its table goes through engine/verify.py."""
    from engine import verify
    name, rows = result["source"].split(":", 1)[1], result.get("table") or []
    base_name = name[: -len("_window")] if name.endswith("_window") else name
    spec = verify.INTENT_FIGURES.get(name)
    keys = None if spec is None else spec[0]
    if name == "compare":
        keys = ("measure",)
    cells, note = [], ""
    if rows and (spec is not None or name == "compare"):
        try:
            facts = verify.Facts()
            window = None
            if name == "missed_outlets":
                _label, start, end = intents_more._missed_range(" ".join(question.lower().split()))
                window = (start.isoformat(), end.isoformat())
            cells = (verify.verify_compare(facts, rows) if name == "compare"
                     else verify.verify_table(facts, name, rows, viewer, window))
        except Exception as err:                    # the checker failing must not hide the answer
            log.warning("ai_ask %s: the checker failed: %s: %s", name, type(err).__name__, err)
            cells = [{"row": viewer, "col": "*", "status": "error", "kind": verify.REDERIVED, "shown": None}]
    elif name in verify.UNVERIFIED:
        note = f" Not re-computed: {verify.UNVERIFIED[name]}."
    label = verify.reconciled_label(cells)
    view = INTENT_VIEW.get(name) or INTENT_VIEW.get(base_name)
    intent = next((i for i in intents.INTENTS if i.name == name), None)
    logic = (f"Fixed rule '{name}': {intent.doc or 'a standard team question'}; same numbers as the dashboard." if intent else
             f"Fixed rule '{name}': a standard team question answered from the team's data.") + note
    cols = list(rows[0].keys()) if rows else []
    source = {"id": "S1", "tier": "certified" if label in (verify.INDEPENDENT, verify.REDERIVED) else "rule", "path": "rule",
              "view": view, "base_tables": verify.view_tables(view) if view else [], "logic": logic, "sql": None,
              "guide_file": None, "checked": True, "reconciled": label, "columns": cols,
              "row_key": _row_key(rows, keys), "rows": rows[:SOURCE_ROWS]}
    marks = _highlights(result["answer"], rows, cells, "S1", keys)
    used = {c["row"] for m in marks for c in m["cells"]}
    picked = [r for r in rows if keys and "|".join(str(r.get(k)) for k in keys) in used][:SOURCE_ROWS]
    if picked:
        source["rows"] = picked
    return source, marks


def _sql_source(result: dict) -> dict:
    """The source of a model-written query: scope-checked and number-checked, not re-computed (tier model)."""
    from engine import verify
    rows, shown = result.get("table") or [], result.get("sql") or ""
    inner = unwrap_sql(shown) or shown
    views = sql_views(inner)
    tables = sorted({t for v in views for t in verify.view_tables(v)})
    return {"id": "S1", "tier": "model", "path": "sql", "view": views[0] if views else None, "base_tables": tables,
            "logic": "A query written by the AI model on the allowed views, limited to your team; the answer sentence is a template over its rows.",
            "sql": inner, "guide_file": None, "checked": True, "reconciled": "none",
            "columns": list(rows[0].keys()) if rows else [], "row_key": _row_key(rows), "rows": rows[:SOURCE_ROWS]}


def _guide_source(result: dict) -> dict:
    path = result["source"].split(":", 1)[1]
    return {"id": "S1", "tier": "guide", "path": "guide", "view": None, "base_tables": [],
            "logic": "Text of a company policy or app guide document; no figure is checked against data.", "sql": None,
            "guide_file": path, "checked": True, "reconciled": "none", "columns": [], "row_key": None, "rows": []}


def _function_source(result: dict) -> dict:
    """The source of a fixed-function answer: the function's own rows, not recomputed here (tier rule)."""
    name, rows = result["source"].split(":", 1)[1], result.get("table") or []
    return {"id": "S1", "tier": "rule", "path": "function", "view": None, "base_tables": [],
            "logic": f"Fixed function '{name}': a standard team question answered from the team's KPI figures; same numbers as the dashboard.",
            "sql": None, "guide_file": None, "checked": True, "reconciled": "none", "columns": list(rows[0].keys()) if rows else [],
            "row_key": _row_key(rows), "rows": rows[:SOURCE_ROWS]}


def with_provenance(viewer: str, question: str, result: dict) -> dict:
    """Add `sources` and `highlights` to an ai_ask result (empty lists when the answer states no figure). Never raises."""
    result.setdefault("sources", [])
    result.setdefault("highlights", [])
    src = result.get("source") or ""
    try:
        if src.startswith("intent:") and src.split(":", 1)[1] not in NO_SOURCE:
            source, marks = _intent_source(viewer, question, result)
            result["sources"], result["highlights"] = [source], marks
        elif src == "sql":
            result["sources"] = [_sql_source(result)]
        elif src.startswith("function:"):
            result["sources"] = [_function_source(result)]
        elif src.startswith("rag:"):
            result["sources"] = [_guide_source(result)]
    except Exception as err:            # provenance is extra information: log it, never lose the answer
        log.warning("ai_ask provenance for '%s' failed: %s: %s", src, type(err).__name__, err)
    tiers = {s["id"]: s.get("tier") for s in result["sources"]}
    for mark in result["highlights"]:   # A18: model SQL is never reconciled, so its highlights (none today) are not verified
        if tiers.get(mark.get("source_id")) == "model" or "status" not in mark:
            mark["status"] = "not_verified"
    return result


# ---------------------------------------------------------------- public
def _log(viewer, question, result, status, error=None) -> None:
    """Write one CHAT_LOG row (OK or Error)."""
    insert_once("APP.CHAT_LOG", {
        "chat_id": next_id("CQ", "APP.CHAT_LOG", "chat_id"), "persona_code": viewer, "asked_at": clock.now(),
        "question": question, "answer": (result or {}).get("answer"), "sql_text": (result or {}).get("sql"),
        "source": (result or {}).get("source"), "row_count": len((result or {}).get("table") or []),
        "status": status, "error": error}, ["chat_id"])


def ai_ask(viewer_code: str, question: str) -> dict:
    """Route and answer one question. Returns {answer, table, sql, source}; logs to CHAT_LOG; AIError on failure.

    A10: an intent (intents.py, about 26 plain-language questions) is answered with no LLM call from engine/kpi.py or an
    allowed view. A vague question tries the intent table, then SQL, then the rule book; nothing found = NO_ANSWER with
    `suggestions` (up to 4 questions for the role). A failed query is retried once with the database error and
    every failed query is logged (question, SQL, error).

    LLM calls: rule question = 0 (one clear passage, or "not in the rule book") or 1 (two close passages from
    different files are combined); data question = 1 (the SQL); a repeat of an earlier question = 0.
    The router calls the LLM only when the rule and data words weigh the same. `source` is None when the rule book
    has no answer.
    """
    if not question or not question.strip():
        raise BadInput("Type a question first")
    if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code]) is None:
        raise NotFound(f"Unknown person {viewer_code}")
    question = question.strip()[:500]
    with llm.question_path():                      # A17: every model call of a question has the question-path time slices
        try:
            result = _known(viewer_code, question) or _cached(viewer_code, question)  # a vetted answer beats an old cached one
            if result is None:
                result = _route_answer(viewer_code, intents_more.fix_typos(question))
        except llm.LLMUnavailable as err:          # no model answered in time: an honest reply, no model text
            _log(viewer_code, question, {"sql": getattr(err, "sql", None)}, "Error", err.message)
            return with_provenance(viewer_code, question, _could_not_answer(viewer_code, question))
        except AIError as err:
            _log(viewer_code, question, {"sql": getattr(err, "sql", None)}, "Error", getattr(err, "detail", "") or err.message)
            err.suggestions = suggest.suggest(question, _role_of(viewer_code), viewer_code)
            raise
    _log(viewer_code, question, result, "OK")
    return with_provenance(viewer_code, question, result)


COULD_NOT_ANSWER = "I could not answer this: the AI model did not reply in time. Try again, or pick one of these:"


def _could_not_answer(viewer: str, question: str) -> dict:
    """Every model failed or timed out on the question path: say so, with suggestions; no source, no model text."""
    return {"answer": COULD_NOT_ANSWER, "table": [], "sql": None, "source": None,
            "suggestions": suggest.suggest(question, _role_of(viewer), viewer)}


def _answer(viewer: str, question: str) -> dict:
    """The vetted paths first, then the route (rule book / SQL)."""
    return _known(viewer, question) or _route_answer(viewer, question)


HELP = re.compile(r"^(how (do|does|can|should|to)\b|where (do|can|is|are|will|would)\b|what (does|do|is|are) (the |a |an )?.{0,40}"
                  r"(page|tab|button|bell|card|label|column|section|badge|status|screen|mean|show|do|for)\b|which (page|tab|button)\b|"
                  r"what happens (when|if) i (press|click|tap)|who (can|could) see\b|"
                  r"what (happens )?if i (never|forget|forgot|don'?t|do not|didn'?t|did not|miss)\b|what if i\b|why (is|are|does|do)\b.{0,50}\b(red|green|blue|orange|amber|gr[ae]y|violet|colou?r(ed|s)?)\b)", re.I)
# "how is X worked out / calculated": how a figure is made, which the dashboard guide explains (never a number from an intent)
FORMULA = re.compile(r"^(how|what) (is|are|does|do)\b.{0,50}\b(worked out|calculated|computed|measured|derived|determined|works out)\b", re.I)
# "how do I / what do I do if ...": the asker wants the app step, so a guide hit wins a tie with a rule-book hit
PERSONAL = re.compile(r"^(how|what|where) (do|can|should|would) i\b", re.I)
# wider shapes (what happens when, can I, who can see, is there a way): answered from the guide only when the guide
# fits at least as well as the rule book, so a rule question is never taken by a how-to page
BROAD = re.compile(r"^(what happens (when|if)\b|can (i|we|a|an)\b|could i\b|who (can|could|sees?|gets?)\b|is there (a|any) way\b|"
                   r"how (is|are|was|were|will)\b|what (is|are) .{0,40}\bfor\b)", re.I)
APP_WORDS = re.compile(r"\b(page|tab|button|bell|notifications?|checklist|nudges?|chat|messages?|tasks?|team|plans?|dashboard|admin|ai|"
                       r"check[- ]?in|skip|close day|mention|@|card|badge|pace|score|completion|flagged|missed|carry-?overs?|my day|"
                       r"approve|reject|snooze|escalat\w*|jobs?|summary|geo-?fence|invalid|market day|advance|demo|clock|reply|respond|"
                       r"re-?plans?|unread|read|acknowledg\w*|e-?mails?|icon|notif\w*|reminders?)\b", re.I)


WEAK_RULE_FILES = ("docs/policies/glossary.md", "docs/policies/roles.md")     # definitions, not procedures: a guide step beats them
GUIDE_FLOOR = 0.45                                                            # a guide hit this good still beats a weak rule hit


def _guide_beats_rules(q: str, floor=None, tie_wins: bool = False) -> bool:
    """The best guide chunk is confident (at `floor` when given) and beats the best rule-book chunk: the rule hit is missing,
    not confident, a glossary or roles definition, or scores lower. A tie with a real rule file goes to the rule book."""
    guide = rag.search(q, only="guide-", floor=floor)
    if not guide or not guide[0]["confident"]:
        return False
    rules = rag.search(q)
    if not rules or not rules[0]["confident"] or rules[0]["file"] in WEAK_RULE_FILES:
        return True
    return guide[0]["score"] >= rules[0]["score"] if tie_wins else guide[0]["score"] > rules[0]["score"]


def _guide_answer(question: str):
    """'How do I ...', 'where do I see ...', 'what does X show/mean' about the app: the app guide (docs/policies/guide-*.md),
    answered from its text with the file cited. None when it is not such a question or the guide has nothing confident.

    A how/where/what-does shape with an app word goes to the guide (a slightly weaker guide hit still beats a glossary or
    roles hit); the same shape without an app word, and the broader shapes, need the guide to beat the rule book."""
    q = " ".join(question.strip().split())
    formula = bool(FORMULA.search(q))
    narrow, broad = bool(HELP.search(q)) or formula, bool(BROAD.search(q))
    if not (narrow or broad):
        return None
    app, tie = bool(APP_WORDS.search(q)), bool(PERSONAL.search(q)) or formula
    floor = None
    if narrow:                                    # a slightly weaker guide hit is accepted, but it must beat the rule-book hit
        floor = GUIDE_FLOOR if _guide_beats_rules(q, GUIDE_FLOOR, tie_wins=app or tie) else None
        if floor is None and not _guide_beats_rules(q, tie_wins=tie):
            return None
    elif not (app and _guide_beats_rules(q, tie_wins=tie)):
        return None
    res = rag.answer(q, only="guide-", combine=False)           # A17: one guide section, never a model call
    if res["source"] is None and floor is not None:
        res = rag.answer(q, only="guide-", floor=floor, combine=False)
    if res["source"] is None:
        return None
    return {"answer": res["answer"], "table": [], "sql": None, "source": res["source"]}


DEFINITION = re.compile(intents.DEFINITION, re.I)
# the framing words of a definition question; the rest is the subject that is looked up ("an invalid visit")
DEFINITION_FRAME = re.compile(r"\b(what|which|is|are|does|do|counts?|counted|qualif\w*|classed|treated|as|definitions?|define|"
                              r"meaning|meant|mean|by|of)\b", re.I)


def _definition_answer(viewer: str, question: str) -> dict:
    """'What is the cut-off for X', 'what counts as X', 'what does X mean': the glossary or rule book, else the app guide,
    else the no-answer text. Never a data intent and never the SQL writer: a definition states no team figure.
    The subject alone is looked up, so framing words ("qualifies", "definition") do not dilute the match."""
    subject = " ".join(DEFINITION_FRAME.sub(" ", question).split()) or question
    res = rag.answer(subject)
    if res["source"] is None:
        res = rag.answer(subject, only="guide-", combine=False)
    if res["source"] is None:
        return _no_answer(viewer, question)
    return {"answer": res["answer"], "table": [], "sql": None, "source": res["source"]}


def _known(viewer: str, question: str):
    """Future leave, a named person, a compare, one person's fact, an area, then the intent table; None when none applies."""
    question = intents_more.fix_typos(question)
    no_data = intents_more.no_data(question)              # first: a question the data cannot answer is never sent to a how-to page
    if no_data is not None:
        return no_data
    guide = _guide_answer(question)
    if guide is not None:
        return guide
    if DEFINITION.search(" ".join(question.lower().split())):
        return _definition_answer(viewer, question)
    window =None if intents.future_leave(question) else intents_more.windowed(question, viewer)
    if window is not None:
        return window
    if intents.future_leave(question):
        return _no_future(viewer, question)
    person = intents.person_match(question, viewer)
    if person is not None:
        if person[0] == "missing":
            return _no_person(viewer, question)
        return intents.person_ambiguous(person[1], viewer) if person[0] == "ambiguous" else intents.person_answer(viewer, person[1], question)
    pair = intents.compare_match(question, viewer)
    if pair is not None:
        if pair[0] == "missing":
            return _no_person(viewer, question)
        return intents.person_ambiguous(pair[1], viewer) if pair[0] == "ambiguous" else intents.compare_answer(viewer, pair[1])
    fact = intents.person_fact_match(question, viewer)
    if fact is not None:
        return _no_person(viewer, question) if fact[0] == "missing" else intents.person_fact_answer(viewer, fact[1], fact[2])
    area = intents.area_answer(question, viewer)
    if area is not None:
        if "missing" in area:
            return _no_person(viewer, question) if area["missing"] == "person" else _no_area(viewer, question)
        return area
    name = functions.match(question, viewer)           # CONTRACT 3.14 F: the fixed functions come before the intent table
    if name is not None:
        return why_parts.answer(viewer, question, name)
    intent = intents.match(question)
    if intent is None:
        return None
    return _names_guard(question, intents.answer(intent, viewer, question), _role_of(viewer))


WHO_SHAPE = re.compile(r"^(which|who)\b.{0,30}\b(dsrs?|tses?|asms?|rsms?|reps?|salespeople|people|persons?|team|members|"
                       r"performers?|staff|reports|clusters?|areas?|regions?)\b|^who\b", re.I)
PERSON_CODE = re.compile(r"\b(GT|CH|RS|AS|TS|DS)\d{3}\b")
NOBODY = re.compile(r"\b(nobody|no one|none|everyone|every|all of|there (is|are) no|no [a-z ]{0,25}(is|are|has|have|was|were)|not (in|on) )", re.I)


def _names_guard(question: str, result: dict, role=None):
    """A 'who / which person' question needs an answer that names someone (or says nobody does). An intent answer that is only a
    total is dropped, so the question goes on to the SQL writer or the no-answer text."""
    if role == "DSR" or not WHO_SHAPE.search(question.strip()):        # a DSR has nobody below: a "who" answer is about themselves
        return result
    text = result.get("answer") or ""
    if PERSON_CODE.search(text) or NOBODY.search(text) or result.get("missing"):
        return result
    return None


def sql_fallback_on() -> bool:
    """False only when ASSISTANT_SQL_FALLBACK is 'off' (CONTRACT 3.14 E). Any other value counts as 'on' and is logged."""
    setting = str(config_value("ASSISTANT_SQL_FALLBACK", "on")).strip().lower()
    if setting not in ("on", "off"):
        log.warning("ASSISTANT_SQL_FALLBACK is '%s': treated as 'on'", setting)
    return setting != "off"


def sql_stage_on(question: str) -> bool:
    """False when the setting is 'off' or the question is a why-question: the model-written SQL stage is skipped (CONTRACT 3.14 E)."""
    return sql_fallback_on() and not functions.is_why(question)


def _route_answer(viewer: str, question: str) -> dict:
    """rule -> rule book; data -> SQL; vague -> SQL, then rule book; nothing found -> the no-answer text with suggestions."""
    if OUTLET_COUNT.search(question):
        return _no_answer(viewer, question)
    route = _route(question)
    if route != "rule" and not sql_stage_on(question):          # the model-written SQL stage is skipped: rule book or no answer
        result = _rule_answer(question)
        return result if _rule_shown(question, result) else _no_answer(viewer, question)
    if route == "rule":
        result = _rule_answer(question)
        return result if _rule_shown(question, result) else _no_answer(viewer, question)
    try:
        return _data_answer(viewer, question)
    except NotData:
        result = _rule_answer(question)
        return result if _rule_shown(question, result) else _no_answer(viewer, question)
    except AIError as err:
        if route == "data":
            raise
        log.warning("Vague question: SQL failed (%s), trying the rule book", err.message)
        result = _rule_answer(question)
        return result if _rule_shown(question, result) else _no_answer(viewer, question)
