"""Messages page: direct, team and group threads, @ tags, nudges, send as email."""
import streamlit as st

from core import auth, ui
from engine import accounts, messages
from engine.errors import ContractError

GROUP_KINDS = ("role", "tse_team", "asm_area")
BADGE_COLOUR = {"Nudge": "orange", "Reply": "blue"}


def thread_list(me: str) -> dict:
    """{thread_id: thread}: existing threads, plus a direct chat for each contact."""
    threads = {t["thread_id"]: t for t in messages.chat_threads(me)}
    for contact in accounts.chat_contacts(me):
        thread_id = ui.dm_thread(me, contact["persona_code"])
        threads.setdefault(thread_id, {"thread_id": thread_id,
                                       "title": f"Chat with {contact['persona_name']}"})
    return threads


def choose_thread(user: dict) -> dict | None:
    """Pick an existing thread or start a direct chat."""
    threads = thread_list(user["persona_code"])

    def label(thread_id: str) -> str:
        title, kind = threads[thread_id]["title"], threads[thread_id].get("kind", "dm")
        if kind in GROUP_KINDS:
            return f"{title} (Group)"
        return f"{title} ({'Team' if kind == 'team' else 'Direct'}, {thread_id.split(':')[1]})"

    chosen = st.selectbox("Chat", list(threads), index=None, format_func=label, key="thread")
    return threads.get(chosen)


def member_names(me: str, thread_id: str) -> dict:
    """{code: name} of the other people in a thread."""
    return {m["persona_code"]: m["persona_name"]
            for m in messages.thread_members(thread_id, me) if m["persona_code"] != me}


def show_messages(user: dict, thread_id: str) -> None:
    """Messages of the open thread; nudges and the replies to them are marked."""
    sent = messages.list_messages(thread_id, user["persona_code"])
    if not sent:
        st.caption("No messages yet.")
    for message in sent:
        with st.container(border=True):
            colour = BADGE_COLOUR.get(message["type"])
            badge = f" :{colour}-badge[{message['type']}]" if colour else ""
            st.markdown(f"**{message['sender_name']}**{badge}")
            st.text(message["body"])
            st.caption(message["created_at"])


def write_box(user: dict, thread: dict) -> None:
    """Message form with an @ picker and Send as email."""
    me, thread_id = user["persona_code"], thread["thread_id"]
    names = member_names(me, thread_id)
    sent_key = f"sent_{thread_id}"
    key = f"{thread_id}_{st.session_state.get(sent_key, 0)}"  # changes only after a successful send
    with st.form(f"write_{thread_id}"):
        body = st.text_area("Message", key=f"body_{key}")
        tags = st.multiselect("@ Tag people", list(names), key=f"tags_{key}",
                              format_func=lambda c: f"{names[c]} ({c})")
        email = st.checkbox("Send as email", key=f"email_{key}")
        if not st.form_submit_button("Send"):
            return
    if not body.strip():
        st.error("Write a message.")
        return
    missing = [f"@{c}" for c in tags if f"@{c}" not in body.upper()]
    try:
        result = messages.send_message(me, thread_id, " ".join(missing + [body]), email)
    except ContractError as error:
        st.error(str(error))
        return
    st.session_state["email_status"] = result.get("email_status")
    st.session_state[sent_key] = st.session_state.get(sent_key, 0) + 1
    st.rerun()


def show_email_status() -> None:
    """Say what happened to the email of the message just sent."""
    status = st.session_state.pop("email_status", None)
    if status == "Sent":
        st.success("Message sent and emailed to the test inbox.")
    elif status == "Skipped":
        st.warning("Message sent. Email skipped: email isn't configured.")
    elif status == "Failed":
        st.error("Message sent, but the email failed.")


def main() -> None:
    """Thread picker, messages and the write box."""
    user = auth.require_login(auth.PAGES["messages"][2])
    st.title("Messages")
    show_email_status()
    if auth.people_below(user["persona_code"]) and st.button("New nudge"):
        ui.nudge_dialog(user["persona_code"])
    thread = choose_thread(user)
    if thread:
        show_messages(user, thread["thread_id"])
        if "SYSTEM" in thread["thread_id"].removeprefix("DM:").split("|"):
            st.caption("System messages can't be replied to.")
        else:
            write_box(user, thread)


main()
