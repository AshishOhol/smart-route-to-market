"""Shared screen pieces: header, notification bell, nudge dialog, dashboard cards."""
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

# Dashboard colour tokens and card style. Status is always written as text too, never colour alone.
DASHBOARD_CSS = """<style>
:root{--surface:#FFFFFF;--sunk:#F5F8FA;--ink:#111A3A;--ink2:#43506A;--ink3:#6F7D93;--line:#D9E2EA;
--r:#C0392B;--r-s:#FBE9E7;--a:#B7700A;--a-s:#FDF1DD;--g:#1E7B47;--g-s:#E4F3EA;}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:6px;padding:9px 11px;min-height:96px;
font-family:"Segoe UI",system-ui,sans-serif;color:var(--ink)}
.kpi-title{font-size:11.5px;color:var(--ink2)}
.kpi-value{font-size:19px;font-weight:600;font-variant-numeric:tabular-nums}
.kpi-sub{font-size:11px;color:var(--ink3)}
.kpi-status{display:inline-block;font-size:11px;border-radius:12px;padding:1px 8px;margin-top:4px}
.kpi-g{color:var(--g);background:var(--g-s)}
.kpi-a{color:var(--a);background:var(--a-s)}
.kpi-r{color:var(--r);background:var(--r-s)}
.kpi-wait{background:var(--sunk);border-style:dashed;color:var(--ink3)}
.kpi-src{font-size:10px;color:var(--ink3);margin-top:4px}
</style>"""


def dashboard_css() -> None:
    """Add the dashboard styles to the page."""
    st.html(DASHBOARD_CSS)


def kpi_card(title: str, value: str, sub: str = "", status: tuple | None = None, view: str | None = None) -> None:
    """One figure; status is (colour "g" | "a" | "r", label); view: the V_KPI_* view behind it, written as a small source line."""
    chip = f'<div class="kpi-status kpi-{status[0]}">{escape(status[1])}</div>' if status else ""
    src = f'<div class="kpi-src">Source: {escape(view)} · {TIER_WORDS["certified"]}</div>' if view else ""
    st.html(f'<div class="kpi"><div class="kpi-title">{escape(title)}</div>'
            f'<div class="kpi-value">{escape(value)}</div><div class="kpi-sub">{escape(sub)}</div>{chip}{src}</div>')


def waiting_card(title: str, why: str) -> None:
    """A box for a figure that has no data source yet; it never shows a number."""
    st.html(f'<div class="kpi kpi-wait"><div class="kpi-title">{escape(title)}</div>'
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
             view="V_KPI_SUMMARY")


# ---------------------------------------------------------------- AI source panel: where a pointer or answer came from
# One colour per pointer, by pointer order (max 4): dot / exact-cell colour (strong) and the number is always written too.
POINTER_COLOURS = [("#1F6FB2", "#CFE2F3"), ("#B5560B", "#F8DCC4"), ("#2E7D4F", "#D3EBDC"), ("#7B4BA8", "#E4D7F0")]
TIER_WORDS = {"certified": "Certified rule", "model": "Model-written query, not certified", "guide": "Guide"}
TABLE_ROWS, TABLE_COLUMNS = 6, 5
SOURCE_CSS = """<style>
.src{font-family:"Segoe UI",system-ui,sans-serif;font-size:12px;color:#43506A;margin:2px 0}
.src b{color:#111A3A}.src-badge{font-size:11px;border-radius:10px;padding:0 7px;margin-left:6px;color:#1E7B47;background:#E4F3EA}
.src-tab{border-collapse:collapse;font-size:11.5px;font-family:"Segoe UI",system-ui,sans-serif;color:#111A3A;margin:4px 0}
.src-tab th,.src-tab td{border:1px solid #D9E2EA;padding:2px 7px;text-align:left;font-variant-numeric:tabular-nums}
.src-tab th{background:#F5F8FA;font-weight:600}.src-tab th.used{background:#EAF1F7}.src-tab tr.used td{background:#F7FAFC}
.dot{display:inline-block;min-width:15px;height:15px;border-radius:8px;color:#fff;font-size:10px;line-height:15px;
text-align:center;font-weight:600;margin-right:4px;font-family:"Segoe UI",system-ui,sans-serif}
.note{font-size:11px;color:#6F7D93;font-style:italic}
</style>"""


def colour(index: int) -> tuple:
    """(strong, light) colour of the pointer at this position (0-based); wraps after 4."""
    return POINTER_COLOURS[index % len(POINTER_COLOURS)]


def pointer_dot(index: int) -> str:
    """HTML of a numbered colour dot for the pointer at this position (0-based)."""
    return f'<span class="dot" style="background:{colour(index)[0]}">{index + 1}</span>'


def source_line_html(source: dict) -> str:
    """'<view> · built from <tables> · <tier in words> [checked]'; a guide shows its file name only."""
    tier = TIER_WORDS.get(source.get("tier"), "Source")
    if source.get("tier") == "guide":
        return f'<div class="src">Source: <b>{escape(str(source.get("guide_file") or ""))}</b> · {tier}</div>'
    parts = [f'Source: <b>{escape(str(source.get("view") or ""))}</b>']
    if source.get("base_tables"):
        parts.append("built from " + escape(", ".join(source["base_tables"])))
    badge = '<span class="src-badge">checked</span>' if source.get("checked") is True else ""
    return f'<div class="src">{" · ".join(parts + [tier])}{badge}</div>'


def _cell_text(value) -> str:
    """A table value as short text (floats to 4 significant figures)."""
    if value is None:
        return "-"
    return f"{value:,.4g}" if isinstance(value, float) else str(value)


def used_table_html(source: dict, marks: dict) -> str:
    """Only the rows used (max 6) and at most 5 columns; marks = {(row key, column): pointer index} colour the exact cells."""
    key = source.get("row_key")
    used_keys = list(dict.fromkeys(r for r, _ in marks))
    used_cols = list(dict.fromkeys(c for _, c in marks))
    order = list(dict.fromkeys([key] + list(source.get("columns") or []) + used_cols))
    keep = list(dict.fromkeys([key] + used_cols))                         # the key and used columns always stay
    keep += [c for c in order if c not in keep][:max(0, TABLE_COLUMNS - len(keep))]
    columns = [c for c in order if c in keep]                             # in the source's own column order
    rows = [r for k in used_keys for r in (source.get("rows") or []) if str(r.get(key)) == str(k)][:TABLE_ROWS]
    head = "".join(f'<th class="{"used" if c in used_cols else ""}">{escape(str(c))}</th>' for c in columns)
    body = []
    for row in rows:
        cells = []
        for c in columns:
            at = marks.get((str(row.get(key)), c))
            style = f' style="background:{colour(at)[1]};box-shadow:inset 3px 0 {colour(at)[0]}"' if at is not None else ""
            tag = f'<sup>{at + 1}</sup>' if at is not None else ""
            cells.append(f"<td{style}>{escape(_cell_text(row.get(c)))}{tag}</td>")
        body.append(f'<tr class="used">{"".join(cells)}</tr>')
    return f'<table class="src-tab"><tr>{head}</tr>{"".join(body)}</table>'


def cell_marks(refs: list, source_id: str) -> dict:
    """{(row key, column): pointer index} for one source, from refs [{index, source_id, cells: [{row, col}]}]; first wins."""
    marks = {}
    for ref in refs:
        if ref.get("source_id") == source_id:
            for cell in ref.get("cells") or []:
                marks.setdefault((str(cell["row"]), cell["col"]), ref["index"])
    return marks


def render_source_panel(sources: list, refs: list) -> None:
    """Per distinct source the refs use: one source line, the used-rows table, and 'How this was calculated' (collapsed)."""
    by_id = {s["id"]: s for s in sources or []}
    used = [by_id[i] for i in dict.fromkeys(r.get("source_id") for r in refs) if i in by_id]
    if not used:
        return
    st.html(SOURCE_CSS)
    for source in used:
        st.html(source_line_html(source))
        if source.get("tier") == "guide":
            continue
        marks = cell_marks(refs, source["id"])
        if marks and source.get("rows"):
            st.html(used_table_html(source, marks))
        if source.get("logic") or source.get("sql"):
            with st.expander("How this was calculated"):
                if source.get("logic"):
                    st.caption(source["logic"])
                if source.get("sql"):
                    st.code(source["sql"], language="sql")


def pointer_html(index: int, pointer: dict) -> str:
    """One summary pointer with its dot; withheld shows only a note (never a number); not_verified keeps a small note."""
    if pointer.get("status") == "withheld":
        return f'{pointer_dot(index)}<span class="note">Could not verify this point, so it is not shown.</span>'
    note = ' <span class="note">(not verified)</span>' if pointer.get("status") == "not_verified" else ""
    return f'{pointer_dot(index)}{escape(pointer.get("text") or "")}{note}'


def render_pointers(pointers: list) -> list:
    """Draw the pointers with dots; returns their refs for render_source_panel (withheld ones are left out)."""
    st.html(SOURCE_CSS + "".join(f'<div style="margin:3px 0;font-size:15px">{pointer_html(i, p)}</div>'
                                 for i, p in enumerate(pointers)))
    return [{"index": i, "source_id": p.get("source_id"), "cells": p.get("cells")}
            for i, p in enumerate(pointers) if p.get("status") != "withheld" and p.get("source_id")]


def highlight_html(text: str, highlights: list) -> str:
    """The answer text with each highlight's first match tinted in its pointer colour and numbered (matched by text in the answer only)."""
    text, spans = text or "", []
    for index, item in enumerate(highlights or []):         # first free match of each highlight in the plain text
        needle, start = item.get("text") or "", 0
        while needle and (at := text.find(needle, start)) >= 0:
            if all(at >= e or at + len(needle) <= s for s, e, _ in spans):
                spans.append((at, at + len(needle), index))
                break
            start = at + 1
    out, pos = [], 0
    for start, end, index in sorted(spans):
        strong, light = colour(index)
        out += [escape(text[pos:start]), f'<span style="background:{light};border-bottom:2px solid {strong};padding:0 2px">'
                f'{escape(text[start:end])}<sup>{index + 1}</sup></span>']
        pos = end
    return f'<div style="font-size:15px">{"".join(out + [escape(text[pos:])])}</div>'


def render_answer_sources(answer: str, sources: list, highlights: list) -> None:
    """An assistant answer with highlighted numbers, then the source panel for the sources it cites."""
    st.html(SOURCE_CSS + highlight_html(answer, highlights))
    refs = [{"index": i, "source_id": h.get("source_id"), "cells": h.get("cells")} for i, h in enumerate(highlights or [])]
    cited = {r["source_id"] for r in refs}
    refs += [{"index": len(refs), "source_id": s["id"], "cells": []} for s in sources or [] if s["id"] not in cited]
    render_source_panel(sources, refs)


def show_email_note(status: str | None) -> None:
    """Say what happened to the email of a message that is already saved (nothing for a message without email)."""
    if status in EMAIL_NOTES:
        level, text = EMAIL_NOTES[status]
        getattr(st, level)(text)


def dm_thread(first: str, second: str) -> str:
    """Thread id of a direct chat (CONTRACT 1.5 format)."""
    return "DM:" + "|".join(sorted((first, second)))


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


def header(user: dict) -> None:
    """Show name, role, demo time, nudge button, bell and logout."""
    info, nudge, notes, out = st.columns([6, 2, 2, 2], vertical_alignment="center")
    with info:
        st.markdown(f"**{user['name']}** · {user['role']} · {user['persona_code']}")
        st.caption(f"Demo time: {clock.now_dt():%d %b %Y, %H:%M} IST")
    with nudge:
        if auth.people_below(user["persona_code"]) and st.button("Nudge"):
            nudge_dialog(user["persona_code"])
    with notes:
        bell(user["persona_code"])
    with out:
        if st.button("Log out"):
            auth.logout()
    st.divider()
