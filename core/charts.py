"""Dashboard charts (Altair). Every chart prints its values, so colour is never the only signal."""
import altair as alt
import pandas as pd

# Heat bands: PROPOSED on 8 Dec, to be confirmed by Lane A: green at target or above, amber from 50%, red below.
AMBER_FROM = 0.50
BANDS = ["At target", "50% to target", "Below 50%", "Not working", "No figure"]
FILL = ["#DDF0E4", "#FDF1DD", "#F6CFC9", "#E9EEF3", "#F5F8FA"]
BAR = ["#1E7B47", "#B7700A", "#C0392B", "#6F7D93", "#6F7D93"]
NAVY, BLUE = "#0C0F44", "#008CC9"
REASONS = {"invalid_geofence": "Outside geo-fence", "invalid_too_short": "Too short", "invalid_mock": "Mock GPS"}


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
    text = base.mark_text(dy=-11).encode(text=alt.Text("completion_pct:Q", format=".0%"))
    rule = alt.Chart(pd.DataFrame({"t": [target]})).mark_rule(strokeDash=[4, 3], color=NAVY).encode(y="t:Q")
    return (line + text + rule).properties(height=230)


def heat_map(rows: pd.DataFrame, target: float):
    """DSR by day completion, the value printed in each cell; Leave and Absent are written out."""
    data = rows.assign(day=pd.to_datetime(rows["plan_date"]).dt.strftime("%d %b"),
                       name=rows["persona_name"] + " (" + rows["persona_code"] + ")")
    off = data["day_status"].isin(["Leave", "Absent"])
    data["band"] = [("Not working" if o else band(v, target)) for o, v in zip(off, data["completion_pct"])]
    data["cell"] = [s if o else ("-" if pd.isna(v) else f"{v:.0%}")
                    for o, s, v in zip(off, data["day_status"], data["completion_pct"])]
    base = alt.Chart(data[["day", "name", "band", "cell"]]).encode(
        x=alt.X("day:O", sort=None, title=None, axis=alt.Axis(labelAngle=0, orient="top")),
        y=alt.Y("name:N", title=None, axis=alt.Axis(labelLimit=220)))
    cells = base.mark_rect(stroke="white").encode(
        color=alt.Color("band:N", scale=alt.Scale(domain=BANDS, range=FILL),
                        legend=alt.Legend(title=None, orient="bottom")))
    return (cells + base.mark_text(color=NAVY).encode(text="cell:N")).properties(height=alt.Step(30))


def invalid_reasons(row: pd.Series):
    """Count of invalid visits by reason (one visit can have two reasons)."""
    data = pd.DataFrame({"reason": list(REASONS.values()), "visits": [int(row[c]) for c in REASONS]})
    base = alt.Chart(data).encode(y=alt.Y("reason:N", sort=None, title=None, axis=alt.Axis(labelLimit=160)),
                                  x=alt.X("visits:Q", title="Invalid visits", axis=alt.Axis(tickMinStep=1)))
    return (base.mark_bar(color=BLUE) + base.mark_text(align="left", dx=4).encode(text="visits:Q")
            ).properties(height=alt.Step(34))


def sales_by_month(rows: pd.DataFrame):
    """Invoiced value (bar) against target (tick) per month, in lakh rupees."""
    data = rows.sort_values("month_start")
    data = data.assign(month=pd.to_datetime(data["month_start"]).dt.strftime("%b"),
                       invoiced=data["invoiced_value"] / 1e5, target=data["target_value"] / 1e5)
    data["label"] = [f"{i:.1f} of {t:.1f}" for i, t in zip(data["invoiced"], data["target"])]
    base = alt.Chart(data[["month", "invoiced", "target", "label"]]).encode(
        x=alt.X("month:O", sort=None, title=None, axis=alt.Axis(labelAngle=0)))
    bars = base.mark_bar(color=BLUE).encode(y=alt.Y("invoiced:Q", title="Rs lakh (bar invoiced, line target)"))
    ticks = base.mark_tick(color=NAVY, thickness=3, size=40).encode(y="target:Q")
    text = base.mark_text(dy=-10).encode(y="target:Q", text="label:N")
    return (bars + ticks + text).properties(height=230)
