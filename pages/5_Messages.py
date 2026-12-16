"""Messages page: group chats and one-to-one chats (a dropdown each), @ tags, nudges, send as email."""
import streamlit as st

from core import a11, auth, drafts, ui
from engine import accounts, messages
from engine.errors import ContractError

BADGE_COLOUR = {"Nudge": "orange", "Reply": "blue"}


def thread_list(me: str) -> dict:
    """{thread_id: thread}: existing threads, plus a direct chat for each contact."""
    threads = {t["thread_id"]: t for t in messages.chat_threads(me)}
    for contact in accounts.chat_contacts(me):
        thread_id = ui.dm_thread(me, contact["persona_code"])
        threads.setdefault(thread_id, {"thread_id": thread_id,
                                       "title": f"Chat with {contact['persona_name']}"})
    return threads


def person_choices(me: str, threads: dict) -> dict:
    """{thread_id: 'Name (ROLE)'} of the one-to-one chats, in the order of `threads`."""
    roles = {c["persona_code"]: c["role"] for c in accounts.chat_contacts(me)}
    choices = {}
    for thread_id, thread in threads.items():
        if not thread_id.startswith("DM:"):
            continue
        other = next(code for code in thread_id.removeprefix("DM:").split("|") if code != me)
        name = "System messages" if other == "SYSTEM" else thread["title"].removeprefix("Chat with ")
        choices[thread_id] = f"{name} ({roles[other]})" if other in roles else name
    return choices


def clear_choice(key: str) -> None:
    """Dropdown callback: one chat is open at a time, so picking in one dropdown empties the other."""
    st.session_state[key] = None


def choose_thread(user: dict) -> dict | None:
    """Pick a group chat or a one-to-one chat."""
    me = user["persona_code"]
    threads = thread_list(me)
    groups, people = ui.group_choices(me, threads), person_choices(me, threads)
    left, right = st.columns(2)
    left.selectbox("Group chat", list(groups), index=None, format_func=groups.get, key="thread_group",
                   placeholder="Choose a group", on_change=clear_choice, args=("thread_dm",))
    right.selectbox("One-to-one chat", list(people), index=None, format_func=people.get, key="thread_dm",
                    placeholder="Choose a person", on_change=clear_choice, args=("thread_group",))
    return threads.get(st.session_state.get("thread_group") or st.session_state.get("thread_dm"))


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


def reply_context(me: str, thread_id: str) -> tuple:
    """('nudge_reply', nudge_id) when I have an unanswered nudge in this direct chat, else ('chat', None)."""
    waiting = [m for m in messages.list_messages(thread_id, me)
               if m["type"] == "Nudge" and m["recipient"] == me and m["acknowledged_at"] is None]
    return ("nudge_reply", waiting[-1]["message_id"]) if waiting else ("chat", None)


def dm_box(user: dict, thread_id: str) -> None:
    """Direct chat: the draft box, pre-filled once with the suggested text; a waiting nudge is answered as a nudge reply."""
    me = user["persona_code"]
    other = next(code for code in thread_id.removeprefix("DM:").split("|") if code != me)
    context, nudge_id = reply_context(me, thread_id)
    send = ((lambda text: a11.reply_to_nudge(me, nudge_id, text)) if nudge_id
            else (lambda text: a11.send_message(me, thread_id, text)))
    drafts.draft_box(me, other, context, f"dm_{me}_{thread_id}", send, "Message sent.", nudge_id=nudge_id,
                     prefill=True, rerun=True)


def forget_left_thread(me: str, thread_id: str) -> None:
    """Switching thread resets the box of the thread just left (a cleared box is cleared only until you switch)."""
    last = st.session_state.get("draft_thread")
    if last and last != thread_id and last.startswith("DM:"):
        drafts.forget(f"dm_{me}_{last}")
    st.session_state["draft_thread"] = thread_id


def write_box(user: dict, thread: dict) -> None:
    """Group threads keep the form with an @ picker and Send as email; direct chats get the draft box."""
    if thread["thread_id"].startswith("DM:"):
        dm_box(user, thread["thread_id"])
        return
    group_box(user, thread)


def group_box(user: dict, thread: dict) -> None:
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
    ui.show_email_note(st.session_state.pop("email_status", None))


def main() -> None:
    """Thread picker, messages and the write box."""
    user = auth.require_login(auth.PAGES["messages"][2])
    st.title("Messages")
    drafts.show_flash()
    show_email_status()
    if auth.people_below(user["persona_code"]) and st.button("New nudge"):
        ui.nudge_dialog(user["persona_code"])
    thread = choose_thread(user)
    forget_left_thread(user["persona_code"], thread["thread_id"] if thread else None)
    if thread:
        show_messages(user, thread["thread_id"])
        if "SYSTEM" in thread["thread_id"].removeprefix("DM:").split("|"):
            st.caption("System messages can't be replied to.")
        else:
            write_box(user, thread)


main()
