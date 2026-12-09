"""The A11 functions the pages call (CONTRACT 2.20), in one place. No logic here: the pages import from this module."""
from ai.polish import polish_draft
from engine.drafts import suggest_draft
from engine.messages import (email_message, escalation_pair, reply_to_escalation, reply_to_nudge,
                             thread_of_notification)

__all__ = ["email_message", "escalation_pair", "polish_draft", "reply_to_escalation", "reply_to_nudge",
           "suggest_draft", "thread_of_notification"]
