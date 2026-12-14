"""Dashboard charts (Altair). Every chart prints its values, so colour is never the only signal."""
import altair as alt
import pandas as pd

# Heat bands: green at or above score_target_pct (passed in), amber from 50% to below it, red below 50%.
AMBER_FROM = 0.50
BANDS = ["At target", "50% to target", "Below 50%", "Not working", "No figure"]
# Design "Direction F": status green / amber / red, blue for neutral series, navy for target lines.
FILL = ["#D9EFE2", "#FBEFC4", "#F5D4CF", "#E6EBF2", "#F1F5F9"]
BAR = ["#1F7A4D", "#E0A100", "#C0392B", "#8A94A6", "#8A94A6"]
NAVY, BLUE = "#0F2A6B", "#0069A8"
GRID, MUTED, INK = "#E3E8F0", "#5B6577", "#0F1B3D"
FONT = "Inter, Segoe UI, sans-serif"


def styled(chart):
    """The shared look: light grid, muted readable labels, no frame. Applied to the finished chart (same data and marks)."""
    return (chart.configure_view(strokeWidth=0)
            .configure_axis(gridColor=GRID, domainColor=GRID, tickColor=GRID, labelColor=MUTED, titleColor=MUTED,
                            labelFont=FONT, titleFont=FONT, labelFontSize=12, titleFontSize=12, titleFontWeight="normal")
            .configure_legend(labelColor=INK, labelFont=FONT, labelFontSize=12, symbolType="square")
            .configure_text(color=INK, font=FONT, fontSize=12))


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
    return styled((bars + text + rule).properties(height=alt.Step(30)))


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
    return styled((line + text + rule).properties(height=230))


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
    return styled((cells + base.mark_text(color=INK).encode(text="cell:N")).properties(height=alt.Step(30)))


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
        color=alt.Color("state:N", scale=alt.Scale(domain=list(kinds.values()), range=["#C0392B", "#0069A8"]),
                        legend=alt.Legend(title=None, orient="bottom")))
    text = alt.Chart(totals).mark_text(align="left", dx=4).encode(y=y, x="total:Q", text="label:N")
    return styled((bars + text).properties(height=alt.Step(30)))


# ---------------------------------------------------------------- AI page: key numbers under the summary
ATTENDANCE_KINDS = {"present": "Present", "absent": "Absent", "leave": "Leave"}
ATTENDANCE_COLOURS = ["#0069A8", "#C0392B", "#E0A100"]


def _person_name(row: dict) -> str:
    return f"{row['persona_name']} ({row['persona_code']})"


# Source line of every Score level: kpi_children reads V_KPI_SUMMARY (its chain comes from core/ui.py SOURCE_TEXT).
SCORE_SOURCE = {"id": "score", "tier": "certified", "view": "V_KPI_SUMMARY"}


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
    return styled((bars + text).properties(height=alt.Step(30)))


def sales_bars(rows: pd.DataFrame):
    """Per DSR: invoiced value as a share of the month's target; the dashed line is 100% of the month's target."""
    y = alt.Y("name:N", sort=list(rows["name"]), title=None, axis=alt.Axis(labelLimit=220))
    top = max(1.0, float(rows["achievement"].max()))
    bars = alt.Chart(rows).mark_bar(color=BLUE).encode(
        y=y, x=alt.X("achievement:Q", scale=alt.Scale(domain=[0, top * 1.8]), title="Share of the month's target",
                     axis=alt.Axis(format="%", values=[0, 0.25, 0.5, 0.75, 1])))
    text = alt.Chart(rows).mark_text(align="left", dx=4).encode(y=y, x="achievement:Q", text="label:N")
    rule = alt.Chart(pd.DataFrame({"t": [1.0]})).mark_rule(strokeDash=[4, 3], color=NAVY).encode(x="t:Q")
    return styled((bars + text + rule).properties(height=alt.Step(30)))
