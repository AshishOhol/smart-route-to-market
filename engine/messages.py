"""Nudges, chat threads, @mentions and Send as email (CONTRACT 3.6). No Streamlit imports."""
import re

from core import db
from engine import accounts, clock, emailer, notifications
from engine._util import fetch, fetch_one, insert_once, next_id
from engine.errors import BadInput, NotAllowed, NotFound

MENTION = re.compile(r"@([A-Za-z]{2,3}\d{3})")


def _name(code: str) -> str:
    r = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code])
    return r["persona_name"] if r else ("System" if code == "SYSTEM" else code)


def _dm(a: str, b: str) -> str:
    """Thread id of a 1:1 chat: the two codes sorted."""
    x, y = sorted([a, b])
    return f"DM:{x}|{y}"


def _members(thread_id: str) -> list:
    """Persona codes in a thread (DM: the two; TEAM:<manager>: manager + direct reports)."""
    if thread_id.startswith("DM:") and "|" in thread_id:
        return thread_id[3:].split("|")
    if thread_id.startswith("TEAM:"):
        boss = thread_id[5:]
        rows = fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE reports_to = ?", [boss])
        if not rows:
            raise NotFound(f"No team for {boss}")
        return [boss] + [r["persona_code"] for r in rows]
    raise BadInput(f"Bad thread id {thread_id}")


def _assert_member(thread_id: str, viewer: str) -> list:
    members = _members(thread_id)
    if viewer not in members:
        raise NotAllowed("You are not in this conversation")
    return members


# ---------------------------------------------------------------- nudges
def send_nudge(sender_code, recipient_code, body) -> dict:
    """Nudge someone strictly below (SYSTEM may nudge anyone): MESSAGES row + a Nudge notification."""
    if not body or not str(body).strip():
        raise BadInput("A nudge needs text")
    if sender_code != "SYSTEM" and not fetch_one(
            "SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ? AND persona_code <> viewer_code",
            [sender_code, recipient_code]):
        raise NotAllowed("You can only nudge people below you")
    mid, thread = next_id("MS", "APP.MESSAGES", "message_id"), _dm(sender_code, recipient_code)
    insert_once("APP.MESSAGES", {"message_id": mid, "thread_id": thread, "msg_type": "Nudge", "sender": sender_code,
                                 "recipient": recipient_code, "body": body.strip(), "mentions": None,
                                 "created_at": clock.now(), "acknowledged_at": None, "sent_as_email": False,
                                 "email_id": None}, ["message_id"])
    notifications.add(recipient_code, "Nudge", f"Nudge from {_name(sender_code)}", body.strip(), "Message", mid)
    return {"message_id": mid, "thread_id": thread, "msg_type": "Nudge", "sender": sender_code,
            "recipient": recipient_code, "acknowledged_at": None}


def acknowledge_nudge(message_id, persona_code) -> dict:
    """Recipient acknowledges a nudge (also marks its notification read)."""
    m = fetch_one("SELECT * FROM APP.MESSAGES WHERE message_id = ? AND msg_type = 'Nudge'", [message_id])
    if m is None:
        raise NotFound(f"Unknown nudge {message_id}")
    if m["recipient"] != persona_code:
        raise NotAllowed("Only the recipient can acknowledge a nudge")
    stamp = clock.now()
    db.execute("UPDATE APP.MESSAGES SET acknowledged_at = ? WHERE message_id = ? AND acknowledged_at IS NULL",
               [stamp, message_id])
    db.execute("UPDATE APP.NOTIFICATIONS SET is_read = TRUE, read_at = ? WHERE persona_code = ? "
               "AND ref_type = 'Message' AND ref_id = ? AND is_read = FALSE", [stamp, persona_code, message_id])
    row = fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [message_id])
    return {"message_id": message_id, "acknowledged_at": row["acknowledged_at"]}


# ---------------------------------------------------------------- threads
def chat_threads(viewer_code) -> list:
    """The viewer's team threads and DMs that have messages, newest first (empty threads last)."""
    me = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    ids = []
    if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE reports_to = ?", [viewer_code]):
        ids.append(f"TEAM:{viewer_code}")
    if me["reports_to"]:
        ids.append(f"TEAM:{me['reports_to']}")
    for r in fetch("SELECT DISTINCT thread_id FROM APP.MESSAGES WHERE thread_id LIKE 'DM:%' AND "
                   "(sender = ? OR recipient = ?)", [viewer_code, viewer_code]):
        ids.append(r["thread_id"])
    out = [_thread_summary(t, viewer_code) for t in dict.fromkeys(ids)]
    return sorted(out, key=lambda t: t["last_at"] or "", reverse=True)


def _thread_summary(thread_id: str, viewer: str) -> dict:
    members = _members(thread_id)
    last = fetch_one("SELECT body, created_at FROM APP.MESSAGES WHERE thread_id = ? "
                     "ORDER BY created_at DESC, message_id DESC LIMIT 1", [thread_id])
    unread = fetch_one("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS n JOIN APP.MESSAGES m ON m.message_id = n.ref_id "
                       "WHERE n.persona_code = ? AND n.notif_type = 'Mention' AND n.ref_type = 'Message' "
                       "AND n.is_read = FALSE AND m.thread_id = ?", [viewer, thread_id])["n"]
    if thread_id.startswith("TEAM:"):
        title = f"Team of {_name(thread_id[5:])}"
    else:
        title = f"Chat with {_name(next(m for m in members if m != viewer))}"
    return {"thread_id": thread_id, "title": title, "members": members,
            "member_names": {m: _name(m) for m in members},
            "last_message": last["body"] if last else None, "last_at": last["created_at"] if last else None,
            "unread_mentions": unread}


def thread_members(thread_id, viewer_code) -> list:
    """Members of a thread as [{persona_code, persona_name, role}] (for the @ picker). Not a member -> NotAllowed."""
    codes = _assert_member(thread_id, viewer_code)
    rows = {r["persona_code"]: r for r in fetch(
        "SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code IN ("
        + ",".join("?" * len(codes)) + ")", codes)}
    return [rows[c] for c in codes if c in rows]


def list_messages(thread_id, viewer_code, limit=100) -> list:
    """Messages of a thread, oldest first, with sender_name. Not a member -> NotAllowed."""
    _assert_member(thread_id, viewer_code)
    rows = fetch("SELECT * FROM APP.MESSAGES WHERE thread_id = ? ORDER BY created_at DESC, message_id DESC LIMIT ?",
                 [thread_id, int(limit)])
    for r in rows:
        r["sender_name"] = _name(r["sender"])
    return rows[::-1]


# ---------------------------------------------------------------- send
def _mentions(body: str, members: list) -> list:
    """@CODE tokens in the body, upper-cased; an unknown or non-member code -> BadInput."""
    codes = list(dict.fromkeys(m.upper() for m in MENTION.findall(body)))
    for code in codes:
        if code not in members:
            raise BadInput(f"@{code} is not in this conversation")
    return codes


def send_message(sender_code, thread_id, body, send_as_email=False) -> dict:
    """Post to a thread (members only). @CODE tags notify members; send_as_email logs an email per other member."""
    if not body or not str(body).strip():
        raise BadInput("A message needs text")
    members = _assert_member(thread_id, sender_code)
    if thread_id.startswith("DM:"):
        other = next(m for m in members if m != sender_code)
        if other not in {c["persona_code"] for c in accounts.chat_contacts(sender_code)}:
            raise NotAllowed("You cannot chat with this person")
    body = body.strip()
    tagged = _mentions(body, members)
    mid = next_id("MS", "APP.MESSAGES", "message_id")
    insert_once("APP.MESSAGES", {"message_id": mid, "thread_id": thread_id, "msg_type": "Chat",
                                 "sender": sender_code, "recipient": None if thread_id.startswith("TEAM:") else other,
                                 "body": body, "mentions": ",".join(tagged) or None, "created_at": clock.now(),
                                 "acknowledged_at": None, "sent_as_email": False, "email_id": None}, ["message_id"])
    for code in tagged:
        if code != sender_code:
            notifications.add(code, "Mention", f"{_name(sender_code)} mentioned you", body, "Message", mid)
    result = {"message_id": mid, "thread_id": thread_id, "mentions": tagged, "sent_as_email": False}
    if send_as_email:
        result.update(_email_members(sender_code, members, mid, body))
    return result


def _email_members(sender: str, members: list, message_id: str, body: str) -> dict:
    """Email every other member (routed to the test inbox); update MESSAGES; return email fields."""
    sent = [emailer.send_email("Chat", message_id, m, f"Message from {_name(sender)}", body)
            for m in members if m != sender]
    statuses = [s["status"] for s in sent]
    status = "Failed" if "Failed" in statuses else ("Sent" if "Sent" in statuses else "Skipped")
    first = sent[0]["email_id"] if sent else None
    db.execute("UPDATE APP.MESSAGES SET sent_as_email = TRUE, email_id = ? WHERE message_id = ?", [first, message_id])
    return {"sent_as_email": True, "email_id": first, "email_status": status}
