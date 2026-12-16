"""Beat map: today's planned outlets on a map, coloured by visit status. Pages only display."""
import pandas as pd
import streamlit as st

from core import auth
from engine import beat_map
from engine.errors import ContractError

try:
    import pydeck
except ImportError:                       # fall back to the plain Streamlit map
    pydeck = None

CACHE_SECONDS = 30
ALL = "All beats"
STATUS = {"visited": ("Visited", "#1E9E5A", [30, 158, 90]), "missed": ("Missed", "#D64545", [214, 69, 69]),
          "invalid": ("Invalid", "#E08A00", [224, 138, 0]), "pending": ("Pending", "#7A8699", [122, 134, 153])}
MANAGERS = ("GT", "CH", "RSM", "ASM")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def load_map(viewer_code: str, person_code: str) -> dict:
    """The one beat_map call of a page load, kept 30 seconds per viewer and person."""
    return beat_map.beat_map(viewer_code, person_code)


def totals_line(counts: dict) -> str:
    """'Visited 3 · Missed 1 · Pending 5 · Invalid 0'."""
    order = ("visited", "missed", "pending", "invalid")
    return " · ".join(f"{STATUS[k][0]} {counts[k]}" for k in order)


def beat_table(beats: list, with_owner: bool) -> pd.DataFrame:
    """One row per beat: name, owner and role (managers), a count per status, outlets."""
    rows = []
    for b in beats:
        row = {"Beat": b["beat_name"]}
        if with_owner:
            row.update({"Owner": b["owner_name"], "Role": b["owner_role"]})
        row.update({"Visited": b["counts"]["visited"], "Missed": b["counts"]["missed"],
                    "Pending": b["counts"]["pending"], "Invalid": b["counts"]["invalid"],
                    "Outlets": b["counts"]["outlets"]})
        rows.append(row)
    return pd.DataFrame(rows)


def outlet_frame(beats: list) -> pd.DataFrame:
    """The outlets of the chosen beats as one table (names only), with a colour per status."""
    rows = []
    for b in beats:
        for o in b["outlets"]:
            label, hexcolour, rgb = STATUS[o["status"]]
            rows.append({"Beat": b["beat_name"], "Stop": o["plan_seq"], "Outlet": o["outlet_name"],
                         "Class": o["outlet_class"], "Status": label, "Reason": o["miss_reason"] or "",
                         "Source": o["source"], "Closed for good": "Yes" if o["permanently_closed"] else "",
                         "latitude": o["latitude"], "longitude": o["longitude"], "colour": hexcolour, "rgb": rgb})
    return pd.DataFrame(rows)


def draw_map(pins: pd.DataFrame) -> None:
    """Pins coloured by status: pydeck with an outlet-name tooltip, else st.map."""
    if pydeck is None:
        st.map(pins, latitude="latitude", longitude="longitude", color="colour", size=25)
        return
    layer = pydeck.Layer("ScatterplotLayer", data=pins[["Outlet", "Status", "latitude", "longitude", "rgb"]],
                         get_position=["longitude", "latitude"], get_fill_color="rgb", get_radius=40,
                         radius_min_pixels=5, pickable=True)
    view = pydeck.ViewState(latitude=float(pins["latitude"].mean()), longitude=float(pins["longitude"].mean()), zoom=12)
    st.pydeck_chart(pydeck.Deck(layers=[layer], initial_view_state=view,
                                tooltip={"text": "{Outlet}\n{Status}"}))


def legend() -> str:
    """A one-line colour key."""
    return " · ".join(f"<span style='color:{c}'>●</span> {n}" for n, c, _ in STATUS.values())


def show(beats: list) -> None:
    """Map and outlet table for the chosen beats."""
    frame = outlet_frame(beats)
    if frame.empty:
        st.info("No outlets planned for this selection today.")
        return
    pins = frame.dropna(subset=["latitude", "longitude"])
    if pins.empty:
        st.info("None of these outlets has a location, so there is nothing to draw.")
    else:
        draw_map(pins)
    st.markdown(legend(), unsafe_allow_html=True)
    st.dataframe(frame.drop(columns=["latitude", "longitude", "colour", "rgb"]), hide_index=True, width="stretch")


def main() -> None:
    """Totals, the beat list, a beat filter (default all) and the map."""
    user = auth.require_login(auth.PAGES["beat_map"][2])
    st.title("Beat map")
    try:
        data = load_map(user["persona_code"], user["persona_code"])
    except ContractError as error:
        st.error(str(error) or "The beat map could not be loaded.")
        return
    st.caption(f"Demo date {data['as_of']} · {data['counts']['outlets']} outlets")
    st.markdown(f"**{totals_line(data['counts'])}**"
                + (f" · No location {data['counts']['without_location']}" if data["counts"]["without_location"] else ""))
    beats = data["beats"]
    if not beats:
        st.info("No beats are planned for today.")
        return
    st.dataframe(beat_table(beats, user["role"] in MANAGERS), hide_index=True, width="stretch")
    names = [f"{b['beat_name']} · {b['owner_name']}" for b in beats]
    pick = st.selectbox("Show", [ALL] + names) if len(beats) > 1 else ALL
    show(beats if pick == ALL else [beats[names.index(pick)]])


main()
