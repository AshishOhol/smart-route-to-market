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
                        legend=alt.Legend(title=None, orient="bottom")))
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
