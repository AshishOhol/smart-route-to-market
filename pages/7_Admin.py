"""Admin page (Head of GT only): demo-clock jobs, advance day, data source."""
import streamlit as st

from core import db
from core.auth import require_login
from engine import clock, jobs
from engine.errors import ContractError

require_login(roles=["GT"])
viewer = st.session_state["persona_code"]
if viewer != "GT001":
    st.error("This page is only for the Head of GT.")
    st.stop()

JOBS = [("0730", "Run 07:30 job"), ("1100", "Run 11:00 job"), ("1900", "Run 19:00 job")]

st.title("Admin")


def show_clock_and_jobs() -> None:
    st.subheader("Demo clock and jobs")
    st.metric("Demo time now", clock.now())
    cols = st.columns(len(JOBS) + 1)
    for col, (job, label) in zip(cols, JOBS):
        if col.button(label, key=f"job_{job}"):
            try:
                st.session_state["admin_result"] = {"title": label, "data": jobs.run_job(job, viewer)}
            except ContractError as err:
                st.session_state["admin_result"] = {"title": label, "error": str(err)}
            st.rerun()
    if cols[-1].button("Advance to next day", key="advance"):
        try:
            st.session_state["admin_result"] = {"title": "Advance to next day", "data": clock.advance_day()}
        except ValueError as err:
            st.session_state["admin_result"] = {"title": "Advance to next day", "error": str(err)}
        st.rerun()
    res = st.session_state.get("admin_result")
    if res:
        if "error" in res:
            st.error(res["error"])
        else:
            st.success(res["title"] + " done")
        if "data" in res:
            st.json(res["data"])


def show_data_source() -> None:
    st.subheader("Data source")
    st.write("Current DB_MODE: **" + db.get_mode() + "**")
    if st.button("Test Snowflake connection"):
        try:
            info = db.test_snowflake()
            st.success(f"Connected. Account {info['account']}, warehouse {info['warehouse']}.")
        except db.DbError as err:
            st.warning(str(err))
    st.markdown(
        "**To switch to Snowflake**\n"
        "1. `pip install -r requirements-snowflake.txt`\n"
        "2. Fill `[snowflake]` in `.streamlit/secrets.toml` (account, user, one of password / private_key_path / token, "
        "role, warehouse, database).\n"
        "3. Run `python -m loader.push_to_snowflake` to copy the tables.\n"
        "4. Set `DB_MODE = \"snowflake\"` and restart the app. `LLM_MODE = \"cortex\"` then becomes available.")


show_clock_and_jobs()
st.divider()
show_data_source()
