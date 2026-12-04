"""Messages page: direct and team threads, @ tags, nudges, send as email."""
import streamlit as st

from core import api, auth, ui


def thread_list(me: str) -> dict:
    """{thread_id: thread}: existing threads, plus a direct chat for each contact."""
    threads = {t["thread_id"]: t for t in api.chat_threads(me)}
    for contact in api.chat_contacts(me):
        thread_id = api.dm_thread(me, contact["persona_code"])
        threads.setdefault(thread_id, {"thread_id": thread_id, "members": [me, contact["persona_code"]],
                                       "title": f"Chat with {contact['persona_name']}"})
    return threads


def choose_thread(user: dict) -> dict | None:
    """Pick an existing thread or start a direct chat."""
    threads = thread_list(user["persona_code"])

    def label(thread_id: str) -> str:
        kind = "Team" if thread_id.startswith("TEAM:") else "Direct"
        return f"{threads[thread_id]['title']} ({kind}, {thread_id.split(':')[1]})"

    chosen = st.selectbox("Chat", list(threads), index=None, format_func=label, key="thread")
    return threads.get(chosen)


def member_names(me: str, thread: dict) -> dict:
    """{code: name} of the other people in a thread."""
    others = [c for c in thread["members"] if c != me]
    if thread["thread_id"].startswith("TEAM:"):
        names = api.team_members(me, thread["thread_id"].split(":")[1])
    else:
        names = {c: thread["title"].removeprefix("Chat with ") for c in others}
    return {c: names.get(c, c) for c in others}


def show_messages(user: dict, thread_id: str) -> None:
    """Messages of the open thread; nudges are marked as a separate type."""
    messages = api.list_messages(thread_id, user["persona_code"])
    if not messages:
        st.caption("No messages yet.")
    for message in messages:
        with st.container(border=True):
            badge = " :orange-badge[Nudge]" if message["msg_type"] == "Nudge" else ""
            st.markdown(f"**{message['sender_name']}**{badge}")
            st.text(message["body"])
            st.caption(message["created_at"])


def write_box(user: dict, thread: dict) -> None:
    """Message form with an @ picker and Send as email."""
    me, thread_id = user["persona_code"], thread["thread_id"]
    names = member_names(me, thread)
    with st.form(f"write_{thread_id}", clear_on_submit=False):
        body = st.text_area("Message")
        tags = st.multiselect("@ Tag people", list(names),
                              format_func=lambda c: f"{names[c]} ({c})")
        email = st.checkbox("Send as email")
        if not st.form_submit_button("Send"):
            return
    if not body.strip():
        st.error("Write a message.")
        return
    missing = [f"@{c}" for c in tags if f"@{c}" not in body.upper()]
    try:
        result = api.send_message(me, thread_id, " ".join(missing + [body]), email)
    except api.ContractError as error:
        st.error(str(error))
        return
    st.session_state["email_status"] = result.get("email_status")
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
    if api.people_below(user["persona_code"]) and st.button("New nudge"):
        ui.nudge_dialog(user["persona_code"])
    thread = choose_thread(user)
    if thread:
        show_messages(user, thread["thread_id"])
        write_box(user, thread)


main()
