"""AI page (leaders): executive summary on top, then ask a question. Pages only display; logic is in ai/."""
import pandas as pd
import streamlit as st

from ai.ask import ai_ask
from ai.summary import ai_summary
from core.auth import require_login
from engine.errors import ContractError

ALLOWED_ROLES = ["GT", "CH", "RSM"]          # PROJECT_BRIEF section 5: Head of GT, Cluster Head, RSM
user = require_login(roles=ALLOWED_ROLES)
role = (user or {}).get("role") or st.session_state.get("role")     # require_login returns the user dict
if role not in ALLOWED_ROLES:                                       # in case require_login does not filter by role
    st.error("The AI page is for the Head of GT, Cluster Heads and RSMs.")
    st.stop()
viewer = st.session_state["persona_code"]

EXAMPLES = ["Which DSRs missed the 66% target most often in December?",
            "How many invalid visits did each DSR have in December?",
            "What is the geo-fence rule?"]


def numbers_table(numbers: dict) -> pd.DataFrame:
    """The input numbers per DSR as a table (shown under the summary, and instead of it when the AI text is rejected)."""
    return pd.DataFrame.from_dict(numbers.get("dsrs", {}), orient="index").rename_axis("DSR").reset_index()


def show_summary() -> None:
    st.subheader("Executive summary")
    refresh = st.button("Refresh summary")
    key = f"ai_summary_{viewer}"
    if refresh or key not in st.session_state:
        try:
            with st.spinner("Writing the summary..."):
                st.session_state[key] = ai_summary(viewer, refresh=refresh)
        except ContractError as err:
            st.session_state[key] = {"error": str(err), "numbers": getattr(err, "numbers", None)}
    res = st.session_state[key]
    if "error" in res:
        st.error(res["error"])
        if res["numbers"]:
            st.caption("The numbers behind the summary (month to date):")
            st.dataframe(numbers_table(res["numbers"]), hide_index=True)
        return
    if res.get("notice"):
        st.warning(res["notice"])
    for bullet in res["bullets"]:
        st.markdown(f"- {bullet}")
    st.caption(f"Generated {res['generated_at']}" + (" (saved)" if res["cached"] else ""))
    if res.get("fallback"):
        st.caption("The numbers behind the summary (month to date):")
        st.dataframe(numbers_table(res["numbers"]), hide_index=True)
        return
    with st.expander("Numbers used"):
        st.dataframe(numbers_table(res["numbers"]), hide_index=True)


def show_ask() -> None:
    st.subheader("Ask a question")
    st.caption("About your team's numbers or about the rules. Examples: " + " | ".join(EXAMPLES))
    with st.form("ask_form"):
        question = st.text_input("Your question")
        sent = st.form_submit_button("Ask")
    key = f"ai_answer_{viewer}"
    if sent:
        try:
            with st.spinner("Thinking..."):
                st.session_state[key] = ai_ask(viewer, question)
        except ContractError as err:
            st.session_state[key] = {"error": str(err)}
    res = st.session_state.get(key)
    if not res:
        return
    if "error" in res:
        st.error(res["error"])
        return
    st.write(res["answer"])
    if res["source"]:
        st.caption("Source: " + res["source"])
    if res["table"]:
        st.dataframe(pd.DataFrame(res["table"]), hide_index=True)
    if res["sql"]:
        with st.expander("Show SQL"):
            st.code(res["sql"], language="sql")


st.title("AI")
show_summary()
st.divider()
show_ask()
