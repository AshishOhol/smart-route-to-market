"""Fixed assistant functions (CONTRACT 3.14 A). No Streamlit, no model, no new SQL: each reads existing engine functions.

Shared return keys: function, title, window, facts, rows, unavailable. Shares are fractions, rupees whole numbers.
Errors: NotFound (unknown viewer or entity), NotAllowed (entity outside the viewer's V_SCOPE), BadInput (as_of not the demo date).
"""
import re

from engine import clock, kpi, role_kpis
from engine import executive as ex
from engine._util import fetch_one, parse_date
from engine.errors import BadInput, NotFound

ROW_KEYS = ("persona_code", "persona_name", "role", "invoiced_value", "ordered_value", "target_value", "achievement_pct", "bills")
MONTH_ONLY = "I can show this month only, not a comparison with the previous month."


def _check_as_of(as_of) -> None:
    """None or the demo date passes; anything else is BadInput (the KPI views read the demo clock)."""
    if as_of is None:
        return
    try:
        day = parse_date(as_of).isoformat()
    except (ValueError, TypeError) as err:
        raise BadInput("as_of must look like 'YYYY-MM-DD'") from err
    if day != clock.today():
        raise BadInput(f"as_of can only be the demo date, {clock.today()}")


def _whole(value):
    """A rupee amount as a whole number (None stays None)."""
    return None if value is None else int(round(float(value)))


def _fraction(value):
    """A share as a fraction rounded to 4 places (0.5714), which also removes float-sum noise of the view."""
    return None if value is None else round(float(value), 4)


def _row(r: dict) -> dict:
    """One table row with the contract's keys and number types."""
    out = {k: r[k] for k in ("persona_code", "persona_name", "role")}
    out.update(invoiced_value=_whole(r["invoiced_value"]), ordered_value=_whole(r["ordered_value"]),
               target_value=_whole(r["target_value"]), achievement_pct=_fraction(r["achievement_pct"]),
               bills=None if r["bills"] is None else int(r["bills"]))
    return out


def sales_performance(viewer_code: str, entity=None, as_of=None) -> dict:
    """This month's sales of `entity` (default the viewer) and of the people directly below, from kpi.sales_by_person."""
    _check_as_of(as_of)
    person = kpi._person(viewer_code, entity)            # NotFound / NotAllowed, the same checks as every kpi function
    everyone = kpi.sales_by_person(viewer_code, "all")
    own = next((r for r in everyone if r["persona_code"] == person), None)
    below = [r for r in everyone if r["reports_to"] == person and r["persona_code"] != person]
    rows = [_row(r) for r in (below or ([own] if own else []))]       # a DSR has nobody below: the table is their own row
    facts = {"invoiced_value": None, "ordered_value": None, "target_value": None, "achievement_pct": None,
             "bills": None, "billed_outlets": None}
    if own:
        facts.update(invoiced_value=_whole(own["invoiced_value"]), ordered_value=_whole(own["ordered_value"]),
                     target_value=_whole(own["target_value"]), achievement_pct=_fraction(own["achievement_pct"]),
                     bills=int(own["bills"]), billed_outlets=int(own["billed_outlets"]))
    window = role_kpis.to_today(ex.period_for())
    name = own["persona_name"] if own else person
    return {"function": "sales_performance", "title": f"Sales this month: {name}", "window": window,
            "facts": facts, "rows": rows, "unavailable": [MONTH_ONLY]}


def _score_row(r: dict, sales: dict) -> dict:
    """One direct report: score card from kpi_by_report plus this month's sales from sales_by_person."""
    s = sales.get(r["persona_code"]) or {}
    return {"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
            "invoiced_value": _whole(s.get("invoiced_value")), "target_value": _whole(s.get("target_value")),
            "achievement_pct": _fraction(s.get("achievement_pct")), "score_pct": _fraction(r["score_pct"])}


def cluster_performance(viewer_code: str, entity=None, as_of=None) -> dict:
    """Sales and score of `entity` (default the viewer) and of each direct report, from kpi.kpi_by_report and kpi.sales_by_person."""
    _check_as_of(as_of)
    person = kpi._person(viewer_code, entity)
    reports = kpi.kpi_by_report(viewer_code, person)
    if person == viewer_code:                                            # the viewer's own direct reports
        sales = {r["persona_code"]: r for r in kpi.sales_by_person(viewer_code, "reports")}
        own = next((r for r in kpi.sales_by_person(viewer_code, "all") if r["persona_code"] == person), None)
    else:                                                                # "reports" is the viewer's only: filter "all" instead
        everyone = kpi.sales_by_person(viewer_code, "all")
        sales = {r["persona_code"]: r for r in everyone if r["reports_to"] == person}
        own = next((r for r in everyone if r["persona_code"] == person), None)
    summary = kpi.kpi_summary(viewer_code, person)                       # the entity's own score, same number as kpi_by_report gives
    own = own or {}
    facts = {"reports": len(reports), "invoiced_value": _whole(own.get("invoiced_value")),
             "target_value": _whole(own.get("target_value")), "achievement_pct": _fraction(own.get("achievement_pct")),
             "score_pct": _fraction(summary["score_pct"])}
    window = f"{role_kpis.to_today(ex.period_for())}; score {role_kpis.through(summary)}"
    unavailable = [] if reports else ["You have no one under you to compare." if person == viewer_code
                                       else f"There is no one under {summary['persona_name']} to compare."]
    return {"function": "cluster_performance", "title": f"Team performance: {summary['persona_name']}", "window": window,
            "facts": facts, "rows": [_score_row(r, sales) for r in reports], "unavailable": unavailable}


def _team_codes(viewer_code: str, person: str) -> set:
    """The people below `person` inside the viewer's scope (reports_to chain of sales_by_person's rows), or {person} if nobody."""
    parent = {r["persona_code"]: r["reports_to"] for r in kpi.sales_by_person(viewer_code, "all")}
    team = set()
    for code in parent:
        up = parent.get(code)
        while up is not None:
            if up == person:
                team.add(code)
                break
            up = parent.get(up)
    return team or {person}


def attendance_summary(viewer_code: str, entity=None, as_of=None) -> dict:
    """This month's absent / leave / late days of the team of `entity`, and today's DSR counts, from kpi.attendance_counts and kpi.today_progress."""
    from ai import intents
    _check_as_of(as_of)
    person = kpi._person(viewer_code, entity)
    team = _team_codes(viewer_code, person)
    rows = [{k: r[k] for k in ("persona_code", "persona_name", "role", "absent_days", "leave_days", "late_days")}
            for r in kpi.attendance_counts(viewer_code, persona_codes=team)]
    today = kpi.today_progress(viewer_code, person)
    facts = {"absent_days": sum(r["absent_days"] for r in rows), "leave_days": sum(r["leave_days"] for r in rows),
             "late_days": sum(r["late_days"] for r in rows), "dsrs_absent_today": int(today["dsrs_absent"]),
             "dsrs_on_leave_today": int(today["dsrs_on_leave"]), "dsrs_working_today": int(today["dsrs_working"])}
    name = today["persona_name"]
    return {"function": "attendance_summary", "title": f"Attendance this month: {name}",
            "window": role_kpis.to_today(ex.period_for()), "facts": facts, "rows": rows,
            "unavailable": [intents.future_leave_text()]}


def outlet_coverage(viewer_code: str, entity=None, as_of=None) -> dict:
    """Outlets owned and reached this month by the TSEs of `entity`, from executive.outlet_rows and executive.outlets_reached.

    Reached = distinct outlets a TSE visited genuinely from the 1st to the demo date, open day included (the engine's own rule).
    Coverage = reached / owned (to confirm with the manager). Neither feeder goes through viewer_row, so every role can ask.
    """
    _check_as_of(as_of)
    person = kpi._person(viewer_code, entity)
    team = _team_codes(viewer_code, person) | {person}
    per = ex.period_for()
    start, end = per["start"], per["as_of"].isoformat()
    names = {p["persona_code"]: p["persona_name"] for p in ex.scope_people(viewer_code)}
    owned_by = {}
    for o in ex.outlet_rows(viewer_code):
        if o["tse_code"] in team:
            owned_by.setdefault(o["tse_code"], []).append(o)
    rows = []
    for tse in sorted(owned_by):
        owned, reached = len(owned_by[tse]), ex.outlets_reached(viewer_code, owned_by[tse], start, end)
        rows.append({"persona_code": tse, "persona_name": names.get(tse), "outlets_owned": owned, "outlets_reached": reached,
                     "coverage": round(reached / owned, 4) if owned else None})
    owned, reached = sum(r["outlets_owned"] for r in rows), sum(r["outlets_reached"] for r in rows)
    facts = {"outlets_owned": owned, "outlets_reached": reached, "outlets_not_reached": owned - reached,
             "coverage": round(reached / owned, 4) if owned else None}
    unavailable = ["I can show coverage per TSE, not per beat."]
    if not rows:
        unavailable.insert(0, "There is no TSE with outlets in this team.")
    return {"function": "outlet_coverage", "title": f"Outlet coverage this month: {names.get(person, person)}",
            "window": f"{role_kpis.to_today(per)}; reached = genuine TSE visits", "facts": facts, "rows": rows,
            "unavailable": unavailable}


ACTION_KEYS = ("rank", "action_id", "title", "owner_code", "owner_name", "due_date", "kpi", "status")
LEADERS_ONLY = "Recommended actions are shown to the Head of GT and Cluster Heads."


def recommended_actions(viewer_code: str, entity=None, as_of=None) -> dict:
    """The viewer's Top actions from actions.top_actions; leaders (GT, CH) only, others get rows [] and a sentence."""
    from engine import actions
    row = fetch_one("SELECT persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if row is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if entity is not None and entity != viewer_code:
        raise BadInput("recommended actions are only for the viewer; entity must be the viewer")
    _check_as_of(as_of)
    leader = row["role"] in ex.VIEWER_ROLES                  # the same GT / CH rule as the executive screen; viewer_row is not relaxed
    rows = [{k: a[k] for k in ACTION_KEYS} for a in actions.top_actions(viewer_code)] if leader else []
    return {"function": "recommended_actions", "title": f"Recommended actions: {row['persona_name']}",
            "window": role_kpis.to_today(ex.period_for()), "facts": {"count": len(rows)}, "rows": rows,
            "unavailable": [] if leader else [LEADERS_ONLY]}


OUTSIDE_APP = "Outside app"                    # the invoice source label the OUTSIDE_APP_RATE rule counts (signal_rules.outside_app_rate)
NO_WAIT_VIEW = "I can show the totals, not how long ordered value has waited for an invoice."
NO_TARGET_OUTLETS = "I cannot show the billed-outlet target: no engine function returns it yet."


def _conversion(invoiced, ordered):
    """Invoiced / ordered as a fraction rounded to 4 places; None when nothing is ordered."""
    return round(invoiced / ordered, 4) if ordered else None


def billing_conversion(viewer_code: str, entity=None, as_of=None) -> dict:
    """Invoiced against ordered this month for `entity` and the people below, from kpi.sales_by_person and executive.invoice_source_rows.

    Conversion = invoiced / ordered (to confirm with the manager). Both figures run from the 1st to the demo date, open day included.
    invoice_source_rows joins V_SCOPE only (no viewer_row), so it is read with the entity as the scope person (the entity is inside the viewer's scope).
    """
    _check_as_of(as_of)
    person = kpi._person(viewer_code, entity)
    everyone = kpi.sales_by_person(viewer_code, "all")
    own = next((r for r in everyone if r["persona_code"] == person), None)
    below = [r for r in everyone if r["reports_to"] == person and r["persona_code"] != person]
    rows = [{"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
             "ordered_value": _whole(r["ordered_value"]), "invoiced_value": _whole(r["invoiced_value"]),
             "conversion": _conversion(r["invoiced_value"], r["ordered_value"])} for r in (below or ([own] if own else []))]
    per = ex.period_for()
    lines = ex.invoice_source_rows(person, per["start"], per["as_of"].isoformat())
    total = sum(r["line_value"] for r in lines)
    outside = sum(r["line_value"] for r in lines if r["source"] == OUTSIDE_APP)
    facts = {"ordered_value": None, "invoiced_value": None, "conversion": None, "billed_outlets": None,
             "target_billed_outlets": None, "outside_app_share": round(outside / total, 4) if total else None}
    if own:
        facts.update(ordered_value=_whole(own["ordered_value"]), invoiced_value=_whole(own["invoiced_value"]),
                     conversion=_conversion(own["invoiced_value"], own["ordered_value"]), billed_outlets=int(own["billed_outlets"]))
    name = own["persona_name"] if own else person
    return {"function": "billing_conversion", "title": f"Invoiced so far this month against ordered: {name}",
            "window": f"{role_kpis.to_today(per)}; invoiced so far this month, open day included",
            "facts": facts, "rows": rows, "unavailable": [NO_WAIT_VIEW, NO_TARGET_OUTLETS]}


# ---------------------------------------------------------------- router: which function takes a question (CONTRACT 3.14 A, F)
CODE_IN_TEXT = re.compile(r"\b(GT|CH|RS|AS|TS|DS)\d{3}\b", re.I)          # a named person goes to the person branches, not here
WHY_LEAD = re.compile(r"^(so |but )?(why|how come|what (caused|explains|is behind|is driving))\b")
WHY_SUBJECT = re.compile(r"\b(sales?|sold|sell\w*|billing|billed|invoice\w*|target|achievement|attendance|absent|absences?|absentees?|"
                         r"leaves?|coverage|reached|conversion|clusters?|score|behind|completion)\b")
# Rule and app words: a why-question holding one of them is about the rules or the app, not about a data subject.
# Every term is matched as a whole word, so "red" does not match "reduced" and "tab" does not match "table".
RULE_BLOCK_TERMS = (r"my (visits?|plans?|check-?ins?|nudges?|tasks?|escalations?|checklist|day)", r"rejected", r"approved", r"pending",
                    r"escalat\w*", r"geo-?fence", r"genuine", r"invalid", r"mock", r"market day", r"re-?plans?", r"snooze",
                    r"carry-?overs?", r"cut-?offs?", r"allowed", r"can'?t", r"cannot", r"red", r"green", r"amber", r"colou?r(ed|s)?",
                    r"page", r"button", r"tab")
RULE_BLOCK = re.compile(r"\b(" + "|".join(RULE_BLOCK_TERMS) + r")\b")
WHY_PICK = (("billing_conversion", r"\bconversion\b"), ("outlet_coverage", r"\b(coverage|reached)\b"),
            ("cluster_performance", r"\bclusters?\b"),
            ("attendance_summary", r"\b(attendance|absent|absences?|absentees?|leaves?)\b"),
            ("sales_performance", r"\b(sales?|sold|sell\w*|billing|billed|invoice\w*|target|achievement)\b"))
ROUTE_TABLE = (      # plain (not why) questions that go to a function; everything else keeps going to the intents
    ("recommended_actions", (r"\brecommended actions?\b", r"\brecommend\w* .{0,20}\bactions?\b", r"\bnext best actions?\b",
                             r"\btop actions?\b", r"\bwhat actions? (should|do|can)\b", r"\bwhat should we do about\b")),
    ("billing_conversion", (r"\bconversion\b", r"\b(ordered|orders?) (vs|versus|against) invoic\w*", r"\binvoic\w* (vs|versus|against) (ordered|orders?)",
                            r"\borders? (turn|turned|become|converted)\w* (in)?to invoices?")),
    ("outlet_coverage", (r"\bcoverage\b", r"\boutlets? (not )?reached\b")),
    ("cluster_performance", (r"\bclusters?\b.{0,40}\b(compar\w*|versus|vs)\b", r"\bcompar\w*\b.{0,40}\bclusters?\b",
                             r"\bhow (is|are) each cluster\b", r"\bcluster performance\b")),
    ("attendance_summary", (r"\battendance summary\b",)),
    ("sales_performance", (r"\bsales performance\b",)))


def _plain(question: str) -> str:
    """The question lower-cased, '?' removed, spaces single."""
    return " ".join(question.lower().replace("?", " ").split())


def is_why(question: str) -> bool:
    """A why-question about a data subject (sales, attendance, ...), not a rule or app question (those hold a block-list word)."""
    q = _plain(question)
    return bool(WHY_LEAD.search(q) and WHY_SUBJECT.search(q) and not RULE_BLOCK.search(q))


def match(question: str, viewer=None):
    """The fixed function that takes the question, or None (then the intents, the rule book and the rest see it as before)."""
    if CODE_IN_TEXT.search(question):
        return None
    q = _plain(question)
    if is_why(q):
        return next((name for name, pat in WHY_PICK if re.search(pat, q)), None)
    return next((name for name, pats in ROUTE_TABLE if any(re.search(p, q) for p in pats)), None)


# ---------------------------------------------------------------- plain answer from the facts (no parts)
CONVERSION_ABOVE_ONE = ("Invoiced is higher than ordered this month. This is not an error: the definition of billing conversion "
                        "is still to be confirmed with the manager.")
FRACTION_KEYS = ("achievement_pct", "score_pct", "coverage", "conversion", "outside_app_share")


def _fact_text(key: str, value) -> str:
    """One fact as 'label value' for the plain answer (rupees with Rs, shares as a percentage, the rest whole numbers)."""
    label = key.replace("_pct", "").replace("_", " ")
    if key in FRACTION_KEYS:
        return f"{label} {ex.pct(value)}"
    return f"{label} Rs {ex.n(value)}" if key.endswith("_value") else f"{label} {value}"


def plain_answer(res: dict) -> str:
    """The function's facts as one short text (used until a function has its six-part answer)."""
    facts = res["facts"]
    text = f"{res['title']} ({res['window']}): " + "; ".join(_fact_text(k, v) for k, v in facts.items() if v is not None) + "."
    if res["function"] == "recommended_actions" and res["rows"]:
        text += " " + "; ".join(f"{r['rank']}. {r['title']} ({r['owner_name']})" for r in res["rows"]) + "."
    if res["function"] == "billing_conversion" and (facts.get("conversion") or 0) > 1:
        text += " " + CONVERSION_ABOVE_ONE
    return " ".join([text] + res["unavailable"])


def run(name: str, viewer: str) -> dict:
    """Call the fixed function by name for the viewer (about themselves)."""
    return globals()[name](viewer)
