"""Every call the draft screens make to Lane A's message functions (CONTRACT 2.20 and 3.6), in one place.

No logic here: if a function changes, this file is the one place to fix. The pages and core/drafts.py import only from here.
"""
from ai.polish import polish_draft
from engine.drafts import suggest_draft
from engine.messages import (email_message, escalation_pair, reply_to_escalation, reply_to_nudge, send_message,
                             send_nudge, thread_of_notification)

__all__ = ["email_message", "escalation_pair", "polish_draft", "reply_to_escalation", "reply_to_nudge",
           "send_message", "send_nudge", "suggest_draft", "thread_of_notification"]
