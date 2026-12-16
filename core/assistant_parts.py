"""The six-part answer of the floating assistant (CONTRACT 3.14): What happened, Why, Business impact, Recommended action,
Owner, Evidence, and the "Not certified" strip of a model-written answer.

Drawing only: every word and figure comes from the ai_ask result. The evidence items carry no unit, so the label and the
format of each figure are mapped here. No tables. core/ui.py puts draw() around ai.assistant_panel.draw_reply.
"""
import re
from html import escape

import streamlit as st

from core import ui

REDUCED_START = "This is a reduced chain"                       # CONTRACT 3.14 C: what_happened starts with this sentence
REDUCED_END = "for the Head of GT and Cluster Heads."           # ... and the sentence ends here
TAGS = {"observed": "ap-observed", "plausible": "ap-plausible"}

LABELS = {
    "invoiced_value": "Invoiced so far", "ordered_value": "Ordered so far", "target_value": "Month target",
    "achievement_pct": "Target achieved", "bills": "Bills", "billed_outlets": "Billed outlets",
    "completion_done_pct": "Planned visits done", "invalid_pct": "Invalid visit share", "score_pct": "Score",
    "reports": "Direct reports", "conversion": "Billing conversion", "outside_app_share": "Billed outside the app",
    "absent_days": "Absent days", "leave_days": "Leave days", "late_days": "Late starts",
    "dsrs_absent_today": "DSRs absent today", "dsrs_on_leave_today": "DSRs on leave today",
    "dsrs_working_today": "DSRs working today", "coverage": "Outlet coverage", "outlets_owned": "Outlets owned",
    "outlets_reached": "Outlets reached", "outlets_not_reached": "Outlets not reached",
    "tse_market_days": "TSE market days", "tse_working_days": "TSE working days",
    "outlets": "Outlets with no TSE in market", "at_risk": "Sales at risk a month", "count": "Recommended actions",
    "run_rate": "Month-end estimate", "target": "Target the estimate is set against",
    # the expected-impact figure of a recommended action (engine/actions.py)
    "field_cost_no_market_work": "Cost of days without market work", "outlet_visits_not_made": "Planned visits not made",
    "invalid_visits": "Invalid visits", "gap_to_target": "Gap to target at month end",
    "outside_app_invoice_value": "Invoiced outside the app", "secondary_sales_at_risk": "Secondary sales at risk",
}
SHARES = {"achievement_pct", "completion_done_pct", "invalid_pct", "score_pct", "conversion", "outside_app_share", "coverage"}
RUPEES = {"invoiced_value", "ordered_value", "target_value", "run_rate", "target", "at_risk", "field_cost_no_market_work",
          "gap_to_target", "outside_app_invoice_value", "secondary_sales_at_risk"}

CSS = """<style>
.ap{font-family:Inter,"Segoe UI",system-ui,sans-serif;font-size:13px;line-height:1.45;color:#0F1B3D;overflow-wrap:anywhere}
.ap-h{display:flex;align-items:center;gap:7px;margin:10px 0 2px;font:600 10.5px "IBM Plex Mono",ui-monospace,monospace;
letter-spacing:.06em;text-transform:uppercase;color:#5B6577}
.ap-h:first-child{margin-top:0}
.ap-reduced{font-size:11.5px;color:#5B6577;margin-bottom:4px}
.ap-why{display:flex;align-items:flex-start;gap:7px;margin:5px 0}
.ap-why>span:last-child{min-width:0}
.ap-tag{flex:none;margin-top:1px;border-radius:10px;padding:1px 7px;font:600 9.5px "IBM Plex Mono",ui-monospace,monospace;
letter-spacing:.04em;text-transform:uppercase;background:#F1F5F9;color:#43506A;border:1px solid #DDE3EC}
.ap-observed{background:#E8F1FA;color:#0F2A6B;border-color:#C9DAF0}
.ap-plausible,.ap-estimate{background:#FCF3D0;color:#8A6500;border-color:#EBD58A}
.ap-quiet{margin-top:10px;padding:7px 10px 8px;border-left:3px solid #0069A8;border-radius:0 8px 8px 0;background:#F1F5F9}
.ap-banner{margin-bottom:6px;padding:6px 10px;border:1px solid #EBD58A;border-radius:8px;background:#FCF3D0;color:#8A6500;
font:600 12px Inter,"Segoe UI",system-ui,sans-serif}
.ap-ev{margin-bottom:8px}
.ap-ev b{font-weight:600}.ap-ev-meta{font-size:11px;color:#5B6577}
</style>"""


# ---------------------------------------------------------------- formatting
def figure_label(figure: str) -> str:
    """The plain words of an evidence figure; 'rank_2_action' is 'Top action 2'; an unknown key is written readably."""
    rank = re.fullmatch(r"rank_(\d+)_action", figure)
    return f"Top action {rank[1]}" if rank else LABELS.get(figure, figure.replace("_", " ").capitalize())


def figure_value(figure: str, value) -> str:
    """A share as a percentage, rupees with their sign, any other number whole; text as it is; null as 'No data'."""
    if value is None:
        return "No data"
    if isinstance(value, str):
        return value
    if figure in SHARES:
        return f"{float(value):.1%}"
    return f"₹{float(value):,.0f}" if figure in RUPEES else f"{float(value):,.0f}"


def split_reduced(text: str) -> tuple:
    """(the reduced-chain sentence, the rest); ('', text) for a full chain."""
    if not text.startswith(REDUCED_START) or REDUCED_END not in text:
        return "", text
    head, end, rest = text.partition(REDUCED_END)
    return head + end, rest.strip()


# ---------------------------------------------------------------- HTML
def _text(value) -> str:
    return escape(str(value)).replace("\n", "<br>")


def _heading(words: str, extra: str = "") -> str:
    return f'<div class="ap-h">{words}{extra}</div>'


def what_html(text) -> str:
    """'What happened'; the reduced-chain sentence in small grey above the figures."""
    if not text:
        return ""
    reduced, rest = split_reduced(text)
    note = f'<div class="ap-reduced">{_text(reduced)}</div>' if reduced else ""
    return _heading("What happened") + note + f"<div>{_text(rest)}</div>"


def why_html(entries) -> str:
    """'Why' as a list, each line with its OBSERVED or PLAUSIBLE tag."""
    if not entries:
        return ""
    lines = "".join(f'<div class="ap-why"><span class="ap-tag {TAGS.get(e["tag"], "")}">{_text(e["tag"])}</span>'
                    f'<span>{_text(e["text"])}</span></div>' for e in entries)
    return _heading("Why") + lines


def impact_html(impact) -> str:
    """'Business impact'; the ESTIMATE label only when the part carries it."""
    if not impact:
        return ""
    estimate = ' <span class="ap-tag ap-estimate">ESTIMATE</span>' if impact.get("label") == "ESTIMATE" else ""
    return _heading("Business impact", estimate) + f'<div>{_text(impact["text"])}</div>'


def action_html(action, owner) -> str:
    """Recommended action and owner as one quiet block; nothing when both are null."""
    blocks = "".join(_heading(name) + f"<div>{_text(value)}</div>"
                     for name, value in (("Recommended action", action), ("Owner", owner)) if value)
    return f'<div class="ap-quiet">{blocks}</div>' if blocks else ""


def parts_html(parts: dict) -> str:
    """Everything above the two closed boxes; a null part is left out."""
    return ('<div class="ap">' + what_html(parts.get("what_happened")) + why_html(parts.get("why"))
            + impact_html(parts.get("business_impact"))
            + action_html(parts.get("recommended_action"), parts.get("owner")) + "</div>")


def evidence_html(items: list) -> str:
    """Stacked lines: label and value, then the window and the source."""
    lines = "".join(f'<div class="ap-ev"><b>{_text(figure_label(e["figure"]))}</b> · {_text(figure_value(e["figure"], e["value"]))}'
                    f'<div class="ap-ev-meta">{_text(e["window"])} · {_text(e["source"])}</div></div>' for e in items)
    return f'<div class="ap">{lines}</div>'


def source_html(res: dict) -> str:
    """The function's name and what kind of answer it is, said once."""
    return f'<div class="ap">{_text(res.get("source") or "")} · {_text(ui.tier_words(res.get("tier")))}</div>'


def banner_html(text: str) -> str:
    """The amber strip over an answer the AI model wrote."""
    return f'<div class="ap-banner">{_text(text)}</div>'


# ---------------------------------------------------------------- drawing
def draw(res: dict, plain) -> None:
    """One chat answer: the strip when the result has a banner, then the six parts, or `plain(res)` when it has none."""
    if res.get("banner"):
        st.html(CSS + banner_html(res["banner"]))
    parts = res.get("parts")
    if not parts or "error" in res:
        plain(res)
        return
    st.html(CSS + parts_html(parts))
    evidence = parts.get("evidence")
    if evidence:
        with st.expander(f"Evidence ({len(evidence)})"):
            st.html(CSS + evidence_html(evidence))
    with st.expander("Sources"):
        st.html(CSS + source_html(res))
