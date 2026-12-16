"""Shared screen pieces: header, notification bell, nudge dialog, dashboard cards."""
import importlib
import re
from html import escape

import streamlit as st

from core import a11, auth
from engine import clock, notifications

BELL_REFRESH_SECONDS = 20
EMAIL_NOTES = {
    "Sent": ("success", "Message sent and emailed to the test inbox."),
    "Skipped": ("warning", "Message sent. Email isn't set up (check EMAIL_MODE and the [smtp] settings)."),
    "Failed": ("error", "Message sent, but the email failed."),
}

# Dashboard colour tokens and card style (design "Direction F"). Status is always written as text too, never colour alone.
DASHBOARD_CSS = """<style>
:root{--surface:#FFFFFF;--sunk:#F1F5F9;--ink:#0F1B3D;--ink2:#43506A;--ink3:#5B6577;--line:#DDE3EC;
--r:#C0392B;--r-s:#FBE9E7;--a:#8A6500;--a-s:#FCF3D0;--g:#1F7A4D;--g-s:#E4F3EA;--b:#0069A8;}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-height:96px;
font-family:Inter,"Segoe UI",system-ui,sans-serif;color:var(--ink);box-sizing:border-box;overflow-wrap:anywhere}
.kpi-head{display:flex;align-items:center;gap:7px}
.kpi-dot{flex:none;width:9px;height:9px;border-radius:50%;background:var(--b)}
.kpi-dot-g{background:#1F7A4D}.kpi-dot-a{background:#E0A100}.kpi-dot-r{background:#C0392B}.kpi-dot-w{background:#A9B3C4}
.kpi-title{font:500 11px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;letter-spacing:.04em;color:var(--ink3)}
.kpi-value{font-size:22px;font-weight:600;margin:4px 0 2px;font-variant-numeric:tabular-nums}
.kpi-sub{font-size:12px;color:var(--ink3)}
.kpi-status{display:inline-block;font-size:11px;border-radius:12px;padding:1px 8px;margin-top:5px}
.kpi-g{color:var(--g);background:var(--g-s)}
.kpi-a{color:var(--a);background:var(--a-s)}
.kpi-r{color:var(--r);background:var(--r-s)}
.kpi-wait{background:var(--sunk);border-style:dashed;color:var(--ink3)}
.kpi-src{font-size:10px;color:var(--ink3);margin-top:4px;overflow-wrap:anywhere}
.kpi-src code{font-size:10px;background:#F1F4F7;color:var(--ink);padding:0 2px;border-radius:3px}
.hero{display:flex;flex-wrap:wrap;gap:18px;align-items:stretch;border-radius:12px;padding:20px 24px;margin:4px 0 8px;box-sizing:border-box;
background:linear-gradient(100deg,#0F2A6B,#0069A8 55%,#0089CC);color:#fff;font-family:Inter,"Segoe UI",system-ui,sans-serif}
.hero-main{flex:1 1 300px;min-width:0}
.hero-label{font:600 11px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase;letter-spacing:.08em;opacity:.88}
.hero-value{font:700 56px/1.05 "Space Grotesk",Inter,system-ui,sans-serif;margin:6px 0 4px;font-variant-numeric:tabular-nums}
.hero-sub{font-size:13px;opacity:.95}
.hero-cards{display:flex;flex-wrap:wrap;gap:12px;flex:2 1 460px;min-width:0}
.hero-card{flex:1 1 140px;min-width:0;box-sizing:border-box;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.28);
border-radius:10px;padding:12px 14px}
.hero-num{font:700 28px/1.1 "Space Grotesk",Inter,system-ui,sans-serif;margin:6px 0 2px;font-variant-numeric:tabular-nums}
.hero-card .hero-sub{font-size:12px;overflow-wrap:anywhere}
</style>"""


def dashboard_css() -> None:
    """Add the dashboard styles to the page."""
    st.html(DASHBOARD_CSS)


def kpi_card(title: str, value: str, sub: str = "", status: tuple | None = None, source=None, note_key=None) -> None:
    """One figure; status is (colour "g" | "a" | "r", label); source: the view(s) or table(s) behind it, as a source line."""
    chip = f'<div class="kpi-status kpi-{status[0]}">{escape(status[1])}</div>' if status else ""
    src = dash_source_html(source, note_key, short=True) if source and SHOW_SOURCE_LINES else ""
    dot = f'<span class="kpi-dot kpi-dot-{status[0]}"></span>' if status else '<span class="kpi-dot"></span>'
    st.html(f'<div class="kpi"><div class="kpi-head">{dot}<div class="kpi-title">{escape(title)}</div></div>'
            f'<div class="kpi-value">{escape(value)}</div><div class="kpi-sub">{escape(sub)}</div>{chip}{src}</div>')


def hero_band(label: str, value: str, lines: list, cards: list) -> None:
    """The dashboard hero: the big team score with its context lines, then small cards [(label, value, sub)]."""
    small = "".join(f'<div class="hero-card"><div class="hero-label">{escape(c_label)}</div>'
                    f'<div class="hero-num">{escape(c_value)}</div><div class="hero-sub">{escape(c_sub)}</div></div>'
                    for c_label, c_value, c_sub in cards)
    subs = "".join(f'<div class="hero-sub">{escape(x)}</div>' for x in lines)
    st.html(f'<div class="hero"><div class="hero-main"><div class="hero-label">{escape(label)}</div>'
            f'<div class="hero-value">{escape(value)}</div>{subs}</div><div class="hero-cards">{small}</div></div>')


def waiting_card(title: str, why: str) -> None:
    """A box for a figure that has no data source yet; it never shows a number."""
    st.html(f'<div class="kpi kpi-wait"><div class="kpi-head"><span class="kpi-dot kpi-dot-w"></span>'
            f'<div class="kpi-title">{escape(title)}</div></div>'
            f'<div class="kpi-value">Waiting for data</div><div class="kpi-sub">{escape(why)}</div></div>')


def market_days_card(row: dict, min_visits) -> None:
    """A TSE's own market days this month; 'Not applicable' for anyone else (only a TSE has them)."""
    title = "My market days"
    if row["role"] != "TSE":
        kpi_card(title, "Not applicable", "only a TSE has market days")
        return
    if not row["tse_working_days"]:
        waiting_card(title, "No working day yet this month")
        return
    share = row["tse_market_days"] / row["tse_working_days"]
    kpi_card(title, f"{row['tse_market_days']} of {row['tse_working_days']}",
             f"working days with at least {min_visits} own genuine visits · {share:.0%} of working days",
             source="V_KPI_SUMMARY")


# ---------------------------------------------------------------- plain words about the data (the ONE place)
# Views: what the name means, what it is built from (its direct inputs, read from sql/03_views.sql and sql/04_kpi_views.sql)
# and how its figures are worked out (rules from those files, engine/kpi.py and CLAUDE.md). Tables: what they hold and the
# file they were loaded from (loader/build_duckdb.py). A name missing here is shown with its name only, never invented text.
DEMO_CSV = "synthetic demo data made by generator/run_all.py"
APP_ROWS = "written by the app; the demo history (1-10 Dec) is pre-filled by generator/workflow_seed.py, synthetic demo data"
SOURCE_TEXT = {
    "V_SCOPE": {"what": "a view of who may see whom: one row per viewer and each person in the viewer's team",
                "from": ["HIERARCHY_MASTER"],
                "how": "A person's team is the person and everyone below them in the reporting line."},
    "V_DSR_DAY": {"what": "a view of each DSR's day: one row per DSR and date (planned outlets, genuine visits, daily target)",
                  "from": ["PLAN_HEADER", "JOURNEY_PLAN", "VISIT_LOG", "ATTENDANCE_LOG", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                  "how": "Planned outlets are the day's journey plan without removed outlets. A visit is genuine when it is "
                         "within 100 m of the outlet, lasts at least 3 minutes, uses no mock GPS and has an outcome. The "
                         "daily target is 66% of the planned outlets rounded up (25 planned gives 17), on a Present day only."},
    "V_TSE_DAY": {"what": "a view of each TSE's own day: one row per TSE and date (own visits, market day)",
                  "from": ["PLAN_HEADER", "JOURNEY_PLAN", "VISIT_LOG", "ATTENDANCE_LOG", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                  "how": "A market day is a Present day with at least 10 of the TSE's own genuine visits."},
    "V_TEAM_CHECKLIST": {"what": "a view of checklist progress: one row per person and day (items done, items in total)",
                         "from": ["DAILY_CHECKLIST", "HIERARCHY_MASTER"],
                         "how": "Counts each person's checklist items for the day and how many are Done. The list is "
                                "built by the 07:30 job; items still open at 19:00 become Missed."},
    "V_SALES_MTD": {"what": "a view of sales this month: one row per DSR and month (target, ordered and invoiced value)",
                    "from": ["TARGETS", "INVOICE_LINE", "ORDER_LINE", "CALENDAR"],
                    "how": "Starts from each DSR's monthly target and adds the invoiced and ordered value of the same month."},
    "V_VISIT_QUALITY": {"what": "a view of visit checks: one row per visit with the reasons it was invalid",
                        "from": ["VISIT_LOG"],
                        "how": "A visit is invalid when it failed a check; the reason says outside the geo-fence, too "
                               "short or mock GPS. One visit can fail on more than one reason."},
    "V_KPI_SUMMARY": {"what": "a view of KPI figures: one row per person (score, completion, target)",
                      "from": ["V_DSR_DAY", "V_TSE_DAY", "V_SCOPE", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                      "how": "A DSR's score is the share of completed working days this month on which genuine visits "
                             "reached 66% of the planned outlets. Completed days only: today counts after 19:00. A "
                             "manager's score is the simple average of the scores of the people directly under them."},
    "V_KPI_BY_REPORT": {"what": "a view of the KPI figures of each person directly under a manager",
                        "from": ["V_KPI_SUMMARY"],
                        "how": "The same score as the person's own KPI row, listed under their manager."},
    "V_KPI_DAILY": {"what": "a view of daily completion: one row per person's team and date",
                    "from": ["V_DSR_DAY", "V_SCOPE", "CONFIG_THRESHOLD"],
                    "how": "For each date: genuine visits divided by planned outlets over the working DSRs in the "
                           "team. The charts show completed days only."},
    "V_KPI_SALES": {"what": "a view of sales against target this month: one row per person's team",
                    "from": ["V_SALES_MTD", "V_SCOPE", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                    "how": "Invoiced value so far this month divided by the whole month's target. A DSR sees their "
                           "own; a manager sees the total of the DSRs in the team."},
    "V_KPI_QUALITY": {"what": "a view of invalid visits this month: one row per person's team",
                      "from": ["V_VISIT_QUALITY", "V_SCOPE", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                      "how": "Counts the DSR visits this month, today included, and the invalid ones; the share is "
                             "invalid divided by visits. Reasons: outside 100 m, under 3 minutes, mock GPS."},
    "V_KPI_OPEN": {"what": "a view of open work right now: one row per person's team",
                   "from": ["PLAN_HEADER", "ESCALATION_LOG", "DAILY_CHECKLIST", "TASKS", "V_SCOPE", "HIERARCHY_MASTER",
                            "CONFIG_THRESHOLD"],
                   "how": "Plans pending counts every plan still waiting for approval in the team, any date. Open "
                          "escalations counts open escalations about people in the team."},
    "V_KPI_ATTENDANCE": {"what": "a view of attendance: one row per DSR or TSE and day",
                         "from": ["ATTENDANCE_LOG", "LEAVE_LOG", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                         "how": "The day's status is Present, Absent or Leave. A late start is a Present day that "
                                "started after 10:30."},
    "V_KPI_ATTENDANCE_MTD": {"what": "a view of attendance this month: one row per DSR or TSE, with today's status",
                             "from": ["V_KPI_ATTENDANCE", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                             "how": "Counts Absent, Leave and late days from the 1st of the month to today, and carries "
                                    "today's status (absent, on leave, late) from today's row."},
    "V_KPI_ESCALATIONS": {"what": "a view of escalations: one row per escalation (about whom, who holds it, open or resolved)",
                          "from": ["ESCALATION_LOG", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                          "how": "The holder is the person it was escalated to. Age is the hours since it was raised, "
                                 "up to now if open or up to when it was resolved."},
    "V_KPI_ESCALATION_COUNTS": {"what": "a view of escalations per holder: open and resolved while held",
                                "from": ["V_KPI_ESCALATIONS", "HIERARCHY_MASTER"],
                                "how": "For each holder, all escalations they received: still open, and resolved while "
                                       "they held them. Resolved means the cause was cleared, not who cleared it."},
    "V_KPI_TODAY": {"what": "a view of today so far: one row per person's team",
                    "from": ["V_DSR_DAY", "V_TSE_DAY", "V_SCOPE", "BEAT_MASTER", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"],
                    "how": "Today's genuine visits against today's target (66% of planned outlets, rounded up), DSRs "
                           "working and DSRs already at target; for a TSE, own genuine visits toward the 10 of a market day."},
    "V_KPI_AREA": {"what": "a view of beats: one row per beat with its DSR and planned outlets",
                   "from": ["BEAT_MASTER", "HIERARCHY_MASTER"]},
    "V_KPI_OUTLETS": {"what": "a view of outlets: one row per outlet with its DSR", "from": ["OUTLET_MASTER", "HIERARCHY_MASTER"]},
    "CALENDAR": {"what": "calendar days", "file": "calendar.csv"},
    "HIERARCHY_MASTER": {"what": "people and who reports to whom", "file": "hierarchy_master.csv"},
    "BEAT_MASTER": {"what": "beats (sales routes)", "file": "beat_master.csv"},
    "OUTLET_MASTER": {"what": "outlets", "file": "outlet_master.csv"},
    "PLAN_HEADER": {"what": "one plan per person and day, with its approval status", "file": "plan_header.csv"},
    "JOURNEY_PLAN": {"what": "the outlets planned per day", "file": "journey_plan.csv"},
    "VISIT_LOG": {"what": "check-ins with distance, minutes, mock-GPS flag and outcome", "file": "visit.csv"},
    "ATTENDANCE_LOG": {"what": "attendance per person and day", "file": "attendance.csv"},
    "LEAVE_LOG": {"what": "leave records", "file": "leave.csv"},
    "ORDER_LINE": {"what": "order lines", "file": "order_line.csv"},
    "INVOICE_LINE": {"what": "invoice lines", "file": "invoice_line.csv"},
    "TARGETS": {"what": "monthly sales targets", "file": "targets.csv"},
    "CONFIG_THRESHOLD": {"what": "rule settings (66% target, 100 m, 3 minutes, 19:00 close, demo clock)",
                         "file": "config_threshold.csv, plus settings added by sql/02_app_tables.sql"},
    "DAILY_CHECKLIST": {"what": "each person's checklist items per day", "app": True},
    "TASKS": {"what": "tasks assigned by one person to another", "app": True},
    "ESCALATION_LOG": {"what": "escalations raised by the rules", "app": True},
}
TIER_WORDS = {"certified": "Certified rule", "rule": "Fixed rule, not recomputed",
              "model": "Model-written query, not certified", "guide": "Guide"}
RECONCILED_WORDS = {"independent": "recomputed independently", "re-derivation": "recomputed with the same logic",
                    "none": "not recomputed", "not_verified": "the check could not run",
                    "mismatch": "a figure did not match the check and is withheld"}
LABELS_EXPLAINED = [
    ("view", "A name starting with V_ is a view: a saved question in the database. It holds no data of its own; it "
             "reads other tables each time."),
    ("checked", "The app's checks passed: the answer is limited to your team and its numbers match the rows."),
    ("recomputed independently", "The app worked the number out a second time from the raw tables with its own "
                                 "rules, and it agrees."),
    ("recomputed with the same logic", "The app worked the number out a second time with the same definition, and it agrees."),
    ("Certified rule", "A fixed rule written in the app, and its numbers were recomputed."),
    ("Fixed rule, not recomputed", "A fixed rule written in the app; no second calculation exists for it yet."),
    ("Model-written query, not certified", "The AI wrote the database query. It is limited to your team and its "
                                           "numbers are checked against the rows, but not recomputed."),
    ("Guide", "Text from a policy or app guide document; no numbers are checked."),
]
# Dashboard elements with something extra to say about what they count.
DASH_NOTES = {
    "escalations_with_me": "Counts escalations held by you (sent to you), whoever they are about.",
    "escalations_by_holder": "Counts, per holder, every escalation they received: still open, and resolved while held.",
    "pace": "Behind the usual pace = genuine visits more than 30% below what is usual by now (target spread over 09:40-15:30), "
            "worked out in the app.",
    "plans_pending_today": "Today's DSR plans still Pending, from the plan status in V_DSR_DAY.",
    "absent_today": "Uses this view's today columns, taken from today's row of V_KPI_ATTENDANCE.",
    "team_checklist": "Counts the checklist items of everyone below you (every role), not only DSRs.",
}


# ---------------------------------------------------------------- AI source panel (CONTRACT 3.10 addendum A16)
# One colour per figure, by order (4 colours, then they repeat); its number is always written next to the figure in the text.
POINTER_COLOURS = [("#1F6FB2", "#CFE2F3"), ("#B5560B", "#F8DCC4"), ("#2E7D4F", "#D3EBDC"), ("#7B4BA8", "#E4D7F0")]
TABLE_ROWS, TABLE_COLUMNS, SQL_LINES = 6, 5, 12
LEGEND = "Same colour = same number in the table below."
# Source lines on the dashboard (cards, tables, charts) and under the Score chart of the AI page. Off for now; set True to
# draw them again (the wording stays in SOURCE_TEXT / DASH_NOTES). The summary's "Sources" expander and answers are not affected.
SHOW_SOURCE_LINES = False
NO_SOURCES_NOTE = "Saved before sources were added. Press Refresh summary to see where each number comes from."
SOURCE_CSS = """<style>
.src{font-family:"Segoe UI",system-ui,sans-serif;font-size:12px;color:#43506A;margin:2px 0;overflow-wrap:anywhere}
.src b{color:#111A3A}.src-badge{font-size:11px;border-radius:10px;padding:0 7px;margin-left:6px;color:#1E7B47;background:#E4F3EA}
.src code,.how code,.kpi-src code{font-size:11px;background:#F1F4F7;color:#111A3A;padding:0 3px;border-radius:3px;white-space:nowrap}
.src-wrap{overflow-x:auto;max-width:100%}
.src-tab{border-collapse:collapse;font-size:11.5px;font-family:"Segoe UI",system-ui,sans-serif;color:#111A3A;margin:2px 0 8px}
.src-tab th,.src-tab td{border:1px solid #D9E2EA;padding:2px 7px;text-align:left;font-variant-numeric:tabular-nums;white-space:nowrap}
.src-tab th{background:#F1F5F9;font:600 11px "IBM Plex Mono",ui-monospace,monospace;text-transform:uppercase}.src-tab th.used{background:#EAF1F7}.src-tab tr.used td{background:#F7FAFC}
.dot{display:inline-block;min-width:15px;height:15px;border-radius:8px;color:#fff;font-size:10px;line-height:15px;
text-align:center;font-weight:600;margin:0 2px 0 1px;font-family:"Segoe UI",system-ui,sans-serif;vertical-align:1px}
.fig{border-radius:4px;padding:0 3px;font-weight:600}
.note{font-size:11px;color:#6F7D93;font-style:italic}
.legend{font-size:11px;color:#6F7D93;margin:2px 0 4px}
.ai-text{font-size:15px;margin:3px 0;line-height:1.6;overflow-wrap:anywhere}
.how{font-family:"Segoe UI",system-ui,sans-serif;font-size:12.5px;color:#111A3A;line-height:1.5;overflow-wrap:anywhere}
.how h4{font-size:13px;margin:10px 0 2px}.how p{margin:1px 0}.how .k{color:#43506A;font-weight:600}
</style>"""
DIGIT = re.compile(r"\d")


def colour(index: int) -> tuple:
    """(strong, light) colour of the figure at this position (0-based); repeats after 4."""
    return POINTER_COLOURS[index % len(POINTER_COLOURS)]


def pointer_dot(index: int) -> str:
    """HTML of a numbered colour dot for the figure at this position (0-based)."""
    return f'<span class="dot" style="background:{colour(index)[0]}">{index + 1}</span>'


def code(name) -> str:
    """A view, table or file name drawn as code, so its underscores always show."""
    return f"<code>{escape(str(name))}</code>"


def tier_words(tier) -> str:
    """The tier in plain words; an unknown value is written as it is."""
    return TIER_WORDS.get(tier, str(tier or "Unknown tier"))


def reconciled_words(value) -> str:
    """The five-value `reconciled` text in plain words; an unknown value is written as it is."""
    return RECONCILED_WORDS.get(value, str(value)) if value else ""


def not_verified(cells) -> bool:
    """True when any cell says its check could not run (cell `verified` is not_verified)."""
    return any(c.get("verified") == "not_verified" for c in cells or [])


def _bare(name) -> str:
    """'CORE.VISIT_LOG' -> 'VISIT_LOG'."""
    return str(name).split(".")[-1]


def lineage(name, base_tables=None) -> list:
    """Levels of the chain: [name], the views it is built on (level by level), then the base tables.

    Uses SOURCE_TEXT; a view missing there gets only the base tables given by the backend (never guessed).
    """
    name = _bare(name)
    if name not in SOURCE_TEXT or "from" not in SOURCE_TEXT[name]:
        return [[name]] + ([sorted({_bare(t) for t in base_tables})] if base_tables else [])
    levels, tables, current = [[name]], set(), [name]
    while current:
        inputs = [i for v in current for i in SOURCE_TEXT.get(v, {}).get("from", [])]
        views = list(dict.fromkeys(i for i in inputs if i.startswith("V_")))
        tables |= {i for i in inputs if not i.startswith("V_")}
        if views:
            levels.append(views)
        current = views
    return levels + [sorted(tables)]


def files_of(tables) -> list:
    """Where each base table's rows come from: its CSV file, or 'written by the app'."""
    out = []
    for t in tables:
        info = SOURCE_TEXT.get(_bare(t), {})
        out.append(info.get("file") or ("app" if info.get("app") else None))
    return out


def chain_html(levels: list) -> str:
    """'V_X ← V_A, V_B ← tables T1, T2' with every name as code."""
    parts = []
    for n, level in enumerate(levels):
        names = ", ".join(code(x) for x in level)
        parts.append(("tables " if n == len(levels) - 1 and n > 0 and not level[0].startswith("V_") else "") + names)
    return " ← ".join(parts)


def source_line_html(source: dict) -> str:
    """'Source: <view ← views ← tables> · <tier> · <reconciled> [checked]'; a guide names its file only."""
    badge = '<span class="src-badge">checked</span>' if source.get("checked") is True else ""
    if source.get("tier") == "guide":
        return f'<div class="src">Source: {code(source.get("guide_file") or "")} · Guide{badge}</div>'
    parts = [("Source: " + chain_html(lineage(source["view"], source.get("base_tables")))) if source.get("view") else "Source"]
    parts.append(escape(tier_words(source.get("tier"))))
    if reconciled_words(source.get("reconciled")):
        parts.append(escape(reconciled_words(source.get("reconciled"))))
    return f'<div class="src">{" · ".join(parts)}{badge}</div>'


def row_id(source: dict, row: dict) -> str:
    """The value that names a row: its row_key value, or the key columns joined with '|' (e.g. 'DS008|2026-12-09')."""
    return "|".join(str(row.get(k)) for k in str(source.get("row_key") or "").split("|"))


def _cell_text(value) -> str:
    """A table value as short text."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return f"{value:,.4g}" if isinstance(value, float) else str(value)


def _table_columns(source: dict, used_cols: list) -> list:
    """Key columns and used columns always; other columns fill up to 5; in the source's own order."""
    keys = [k for k in str(source.get("row_key") or "").split("|") if k]
    order = list(dict.fromkeys(keys + list(source.get("columns") or []) + used_cols))
    keep = list(dict.fromkeys(keys + used_cols))
    keep += [c for c in order if c not in keep][:max(0, TABLE_COLUMNS - len(keep))]
    return [c for c in order if c in keep]


def used_table_html(source: dict, marks: dict, tint: bool = True) -> str:
    """The source rows (only the rows used, max 6); marks = {(row id, column): index} tint the exact cells (colour only).

    In a source whose `reconciled` is mismatch, a figure not tied to a shown figure is written as '–' (it may be withheld).
    tint=False (the executive summary): the same rows and values as plain cells, no colour on cells, rows or headers.
    """
    used_cols = list(dict.fromkeys(c for _, c in marks))
    columns, keys = _table_columns(source, used_cols), str(source.get("row_key") or "").split("|")
    hide = source.get("reconciled") == "mismatch"
    head = "".join(f'<th class="{"used" if tint and c in used_cols else ""}">{escape(str(c))}</th>' for c in columns)
    body = []
    for row in (source.get("rows") or [])[:TABLE_ROWS]:
        rid, cells = row_id(source, row), []
        for c in columns:
            at = marks.get((rid, c))
            text = "–" if hide and at is None and c not in keys else _cell_text(row.get(c))
            style = f' style="background:{colour(at)[1]};box-shadow:inset 3px 0 {colour(at)[0]}"' if tint and at is not None else ""
            cells.append(f"<td{style}>{escape(text)}</td>")
        body.append(f'<tr class="{"used" if tint and any(r == rid for r, _ in marks) else ""}">{"".join(cells)}</tr>')
    return f'<div class="src-wrap"><table class="src-tab"><tr>{head}</tr>{"".join(body)}</table></div>'


def cell_marks(refs: list, source_id: str) -> dict:
    """{(row id, column): index} for one source from refs [{index, source_id, cells: [{row, col, verified}]}]; first wins."""
    marks = {}
    for ref in refs:
        if ref.get("source_id") == source_id:
            for cell in ref.get("cells") or []:
                marks.setdefault((str(cell.get("row")), cell.get("col")), ref["index"])
    return marks


def _trimmed(sql: str) -> str:
    """At most 12 lines of SQL, never the whole of a long query."""
    lines = str(sql).strip().splitlines()
    return "\n".join(lines[:SQL_LINES] + (["..."] if len(lines) > SQL_LINES else []))


def how_html(source: dict, figures: list) -> str:
    """The plain-words block of one source: what it is, where the data comes from, how it is worked out, technical."""
    view = _bare(source.get("view") or "")
    info = SOURCE_TEXT.get(view, {})
    levels = lineage(view, source.get("base_tables")) if view else []
    rows = [f"<h4>{code(view) if view else 'Source'}</h4>"]
    if info.get("what"):
        rows.append(f'<p><span class="k">What it is:</span> {code(view)} is {escape(info["what"])}.</p>')
    if levels:
        files = [f for f in files_of(levels[-1]) if f]
        origin = []
        if any(f != "app" for f in files):
            origin.append("files " + ", ".join(code(f) for f in dict.fromkeys(f for f in files if f != "app")) + f" ({DEMO_CSV})")
        if "app" in files:
            origin.append(f"app tables {APP_ROWS}")
        tail = (" ← " + "; ".join(origin)) if origin else ""
        rows.append(f'<p><span class="k">Where the data comes from:</span> {chain_html(levels)}{tail}.</p>')
    if info.get("how"):
        rows.append(f'<p><span class="k">How it is worked out:</span> {escape(info["how"])}</p>')
    tech = f"view {code(view)}" if view else "no view"
    if figures:
        tech += " · feeds " + ", ".join(code(f) for f in figures)
    rows.append(f'<p><span class="k">Technical:</span> {tech} · {escape(tier_words(source.get("tier")))}</p>')
    return "".join(rows)


def labels_html() -> str:
    """What the small labels mean, written once."""
    return "<h4>What the labels mean</h4>" + "".join(f'<p><span class="k">{escape(k)}:</span> {escape(v)}</p>'
                                                     for k, v in LABELS_EXPLAINED)


def render_how(sources: list, refs: list) -> None:
    """ONE collapsed 'How this was calculated': a plain-words block per source (guides excluded), then the labels."""
    explained = [s for s in sources if s.get("tier") != "guide"]
    if not explained:
        return
    with st.expander("How this was calculated"):
        for source in explained:
            figures = list(dict.fromkeys(c.get("col") for r in refs if r.get("source_id") == source.get("id")
                                         for c in r.get("cells") or []))
            st.html(SOURCE_CSS + f'<div class="how">{how_html(source, figures)}</div>')
            if source.get("sql"):
                st.code(_trimmed(source["sql"]), language="sql")
        st.html(SOURCE_CSS + f'<div class="how">{labels_html()}</div>')


def render_source_panel(sources: list, refs: list, also: tuple = ()) -> None:
    """Legend, one source line per distinct source used (refs, plus ids in `also`) with its used-rows table, then ONE
    collapsed 'How this was calculated'. A guide shows its file name only."""
    by_id = {s.get("id"): s for s in sources or []}
    ids = list(dict.fromkeys([r.get("source_id") for r in refs] + list(also)))
    used = [by_id[i] for i in ids if i in by_id]
    if not used:
        return
    with_table = [s for s in used if s.get("tier") != "guide" and s.get("rows")]
    legend = f'<div class="legend">{LEGEND}</div>' if refs and with_table else ""
    st.html(SOURCE_CSS + legend)
    for source in used:
        st.html(SOURCE_CSS + source_line_html(source))
        if source in with_table:
            st.html(SOURCE_CSS + used_table_html(source, cell_marks(refs, source.get("id"))))
    render_how(used, refs)


def render_summary_sources(sources: list, refs: list, also: tuple = ()) -> None:
    """Executive summary: ONE collapsed 'Sources' with one source line per distinct source used (refs, plus ids in `also`)
    and its used-rows table as plain cells (no colour, no legend), then ONE collapsed 'How this was calculated'."""
    by_id = {s.get("id"): s for s in sources or []}
    ids = list(dict.fromkeys([r.get("source_id") for r in refs] + list(also)))
    used = [by_id[i] for i in ids if i in by_id]
    if not used:
        return
    with st.expander("Sources"):
        for source in used:
            st.html(SOURCE_CSS + source_line_html(source))
            if source.get("tier") != "guide" and source.get("rows"):
                st.html(SOURCE_CSS + used_table_html(source, cell_marks(refs, source.get("id")), tint=False))
    render_how(used, refs)


def _chip(text: str, index: int) -> str:
    strong, light = colour(index)
    return f'<span class="fig" style="background:{light};box-shadow:inset 0 -2px {strong}">{escape(text)}</span>'


def mark_text(text: str, items: list, plain: bool = False) -> str:
    """HTML of `text` with each item's first free match as a small coloured chip followed by its numbered dot.

    items: [(needle, index, note)]. A needle is only matched where it is not part of a longer number or word (so '3'
    never matches inside '1153' or 'DS003'). Only the figure is tinted, never the sentence around it.
    plain=True (the executive summary): the figure stays plain text, no chip and no dot; a note such as 'not verified' stays.
    """
    text, spans = text or "", {}
    for needle, index, note in items:
        if not needle:
            continue
        hit = next((m for m in re.finditer(rf"(?<![\w.]){re.escape(needle)}(?!\w)", text)
                    if m.span() in spans or all(m.end() <= s or m.start() >= e for s, e in spans)), None)
        if hit:
            spans.setdefault(hit.span(), []).append((index, note))
    out, pos = [], 0
    for (start, end), marks in sorted(spans.items()):
        dots = "".join(dict.fromkeys(pointer_dot(i) for i, _ in marks))
        notes = "".join(dict.fromkeys(f' <span class="note">({escape(n)})</span>' for _, n in marks if n))
        figure = escape(text[start:end]) if plain else _chip(text[start:end], marks[0][0]) + dots
        out += [escape(text[pos:start]), figure, notes]
        pos = end
    return "".join(out + [escape(text[pos:])])


# ---------------------------------------------------------------- summary pointers
def _source_order(sources: list) -> dict:
    """{source id: position}; sources are numbered in bullet order (S1, S2, ...)."""
    return {s.get("id"): n for n, s in enumerate(sources or [])}


def withheld_bullets(bullets: list, pointers: list, sources: list) -> set:
    """Bullets that may carry a figure the checker disagreed with (CONTRACT A16: its pointer is simply left out).

    A bullet is withheld when it has a pointer from a source whose `reconciled` is mismatch, or it states a figure (a digit)
    but no pointer survived, or it lies where a mismatched source with no pointer left must sit (by source order). Only a
    summary that has sources is checked; action lines never carry digits.
    """
    if not sources:
        return set()
    order, bad = _source_order(sources), {s.get("id") for s in sources if s.get("reconciled") == "mismatch"}
    where = {}
    for p in pointers or []:
        where.setdefault(p.get("source_id"), []).append(p.get("bullet"))
    hidden = {b for sid in bad for b in where.get(sid, [])}
    hidden |= {i for i, text in enumerate(bullets) if DIGIT.search(text or "") and i not in
               {p.get("bullet") for p in pointers or []}}
    for sid in bad - set(where):                     # lost every pointer: hide the bullets it may sit between
        before = [b for s, bs in where.items() if order.get(s, -1) < order[sid] for b in bs]
        after = [b for s, bs in where.items() if order.get(s, len(order)) > order[sid] for b in bs]
        low, high = (max(before) if before else 0), (min(after) if after else len(bullets) - 1)
        hidden |= set(range(low, high + 1))
    return hidden


def render_summary(bullets: list, pointers: list, sources: list) -> None:
    """Bullets as plain text (no colour, no dots); withheld bullets say so with no number; then ONE collapsed 'Sources'
    (source lines and used-rows tables) and ONE collapsed 'How this was calculated'."""
    hidden = withheld_bullets(bullets, pointers, sources)
    shown = [p for p in pointers or [] if p.get("bullet") not in hidden]
    lines = []
    for i, text in enumerate(bullets):
        if i in hidden:
            lines.append('<span class="note">Could not verify this point, so it is not shown.</span>')
            continue
        mine = [(p.get("text"), n, "not verified" if not_verified(p.get("cells")) else None)
                for n, p in enumerate(shown) if p.get("bullet") == i]
        lines.append(mark_text(text, mine, plain=True))
    st.html(SOURCE_CSS + "".join(f'<div class="ai-text">• {line}</div>' for line in lines))
    refs = [{"index": n, "source_id": p.get("source_id"), "cells": p.get("cells")} for n, p in enumerate(shown)]
    render_summary_sources(sources, refs, also=[s.get("id") for s in sources or [] if s.get("reconciled") == "mismatch"])


# ---------------------------------------------------------------- assistant answers
def _shown_texts(value) -> list:
    """The ways a table value may be written in an answer (71, 1,153, 63.1, 100 for 100.0, 2,126,337)."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        out = [f"{value:,}", str(value), f"{value:g}"]
        if float(value).is_integer():
            out = [f"{value:,.0f}", f"{value:.0f}"] + out
        else:
            out += [f"{value:,.1f}", f"{value:.1f}", f"{value:,.0f}"]
        return list(dict.fromkeys(out))
    return [str(value)]


def _free(span, taken) -> bool:
    return all(span[1] <= s or span[0] >= e for s, e in taken)


def answer_marks(answer: str, sources: list, highlights: list) -> list:
    """[(needle, index, note)] for mark_text-like rendering of an answer: inside each highlight's sentence part, the cell
    values found there (matched by row key + column from the source rows), else the row's name (e.g. 'DS008')."""
    by_id = {s.get("id"): s for s in sources or []}
    spans = []
    for index, h in enumerate(highlights or []):
        seg = (answer or "").find(h.get("text") or "\0")
        if seg < 0:
            continue
        part, source = h["text"], by_id.get(h.get("source_id"), {})
        rows = {row_id(source, r): r for r in source.get("rows") or []}
        note = "not verified" if not_verified(h.get("cells")) else None
        found = []
        for cell in h.get("cells") or []:
            value = rows.get(str(cell.get("row")), {}).get(cell.get("col"))
            for shown in _shown_texts(value):
                hit = next((m.span() for m in re.finditer(rf"(?<![\w.,]){re.escape(shown)}(?![\w]|[.,]\d)", part)
                            if _free((seg + m.start(), seg + m.end()), [(s, e) for s, e, _i, _n in spans + found])), None)
                if hit:
                    found.append((seg + hit[0], seg + hit[1], index, note))
                    break
        if not found:                                  # no value is written in the sentence: mark the row's name
            name = str((h.get("cells") or [{}])[0].get("row", "")).split("|")[0]
            at = part.find(name) if name else -1
            if at >= 0 and _free((seg + at, seg + at + len(name)), [(s, e) for s, e, _i, _n in spans]):
                found.append((seg + at, seg + at + len(name), index, note))
        spans += found
    return spans


def render_spans(text: str, spans: list) -> str:
    """HTML of text with the given (start, end, index, note) spans as chips, each followed by its dot (and note once)."""
    out, pos, noted = [], 0, set()
    for start, end, index, note in sorted(spans):
        tail = f' <span class="note">({escape(note)})</span>' if note and index not in noted else ""
        noted.add(index)
        out += [escape(text[pos:start]), _chip(text[start:end], index), pointer_dot(index), tail]
        pos = end
    return "".join(out + [escape(text[pos:])])


def render_answer(answer: str, sources: list, highlights: list, plain: bool = False) -> None:
    """The answer with only its figures as coloured chips (numbered dot next to each), then the source panel.
    plain=True (the floating chat): no chips, dots or legend, and ONE closed 'Sources' box that also holds how each
    figure was calculated; a 'not verified' note stays beside the sentence it belongs to."""
    if plain:
        notes = [(h.get("text"), n, "not verified") for n, h in enumerate(highlights or []) if not_verified(h.get("cells"))]
        html = mark_text(answer or "", notes, plain=True).replace("\n", "<br>")
    else:
        html = render_spans(answer or "", answer_marks(answer, sources, highlights)).replace("\n", "<br>")
    st.html(SOURCE_CSS + f'<div class="ai-text">{html}</div>')
    if any(s.get("reconciled") == "mismatch" for s in sources or []):
        st.caption("A figure in this answer did not match the check, so it is not highlighted or shown in the table.")
    refs = [{"index": n, "source_id": h.get("source_id"), "cells": h.get("cells")} for n, h in enumerate(highlights or [])]
    if not plain:
        render_source_panel(sources, refs, also=[s.get("id") for s in sources or []])
    elif sources:
        with st.expander("Sources"):
            for source in sources:
                st.html(SOURCE_CSS + source_line_html(source))
                if source.get("tier") != "guide" and source.get("rows"):
                    st.html(SOURCE_CSS + used_table_html(source, cell_marks(refs, source.get("id")), tint=False))
            explained = [s for s in sources if s.get("tier") != "guide"]
            for source in explained:
                figures = list(dict.fromkeys(c.get("col") for r in refs if r.get("source_id") == source.get("id")
                                             for c in r.get("cells") or []))
                st.html(SOURCE_CSS + f'<div class="how"><h4>How this was calculated</h4>{how_html(source, figures)}</div>')
                if source.get("sql"):
                    st.code(_trimmed(source["sql"]), language="sql")
            if explained:
                st.html(SOURCE_CSS + f'<div class="how">{labels_html()}</div>')


# ---------------------------------------------------------------- dashboard: a source on every card, table and chart
def _kind(name: str) -> str:
    """'view', 'app table' or 'table' for a source name."""
    if name.startswith("V_"):
        return "view"
    return "app table" if SOURCE_TEXT.get(name, {}).get("app") else "table"


def dash_source_html(names, note_key: str | None = None, short: bool = False) -> str:
    """'Source: view V_KPI_X · Certified rule' when every name is a V_KPI_* view; anything else says it is read directly
    and is not a certified KPI. Long form adds the chain of each view; a note from DASH_NOTES can follow."""
    names = [names] if isinstance(names, str) else list(names)
    certified = all(n.startswith("V_KPI_") for n in names)
    shown = [f"{_kind(n)} {chain_html(lineage(n)) if (n.startswith('V_') and not short) else code(n)}" for n in names]
    tier = "Certified rule" if certified else "read directly, not a certified KPI"
    note = f" {escape(DASH_NOTES[note_key])}" if note_key else ""
    title = escape(" | ".join(" <- ".join(", ".join(x) for x in lineage(n)) for n in names))
    return f'<div class="kpi-src" title="{title}">Source: {" + ".join(shown)} · {tier}.{note}</div>'


def dash_caption(names, note_key: str | None = None) -> None:
    """The source line under a dashboard table or chart (drawn only when SHOW_SOURCE_LINES is True)."""
    if not SHOW_SOURCE_LINES:
        return
    st.html(SOURCE_CSS + DASHBOARD_CSS + dash_source_html(names, note_key))


def show_email_note(status: str | None) -> None:
    """Say what happened to the email of a message that is already saved (nothing for a message without email)."""
    if status in EMAIL_NOTES:
        level, text = EMAIL_NOTES[status]
        getattr(st, level)(text)


def dm_thread(first: str, second: str) -> str:
    """Thread id of a direct chat (CONTRACT 1.5 format)."""
    return "DM:" + "|".join(sorted((first, second)))


# ---------------------------------------------------------------- group chats (Messages page)
def group_name(thread: dict) -> str:
    """A group thread's name in words, without codes: 'All ASMs', 'TSE team - <name>', 'ASM area - <name>'."""
    thread_id, kind, title = thread["thread_id"], thread.get("kind"), thread["title"]
    if kind == "role":
        return f"All {title}"
    if kind in ("tse_team", "asm_area"):
        leader = thread.get("member_names", {}).get(thread_id.rsplit(":", 1)[1])
        if leader:
            return f"{'TSE team' if kind == 'tse_team' else 'ASM area'} - {leader}"
    return title                                  # a manager's team thread is already "Team of <name>"


def group_choices(viewer: str, threads: dict) -> dict:
    """{thread_id: name} of the group chats the viewer can open, in the order of `threads` ({thread_id: thread}).

    THE ONE PLACE for the group list: when Lane A has a named-groups function, call it here (the viewer is passed for that)."""
    return {thread_id: group_name(thread) for thread_id, thread in threads.items() if not thread_id.startswith("DM:")}


def show_notification(persona_code: str, item: dict) -> None:
    """One notification, with a button to mark it read."""
    key = item["notification_id"]
    with st.container(border=True):
        new = "" if item["is_read"] else " :blue-badge[New]"
        st.markdown(f"**{item['title']}**{new}")
        st.text(item["body"] or "")
        st.caption(item["created_at"])
        if not item["is_read"]:
            st.button("Mark read", key=f"read_{key}", on_click=notifications.mark_read,
                      args=(persona_code, [key]))


@st.fragment(run_every=BELL_REFRESH_SECONDS)
def bell(persona_code: str) -> None:
    """Show the unread count and the notification list; refreshes by itself."""
    unread = notifications.unread_count(persona_code)
    with st.popover(f"🔔 {unread}"):
        items = notifications.list_notifications(persona_code, limit=20)
        if not items:
            st.caption("No notifications")
        if unread:
            st.button("Mark all read", key="read_all", on_click=notifications.mark_read,
                      args=(persona_code,))
        for item in items:
            show_notification(persona_code, item)


@st.dialog("Send a nudge")
def nudge_dialog(persona_code: str, recipient: str | None = None) -> None:
    """Pick someone below you and write a short nudge (with a suggested text, AI polish and Send to Gmail)."""
    from core import drafts          # imported here: core/drafts.py imports this module for the email wording
    people = {p["persona_code"]: p for p in auth.people_below(persona_code)}
    target = st.selectbox(
        "To", list(people), index=list(people).index(recipient) if recipient else None,
        format_func=lambda c: f"{people[c]['persona_name']} ({c}, {people[c]['role']})",
    )
    if target is None:
        st.caption("Choose who to nudge.")
        return
    drafts.draft_box(persona_code, target, "nudge", f"nudge_{persona_code}_{target}",
                     lambda text: a11.send_nudge(persona_code, target, text), "Nudge sent.",
                     prefill=True)


SHELL_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&family=IBM+Plex+Mono:wght@500;600&display=swap');
.stApp{background:#F1F5F9;color:#0F1B3D;font-family:Inter,"Segoe UI",system-ui,sans-serif}
[data-testid="stHeader"],[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"]{display:none}
.stMainBlockContainer{padding:0 2rem 6rem;max-width:none}
.st-key-shell{background:#0F2A6B;margin:0 -2rem .5rem;padding:0 1.25rem;width:calc(100% + 4rem) !important;max-width:none !important;box-sizing:border-box}
.st-key-topbar{padding:10px 0}
.st-key-topbar button{background:transparent;color:#fff;border:1px solid rgba(255,255,255,.4);border-radius:8px;min-height:36px;padding:0 14px}
.st-key-topbar button:hover{background:rgba(255,255,255,.12);border-color:#fff;color:#fff}
.st-key-topbar button p{color:#fff;font-size:13px}
.st-key-tabbar{border-top:1px solid rgba(255,255,255,.14)}
.st-key-tabbar a{text-decoration:none;padding:9px 2px 6px;border-bottom:3px solid transparent;border-radius:0;white-space:nowrap;background:transparent}
.st-key-tabbar a,.st-key-tabbar a p{color:#C9D6F2 !important;font-size:14px}
.st-key-tabbar a:hover,.st-key-tabbar a:hover p,.st-key-tab_on a,.st-key-tab_on a p{color:#fff !important}
.st-key-tab_on a{font-weight:600;border-bottom-color:#38BDF8}
@media (min-width:641px){
.st-key-tabbar [data-testid="stHorizontalBlock"]{gap:24px}
.st-key-tabbar [data-testid="stColumn"]{flex:0 0 auto !important;width:auto !important;min-width:0 !important}
.st-key-topbar [data-testid="stHorizontalBlock"]{gap:12px}
.st-key-topbar [data-testid="stColumn"]{flex:0 0 auto !important;width:auto !important;min-width:0 !important}
.st-key-topbar [data-testid="stColumn"]:first-child{flex:1 1 0 !important}
}
.rtm-brand{display:flex;align-items:center;gap:12px;min-width:0}
.rtm-logo{flex:none;background:#fff;color:#0F2A6B;font:700 14px "Space Grotesk",Inter,sans-serif;border-radius:8px;padding:7px 9px}
.rtm-b1{color:#fff;font-weight:600;font-size:15px;line-height:1.2}
.rtm-b2{color:#9FB4E6;font-size:12px}
.rtm-tag{margin-left:8px;color:#fff;background:rgba(56,189,248,.18);border:1px solid rgba(56,189,248,.55);border-radius:12px;
padding:2px 10px;font:600 11px "IBM Plex Mono",ui-monospace,monospace;letter-spacing:.04em;white-space:nowrap}
.rtm-user{display:flex;align-items:center;gap:9px;justify-content:flex-end;min-width:0}
.rtm-avatar{flex:none;width:34px;height:34px;border-radius:50%;background:#0089CC;color:#fff;font:600 13px Inter,sans-serif;
display:flex;align-items:center;justify-content:center}
.rtm-name{color:#fff;font-size:13px;font-weight:600;line-height:1.2}
.rtm-role{color:#9FB4E6;font:500 11px "IBM Plex Mono",ui-monospace,monospace}
.st-key-asst_fab{position:fixed;right:24px;bottom:24px;z-index:1000;width:auto}
.st-key-asst_fab button{width:64px;height:64px;min-height:64px;padding:0;border:0;border-radius:50%;color:#fff;
background:linear-gradient(135deg,#0F2A6B,#0089CC);box-shadow:0 6px 18px rgba(15,42,107,.38)}
.st-key-asst_fab button:hover{filter:brightness(1.12);color:#fff}
.st-key-asst_fab button div[aria-hidden="true"]{display:none}
.st-key-asst_fab button span{font-size:30px;color:#fff}
.asst-head{background:linear-gradient(100deg,#0F2A6B,#0089CC);color:#fff;border-radius:8px;padding:10px 14px;margin-bottom:6px;
font:600 15px Inter,sans-serif}
.st-key-asst_chips{gap:.3rem}
.st-key-asst_chips button{min-height:30px;padding:3px 12px;border-radius:999px;background:#E8F1FA;border:1px solid #C9DAF0;color:#0F2A6B;
justify-content:flex-start;text-align:left}
.st-key-asst_chips button:hover{background:#DCEBFA;border-color:#0069A8;color:#0F2A6B}
.st-key-asst_chips button p{font-size:12px;line-height:1.25;color:#0F2A6B}
</style>"""
PANEL_WIDTH = 520                              # the floating assistant: px, narrower only when the window is
PANEL_HEIGHT, PANEL_MIN_HEIGHT, PANEL_VH = 780, 420, 86      # 86% of the window, at most 780 px, at least 420 px if it fits
PANEL_BOTTOM, PANEL_TOP_GAP = 100, 12          # it stands above the round button (24 + 64 px) and never leaves the window

# The panel is one column: header and chips at their own size, the chat takes what is left and scrolls by itself, the
# typing box stays at the bottom. Streamlit caps a popover at 70vh with its own scrollbar, so that is overridden here.
_POP = '[data-testid="stPopoverBody"]:has(.st-key-asst_body)'
_ROOM = f"calc(100vh - {PANEL_BOTTOM + PANEL_TOP_GAP}px)"                       # the most the window can give
PANEL_WIDTH_CSS = f"min({PANEL_WIDTH}px,calc(100vw - 2rem))"
PANEL_HEIGHT_CSS = f"min(max({PANEL_MIN_HEIGHT}px,min({PANEL_VH}vh,{PANEL_HEIGHT}px)),{_ROOM})"
PANEL_CSS = f"""<style>
{_POP}{{position:fixed !important;top:auto !important;left:auto !important;right:24px !important;bottom:{PANEL_BOTTOM}px !important;
transform:none !important;box-sizing:border-box !important;width:{PANEL_WIDTH_CSS} !important;min-width:{PANEL_WIDTH_CSS} !important;
max-width:{PANEL_WIDTH_CSS} !important;height:{PANEL_HEIGHT_CSS} !important;max-height:{_ROOM} !important;padding:12px !important;
overflow:hidden !important;display:flex !important;flex-direction:column !important}}
{_POP} div:has(.st-key-asst_body){{display:flex !important;flex-direction:column !important;flex:1 1 0 !important;
min-height:0 !important;height:auto !important;max-height:none !important}}
.st-key-asst_body{{display:flex !important;flex-direction:column !important;flex-wrap:nowrap !important;flex:1 1 0 !important;
min-height:0 !important;height:auto !important;max-height:none !important;overflow:hidden !important;gap:.5rem !important}}
.st-key-asst_body>*{{flex:0 0 auto !important}}
.st-key-asst_body>:has(.st-key-asst_history),.st-key-asst_body .st-key-asst_history{{flex:1 1 0 !important;min-height:0 !important;
height:auto !important;max-height:none !important}}
.st-key-asst_history{{overflow-y:auto !important}}
.st-key-asst_chips{{max-height:clamp(96px,calc(100vh - 640px),190px);overflow-y:auto}}
.st-key-asst_body>:has(.st-key-asst_scroll),.st-key-asst_body .st-key-asst_scroll{{display:none !important}}
</style>"""
SHELL_CSS = SHELL_CSS + PANEL_CSS

# A new answer is shown from its first line. Streamlit keeps the chat at the bottom, so this scrolls it back up: a few
# times, because the answer still grows while it is drawn; the wheel event stops Streamlit's own scroll; a real touch or
# wheel by the user ends it. __TURN__ changes with every answer, so the script runs once per answer.
SCROLL_SCRIPT = """<script>/* answer __TURN__ */
(function () {
  const chat = () => document.querySelector('.st-key-asst_history');
  const show = () => {
    const box = chat();
    const messages = box ? box.querySelectorAll('[data-testid="stChatMessage"]') : [];
    if (!messages.length) return;
    box.dispatchEvent(new Event('wheel'));
    box.scrollTop += messages[messages.length - 1].getBoundingClientRect().top - box.getBoundingClientRect().top - 4;
  };
  const timers = [80, 300, 700, 1300].map((ms) => setTimeout(show, ms));
  const stop = (event) => { if (event.isTrusted) timers.forEach(clearTimeout); };
  const box = chat();
  if (box) ['wheel', 'pointerdown', 'touchstart'].forEach((type) => box.addEventListener(type, stop, { passive: true }));
})();
</script>"""
ASSISTANT_PENDING = "Assistant is being connected"
CHIP_LIMIT = 5                                 # suggested questions shown (ai.intents.suggestions(role, CHIP_LIMIT))
WHY_CHIPS = ("Why are sales low this month?",  # then, for every role, two why-questions that get the six-part answer
             "Why is attendance low this month?")          # (tests/test_assistant_parts.py asks each one for each role)


def _initials(name: str) -> str:
    """'Priya Nair' -> 'PN'."""
    return "".join(w[0] for w in name.split()[:2]).upper() or "?"


def _brand_html() -> str:
    return ('<div class="rtm-brand"><div class="rtm-logo">RTM</div><div><div class="rtm-b1">Smart Route-to-Market</div>'
            '<div class="rtm-b2">General Trade · Sales</div></div>'
            f'<span class="rtm-tag">DEMO DATA · {clock.now_dt():%d %b %Y, %H:%M} IST</span></div>')


def _user_html(user: dict) -> str:
    return (f'<div class="rtm-user"><div class="rtm-avatar">{escape(_initials(user["name"]))}</div><div>'
            f'<div class="rtm-name">{escape(user["name"])}</div>'
            f'<div class="rtm-role">{escape(user["role"])} · {escape(user["persona_code"])}</div></div></div>')


def top_bar(user: dict) -> None:
    """Logo, title, demo tag, Nudge, bell with the unread count, who is logged in and Log out."""
    brand, nudge, notes, who, out = st.columns([6, 1.1, 1, 2.6, 1.1], vertical_alignment="center")
    brand.html(_brand_html())
    with nudge:
        if auth.people_below(user["persona_code"]) and st.button("Nudge"):
            nudge_dialog(user["persona_code"])
    with notes:
        bell(user["persona_code"])
    who.html(_user_html(user))
    with out:
        if st.button("Log out"):
            auth.logout()


def tab_bar(pages: list, current) -> None:
    """One link per page the role may open (the same list as the menu); the current one is underlined."""
    columns = st.columns([1] * len(pages) + [max(1, 12 - len(pages))])
    for column, page in zip(columns, pages):
        with column, st.container(key="tab_on" if current is not None and page.title == current.title else f"tab_{page.title}"):
            st.page_link(page, label=page.title)


def chip_questions(role) -> list:
    """The role's suggested questions from ai.intents and the two why-questions; none when ai.intents has no list for the
    role (it would give GT's)."""
    from ai import intents
    return intents.suggestions(role, CHIP_LIMIT) + list(WHY_CHIPS) if role in intents.SUGGESTIONS else []


def ask_chip(viewer: str, question: str) -> None:
    """Chip callback: only notes the question. It is asked in the draw (answer_chip), never on a plain redraw."""
    st.session_state[f"asst_chip_run_{viewer}"] = question


def answer_chip(viewer: str, reply_to) -> None:
    """Ask the chip clicked on the last run and add its turn to the chat the way ai.assistant_panel.render_chat does
    ({"question", "res"}, session key asst_chat_<viewer>, newest last). The click is forgotten only after the turn is saved,
    so a refresh tick that stops this run earlier leaves it pending for the next run."""
    key = f"asst_chip_run_{viewer}"
    question = st.session_state.get(key)
    if not question:
        return
    res = reply_to(viewer, question)
    st.session_state.setdefault(f"asst_chat_{viewer}", []).append({"question": question, "res": res})
    st.session_state.pop(key, None)


def suggestion_chips(user: dict, reply_to) -> None:
    """The role's suggested questions as small buttons, two to a row, above the chat; a click asks the question."""
    questions = chip_questions(user.get("role"))
    if not questions:
        return
    answer_chip(user["persona_code"], reply_to)
    with st.container(key="asst_chips"):
        st.caption("Try one of these:")
        for start in range(0, len(questions), 2):
            for column, number in zip(st.columns(2, gap="small"), range(start, min(start + 2, len(questions)))):
                column.button(questions[number], key=f"asst_chip_{number}", width="stretch", on_click=ask_chip,
                              args=(user["persona_code"], questions[number]))


def install_parts_drawing(panel) -> None:
    """Put core.assistant_parts.draw around panel.draw_reply, once: the six-part answer and the "Not certified" strip are
    drawn by Lane B without changing ai/assistant_panel.py, whose chat still calls draw_reply for every turn."""
    original = getattr(panel, "draw_reply", None)
    if original is None or getattr(original, "draws_parts", False):
        return
    from core import assistant_parts                      # imported here: assistant_parts imports this module

    def draw_reply(res: dict) -> None:
        assistant_parts.draw(res, original)
    draw_reply.draws_parts = True
    panel.draw_reply = draw_reply


def _assistant_body(user: dict) -> None:
    """The assistant (ai/assistant_panel.py): the role's suggested questions, then the chat; a grey line until that file exists."""
    try:
        from ai.assistant_panel import render_assistant_body, reply_to
    except ModuleNotFoundError as err:
        if err.name not in ("ai", "ai.assistant_panel"):
            raise                                   # a missing library inside the panel is a real error, not "not connected yet"
        st.caption(ASSISTANT_PENDING)
        return
    install_parts_drawing(importlib.import_module("ai.assistant_panel"))
    suggestion_chips(user, reply_to)
    render_assistant_body(user, key_prefix="asst", chat_only=True)
    scroll_to_answer(user["persona_code"])


def scroll_to_answer(viewer: str) -> None:
    """Show the newest answer from its start (SCROLL_SCRIPT); nothing before the first answer."""
    turns = st.session_state.get(f"asst_chat_{viewer}")
    if turns:
        with st.container(key="asst_scroll"):
            st.html(SCROLL_SCRIPT.replace("__TURN__", str(len(turns))), unsafe_allow_javascript=True)


def assistant_button(user: dict) -> None:
    """A round button fixed at the bottom-right; it opens a popover panel (st.popover keeps it open while widgets inside
    rerun the app). The body is drawn only while the panel is open. CSS needs only the st-key-asst_fab class."""
    with st.container(key="asst_fab"):
        panel = st.popover("​", icon=":material/auto_awesome:", help="Smart RTM Assistant", key="asst_pop",
                           on_change="rerun")
        with panel:
            st.html('<div class="asst-head">Smart RTM Assistant</div>')
            if panel.open:
                with st.container(key="asst_body"):              # its size is set by PANEL_CSS
                    _assistant_body(user)


def header(user: dict, pages: list | None = None, current=None) -> None:
    """The shell on every page: top bar, tab row (when `pages` is given), and the floating assistant button."""
    st.html(SHELL_CSS)
    with st.container(key="shell", gap=None):
        with st.container(key="topbar"):
            top_bar(user)
        if pages:
            with st.container(key="tabbar"):
                tab_bar(pages, current)
    assistant_button(user)
