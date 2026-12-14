"""Executive screen for Head of GT and Cluster Heads (docs/executive_signatures.md, blocks A and E; cards follow in block B).

Every figure is computed from person-day, plan-line and invoice rows read through V_SCOPE of the viewer, never from the
leader roll-up rows. Text comes from fixed templates (no model). No Streamlit here. All meanings are working
assumptions, not confirmed by the manager (docs/working_assumptions.md).
"""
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
}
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
    if not done:
        raise BadInput(f"No completed working day before {day.isoformat()} in its month yet")
    return {"as_of": day, "month_start": first, "start": first.isoformat(), "end": done[-1].isoformat(),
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
    zero = sorted(t for t in tses if counts["market"].get(t, 0) == 0)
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
    days = person_day_rows(viewer_code, period["start"], period["end"])
    counts = day_counts(days, sig)
    return {"viewer": viewer, "period": period, "sig": sig, "person_days": days, "counts": counts,
            "plans": plan_rows(viewer_code, period["start"], period["end"]),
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
    return {"days": days, "cost": cost, "so_far": rupees(days * cost),
            "forecast": rupees(days / per["completed"] * per["month_days"] * cost)}


# ---------------------------------------------------------------- A. impact figures
def impact_figures(viewer_code: str, as_of=None) -> list:
    """The six impact figures of block A, in order, each with parts and the period."""
    ctx = context(viewer_code, as_of)
    per, c, patch = ctx["period"], ctx["counts"], ctx["patch"]
    text, cost = span(per["start"], per["end"]), field_cost_numbers(ctx)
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
                  f"{per['month_start'].strftime('%B')} only"), "parts": []},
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
