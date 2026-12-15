"""Download report for the Head of GT and the Cluster Heads (CONTRACT 3.15), built from what engine.report.executive_report
returns. Its wording and numbers are printed as they come; nothing is computed here, and numbers are only formatted the way
the executive blocks already do (core/exec_blocks.py).

Format: a PDF (core/report_pdf.py, fpdf2). When fpdf2 or a Unicode font is missing the button gives the self-contained HTML
file instead (inline styles, no external links, prints to A4), which this module also builds.
"""
import logging
from html import escape

import streamlit as st

from core import exec_blocks
from engine import clock, report
from engine.errors import BadInput, NotAllowed, NotFound

ROLES = exec_blocks.ROLES                           # only the Head of GT and the Cluster Heads
CACHE_SECONDS = 300                                 # four engine calls: read once per five minutes, like the other blocks
REPORT_ERRORS = (NotAllowed, NotFound, BadInput)    # what executive_report raises (CONTRACT 3.15)
LOG = logging.getLogger(__name__)
BUTTON_LABEL = "Download report"
NO_DATA = "No data"
NO_ACTIONS = "No actions need attention"
DEMO_TAG = "DEMO DATA"

CSS = """
@page{size:A4;margin:8mm}
*{box-sizing:border-box}
body{margin:0;background:#FFFFFF;color:#0F1B3D;font:7.6pt/1.28 Inter,"Segoe UI",Arial,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.page{max-width:194mm;margin:0 auto}
h1{font:700 15pt "Space Grotesk",Inter,"Segoe UI",Arial,sans-serif;margin:0;color:#0F2A6B}
h2{font:600 8pt "IBM Plex Mono",Consolas,monospace;text-transform:uppercase;letter-spacing:.05em;color:#5B6577;margin:7px 0 4px;
border-bottom:2px solid #38BDF8;padding-bottom:2px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
.who{color:#43506A;margin-top:2px}
.tag{font:700 8pt "IBM Plex Mono",Consolas,monospace;background:#FCF3D0;color:#8A6500;border-radius:999px;padding:2px 9px;white-space:nowrap}
.badge{font:700 7pt "IBM Plex Mono",Consolas,monospace;border-radius:999px;padding:1px 6px;letter-spacing:.04em}
.fact{background:#E4F3EA;color:#1F7A4D}.est{background:#FCF3D0;color:#8A6500}
.green{color:#1F7A4D}.amber{color:#8A6500}.red{color:#C0392B}
.figs{display:grid;grid-template-columns:repeat(3,1fr);gap:5px}
.fig{border:1px solid #DDE3EC;border-radius:6px;padding:3px 7px;break-inside:avoid}
.k{font:600 7pt "IBM Plex Mono",Consolas,monospace;text-transform:uppercase;letter-spacing:.04em;color:#5B6577}
.num{font:700 11.5pt "Space Grotesk",Inter,"Segoe UI",Arial,sans-serif;margin:2px 0}
.unit{font:500 8pt Inter,Arial,sans-serif;color:#5B6577;margin-left:4px}
.note{font-size:7pt;color:#5B6577}
.card{border:1px solid #DDE3EC;border-radius:6px;padding:3px 7px;margin-bottom:4px;break-inside:avoid}
.head{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
.head b{font-size:8.6pt}.val{font:700 10.5pt "Space Grotesk",Inter,"Segoe UI",Arial,sans-serif}
.three{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:3px}
.lab{font:700 7pt "IBM Plex Mono",Consolas,monospace;color:#0069A8;letter-spacing:.05em}
.act{display:flex;gap:8px;border-top:1px solid #DDE3EC;padding:2px 0;break-inside:avoid}
.act:first-of-type{border-top:0}
.rank{flex:none;width:18px;height:18px;border-radius:50%;background:#0F2A6B;color:#FFFFFF;font:700 8pt Arial,sans-serif;text-align:center;line-height:18px}
.method{white-space:pre-wrap}
.foot{margin-top:6px;border-top:1px solid #DDE3EC;padding-top:4px}
"""


# ---------------------------------------------------------------- the data
@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def report_data(viewer: str, demo_now: str) -> dict:
    """The executive report of the viewer; cached, and keyed by the demo time so a clock change reads again."""
    return report.executive_report(viewer)


def file_name(data: dict, extension: str = "pdf") -> str:
    """Smart-RTM-report-<viewer code>-<as-of date>.pdf (or .html for the fallback file)"""
    return f"Smart-RTM-report-{data['viewer']['persona_code']}-{data['as_of']}.{extension}"


# ---------------------------------------------------------------- the pieces of the page
def text(value) -> str:
    """Escaped text; null shows 'No data'."""
    return escape(NO_DATA if value is None else str(value))


def badge(kind: str) -> str:
    return f'<span class="badge {"est" if kind == "ESTIMATE" else "fact"}">{escape(str(kind))}</span>'


def tone(status) -> str:
    """The colour class of a green, amber or red status; nothing for null or anything else."""
    return f" {status}" if status in exec_blocks.STATUSES else ""


def amount(value, unit: str) -> str:
    """A value as the executive blocks write it (thousands separators, no new rounding); null as 'No data'."""
    return NO_DATA if value is None else exec_blocks.as_sent(value)


def figure_html(figure: dict) -> str:
    """One impact figure: title, value with its unit, FACT or ESTIMATE, caption."""
    unit = "" if figure["value"] is None else f'<span class="unit">{escape(figure["unit"])}</span>'
    return (f'<div class="fig"><div class="k">{text(figure["title"])}</div>'
            f'<div class="num">{escape(amount(figure["value"], figure["unit"]))}{unit}</div>'
            f'{badge(figure["kind"])}<div class="note">{text(figure.get("caption") or "")}</div></div>')


def card_html(card: dict) -> str:
    """One root cause card: heading, value with its badge, then why, so what and now what."""
    value = NO_DATA if card["headline_value"] is None else exec_blocks.headline(card["headline_value"], card["headline_unit"])
    three = "".join(f'<div><div class="lab">{label}</div>{text(card[key])}</div>'
                    for label, key in (("WHY", "why"), ("SO WHAT", "so_what"), ("NOW WHAT", "now_what")))
    return (f'<div class="card"><div class="head"><b>{text(card["headline"])}</b>'
            f'<span class="val{tone(card.get("status"))}">{escape(value)}</span>{badge(card["kind"])}</div>'
            f'<div class="three">{three}</div></div>')


def action_html(action: dict) -> str:
    """One Top action: rank, title, owner, due date, expected impact with its badge."""
    impact = action["expected_impact"]
    due = exec_blocks.day(action["due_date"]) if action.get("due_date") else NO_DATA
    shown = NO_DATA if impact["value"] is None else f'{amount(impact["value"], impact["unit"])} {impact["unit"]}'
    return (f'<div class="act"><span class="rank">{escape(str(action["rank"]))}</span><div><b>{text(action["title"])}</b>'
            f'<div class="note">Owner: {text(action["owner_name"])} · Due {escape(due)} · Expected impact: '
            f'<b>{escape(shown)}</b> {badge(impact["kind"])}</div></div></div>')


def period_text(data: dict) -> str:
    """'As of 10 Dec. Completed working days 1 Dec to 9 Dec.'"""
    if data["period_end"]:
        window = f"Completed working days {exec_blocks.day(data['period_start'])} to {exec_blocks.day(data['period_end'])}."
    else:
        window = "No completed working day yet this month."
    return f"As of {exec_blocks.day(data['as_of'])}. {window}"


def html_document(data: dict) -> str:
    """The whole report as one HTML page: inline styles, no scripts, no external links."""
    viewer = data["viewer"]
    actions = "".join(action_html(a) for a in data["top_actions"]) or f'<div class="note">{NO_ACTIONS}</div>'
    body = (f'<div class="page"><div class="top"><div><h1>{text(data["title"])}</h1>'
            f'<div class="who">{text(viewer["persona_name"])} ({text(viewer["persona_code"])}), {text(viewer["role"])} · '
            f'{escape(period_text(data))}</div></div><span class="tag">{DEMO_TAG}</span></div>'
            f'<h2>Impact figures</h2><div class="figs">{"".join(figure_html(f) for f in data["impact_figures"])}</div>'
            f'<h2>Root causes</h2>{"".join(card_html(c) for c in data["cards"])}'
            f'<h2>Top actions</h2>{actions}'
            f'<h2>Method and assumptions</h2><div class="method">{text(data["method_and_assumptions"]["text"])}</div>'
            f'<div class="foot note">{text(data["demo_note"])}</div></div>')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{text(data["title"])} '
            f'{escape(viewer["persona_code"])} {escape(data["as_of"])}</title><style>{CSS}</style></head><body>{body}</body></html>')


# ---------------------------------------------------------------- the file and the button
def download_file(data: dict) -> tuple:
    """(bytes, file name, mime type): the PDF; the HTML file when fpdf2 or a usable font is missing (logged, never a crash)."""
    from core import report_pdf
    try:
        return report_pdf.build_pdf(data), file_name(data, "pdf"), "application/pdf"
    except report_pdf.PdfUnavailable as why:
        LOG.warning("PDF report not available (%s); giving the HTML file", why)
        return html_document(data).encode("utf-8"), file_name(data, "html"), "text/html"


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def report_file(viewer: str, demo_now: str) -> tuple:
    """The file to download, built once per five minutes from the cached report."""
    return download_file(report_data(viewer, demo_now))


def draw_download(viewer: str, role: str) -> None:
    """The Download report button for a Head of GT or a Cluster Head; a refusal is one short grey line."""
    if role not in ROLES:
        return
    try:
        body, name, mime = report_file(viewer, str(clock.now_dt()))
    except REPORT_ERRORS as error:
        st.caption(str(error) or "The report is not available.")
        return
    st.download_button(BUTTON_LABEL, data=body, file_name=name, mime=mime, key="report_download",
                       help="A4 report with the figures, root causes and top actions.")
