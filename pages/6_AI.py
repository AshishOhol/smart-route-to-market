"""AI page (leaders): the saved executive summary and the question box draw first; the summary is written only on a click."""
import streamlit as st

from ai.assistant_panel import render_assistant_body
from core import charts, ui
from core.auth import require_login
from engine.errors import NotAllowed, NotFound

ALLOWED_ROLES = ["GT", "CH", "RSM"]          # PROJECT_BRIEF section 5: Head of GT, Cluster Head, RSM
user = require_login(roles=ALLOWED_ROLES)
role = (user or {}).get("role") or st.session_state.get("role")     # require_login returns the user dict
if role not in ALLOWED_ROLES:                                       # in case require_login does not filter by role
    st.error("The AI page is for the Head of GT, Cluster Heads and RSMs.")
    st.stop()
viewer = st.session_state["persona_code"]
DRILL_KEY, DRILL_GEN = f"ai_drill_{viewer}", f"ai_drill_gen_{viewer}"


def drill_path() -> list:
    """Codes drilled into below the viewer on the Score tab (empty = the viewer's direct reports)."""
    return st.session_state.setdefault(DRILL_KEY, [])


def drill_to(path: list) -> None:
    """Move the Score tab to another level (codes below the viewer); new button keys so no old click re-fires."""
    st.session_state[DRILL_KEY] = path
    st.session_state[DRILL_GEN] = st.session_state.get(DRILL_GEN, 0) + 1


def draw_breadcrumb(crumbs: list, path: list, tag: str) -> None:
    """Breadcrumb as buttons (one click jumps to that level; the current level is not a button) and Back."""
    cells = st.columns([1.2] * len(crumbs) + [max(1.0, 8 - 1.2 * len(crumbs)), 1], vertical_alignment="center")
    for depth, (cell, code) in enumerate(zip(cells, crumbs)):
        label = code if depth == 0 else f"> {code}"
        if depth == len(crumbs) - 1:
            cell.markdown(f"**{label}**")
        else:
            cell.button(label, key=f"drill_crumb_{tag}_{depth}", type="tertiary", on_click=drill_to, args=(path[:depth],))
    if path:
        cells[-1].button("Back", key=f"drill_back_{tag}", on_click=drill_to, args=(path[:-1],))


def draw_level_list(level, path: list, tag: str) -> None:
    """The people at this level, worst score first: name, role, score and target status in words, Open team if they have one."""
    for row in level.itertuples():
        name, role, score, status, action = st.columns([4, 1.4, 1.6, 2, 1.6], vertical_alignment="center")
        name.write(row.name)
        role.caption(row.level)
        score.write(row.label)
        status.write(row.status)
        if row.has_team:
            action.button("Open team", key=f"drill_open_{tag}_{row.code}", on_click=drill_to, args=(path + [row.code],))


def draw_score_tab(where: str) -> None:
    """The Score tab, one hierarchy level at a time: breadcrumb, source line (when ui.SHOW_SOURCE_LINES), display-only bars, and the people list."""
    path = drill_path()
    try:
        level = charts.score_level(viewer, path[-1] if path else None)
    except (NotFound, NotAllowed) as err:          # someone outside the team: say so, go back to the first level
        st.error(f"{err}. Showing your direct reports again.")
        drill_to([])
        path, level = [], charts.score_level(viewer)
    tag = f"{where}_{st.session_state.get(DRILL_GEN, 0)}"
    draw_breadcrumb(level.attrs["path"] or [viewer] + path, path, tag)
    if ui.SHOW_SOURCE_LINES:
        st.html(ui.SOURCE_CSS + ui.source_line_html(charts.SCORE_SOURCE))
    if level.empty:
        st.caption("Nobody reports to this person.")
        return
    st.altair_chart(charts.score_bars(level, level.attrs["target"]), width="stretch")
    st.caption(f"The dashed line is the {level.attrs['target']:.0%} score target (days at target).")
    draw_level_list(level, path, tag)


def draw_charts(where: str) -> None:
    """Key numbers as charts under the summary: live numbers, so they are the same for an AI or a template summary."""
    st.caption("Charts show live numbers (the saved summary may be older); on Score, press Open team to go down a level "
               "and use Back or the breadcrumb to go up.")
    frames = charts.summary_frames(viewer)
    tabs = st.tabs(["Score", "Attendance", "Escalations", "Sales"])
    attendance, escalations, sales = (frames[k] for k in ("attendance", "escalations", "sales"))
    with tabs[0]:
        draw_score_tab(where)
    for tab, frame, empty, make in (
            (tabs[1], attendance, "No attendance in your team.", charts.attendance_bars),
            (tabs[2], escalations, "No escalations in your team.", charts.escalation_bars),
            (tabs[3], sales, "No sales targets in your team this month.", charts.sales_bars)):
        with tab:
            if frame.empty:
                st.caption(empty)
            else:
                st.altair_chart(make(frame), width="stretch")


st.title("AI")
render_assistant_body({"persona_code": viewer, "role": role}, key_prefix="page")
st.divider()
st.subheader("Charts")
draw_charts("saved")
