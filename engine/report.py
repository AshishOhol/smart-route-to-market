"""Executive report (CONTRACT 3.15): one read-only dict for the Head of GT and Cluster Heads, built only from the existing
engine functions (nothing is recomputed here). The file (PDF or HTML) and the Download button are built by the page side.
No Streamlit and no core imports here.
"""
from engine import actions, clock, executive
from engine._util import parse_date
from engine.errors import BadInput

TITLE = "Smart RTM executive report"
DEMO_NOTE = "Rupee estimates use demo values that the manager has not confirmed."
IMPACT_TITLES = {"field_cost_no_market_work": "Field cost, no market work", "field_cost_forecast": "Field cost, month-end",
                 "market_days_lost": "Market days lost", "outlet_visits_not_made": "Outlet visits not made",
                 "outlets_no_tse_in_market": "Outlets with no TSE in market",
                 "secondary_sales_at_risk": "Secondary sales at risk"}


def _demo_date(as_of) -> str:
    """as_of as 'YYYY-MM-DD': None means the demo date; any other date than the demo date raises BadInput."""
    demo = clock.today()
    if as_of is None:
        return demo
    try:
        day = parse_date(as_of).isoformat()
    except (ValueError, TypeError) as err:
        raise BadInput("as_of must look like 'YYYY-MM-DD'") from err
    if day != demo:
        raise BadInput(f"as_of must be the demo date {demo}: the report is for the open demo day")
    return day


def executive_report(viewer_code: str, as_of=None) -> dict:
    """The executive report of a Head of GT or Cluster Head. NotFound, NotAllowed (not GT or CH), BadInput (as_of)."""
    viewer = executive.viewer_row(viewer_code)
    day = _demo_date(as_of)
    figures = executive.impact_figures(viewer_code, day)
    return {
        "title": TITLE,
        "viewer": dict(viewer),
        "as_of": day,
        "period_start": figures[0]["period_start"],
        "period_end": figures[0]["period_end"],
        "impact_figures": [{"title": IMPACT_TITLES[f["key"]], **f} for f in figures],
        "cards": executive.cards(viewer_code, day),
        "top_actions": actions.top_actions(viewer_code, day),
        "method_and_assumptions": executive.method_and_assumptions(viewer_code),
        "demo_note": DEMO_NOTE,
    }
