"""Shared screen pieces: header, notification bell, nudge dialog, dashboard cards."""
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
    src = f'<div class="kpi-src">Source: {escape(view)} · {tier_words("certified")}</div>' if view else ""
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


# ---------------------------------------------------------------- AI source panel (CONTRACT 3.10 addendum A16)
# One colour per pointer / highlight, by order (4 colours, then they repeat); its number is always written too.
POINTER_COLOURS = [("#1F6FB2", "#CFE2F3"), ("#B5560B", "#F8DCC4"), ("#2E7D4F", "#D3EBDC"), ("#7B4BA8", "#E4D7F0")]
TIER_WORDS = {"certified": "Certified rule", "rule": "Fixed rule, not recomputed",
              "model": "Model-written query, not certified", "guide": "Guide"}
RECONCILED_WORDS = {"independent": "recomputed independently", "re-derivation": "recomputed with the same logic",
                    "none": "not recomputed", "not_verified": "the check could not run",
                    "mismatch": "a figure did not match the check and is withheld"}
TABLE_ROWS, TABLE_COLUMNS, SQL_LINES = 6, 5, 12
SOURCE_CSS = """<style>
.src{font-family:"Segoe UI",system-ui,sans-serif;font-size:12px;color:#43506A;margin:2px 0}
.src b{color:#111A3A}.src-badge{font-size:11px;border-radius:10px;padding:0 7px;margin-left:6px;color:#1E7B47;background:#E4F3EA}
.src-tab{border-collapse:collapse;font-size:11.5px;font-family:"Segoe UI",system-ui,sans-serif;color:#111A3A;margin:2px 0 8px}
.src-tab th,.src-tab td{border:1px solid #D9E2EA;padding:2px 7px;text-align:left;font-variant-numeric:tabular-nums}
.src-tab th{background:#F5F8FA;font-weight:600}.src-tab th.used{background:#EAF1F7}.src-tab tr.used td{background:#F7FAFC}
.dot{display:inline-block;min-width:15px;height:15px;border-radius:8px;color:#fff;font-size:10px;line-height:15px;
text-align:center;font-weight:600;margin:0 2px;font-family:"Segoe UI",system-ui,sans-serif;vertical-align:1px}
.note{font-size:11px;color:#6F7D93;font-style:italic}
.ai-text{font-size:15px;margin:3px 0;line-height:1.6}
</style>"""
DIGIT = re.compile(r"\d")


def colour(index: int) -> tuple:
    """(strong, light) colour of the pointer / highlight at this position (0-based); repeats after 4."""
    return POINTER_COLOURS[index % len(POINTER_COLOURS)]


def pointer_dot(index: int) -> str:
    """HTML of a numbered colour dot for the pointer / highlight at this position (0-based)."""
    return f'<span class="dot" style="background:{colour(index)[0]}">{index + 1}</span>'


def tier_words(tier) -> str:
    """The tier in plain words; an unknown value is written as it is."""
    return TIER_WORDS.get(tier, str(tier or "Unknown tier"))


def reconciled_words(value) -> str:
    """The five-value `reconciled` text in plain words; an unknown value is written as it is."""
    return RECONCILED_WORDS.get(value, str(value)) if value else ""


def not_verified(cells) -> bool:
    """True when any cell says its check could not run (cell `verified` is not_verified)."""
    return any(c.get("verified") == "not_verified" for c in cells or [])


def source_line_html(source: dict) -> str:
    """'Source: <view> · built from <tables> · <tier> · <reconciled> [checked]'; a guide names its file only."""
    badge = '<span class="src-badge">checked</span>' if source.get("checked") is True else ""
    if source.get("tier") == "guide":
        return f'<div class="src">Source: <b>{escape(str(source.get("guide_file") or ""))}</b> · Guide{badge}</div>'
    parts = [f'Source: <b>{escape(str(source["view"]))}</b>'] if source.get("view") else ["Source"]
    if source.get("base_tables"):
        parts.append("built from " + escape(", ".join(map(str, source["base_tables"]))))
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


def used_table_html(source: dict, marks: dict) -> str:
    """The source rows (only the rows used, max 6); marks = {(row id, column): index} colour the exact cells.

    In a source whose `reconciled` is mismatch, a figure not tied to a shown pointer is written as '–' (it may be withheld).
    """
    used_cols = list(dict.fromkeys(c for _, c in marks))
    columns, keys = _table_columns(source, used_cols), str(source.get("row_key") or "").split("|")
    hide = source.get("reconciled") == "mismatch"
    head = "".join(f'<th class="{"used" if c in used_cols else ""}">{escape(str(c))}</th>' for c in columns)
    body = []
    for row in (source.get("rows") or [])[:TABLE_ROWS]:
        rid, cells = row_id(source, row), []
        for c in columns:
            at = marks.get((rid, c))
            text = "–" if hide and at is None and c not in keys else _cell_text(row.get(c))
            if at is None:
                cells.append(f"<td>{escape(text)}</td>")
            else:
                strong, light = colour(at)
                cells.append(f'<td style="background:{light};box-shadow:inset 3px 0 {strong}">{escape(text)}{pointer_dot(at)}</td>')
        used = any(r == rid for r, _ in marks)
        body.append(f'<tr class="{"used" if used else ""}">{"".join(cells)}</tr>')
    return f'<table class="src-tab"><tr>{head}</tr>{"".join(body)}</table>'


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


def render_source_panel(sources: list, refs: list, also: tuple = ()) -> None:
    """One source line per distinct source used (refs, plus ids in `also`), its used-rows table, then ONE collapsed
    'How this was calculated' with each source's logic and trimmed SQL. A guide shows its file name only."""
    by_id = {s.get("id"): s for s in sources or []}
    ids = list(dict.fromkeys([r.get("source_id") for r in refs] + list(also)))
    used = [by_id[i] for i in ids if i in by_id]
    if not used:
        return
    st.html(SOURCE_CSS)
    for source in used:
        st.html(source_line_html(source))
        if source.get("tier") != "guide" and source.get("rows"):
            st.html(used_table_html(source, cell_marks(refs, source.get("id"))))
    explained = [s for s in used if s.get("tier") != "guide" and (s.get("logic") or s.get("sql"))]
    if explained:
        with st.expander("How this was calculated"):
            for source in explained:
                st.caption(f"{source.get('view') or 'Source'}: {source.get('logic') or ''}")
                if source.get("sql"):
                    st.code(_trimmed(source["sql"]), language="sql")


def mark_text(text: str, items: list) -> str:
    """HTML of `text` with each item's first free match tinted and followed by its numbered dot (and a note if given).

    items: [(needle, index, note)]; the same needle twice gets one tint and both dots. A needle is only matched where it
    is not part of a longer number or word (so '3' never matches inside '1153' or 'DS003').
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
        strong, light = colour(marks[0][0])
        dots = "".join(pointer_dot(i) for i, _ in marks)
        notes = "".join(f' <span class="note">({escape(n)})</span>' for _, n in marks if n)
        out += [escape(text[pos:start]), f'<span style="background:{light};border-bottom:2px solid {strong};padding:0 2px">'
                f'{escape(text[start:end])}</span>{dots}{notes}']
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
    """Bullets with their figures tinted and numbered; withheld bullets say so with no number; then the source panel."""
    hidden = withheld_bullets(bullets, pointers, sources)
    shown = [p for p in pointers or [] if p.get("bullet") not in hidden]
    lines = []
    for i, text in enumerate(bullets):
        if i in hidden:
            lines.append('<span class="note">Could not verify this point, so it is not shown.</span>')
            continue
        mine = [(p.get("text"), n, "not verified" if not_verified(p.get("cells")) else None)
                for n, p in enumerate(shown) if p.get("bullet") == i]
        lines.append(mark_text(text, mine))
    st.html(SOURCE_CSS + "".join(f'<div class="ai-text">• {line}</div>' for line in lines))
    refs = [{"index": n, "source_id": p.get("source_id"), "cells": p.get("cells")} for n, p in enumerate(shown)]
    render_source_panel(sources, refs, also=[s.get("id") for s in sources or [] if s.get("reconciled") == "mismatch"])


# ---------------------------------------------------------------- assistant answers
def render_answer(answer: str, sources: list, highlights: list) -> None:
    """The answer with each highlight tinted and numbered (a note when its check could not run), then the source panel."""
    items = [(h.get("text"), n, "not verified" if not_verified(h.get("cells")) else None)
             for n, h in enumerate(highlights or [])]
    html = "<br>".join(mark_text(line, items) for line in (answer or "").split("\n"))
    st.html(SOURCE_CSS + f'<div class="ai-text">{html}</div>')
    if any(s.get("reconciled") == "mismatch" for s in sources or []):
        st.caption("A figure in this answer did not match the check, so it is not highlighted or shown in the table.")
    refs = [{"index": n, "source_id": h.get("source_id"), "cells": h.get("cells")} for n, h in enumerate(highlights or [])]
    render_source_panel(sources, refs, also=[s.get("id") for s in sources or []])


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
