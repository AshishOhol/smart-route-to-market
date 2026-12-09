"""The A11 functions the pages will call (PROPOSED names), in ONE place.

Until A11 lands in CONTRACT.md every function here is a mock. When it does, each body is replaced by a call to the real
function and the mocks are deleted; the pages do not change. No mock invents a number.
"""
from engine import emailer, messages
from engine.errors import NotAllowed, NotFound

USE_MOCKS = True


def _find_message(sender_code: str, message_id: str) -> dict:
    """The message with this id in one of the sender's threads (MOCK helper: the real function looks it up itself)."""
    for thread in messages.chat_threads(sender_code):
        for item in messages.list_messages(thread["thread_id"], sender_code):
            if item["message_id"] == message_id:
                return item
    raise NotFound(f"Unknown message {message_id}")


def email_message(sender_code: str, message_id: str) -> dict:
    """Email a message the sender already posted, routed to the test inbox: {email_id, status} (Sent|Skipped|Failed).

    MOCK: uses the existing engine emailer (real Gmail when [smtp] is set). Idempotent per message and recipient.
    Real version (A11): `return messages.email_message(sender_code, message_id)`.
    """
    item = _find_message(sender_code, message_id)
    if item["sender"] != sender_code:
        raise NotAllowed("Only the sender can email a message")
    recipient = item.get("recipient") or next(
        m["persona_code"] for m in messages.thread_members(item["thread_id"], sender_code) if m["persona_code"] != sender_code)
    kind = "Nudge" if item["msg_type"] == "Nudge" else "Chat"
    subject = f"{kind} from {item['sender_name']}"
    sent = emailer.send_email(kind, message_id, recipient, subject, item["body"])
    return {"email_id": sent["email_id"], "status": sent["status"]}
