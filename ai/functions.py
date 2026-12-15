"""Fixed assistant functions (CONTRACT 3.14 A). No Streamlit, no model, no new SQL: each reads existing engine functions.

Shared return keys: function, title, window, facts, rows, unavailable. Shares are fractions, rupees whole numbers.
Errors: NotFound (unknown viewer or entity), NotAllowed (entity outside the viewer's V_SCOPE), BadInput (as_of not the demo date).
"""
from engine import clock, kpi, role_kpis
from engine import executive as ex
from engine._util import parse_date
from engine.errors import BadInput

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
