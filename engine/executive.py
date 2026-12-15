"""Executive screen for Head of GT and Cluster Heads (docs/executive_signatures.md, blocks A and E; cards follow in block B).

Every figure is computed from person-day, plan-line and invoice rows read through V_SCOPE of the viewer, never from the
leader roll-up rows. Text comes from fixed templates (no model). No Streamlit here. All meanings are working
assumptions, not confirmed by the manager (docs/working_assumptions.md).
"""
from datetime import timedelta

from engine import clock, signal_rules
from engine._util import config_value, fetch, fetch_one, parse_date
from engine.errors import BadInput, NotAllowed, NotFound

# Settings read through config_value(name, default). A row in CONFIG_THRESHOLD always wins over these values.
# The four rupee values are DEMO VALUES, replace when the manager confirms. The rest are working choices, not confirmed.
FALLBACKS = {
    "FIELD_COST_PER_PERSON_DAY": "2500",       # DEMO VALUE, replace when the manager confirms
    "SALES_REALISATION_RATE": "0.6",           # DEMO VALUE, replace when the manager confirms
    "SALES_LOSS_WITHOUT_TSE": "0.10",          # DEMO VALUE, replace when the manager confirms
    "INTERVENTION_RECOVERY_PCT": "0.5",        # DEMO VALUE, replace when the manager confirms
    "TOP_ACTIONS_N": "5",
    "TOP_ACTIONS_W_IMPACT": "25",              # ranking weights: docs/poc_assessment.md section 9, PROPOSED
    "TOP_ACTIONS_W_SEVERITY": "20",
    "TOP_ACTIONS_W_URGENCY": "15",
    "TOP_ACTIONS_W_RECOVERABILITY": "15",
    "TOP_ACTIONS_W_NUMBER_AFFECTED": "10",
    "TOP_ACTIONS_W_FEASIBILITY": "10",
    "TOP_ACTIONS_W_EVIDENCE": "5",
    "TOP_ACTIONS_DUE_DAYS": "2",               # due date = as_of plus this many working days
    "OFFICE_WORK_SINCE": "2026-11-17",         # DEMO ANCHOR from the audit (docs/poc_assessment.md), replace when the manager confirms
}
TEXT_SETTINGS = ["OFFICE_WORK_SINCE"]          # fallbacks that are dates, not numbers (read with text_value_of)
DEMO_NAMES = ["FIELD_COST_PER_PERSON_DAY", "SALES_REALISATION_RATE", "SALES_LOSS_WITHOUT_TSE", "INTERVENTION_RECOVERY_PCT"]
DEMO_NOTE = "DEMO VALUE, replace when the manager confirms"
_MISSING = "__no_table_row__"
VIEWER_ROLES = ("GT", "CH")
FIELD_ROLES = ("DSR", "TSE")


# ---------------------------------------------------------------- settings
def setting(name: str) -> tuple:
    """(float value, 'table' | 'fallback'): the CONFIG_THRESHOLD row when it exists, else the FALLBACKS value."""
    raw = config_value(name, _MISSING)
    if raw != _MISSING:
        return float(raw), "table"
    if name in FALLBACKS:
        return float(FALLBACKS[name]), "fallback"
    raise KeyError(f"CONFIG_THRESHOLD has no '{name}' and there is no fallback")


def text_value_of(name: str) -> str:
    """A text setting (a date): the CONFIG_THRESHOLD row when it exists, else the FALLBACKS value."""
    return config_value(name, FALLBACKS[name])


def value_of(name: str) -> float:
    """Just the value of setting()."""
    return setting(name)[0]


# ---------------------------------------------------------------- viewer, period, scope
def viewer_row(viewer_code: str) -> dict:
    """The viewer's HIERARCHY_MASTER row; NotFound for an unknown code, NotAllowed unless the role is GT or CH."""
    row = fetch_one("SELECT persona_code, persona_name, role, cluster_code FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?",
                    [viewer_code])
    if row is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if row["role"] not in VIEWER_ROLES:
        raise NotAllowed("The executive screen is for the Head of GT and Cluster Heads only")
    return row


def period_for(as_of=None) -> dict:
    """Reporting day, month and completed working days: the month's 1st up to the last working day before as_of."""
    try:
        day = parse_date(as_of if as_of is not None else clock.today())
    except (ValueError, TypeError) as err:
        raise BadInput("as_of must look like 'YYYY-MM-DD'") from err
    first = day.replace(day=1)
    rows = fetch("SELECT cal_date FROM CORE.CALENDAR WHERE month_start = ? AND is_working_day = TRUE ORDER BY cal_date",
                 [first.isoformat()])
    working = [parse_date(r["cal_date"]) for r in rows]
    done = [d for d in working if d < day]
    # No completed working day yet: end is None for the output, q_end is an empty range for the queries (counts 0, ratios None).
    end = done[-1].isoformat() if done else None
    q_end = end or (first - timedelta(days=1)).isoformat()
    return {"as_of": day, "month_start": first, "start": first.isoformat(), "end": end, "q_end": q_end,
            "completed": len(done), "month_days": len(working), "working_dates": working}


def scope_people(viewer_code: str) -> list:
    """Everyone in the viewer's V_SCOPE (GT all 23, a CH only their cluster) with name, role, boss and cluster."""
    return fetch("SELECT s.persona_code, s.persona_name, s.role, s.reports_to, h.cluster_code, h.distributor_code "
                 "FROM APP.V_SCOPE s JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = s.persona_code "
                 "WHERE s.viewer_code = ? ORDER BY s.persona_code", [viewer_code])


# ---------------------------------------------------------------- feeder (a): person-day rows
def person_day_rows(viewer_code: str, start: str, end: str) -> list:
    """One row per field person per working day: {persona_code, role, date, status, genuine_visits}. Never a roll-up row."""
    rows = fetch(
        "SELECT a.persona_code, a.role, a.att_date, a.status, COALESCE(g.n, 0) AS genuine_visits "
        "FROM CORE.ATTENDANCE_LOG a "
        "JOIN APP.V_SCOPE s ON s.persona_code = a.persona_code AND s.viewer_code = ? "
        "JOIN CORE.CALENDAR c ON c.cal_date = a.att_date AND c.is_working_day = TRUE "
        "LEFT JOIN (SELECT persona_code, visit_date, COUNT(*) AS n FROM CORE.VISIT_LOG WHERE is_genuine = TRUE "
        "           GROUP BY persona_code, visit_date) g ON g.persona_code = a.persona_code AND g.visit_date = a.att_date "
        "WHERE a.att_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) AND a.role IN ('DSR', 'TSE') "
        "ORDER BY a.persona_code, a.att_date", [viewer_code, start, end])
    return [{"persona_code": r["persona_code"], "role": r["role"], "date": r["att_date"], "status": r["status"],
             "genuine_visits": int(r["genuine_visits"])} for r in rows]


# ---------------------------------------------------------------- feeder (b): plan lines and invoice lines
def plan_rows(viewer_code: str, start: str, end: str) -> list:
    """One row per DSR or TSE: planned lines (not Removed; a DSR only on Present days), visited (DSR: genuine visits on
    Present days; TSE: lines Visited) and, for a TSE, genuine visits in the period with and without a plan."""
    planned = fetch(
        "SELECT p.persona_code, p.role, COUNT(*) AS planned, "
        "SUM(CASE WHEN p.visit_status = 'Visited' THEN 1 ELSE 0 END) AS lines_visited "
        "FROM CORE.JOURNEY_PLAN p JOIN APP.V_SCOPE s ON s.persona_code = p.persona_code AND s.viewer_code = ? "
        "LEFT JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = p.persona_code AND a.att_date = p.plan_date "
        "WHERE p.visit_status <> 'Removed' AND p.plan_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "AND (p.role = 'TSE' OR a.status = 'Present') GROUP BY p.persona_code, p.role", [viewer_code, start, end])
    genuine = fetch(
        "SELECT v.persona_code, COUNT(*) AS genuine, "
        "SUM(CASE WHEN v.plan_id IS NULL THEN 1 ELSE 0 END) AS genuine_no_plan "
        "FROM CORE.VISIT_LOG v JOIN APP.V_SCOPE s ON s.persona_code = v.persona_code AND s.viewer_code = ? "
        "LEFT JOIN CORE.ATTENDANCE_LOG a ON a.persona_code = v.persona_code AND a.att_date = v.visit_date "
        "WHERE v.is_genuine = TRUE AND v.visit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "AND (v.role = 'TSE' OR a.status = 'Present') GROUP BY v.persona_code", [viewer_code, start, end])
    by_person = {g["persona_code"]: g for g in genuine}
    out = []
    for p in sorted(planned, key=lambda r: r["persona_code"]):
        g = by_person.get(p["persona_code"], {"genuine": 0, "genuine_no_plan": 0})
        is_dsr = p["role"] == "DSR"
        out.append({"persona_code": p["persona_code"], "role": p["role"], "planned": int(p["planned"]),
                    "visited": int(g["genuine"]) if is_dsr else int(p["lines_visited"]),
                    "genuine": int(g["genuine"]), "genuine_no_plan": int(g["genuine_no_plan"])})
    return out


def dsr_sales_rows(viewer_code: str, month_start: str, end: str) -> list:
    """One row per DSR: {persona_code, cluster_code, distributor_code, target_value, invoiced} from the month's 1st to end."""
    rows = fetch(
        "SELECT t.persona_code, h.cluster_code, h.distributor_code, t.target_value, COALESCE(i.invoiced, 0) AS invoiced "
        "FROM CORE.TARGETS t JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = t.persona_code "
        "JOIN APP.V_SCOPE s ON s.persona_code = t.persona_code AND s.viewer_code = ? "
        "LEFT JOIN (SELECT dsr_code, SUM(line_value) AS invoiced FROM CORE.INVOICE_LINE "
        "           WHERE invoice_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) GROUP BY dsr_code) i "
        "ON i.dsr_code = t.persona_code WHERE t.role = 'DSR' AND t.target_month = CAST(? AS DATE) ORDER BY t.persona_code",
        [viewer_code, month_start, end, month_start])
    return [{**r, "target_value": float(r["target_value"]), "invoiced": float(r["invoiced"])} for r in rows]


def invoice_source_rows(viewer_code: str, start: str, end: str) -> list:
    """Invoice value per distributor and source: {distributor_code, source, line_value} (feeds the outside-app rule)."""
    rows = fetch(
        "SELECT i.distributor_code, i.source, SUM(i.line_value) AS line_value FROM CORE.INVOICE_LINE i "
        "JOIN APP.V_SCOPE s ON s.persona_code = i.dsr_code AND s.viewer_code = ? "
        "WHERE i.invoice_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) GROUP BY i.distributor_code, i.source "
        "ORDER BY i.distributor_code, i.source", [viewer_code, start, end])
    return [{**r, "line_value": float(r["line_value"])} for r in rows]


def outlet_rows(viewer_code: str) -> list:
    """Outlets of the TSEs in the viewer's scope: {outlet_code, tse_code, outlet_class, monthly_potential}."""
    rows = fetch("SELECT o.outlet_code, o.tse_code, o.outlet_class, o.monthly_potential FROM CORE.OUTLET_MASTER o "
                 "JOIN APP.V_SCOPE s ON s.persona_code = o.tse_code AND s.viewer_code = ? ORDER BY o.outlet_code",
                 [viewer_code])
    return [{**r, "monthly_potential": float(r["monthly_potential"])} for r in rows]


# ---------------------------------------------------------------- counts from person-day rows
def day_counts(person_days: list, sig_settings: dict) -> dict:
    """Absent-or-leave and present-not-market person-days (total and per person) and market days per person."""
    absent, pnm, market, days = {}, {}, {}, {}
    for r in person_days:
        p = r["persona_code"]
        days[p] = days.get(p, 0) + 1
        if r["status"] != "Present":
            absent[p] = absent.get(p, 0) + 1
        elif r["genuine_visits"] < signal_rules.market_day_min(sig_settings, r["role"]):
            pnm[p] = pnm.get(p, 0) + 1
        else:
            market[p] = market.get(p, 0) + 1
    return {"absent": absent, "pnm": pnm, "market": market, "days": days,
            "absent_total": sum(absent.values()), "pnm_total": sum(pnm.values()), "all_days": sum(days.values())}


def no_tse_patch(viewer_code: str, person_days: list, counts: dict) -> dict:
    """Outlets whose TSE had 0 market days in the period: {tses, outlets, potential, a_class, a_potential}."""
    tses = [p["persona_code"] for p in scope_people(viewer_code) if p["role"] == "TSE"]
    zero = sorted(t for t in tses if counts["market"].get(t, 0) == 0) if person_days else []
    outlets = [o for o in outlet_rows(viewer_code) if o["tse_code"] in zero]
    a_class = [o for o in outlets if o["outlet_class"] == "A"]
    return {"tses": zero, "outlets": outlets, "count": len(outlets),
            "potential": sum(o["monthly_potential"] for o in outlets),
            "a_count": len(a_class), "a_potential": sum(o["monthly_potential"] for o in a_class)}


# ---------------------------------------------------------------- figure helpers
def figure(key, value, unit, kind="FACT", caption="", method=None) -> dict:
    """One figure of the sheet's shared shape; an ESTIMATE carries the label and a method note, a FACT neither."""
    if kind == "ESTIMATE" and not method:
        raise ValueError(f"ESTIMATE figure {key} needs a method note")
    return {"key": key, "value": value, "unit": unit, "kind": kind, "label": "ESTIMATE" if kind == "ESTIMATE" else None,
            "method": method if kind == "ESTIMATE" else None, "caption": caption}


def rupees(x: float) -> int:
    """Whole rupees."""
    return int(round(x))


def n(x) -> str:
    """Number with thousands separators for text."""
    return f"{x:,.0f}"


def span(start: str, end: str) -> str:
    """'1-9 Dec' (same month) or '30 Nov-9 Dec'."""
    a, b = parse_date(start), parse_date(end)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}-{b.day} {b.strftime('%b')}" if a != b else f"{a.day} {a.strftime('%b')}"
    return f"{a.day} {a.strftime('%b')}-{b.day} {b.strftime('%b')}"


def by_person_text(per_person: dict) -> str:
    """'TS004 7, TS001 1': people by count (largest first), then code."""
    return ", ".join(f"{p} {c}" for p, c in sorted(per_person.items(), key=lambda kv: (-kv[1], kv[0])))


# ---------------------------------------------------------------- context shared by A and the cards
def context(viewer_code: str, as_of=None) -> dict:
    """Viewer, period, settings and the base rows every figure of this module is computed from."""
    viewer = viewer_row(viewer_code)
    period = period_for(as_of)
    sig = signal_rules.load_settings()
    days = person_day_rows(viewer_code, period["start"], period["q_end"])
    counts = day_counts(days, sig)
    return {"viewer": viewer, "period": period, "sig": sig, "person_days": days, "counts": counts,
            "plans": plan_rows(viewer_code, period["start"], period["q_end"]),
            "patch": no_tse_patch(viewer_code, days, counts)}


def visits_not_made(plans: list) -> dict:
    """Planned minus made: DSR (genuine visits on Present days) and TSE (lines Visited), and the total."""
    out = {}
    for role in FIELD_ROLES:
        rows = [r for r in plans if r["role"] == role]
        out[role] = sum(r["planned"] for r in rows) - sum(r["visited"] for r in rows)
    out["total"] = out["DSR"] + out["TSE"]
    return out


def field_cost_numbers(ctx: dict) -> dict:
    """Present-not-market days, their cost so far and the month-end forecast (rate held)."""
    cost = value_of("FIELD_COST_PER_PERSON_DAY")
    days, per = ctx["counts"]["pnm_total"], ctx["period"]
    forecast = rupees(days / per["completed"] * per["month_days"] * cost) if per["completed"] else None
    return {"days": days, "cost": cost, "so_far": rupees(days * cost), "forecast": forecast}


# ---------------------------------------------------------------- A. impact figures
def impact_figures(viewer_code: str, as_of=None) -> list:
    """The six impact figures of block A, in order, each with parts and the period."""
    ctx = context(viewer_code, as_of)
    per, c, patch = ctx["period"], ctx["counts"], ctx["patch"]
    text = span(per["start"], per["end"]) if per["end"] else "no completed working day yet"
    cost = field_cost_numbers(ctx)
    lost = visits_not_made(ctx["plans"])
    loss, real = value_of("SALES_LOSS_WITHOUT_TSE"), value_of("SALES_REALISATION_RATE")
    pnm = figure("present_not_market_days", c["pnm_total"], "person-days", caption=by_person_text(c["pnm"]))
    rows = [
        {**figure("field_cost_no_market_work", cost["so_far"], "INR", "ESTIMATE", f"Paid days with no market work, {text}",
                  f"{c['pnm_total']} present-not-market person-days x {n(cost['cost'])} per person-day (DEMO value); "
                  "leave days not counted"), "parts": [pnm]},
        {**figure("field_cost_forecast", cost["forecast"], "INR", "ESTIMATE", "Month-end if the rate holds",
                  f"{c['pnm_total']} days / {per['completed']} completed working days x {per['month_days']} working days "
                  f"in {per['month_start'].strftime('%b')} x {n(cost['cost'])} (DEMO value); rate held; "
                  f"{per['month_start'].strftime('%B')} only" if per["completed"]
                  else "No completed working day yet, so there is no pace to hold"), "parts": []},
        {**figure("market_days_lost", c["absent_total"] + c["pnm_total"], "person-days", caption=
                  f"{c['absent_total']} absent or leave + {c['pnm_total']} present, not in market"),
         "parts": [figure("absent_or_leave_days", c["absent_total"], "person-days"),
                   figure("present_not_market_days", c["pnm_total"], "person-days")]},
        {**figure("outlet_visits_not_made", lost["total"], "visits", caption="Planned visits not made"),
         "parts": [figure("dsr_visits_not_made", lost["DSR"], "visits"), figure("tse_visits_not_made", lost["TSE"], "visits")]},
        {**figure("outlets_no_tse_in_market", patch["count"], "outlets", caption="Outlets whose TSE had no market day this month"),
         "parts": [figure("monthly_potential", rupees(patch["potential"]), "INR", caption="Potential per month of those outlets")]},
        {**figure("secondary_sales_at_risk", rupees(patch["potential"] * real * loss), "INR", "ESTIMATE",
                  "A risk, not a loss: billing in these patches has not fallen so far",
                  f"{n(patch['potential'])} potential x {real:g} realisation x {loss:.2f} share lost without a TSE "
                  "(DEMO values); per month"), "parts": []},
    ]
    for r in rows:
        r["period_start"], r["period_end"] = per["start"], per["end"]
    return rows


# ---------------------------------------------------------------- E. method and assumptions
SETTING_ORDER = ["MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE", "TARGET_NOT_WORKING_PCT", "CLUSTER_NOT_WORKING_MAX",
                 "NOT_WORKING_TREND_PTS", "ADHERENCE_MIN", "TOP_ACTIONS_N", "FIELD_COST_PER_PERSON_DAY",
                 "SALES_REALISATION_RATE", "SALES_LOSS_WITHOUT_TSE", "INTERVENTION_RECOVERY_PCT"]


def _setting_row(name: str, sig: dict) -> dict:
    """One row of block E: name, value, is_demo and a note that says where the value comes from."""
    if name.startswith("MIN_VISITS_MARKET_DAY_"):
        role = name.rsplit("_", 1)[1]
        own = config_value(name, _MISSING) != _MISSING
        value = signal_rules.market_day_min(sig, role)
        origin = "from the table" if own else "fallback: the table's MIN_VISITS_MARKET_DAY"
    else:
        value, src = setting(name)
        origin = "from the table" if src == "table" else "fallback in code (no table row yet)"
    value = int(value) if float(value).is_integer() else value
    demo = name in DEMO_NAMES
    note = f"{DEMO_NOTE}; {origin}" if demo else f"working assumption, not confirmed; {origin}"
    return {"name": name, "value": value, "is_demo": demo, "note": note}


def method_and_assumptions(viewer_code: str) -> dict:
    """Block E: the method in words and the 11 settings with their values and where each one comes from."""
    viewer_row(viewer_code)
    sig = signal_rules.load_settings()
    dsr, tse = (signal_rules.market_day_min(sig, r) for r in FIELD_ROLES)
    rule = (f"{dsr:g} or more genuine visits (same number for DSR and TSE)" if dsr == tse
            else f"{dsr:g} or more genuine visits for a DSR and {tse:g} or more for a TSE")
    text = (f"A person-day is a market day when the person was present and made {rule}. Field people are DSRs and TSEs. "
            "Figures cover completed working days of the month. The month-end forecast is the pace of those days x the "
            "month's working days; it covers this month only. Counts and days are facts. Rupee figures use demo values "
            "and are labelled ESTIMATE.")
    return {"text": text, "settings": [_setting_row(name, sig) for name in SETTING_ORDER]}


# ================================================================ B. the five cards
# All text is a fixed template over the card's own numbers (text_source "template", no model). The numbers a template may
# print are the card's "facts" (card_facts); guard_input(facts, codes) turns them into the input for ai/guard.unknown_pairs.
ASSUMPTIONS = {
    "not_working_share": ["MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE", "TARGET_NOT_WORKING_PCT",
                          "CLUSTER_NOT_WORKING_MAX", "NOT_WORKING_TREND_PTS"],
    "field_cost": ["FIELD_COST_PER_PERSON_DAY", "MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE"],
    "no_tse_outlets": ["MIN_VISITS_MARKET_DAY_TSE", "SALES_REALISATION_RATE", "SALES_LOSS_WITHOUT_TSE"],
    "mjp_adherence": ["ADHERENCE_MIN"],
    "month_end_forecast": ["INTERVENTION_RECOVERY_PCT"],
}
OFFICE_REASON = "Office / review work"      # JOURNEY_PLAN.miss_reason text for a plan line spent on office work


def ratio(a, b):
    """a / b, or None on a zero denominator or a missing numerator."""
    return a / b if b and a is not None else None


def r4(x):
    """Round a ratio to 4 decimals (None stays None)."""
    return None if x is None else round(x, 4)


def pct(x) -> str:
    """0.2262 -> '22.6%'."""
    return "n/a" if x is None else f"{x * 100:.1f}%"


def pct_whole(x: float) -> str:
    """0.15 -> '15%' (a setting)."""
    return f"{x * 100:g}%"


def est(x) -> str:
    """The one helper that prints a DEMO rupee figure in text: 'ESTIMATE 25,000'."""
    return f"ESTIMATE {n(x)}"


def dm(day) -> str:
    """'9 Dec' from a date or ISO text."""
    d = parse_date(day)
    return f"{d.day} {d.strftime('%b')}"


def words_span(start: str, end: str) -> str:
    """'1 Dec to 9 Dec' (written so that every day number sits next to its month for the number guard)."""
    return f"{dm(start)} to {dm(end)}"


def row(name, value, unit, kind="FACT") -> dict:
    """One Detail row."""
    return {"name": name, "value": value, "unit": unit, "kind": kind}


def join_and(items: list) -> str:
    """'a, b and c'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def add_working_days(as_of, days: int) -> str:
    """as_of plus `days` working days (CALENDAR); when the calendar ends first, the last working day it has."""
    rows = fetch("SELECT cal_date FROM CORE.CALENDAR WHERE is_working_day = TRUE AND cal_date > CAST(? AS DATE) "
                 "ORDER BY cal_date LIMIT ?", [parse_date(as_of).isoformat(), int(days)])
    return rows[-1]["cal_date"] if rows else parse_date(as_of).isoformat()


def due_date(as_of) -> str:
    """as_of plus TOP_ACTIONS_DUE_DAYS working days (a fallback setting, working assumption)."""
    return add_working_days(as_of, int(value_of("TOP_ACTIONS_DUE_DAYS")))


STATUSES = ("green", "amber", "red", None)


def make_card(card_id, headline, value, unit, kind, method, parts, detail, texts, per, change_pts=None, status=None) -> dict:
    """Assemble one card in the key order of block B (status last: green, amber, red or None); an ESTIMATE card carries label and method."""
    if status not in STATUSES:
        raise ValueError(f"card {card_id}: status {status!r} is not green, amber, red or None")
    why, so_what, now_what = texts
    if kind == "ESTIMATE" and not method:
        raise ValueError(f"ESTIMATE card {card_id} needs a method note")
    return {"id": card_id, "headline": headline, "headline_value": value, "headline_unit": unit, "change_pts": change_pts,
            "kind": kind, "label": "ESTIMATE" if kind == "ESTIMATE" else None,
            "method": method if kind == "ESTIMATE" else None, "parts": parts, "detail": detail, "why": why,
            "so_what": so_what, "now_what": now_what, "text_source": "template", "assumptions": ASSUMPTIONS[card_id],
            "period_start": per["start"], "period_end": per["end"], "status": status}


def no_data_texts(per: dict) -> tuple:
    """Texts when the month has no completed working day yet."""
    month = per["month_start"].strftime("%B")
    return (f"No working day has been completed yet in {month}, so there is nothing to report.",
            "Figures start after the first completed working day.", "Check again after the first completed working day.")


# ---------------------------------------------------------------- extra queries for the cards
def streak_signal(viewer_code: str, ctx: dict):
    """The longest run of Present days under the market-day minimum (history up to the period end), or None."""
    rows = person_day_rows(viewer_code, "1900-01-01", ctx["period"]["q_end"])
    sigs = signal_rules.no_market_day_streak(rows, ctx["sig"])
    return min(sigs, key=lambda s: (-s["numbers"]["streak_days"], s["subject_code"])) if sigs else None


def office_lines(person: str, start: str, end: str) -> int:
    """Plan lines of one person with miss_reason 'Office / review work' from start to end (both days included)."""
    got = fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = ? AND miss_reason = ? "
                    "AND plan_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)", [person, OFFICE_REASON, start, end])
    return int(got["n"])


def previous_month_counts(viewer_code: str, ctx: dict):
    """Counts of the whole previous month from the same person-day rows, or None when it has no days."""
    last = ctx["period"]["month_start"] - timedelta(days=1)
    first = last.replace(day=1)
    days = fetch("SELECT cal_date FROM CORE.CALENDAR WHERE month_start = ? AND is_working_day = TRUE ORDER BY cal_date",
                 [first.isoformat()])
    if not days:
        return None
    rows = person_day_rows(viewer_code, first.isoformat(), days[-1]["cal_date"])
    return day_counts(rows, ctx["sig"]) if rows else None


def previous_month_name(per: dict) -> str:
    """'Nov' for a December period."""
    return (per["month_start"] - timedelta(days=1)).strftime("%b")


def patch_invoicing(viewer_code: str, start: str, end: str, tses: list) -> tuple:
    """(value invoiced, outlets billed) for the outlets of the given TSEs, start to end."""
    rows = fetch("SELECT o.outlet_code, o.tse_code, SUM(i.line_value) AS v FROM CORE.INVOICE_LINE i "
                 "JOIN CORE.OUTLET_MASTER o ON o.outlet_code = i.outlet_code "
                 "JOIN APP.V_SCOPE s ON s.persona_code = o.tse_code AND s.viewer_code = ? "
                 "WHERE i.invoice_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) GROUP BY o.outlet_code, o.tse_code",
                 [viewer_code, start, end])
    mine = [r for r in rows if r["tse_code"] in tses]
    return sum(float(r["v"]) for r in mine), len(mine)


def outlets_reached(viewer_code: str, outlets: list, start: str, end: str) -> int:
    """Distinct outlets of the list that a TSE visited genuinely from start to end (end may be the open day)."""
    codes = {o["outlet_code"] for o in outlets}
    rows = fetch("SELECT DISTINCT v.outlet_code FROM CORE.VISIT_LOG v JOIN CORE.OUTLET_MASTER o ON o.outlet_code = v.outlet_code "
                 "JOIN APP.V_SCOPE s ON s.persona_code = o.tse_code AND s.viewer_code = ? "
                 "WHERE v.role = 'TSE' AND v.is_genuine = TRUE AND v.visit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
                 [viewer_code, start, end])
    return len({r["outlet_code"] for r in rows} & codes)


def not_working_by(person_days: list, sig: dict, key_of) -> dict:
    """{group: [not-working person-days, person-days]}: Absent or Leave, or Present under the role's market-day minimum."""
    out = {}
    for r in person_days:
        bad = r["status"] != "Present" or r["genuine_visits"] < signal_rules.market_day_min(sig, r["role"])
        g = out.setdefault(key_of(r), [0, 0])
        g[0] += 1 if bad else 0
        g[1] += 1
    return out


def top_of(per_person: dict):
    """(person, count) with the largest count, ties by code; None when empty."""
    return min(per_person.items(), key=lambda kv: (-kv[1], kv[0])) if per_person else None


# ---------------------------------------------------------------- card 1: share of people not working
def card_not_working(viewer_code: str, ctx: dict, people: dict) -> tuple:
    """Card 1 and its facts."""
    per, c, sig = ctx["period"], ctx["counts"], ctx["sig"]
    mon = per["month_start"].strftime("%b")
    lost = c["absent_total"] + c["pnm_total"]
    share = ratio(lost, c["all_days"])
    prev = previous_month_counts(viewer_code, ctx)
    prev_share = ratio(prev["absent_total"] + prev["pnm_total"], prev["all_days"]) if prev else None
    change = round((share - prev_share) * 100, 1) if share is not None and prev_share is not None else None
    groups = not_working_by(ctx["person_days"], sig, lambda r: people[r["persona_code"]]["cluster_code"])
    clusters = sorted(((cl, ratio(a, b)) for cl, (a, b) in groups.items()), key=lambda kv: (-kv[1], kv[0]))   # unrounded
    absent_sigs = signal_rules.absent_days(ctx["person_days"], sig)
    top_abs = min(absent_sigs, key=lambda s: (-s["numbers"]["absent_days"], s["subject_code"])) if absent_sigs else None
    top_pnm = top_of(c["pnm"])
    target, cl_max, trend = (value_of(k) for k in ("TARGET_NOT_WORKING_PCT", "CLUSTER_NOT_WORKING_MAX", "NOT_WORKING_TREND_PTS"))
    facts = {"share": share, "prev_share": prev_share, "change": change,        # unrounded: texts print them as percentages
             "change_abs": abs(change) if change is not None else None, "clusters": dict(clusters),
             "absent": c["absent_total"], "pnm": c["pnm_total"], "lost": lost,
             "top_pnm_days": top_pnm[1] if top_pnm else 0,
             "top_absent_days": top_abs["numbers"]["absent_days"] if top_abs else 0,
             "target": target, "cluster_max": cl_max, "trend_pts": trend}
    detail = [row(f"Not working, {mon}", r4(share), "share")]
    if prev_share is not None:
        detail.append(row(f"Not working, {previous_month_name(per)}", r4(prev_share), "share"))
    detail += [row(f"Not working, {cl}, {mon}", r4(v), "share") for cl, v in clusters]
    detail += [row("Absent or leave", c["absent_total"], "person-days"), row("Present, not in market", c["pnm_total"], "person-days")]
    if top_pnm:
        detail.append(row(f"Present, not in market: {top_pnm[0]}", top_pnm[1], "person-days"))
    if top_abs:
        detail.append(row(f"Absent: {top_abs['subject_code']}", top_abs["numbers"]["absent_days"], "person-days"))
    parts = [figure("absent_or_leave_days", c["absent_total"], "person-days"),
             figure("present_not_market_days", c["pnm_total"], "person-days"), figure("market_days_lost", lost, "person-days")]
    done = bool(per["completed"])
    texts = not_working_texts(facts, mon, per, clusters, top_pnm, top_abs, people) if done else no_data_texts(per)
    status = not_working_status(not_working_breaches(facts, clusters)) if done else None
    return make_card("not_working_share", "Share of people not working", r4(share), "share", "FACT", None, parts,
                     detail[:8], texts, per, change, status), facts


def not_working_breaches(f: dict, clusters: list) -> dict:
    """The three comparisons of card 1, made once on the unrounded facts; the text and the status both read this."""
    return {"target": f["share"] > f["target"],
            "clusters": [cl for cl, v in clusters if v > f["cluster_max"]],
            "trend": f["change"] is not None and f["change"] > f["trend_pts"]}


def not_working_status(b: dict) -> str:
    """red: share above target; amber: a cluster or the rise above its limit; green: none."""
    return "red" if b["target"] else "amber" if (b["clusters"] or b["trend"]) else "green"


def not_working_texts(f, mon, per, clusters, top_pnm, top_abs, people) -> tuple:
    """why / so_what / now_what of card 1."""
    why = f"{pct(f['share'])} of person-days in {mon} ({words_span(per['start'], per['end'])}) were not working"
    if f["change"] is not None:
        prev_mon = previous_month_name(per)
        way = "up" if f["change"] > 0 else "down" if f["change"] < 0 else "level"
        why += (f", {way} {f['change_abs']} points on {prev_mon} ({pct(f['prev_share'])})" if way != "level"
                else f", level with {prev_mon} ({pct(f['prev_share'])})")
    why += ". " + join_and([f"{cl} is at {pct(v)}" if i == 0 else f"{cl} at {pct(v)}" for i, (cl, v) in enumerate(clusters)]) + "."
    why += f" {f['absent']} person-days were absent or leave and {f['pnm']} were present but not in the market."
    b = not_working_breaches(f, clusters)
    clauses = [f"The share is {'above' if b['target'] else 'within'} the {pct_whole(f['target'])} target"]
    clauses += [f"{cl} is above the {pct_whole(f['cluster_max'])} cluster limit" for cl in b["clusters"]]
    if b["trend"]:
        clauses.append(f"the rise of {f['change_abs']} points is above the {f['trend_pts']:g}-point limit")
    so_what = f"{f['lost']} market days were lost. " + "; ".join(clauses) + "."
    steps, who = [], []
    if top_pnm:
        steps.append(f"{top_pnm[0]} ({top_pnm[1]} of the {f['pnm']} present-not-market days)")
        who.append(top_pnm[0])
    if top_abs:
        steps.append(f"{top_abs['subject_code']} ({f['top_absent_days']} absent days)")
        who.append(top_abs["subject_code"])
    if not steps:
        return why, so_what, "No person stands out; no follow-up is suggested for this card."
    owners = join_and(list(dict.fromkeys(people[p]["reports_to"] for p in who)))
    return why, so_what, f"Start with {join_and(steps)}: {owners} to follow up."


# ---------------------------------------------------------------- card 2: field cost with no market work
def card_field_cost(viewer_code: str, ctx: dict, people: dict) -> tuple:
    """Card 2 and its facts."""
    per, c = ctx["period"], ctx["counts"]
    cost = field_cost_numbers(ctx)
    top = top_of(c["pnm"])
    streak = streak_signal(viewer_code, ctx)
    s_person = streak["subject_code"] if streak else None
    since = text_value_of("OFFICE_WORK_SINCE")
    lines = office_lines(s_person, since, per["q_end"]) if streak else 0
    facts = {"pnm": c["pnm_total"], "top_days": top[1] if top else 0,
             "streak_days": streak["numbers"]["streak_days"] if streak else 0, "office_lines": lines,
             "cost_per_day": cost["cost"], "so_far": cost["so_far"], "forecast": cost["forecast"]}
    method = f"{c['pnm_total']} person-days x {n(cost['cost'])} (DEMO value)"
    parts = [figure("present_not_market_days", c["pnm_total"], "person-days", caption=by_person_text(c["pnm"])),
             figure("field_cost_forecast", cost["forecast"], "INR", "ESTIMATE", "Month-end if the rate holds",
                    f"{c['pnm_total']} days / {per['completed']} completed working days x {per['month_days']} working days x "
                    f"{n(cost['cost'])} (DEMO value); rate held" if per["completed"] else "No completed working day yet")]
    detail = [row("Present, not in market", c["pnm_total"], "person-days")]
    if top:
        detail.append(row(f"of which {top[0]}", top[1], "person-days"))
    if streak:
        detail.append(row(f"{s_person} working days without a market day", facts["streak_days"], "days"))
        if lines:
            detail.append(row(f"{s_person} plan lines '{OFFICE_REASON}' since {dm(since)}, to {dm(per['q_end'])}", lines, "lines"))
    detail += [row("Cost per person-day (DEMO value)", cost["cost"], "INR", "ESTIMATE"),
               row("Field cost so far", cost["so_far"], "INR", "ESTIMATE"),
               row(f"Field cost by end of {per['month_start'].strftime('%B')}, rate held", cost["forecast"], "INR", "ESTIMATE")]
    if not per["completed"]:
        texts = no_data_texts(per)
    else:
        who = s_person or (top[0] if top else None)
        why = (f"{c['pnm_total']} person-days were paid but not in the market"
               + (f", {top[1]} of them {top[0]}'s" if top else "") + ".")
        if streak:
            why += f" {s_person} has had no market day for {facts['streak_days']} working days"
            why += (f"; the plan shows '{OFFICE_REASON}' on {lines} lines since {dm(since)}, to {dm(per['q_end'])}." if lines else ".")
        so_what = (f"{est(cost['so_far'])} so far this month at the demo cost of {n(cost['cost'])} per person-day, and "
                   f"{est(cost['forecast'])} by the end of {per['month_start'].strftime('%B')} if the rate holds.")
        due = due_date(per["as_of"])
        now_what = (f"{people[who]['reports_to']} to review with {who} why the days are office work and report by {dm(due)}."
                    if who else "No person-day was spent outside the market; no follow-up is suggested.")
        texts = (why, so_what, now_what)
    return make_card("field_cost", "Field cost with no market work", cost["so_far"], "INR", "ESTIMATE", method, parts,
                     detail, texts, per), facts


# ---------------------------------------------------------------- card 3: outlets with no TSE in market
def card_no_tse(viewer_code: str, ctx: dict, people: dict) -> tuple:
    """Card 3 and its facts."""
    per, patch = ctx["period"], ctx["patch"]
    real, loss = value_of("SALES_REALISATION_RATE"), value_of("SALES_LOSS_WITHOUT_TSE")
    risk = rupees(patch["potential"] * real * loss)
    open_day = per["as_of"].isoformat()
    reached = outlets_reached(viewer_code, patch["outlets"], per["start"], open_day) if patch["count"] else 0
    tses = patch["tses"]
    invoiced, billed = patch_invoicing(viewer_code, per["start"], per["q_end"], tses) if patch["count"] else (0.0, 0)
    facts = {"outlets": patch["count"], "potential": rupees(patch["potential"]), "a_class": patch["a_count"],
             "a_potential": rupees(patch["a_potential"]), "reached": reached, "at_risk": risk, "invoiced": rupees(invoiced),
             "billed": billed, "market_days": 0, "completed": per["completed"]}
    parts = [figure("monthly_potential", rupees(patch["potential"]), "INR", caption="Potential per month of those outlets"),
             figure("a_class_outlets", patch["a_count"], "outlets", caption=f"A-class potential {n(patch['a_potential'])} a month"),
             figure("outlets_reached", reached, "outlets", caption=f"Reached by a TSE visit, {span(per['start'], open_day)}"),
             figure("secondary_sales_at_risk", risk, "INR", "ESTIMATE", "A risk, not a loss",
                    f"{n(patch['potential'])} potential x {real:g} realisation x {loss:.2f} share lost without a TSE "
                    "(DEMO values); per month")]
    win = span(per["start"], per["q_end"]) if per["end"] else "no completed day"
    detail = [row("Outlets with no TSE in market", patch["count"], "outlets"),
              row("Monthly potential of those outlets", rupees(patch["potential"]), "INR"),
              row("A-class outlets", patch["a_count"], "outlets"),
              row(f"Outlets reached by a TSE visit, {span(per['start'], open_day)}", reached, "outlets")]
    if tses:
        detail.append(row(f"{', '.join(tses)} market days, {win}", f"0 of {per['completed']}", "days"))
    detail += [row(f"Invoiced in the patch, {win}", rupees(invoiced), "INR"),
               row(f"Outlets billed in the patch, {win}", billed, "outlets"),
               row("Secondary sales at risk", risk, "INR", "ESTIMATE")]
    if not patch["count"]:                                  # no TSE-less patch: no figures, one detail row (CONTRACT 3.12, card 3)
        parts, detail = [], detail[:1]
    status = None if not per["completed"] else "green" if not patch["count"] else "amber"    # the text's own 0 / above 0 branch
    if not per["completed"]:
        texts = no_data_texts(per)
    elif not patch["count"]:
        texts = ("Every TSE in scope had at least one market day in the period, so no outlet is without cover.",
                 "No sales are at risk from missing TSE cover.", "No action is needed for this card.")
    else:
        owners = join_and(list(dict.fromkeys(people[t]["reports_to"] for t in tses)))
        why = (f"The {patch['count']} outlets belong to {join_and(tses)}, who had 0 market days of {per['completed']}. "
               f"A TSE visit reached {reached} of the {patch['count']} from {words_span(per['start'], open_day)} "
               f"(includes the open day); {patch['a_count']} are A-class.")
        so_what = (f"Their potential is {n(patch['potential'])} a month. Sales at risk: {est(risk)}. This is a risk, not a loss: "
                   f"the patch invoiced {n(invoiced)} from {words_span(per['start'], per['q_end'])}, and no loss has been measured.")
        now_what = (f"Cover the {patch['a_count']} A-class outlets first: {owners}, or a neighbouring TSE through the ASM, "
                    f"by {dm(due_date(per['as_of']))}.")
        texts = (why, so_what, now_what)
    return make_card("no_tse_outlets", "Outlets with no TSE in market", patch["count"], "outlets", "FACT", None, parts,
                     detail, texts, per, status=status), facts


# ---------------------------------------------------------------- card 4: MJP adherence
def card_adherence(viewer_code: str, ctx: dict, people: dict) -> tuple:
    """Card 4 and its facts."""
    per, sig, plans = ctx["period"], ctx["sig"], ctx["plans"]
    dsr = [r for r in plans if r["role"] == "DSR"]
    tse = [r for r in plans if r["role"] == "TSE"]
    d_pl, d_vis = sum(r["planned"] for r in dsr), sum(r["visited"] for r in dsr)
    t_pl, t_vis = sum(r["planned"] for r in tse), sum(r["visited"] for r in tse)
    t_gen, t_no_plan = sum(r["genuine"] for r in tse), sum(r["genuine_no_plan"] for r in tse)
    lost = visits_not_made(plans)
    head, d_adh, t_adh = ratio(d_vis + t_vis, d_pl + t_pl), ratio(d_vis, d_pl), ratio(t_vis, t_pl)
    floor = sorted(signal_rules.adherence_floor(plans, sig, (per["start"], per["q_end"])),
                   key=lambda s: (-(s["breach_ratio"] or float("inf")), s["subject_code"]))
    low, worst = sig["ADHERENCE_MIN"], (floor[0] if floor else None)
    facts = {"made": d_vis + t_vis, "planned": d_pl + t_pl, "head": head, "dsr": d_adh, "tse": t_adh,
             "tse_in_plan": t_gen - t_no_plan, "tse_not_in_plan": t_no_plan, "tse_genuine": t_gen, "not_made": lost["total"],
             "dsr_not_made": lost["DSR"], "tse_not_made": lost["TSE"], "min": low}
    parts = [figure("dsr_adherence", r4(d_adh), "share"), figure("tse_adherence", r4(t_adh), "share"),
             figure("tse_visits_in_plan", t_gen - t_no_plan, "visits"), figure("tse_visits_not_in_plan", t_no_plan, "visits"),
             figure("tse_genuine_visits", t_gen, "visits"), figure("outlet_visits_not_made", lost["total"], "visits")]
    detail = [row("DSR adherence", r4(d_adh), "share"), row("TSE adherence", r4(t_adh), "share"),
              row("TSE visits in plan", t_gen - t_no_plan, "visits"), row("TSE visits not in plan", t_no_plan, "visits"),
              row(f"Genuine TSE visits, {span(per['start'], per['q_end'])}", t_gen, "visits"),
              row("Visits not made", lost["total"], "visits"), row("Visits not made: DSR", lost["DSR"], "visits"),
              row("Visits not made: TSE", lost["TSE"], "visits")]
    status = None
    if not per["completed"]:
        texts = no_data_texts(per)
    else:
        why = (f"{n(d_vis + t_vis)} of {n(d_pl + t_pl)} planned visits were made in plan ({pct(head)}): DSR {pct(d_adh)}, "
               f"TSE {pct(t_adh)}.")
        if worst:
            p, nums = worst["subject_code"], worst["numbers"]
            low_share = nums["visited"] / nums["planned"]                      # the signal's own value is rounded to 4 places
            facts["lowest"] = {"visited": nums["visited"], "planned": nums["planned"], "adherence": low_share}
            why += f" {p} made {nums['visited']} of {nums['planned']} ({pct(low_share)})"
            others = [r for r in tse if r["persona_code"] != p and r["planned"]] if people[p]["role"] == "TSE" else []
            if others:
                facts["others"] = {r["persona_code"]: r["visited"] / r["planned"] for r in others}
                why += f"; the other TSE{'s' if len(others) > 1 else ''} {join_and([pct(r['visited'] / r['planned']) for r in others])}"
            why += "."
        why += f" Of {t_gen} genuine TSE visits, {t_gen - t_no_plan} were in plan and {t_no_plan} were not in plan."
        weak = [f"{role} adherence is {pct(v)}" for role, v in (("DSR", d_adh), ("TSE", t_adh)) if v is not None and v < low]
        status = "green" if not weak else "amber" if len(weak) == 1 else "red"          # per role against ADHERENCE_MIN
        so_what = (f"{lost['total']} planned visits were not made (DSR {lost['DSR']}, TSE {lost['TSE']}). "
                   + (f"{join_and(weak)}, under the {pct_whole(low)} minimum." if weak
                      else f"DSR and TSE adherence are at or above the {pct_whole(low)} minimum."))
        now_what = f"The {t_no_plan} visits not in plan are shown as a count only."
        if worst:
            p = worst["subject_code"]
            since = text_value_of("OFFICE_WORK_SINCE")
            k = office_lines(p, since, per["q_end"])
            facts["office_lines"] = k
            fix = (f"Fix {p}'s plan: {k} plan lines since {dm(since)}, to {dm(per['q_end'])}, are office work."
                   if k else f"Review {p}'s plan with {people[p]['reports_to']}.")
            now_what = f"{fix} {now_what}"
        texts = (why, so_what, now_what)
    return make_card("mjp_adherence", "MJP adherence: in plan and not in plan", r4(head), "share", "FACT", None, parts,
                     detail, texts, per, status=status), facts


# ---------------------------------------------------------------- card 5: month-end forecast
def month_end_pace(rows: list, done: int, month_days: int) -> tuple:
    """(invoiced, target, run) from dsr_sales_rows: invoiced so far, the month target in whole rupees, and the month-end run rate
    (invoiced / completed working days x working days in the month; None before the first completed day). Card 5 and the KPI strips use it."""
    invoiced = sum(r["invoiced"] for r in rows)
    target = rupees(sum(r["target_value"] for r in rows))
    return invoiced, target, (rupees(invoiced / done * month_days) if done else None)


def card_forecast(viewer_code: str, ctx: dict, people: dict) -> tuple:
    """Card 5 and its facts."""
    per, c, patch = ctx["period"], ctx["counts"], ctx["patch"]
    recovery = value_of("INTERVENTION_RECOVERY_PCT")
    sales = dsr_sales_rows(viewer_code, per["start"], per["q_end"])
    done, month = per["completed"], per["month_days"]
    invoiced, target, run = month_end_pace(sales, done, month)
    open_in = per["as_of"] in per["working_dates"] and done > 0
    with_open = sum(r["invoiced"] for r in dsr_sales_rows(viewer_code, per["start"], per["as_of"].isoformat()))
    base_open = rupees(with_open / (done + 1) * month) if open_in else None
    tses = patch["tses"]
    lost_days = sum(c["days"].get(t, 0) - c["market"].get(t, 0) for t in tses)
    patch_billed = patch_invoicing(viewer_code, per["start"], per["q_end"], tses)[0] if tses else 0.0
    daily = ratio(patch_billed, done)
    inter = rupees(run + lost_days * daily * recovery) if run is not None and daily is not None else run
    attain, attain_open = ratio(run, target), ratio(base_open, target)               # unrounded for the texts
    gap = None if run is None else target - run
    facts = {"invoiced": rupees(invoiced), "completed": done, "month_days": month, "run_rate": run, "base_open": base_open,
             "target": target, "attain": attain, "attain_open": attain_open, "gap": None if gap is None else abs(rupees(gap)),
             "intervention": inter, "recovery": recovery, "lost_days": lost_days}
    mon = per["month_start"].strftime("%B")
    method = (f"{n(invoiced)} invoiced / {done} completed working days x {month} working days in "
              f"{per['month_start'].strftime('%b')}; {mon} only") if done else "No completed working day yet"
    parts = [figure("baseline_with_open_day", base_open, "INR", "ESTIMATE", "Counting the open day",
                    f"{n(with_open)} invoiced to the open day / {done + 1} working days x {month}" if open_in
                    else "The reporting day is not a working day, or no day is completed"),
             figure("target", target, "INR"), figure("attainment", r4(attain), "share", "ESTIMATE", "Baseline / target", method),
             figure("intervention", inter, "INR", "ESTIMATE", "Could reach about",
                    f"baseline + {lost_days} lost days x {n(daily or 0)} a day in the patch x {recovery:g} recovery (DEMO value)")]
    detail = [row(f"Baseline month-end billing ({done} completed days)", run, "INR", "ESTIMATE"),
              row("Baseline counting the open day", base_open, "INR", "ESTIMATE"), row("Target", target, "INR"),
              row("Attainment of target", r4(attain), "share", "ESTIMATE"),
              row("Above target by" if gap is not None and gap < 0 else "Gap to target",
                  None if gap is None else abs(rupees(gap)), "INR", "ESTIMATE"),
              row("Intervention: could reach about", inter, "INR", "ESTIMATE"),
              row(f"Invoiced, {span(per['start'], per['q_end'])}" if done else "Invoiced", rupees(invoiced), "INR"),
              row("Completed working days", done, "days")]
    status = None
    if not done:
        texts = no_data_texts(per)
    else:
        status = "green" if gap < 0 else "amber"                                        # the text's own "above the target" test
        why = (f"At the pace of the {done} completed working days, {mon} billing would reach about {est(run)} against a target "
               f"of {n(target)} ({pct(attain)}).")
        if base_open is not None:
            why += f" Counting the open day it would be about {est(base_open)} ({pct(attain_open)})."
        so_what = (f"The baseline is above the target by about {est(-gap)}. " if gap < 0
                   else f"The gap to target is about {est(gap)}. ") + f"The month may not behave like its first {done} days."
        if lost_days and daily:
            now_what = (f"If {pct_whole(recovery)} of the billing of the {lost_days} days lost in {join_and(tses)}'s patch is "
                        f"recovered, the month could reach about {est(inter)}.")
        elif gap < 0:
            now_what = (f"No TSE patch lost days, so nothing is added to the baseline of about {est(run)}, which is above "
                        "the target. No step is needed for this card.")
        else:
            now_what = (f"No TSE patch lost days, so nothing is added to the baseline of about {est(run)}. The next step is to "
                        f"close the gap to target of about {est(gap)} with billing in the days that remain.")
        texts = (why, so_what, now_what)
    return make_card("month_end_forecast", "Month-end forecast: baseline, target, intervention", run, "INR", "ESTIMATE", method,
                     parts, detail, texts, per, status=status), facts


# ---------------------------------------------------------------- the entry points
def build_cards(viewer_code: str, as_of=None) -> list:
    """[(card, facts)] for the five cards, in the order of block B."""
    ctx = context(viewer_code, as_of)
    people = {p["persona_code"]: p for p in scope_people(viewer_code)}
    return [card_not_working(viewer_code, ctx, people), card_field_cost(viewer_code, ctx, people),
            card_no_tse(viewer_code, ctx, people), card_adherence(viewer_code, ctx, people),
            card_forecast(viewer_code, ctx, people)]


def cards(viewer_code: str, as_of=None) -> list:
    """The five cards of block B for the viewer's scope, in order."""
    return [card for card, _facts in build_cards(viewer_code, as_of)]


def card_facts(viewer_code: str, as_of=None) -> dict:
    """{card id: facts}: the numbers each card's templates may print."""
    return {card["id"]: facts for card, facts in build_cards(viewer_code, as_of)}


def guard_input(facts: dict, codes: list) -> dict:
    """Input for ai/guard.unknown_pairs: the facts, each share (a ratio under 3) also as a percentage, and the people codes the text may name."""
    from ai.guard import numbers_in
    pcts = {f"pct_{i}": round(v * 100, 1) for i, v in enumerate(numbers_in(facts)) if 0 < v < 3}
    return {"team": {**facts, "as_percent": pcts}, "reports": {c: {} for c in codes}}
