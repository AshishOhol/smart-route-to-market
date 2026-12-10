"""Dashboard charts (Altair). Every chart prints its values, so colour is never the only signal."""
import altair as alt
import pandas as pd

# Heat bands: green at or above score_target_pct (passed in), amber from 50% to below it, red below 50%.
AMBER_FROM = 0.50
BANDS = ["At target", "50% to target", "Below 50%", "Not working", "No figure"]
FILL = ["#DDF0E4", "#FDF1DD", "#F6CFC9", "#E9EEF3", "#F5F8FA"]
BAR = ["#1E7B47", "#B7700A", "#C0392B", "#6F7D93", "#6F7D93"]
NAVY, BLUE = "#0C0F44", "#008CC9"


def band(value, target: float) -> str:
    """Name of the heat band of a fraction."""
    if value is None or pd.isna(value):
        return "No figure"
    if value >= target:
        return "At target"
    return "50% to target" if value >= AMBER_FROM else "Below 50%"


def score_bars(rows: pd.DataFrame, target: float):
    """Horizontal bars of days at target; rows need name, score (fraction), label."""
    data = rows.assign(score=rows["score"].fillna(0), band=[band(v, target) for v in rows["score"]])
    base = alt.Chart(data).encode(y=alt.Y("name:N", sort=None, title=None, axis=alt.Axis(labelLimit=220)))
    x = alt.X("score:Q", scale=alt.Scale(domain=[0, 1.45]), title="Days at target",
              axis=alt.Axis(format="%", values=[0, 0.25, 0.5, 0.75, 1]))
    bars = base.mark_bar().encode(x=x, color=alt.Color("band:N", scale=alt.Scale(domain=BANDS, range=BAR),
                                                       legend=alt.Legend(title=None, orient="bottom")))
    text = base.mark_text(align="left", dx=4).encode(x="score:Q", text="label:N")
    rule = alt.Chart(pd.DataFrame({"t": [target]})).mark_rule(strokeDash=[4, 3], color=NAVY).encode(x="t:Q")
    return (bars + text + rule).properties(height=alt.Step(30))


def trend(rows: pd.DataFrame, target: float):
    """Daily completion (genuine / planned) with the target line; rows need plan_date, completion_pct."""
    data = rows.dropna(subset=["completion_pct"])
    data = data.assign(day=pd.to_datetime(data["plan_date"]).dt.strftime("%d %b"))
    base = alt.Chart(data).encode(
        x=alt.X("day:O", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("completion_pct:Q", scale=alt.Scale(domain=[0, 1.1]), title="Genuine / planned",
                axis=alt.Axis(format="%")))
    line = base.mark_line(point=True, color=BLUE)
    text = base.mark_text(dy=-11).encode(text=alt.Text("completion_pct:Q", format=".1%"))
    rule = alt.Chart(pd.DataFrame({"t": [target]})).mark_rule(strokeDash=[4, 3], color=NAVY).encode(y="t:Q")
    return (line + text + rule).properties(height=230)


def heat_map(rows: pd.DataFrame, target: float):
    """DSR by day completion, the value printed in each cell; Leave and Absent are written out."""
    data = rows.assign(day=pd.to_datetime(rows["plan_date"]).dt.strftime("%d %b"),
                       name=rows["persona_name"] + " (" + rows["persona_code"] + ")")
    off = data["day_status"].isin(["Leave", "Absent"])
    data["band"] = [("Not working" if o else band(v, target)) for o, v in zip(off, data["completion_pct"])]
    data["cell"] = [s if o else ("-" if pd.isna(v) else f"{v:.1%}")
                    for o, s, v in zip(off, data["day_status"], data["completion_pct"])]
    base = alt.Chart(data[["day", "name", "band", "cell"]]).encode(
        x=alt.X("day:O", sort=None, title=None, axis=alt.Axis(labelAngle=0, orient="top")),
        y=alt.Y("name:N", title=None, axis=alt.Axis(labelLimit=220)))
    cells = base.mark_rect(stroke="white").encode(
        color=alt.Color("band:N", scale=alt.Scale(domain=BANDS, range=FILL),
                        legend=alt.Legend(title=None, orient="bottom", labelColor=NAVY, labelFontSize=12,
                                          symbolType="square", symbolSize=260, symbolStrokeColor=NAVY,
                                          symbolStrokeWidth=1)))
    return (cells + base.mark_text(color=NAVY).encode(text="cell:N")).properties(height=alt.Step(30))


def escalation_bars(rows: pd.DataFrame):
    """Per holder: open and resolved-while-held escalations, with the counts written next to the bar."""
    names = rows["persona_name"] + " (" + rows["persona_code"] + ")"
    kinds = {"received_open": "Open", "received_resolved": "Resolved while held"}
    data = pd.concat([pd.DataFrame({"name": names, "state": label, "count": rows[column]})
                      for column, label in kinds.items()])
    totals = pd.DataFrame({"name": names, "total": rows["received_total"],
                           "label": [f"{o} open · {r} resolved" for o, r in
                                     zip(rows["received_open"], rows["received_resolved"])]})
    order = list(names)
    y = alt.Y("name:N", sort=order, title=None, axis=alt.Axis(labelLimit=220))
    bars = alt.Chart(data).mark_bar().encode(
        y=y, x=alt.X("count:Q", title="Escalations", axis=alt.Axis(tickMinStep=1)),
        color=alt.Color("state:N", scale=alt.Scale(domain=list(kinds.values()), range=["#C0392B", "#146882"]),
                        legend=alt.Legend(title=None, orient="bottom")))
    text = alt.Chart(totals).mark_text(align="left", dx=4).encode(y=y, x="total:Q", text="label:N")
    return (bars + text).properties(height=alt.Step(30))


# ---------------------------------------------------------------- AI page: key numbers under the summary
ATTENDANCE_KINDS = {"present": "Present", "absent": "Absent", "leave": "Leave"}
ATTENDANCE_COLOURS = ["#146882", "#C0392B", "#B7700A"]


def _person_name(row: dict) -> str:
    return f"{row['persona_name']} ({row['persona_code']})"


# Source line of every Score level: kpi_children reads V_KPI_SUMMARY; its direct inputs per sql/04_kpi_views.sql.
SCORE_SOURCE = {"id": "score", "tier": "certified", "view": "V_KPI_SUMMARY",
                "base_tables": ["V_DSR_DAY", "V_TSE_DAY", "HIERARCHY_MASTER", "CONFIG_THRESHOLD"]}


# ---------------------------------------------------------------- MOCK sources: REMOVE BEFORE PUSH (the only place)
# Off unless SRTM_MOCK_SOURCES=1. Gives the summary pointers/sources and the answer sources/highlights the shape the
# CONTRACT will define, built from real engine rows, so the panel can be seen in the browser before the backend lands.
MOCK_STATUSES = ["verified", "verified", "not_verified", "withheld", "verified"]


def mock_sources_on() -> bool:
    """True only when SRTM_MOCK_SOURCES=1 is set in the environment."""
    import os
    return os.environ.get("SRTM_MOCK_SOURCES") == "1"


def mock_summary(viewer: str, res: dict) -> dict:
    """The summary with mock pointers (one per bullet) and one certified source of real DSR rows; unchanged if it has pointers."""
    from engine import kpi
    if res.get("pointers"):
        return res
    dsrs = kpi.kpi_people(viewer, "DSR")
    columns = ["persona_code", "persona_name", "score_pct", "genuine_done", "planned_done"]
    source = {"id": "S1", "tier": "certified", "path": "engine/kpi.py", "view": "V_KPI_SUMMARY",
              "base_tables": SCORE_SOURCE["base_tables"], "checked": True, "reconciled": True,
              "logic": "Score = completed working days at or above the 66% target, divided by completed working days.",
              "sql": "SELECT persona_code, persona_name, score_pct, genuine_done, planned_done\nFROM APP.V_KPI_SUMMARY\n"
                     "WHERE role = 'DSR' -- scoped by V_SCOPE ...", "guide_file": None, "columns": columns,
              "row_key": "persona_code", "rows": [{c: r[c] for c in columns} for r in dsrs]}
    pointers = [{"text": b, "status": MOCK_STATUSES[i % 5], "source_id": "S1",
                 "cells": [{"row": dsrs[i % len(dsrs)]["persona_code"], "col": "score_pct"}] if dsrs else []}
                for i, b in enumerate(res.get("bullets") or [])]
    return {**res, "pointers": pointers, "sources": [source]}


def _mock_highlight(answer: str, row: dict, key: str) -> list:
    """One highlight: the first number of the first row that is written in the answer (else cells only)."""
    for col, value in row.items():
        if isinstance(value, (int, float)) and col != key:
            texts = [str(value), f"{value:,}", f"{value:.1%}", f"{value:.0%}", f"{value:,.0f}"]
            found = next((t for t in texts if t in (answer or "")), "")
            return [{"text": found, "source_id": "A1", "cells": [{"row": row[key], "col": col}]}]
    return []


# "Who missed their target this week?" (intent:missed_target): each answer figure -> the cell it comes from.
MISSED_TARGET_FIGURES = [("66%", "target"), ("DS008", "genuine_visits"), ("1 day", "completion_pct")]


def mock_missed_target(res: dict) -> dict:
    """The missed-target answer as a certified V_DSR_DAY source; the answer's figures tint their cells in the missed rows."""
    rows = res.get("table") or []
    source = {"id": "A1", "tier": "certified", "path": "ai/intents.py", "view": "V_DSR_DAY",
              "base_tables": ["VISIT_LOG", "JOURNEY_PLAN", "PLAN_HEADER", "ATTENDANCE_LOG", "HIERARCHY_MASTER",
                              "CONFIG_THRESHOLD"], "checked": True, "reconciled": True, "guide_file": None,
              "logic": "A day is missed when genuine visits are below the target (66% of the day's planned outlets). "
                       "Completed working days this week only; today is still in progress and is not counted.",
              "sql": "SELECT d.persona_code, d.plan_date, d.planned, d.genuine_visits, d.target, d.completion_pct\n"
                     "FROM APP.V_DSR_DAY d JOIN APP.V_SCOPE sc ON sc.persona_code = d.persona_code\n"
                     "WHERE ... AND NOT d.target_met ...",
              "columns": ["persona_code", "planned", "genuine_visits", "target", "completion_pct"],
              "row_key": "persona_code", "rows": rows}
    highlights = [{"text": text if text in (res.get("answer") or "") else "", "source_id": "A1",
                   "cells": [{"row": r["persona_code"], "col": col} for r in rows]}
                  for text, col in MISSED_TARGET_FIGURES]
    return {**res, "sources": [source], "highlights": highlights if rows else []}


def mock_answer(res: dict) -> dict:
    """An assistant answer with mock sources/highlights: missed target, model SQL -> table source, rule book -> guide file."""
    import re
    if res.get("sources") or "error" in res:
        return res
    if res.get("source") == "intent:missed_target":
        return mock_missed_target(res)
    if str(res.get("source") or "").startswith("rag:"):
        return {**res, "sources": [{"id": "A1", "tier": "guide", "guide_file": res["source"][4:]}], "highlights": []}
    if res.get("source") != "sql" or not res.get("table"):
        return res
    rows, view = res["table"], re.search(r"\bV_[A-Z_]+", res.get("sql") or "")
    key = next(iter(rows[0]))
    source = {"id": "A1", "tier": "model", "view": view.group(0) if view else "a view", "base_tables": None,
              "checked": False, "reconciled": False, "logic": "A query written by the model on the views, scoped to your team.",
              "sql": "\n".join((res.get("sql") or "").splitlines()[:6]) + "\n...", "columns": list(rows[0]),
              "row_key": key, "rows": rows}
    return {**res, "sources": [source], "highlights": _mock_highlight(res.get("answer"), rows[0], key)}
# ---------------------------------------------------------------- end of MOCK


TARGET_WORDS = {True: "On target", False: "Below target", None: "No score yet"}


def score_level(viewer: str, person: str | None = None) -> pd.DataFrame:
    """One hierarchy level for the Score tab: engine kpi_children of `person` (default the viewer); no score is computed here.

    Columns code, name, role, level, score, label, status (On target / Below target / No score yet), has_team. .attrs: target (None when nobody reports to the person) and
    path (breadcrumb codes viewer -> person; empty when nobody reports to the person). Raises NotFound / NotAllowed.
    """
    from engine import kpi
    rows = kpi.kpi_children(viewer, person)
    score = pd.DataFrame([{"code": r["persona_code"], "name": f"{r['name']} ({r['persona_code']})", "role": r["role"],
                           "level": r["level"], "score": r["score_pct"],
                           "label": "no score yet" if r["score_pct"] is None else f"{r['score_pct']:.1%}",
                           "status": TARGET_WORDS[r["on_target"]], "has_team": bool(r["has_children"])} for r in rows],
                         columns=["code", "name", "role", "level", "score", "label", "status", "has_team"])
    score.attrs["target"] = rows[0]["target_pct"] if rows else None
    score.attrs["path"] = [p["persona_code"] for p in rows[0]["path"]] if rows else []
    return score


def summary_frames(viewer: str) -> dict:
    """The numbers behind the charts, read through engine/kpi.py; empty frames when none.

    Keys: score (the viewer's direct reports, see score_level), attendance, escalations, sales (DSRs: name, achievement, label).
    """
    from engine import kpi
    score = score_level(viewer)
    days = [r for r in kpi.attendance_today(viewer) if r["role"] == "DSR"]
    attendance = pd.DataFrame([{"name": _person_name(r), "present": r["present_days"], "absent": r["absent_days"],
                                "leave": r["leave_days"], "late": r["late_days"]} for r in days],
                              columns=["name", "present", "absent", "leave", "late"])
    escalations = pd.DataFrame([c for c in kpi.escalation_counts(viewer) if c["received_total"]])
    sales = [r for r in kpi.sales_by_person(viewer, "dsr") if r["achievement_pct"] is not None]
    sales = pd.DataFrame([{"name": _person_name(r), "achievement": float(r["achievement_pct"]),
                           "label": f"{r['achievement_pct']:.1%} · {r['invoiced_value']:,.0f} of {r['target_value']:,.0f}"}
                          for r in sales], columns=["name", "achievement", "label"])
    return {"score": score, "attendance": attendance, "escalations": escalations, "sales": sales}


def attendance_bars(rows: pd.DataFrame):
    """Per person: present, absent and leave days this month as one stacked bar; the absent, leave and late counts are written at its end."""
    data = pd.concat([pd.DataFrame({"name": rows["name"], "state": label, "days": rows[column]})
                      for column, label in ATTENDANCE_KINDS.items()])
    ends = pd.DataFrame({"name": rows["name"], "total": rows[list(ATTENDANCE_KINDS)].sum(axis=1),
                         "label": [f"{a} absent · {l} leave · {t} late" for a, l, t in
                                   zip(rows["absent"], rows["leave"], rows["late"])]})
    y = alt.Y("name:N", sort=list(rows["name"]), title=None, axis=alt.Axis(labelLimit=220))
    bars = alt.Chart(data).mark_bar().encode(
        y=y, x=alt.X("days:Q", title="Days this month", axis=alt.Axis(tickMinStep=1)),
        color=alt.Color("state:N", scale=alt.Scale(domain=list(ATTENDANCE_KINDS.values()), range=ATTENDANCE_COLOURS),
                        legend=alt.Legend(title=None, orient="bottom")))
    text = alt.Chart(ends).mark_text(align="left", dx=4).encode(y=y, x="total:Q", text="label:N")
    return (bars + text).properties(height=alt.Step(30))


def sales_bars(rows: pd.DataFrame):
    """Per DSR: invoiced value as a share of the month's target; the dashed line is 100% of the month's target."""
    y = alt.Y("name:N", sort=list(rows["name"]), title=None, axis=alt.Axis(labelLimit=220))
    top = max(1.0, float(rows["achievement"].max()))
    bars = alt.Chart(rows).mark_bar(color=BLUE).encode(
        y=y, x=alt.X("achievement:Q", scale=alt.Scale(domain=[0, top * 1.8]), title="Share of the month's target",
                     axis=alt.Axis(format="%", values=[0, 0.25, 0.5, 0.75, 1])))
    text = alt.Chart(rows).mark_text(align="left", dx=4).encode(y=y, x="achievement:Q", text="label:N")
    rule = alt.Chart(pd.DataFrame({"t": [1.0]})).mark_rule(strokeDash=[4, 3], color=NAVY).encode(x="t:Q")
    return (bars + text + rule).properties(height=alt.Step(30))
