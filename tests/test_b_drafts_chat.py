"""B-A11 drafts UI, step 2: pre-filled draft in direct chats, nudge replies, and the nudge dialog pre-fill.

Group threads keep the old form. Every test works on a private copy of the database."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ai import llm
from core import a11, auth, ui
from engine import emailer, messages
from engine._util import fetch, fetch_one
from engine.errors import AIError, NotAllowed

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"host": "smtp.test", "port": 587, "user": "sender@x.test", "app_password": "NOT-A-REAL-PASSWORD",
          "route_to": "inbox@x.test"}
DM = "DM:DS005|TS003"
GROUP = "GRP:TSE:TS003"


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def messages_page(login_name: str, thread: str | None = None) -> AppTest:
    app = AppTest.from_file(str(ROOT / "pages" / "5_Messages.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    return open_thread(app, thread) if thread else app


def open_thread(app: AppTest, thread: str) -> AppTest:
    key = "thread_dm" if thread.startswith("DM:") else "thread_group"
    return app.selectbox(key=key).set_value(thread).run()


def click(app: AppTest, label: str) -> AppTest:
    return next(b for b in app.button if b.label == label).click().run()


def suggested(sender, recipient, context="chat", nudge_id=None) -> str:
    return a11.suggest_draft(sender, recipient, context, nudge_id=nudge_id)["text"]


# ---------------------------------------------------------------- pre-fill
def test_a_direct_chat_opens_with_the_suggested_text_and_sends_nothing():
    app = messages_page("ts003", DM)
    assert not app.exception and not app.error
    assert app.text_area[0].value == suggested("TS003", "DS005") != ""
    assert [b.label for b in app.button if b.label in ("Suggest text", "Polish with AI", "Clear", "Send")] == [
        "Suggest text", "Polish with AI", "Clear", "Send"]
    assert [c.label for c in app.checkbox] == ["Send to Gmail too"]
    assert messages.list_messages(DM, "TS003") == []


def test_a_group_thread_is_not_pre_filled_and_keeps_its_form():
    app = messages_page("ts003", GROUP)
    assert app.text_area[0].value == "" and app.multiselect and "Suggest text" not in [b.label for b in app.button]


def test_typed_text_is_never_overwritten(monkeypatch):
    def down(prompt, system=None):
        raise AIError("LLM is down in this test")
    monkeypatch.setattr(llm, "complete", down)
    app = messages_page("ts003", DM)
    app.text_area[0].input("Call me about the carry-over outlets").run()
    app.run()
    assert app.text_area[0].value == "Call me about the carry-over outlets"
    click(app, "Polish with AI")                                    # AI is down: the typed text stays as it is
    assert app.text_area[0].value == "Call me about the carry-over outlets" and not app.error


def test_clear_stays_cleared_until_the_thread_is_switched():
    app = messages_page("ts003", DM)
    click(app, "Clear")
    assert app.text_area[0].value == ""
    app.run()
    assert app.text_area[0].value == ""
    open_thread(app, GROUP)
    open_thread(app, DM)
    assert app.text_area[0].value == suggested("TS003", "DS005")


def test_suggest_text_still_refills_after_clear():
    app = click(messages_page("ts003", DM), "Clear")
    click(app, "Suggest text")
    assert app.text_area[0].value == suggested("TS003", "DS005")


@pytest.mark.parametrize("failure", [lambda *a, **k: {"text": "", "rule_id": "X", "kind": "ok", "facts": {}},
                                     lambda *a, **k: {"text": "   ", "rule_id": "X", "kind": "ok", "facts": {}},
                                     lambda *a, **k: (_ for _ in ()).throw(NotAllowed("no")),
                                     lambda *a, **k: (_ for _ in ()).throw(ValueError("boom"))])
def test_an_empty_or_failed_suggestion_leaves_the_box_empty_without_a_banner(monkeypatch, failure):
    monkeypatch.setattr(a11, "suggest_draft", failure)
    app = messages_page("ts003", DM)
    assert not app.exception and not app.error and not app.warning
    assert app.text_area[0].value == ""


def test_the_pre_fill_is_a_peer_neutral_draft_for_a_peer_chat():
    app = messages_page("ds005", "DM:DS005|DS006")
    assert app.text_area[0].value == suggested("DS005", "DS006") != ""
    assert not app.error


def test_system_threads_have_no_box():
    messages.send_nudge("SYSTEM", "DS005", "Check in please")
    app = messages_page("ds005", "DM:DS005|SYSTEM")
    assert not app.text_area and any("can't be replied to" in c.value for c in app.caption)


# ---------------------------------------------------------------- send
def test_send_posts_the_edited_text_and_shows_the_result_at_the_top():
    app = messages_page("ts003", DM)
    app.text_area[0].input("Please start with the carry-overs").run()
    click(app, "Send")
    assert not app.exception and not app.error
    assert app.success[0].value == "Message sent."
    assert [m["body"] for m in messages.list_messages(DM, "TS003")] == ["Please start with the carry-overs"]
    assert any(t.value == "Please start with the carry-overs" for t in app.text)         # the list refreshed
    assert app.text_area[0].value == ""                                                    # not pre-filled again


def test_send_to_gmail_in_a_direct_chat(monkeypatch):
    delivered = []
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, subject, body: delivered.append(cfg["route_to"]))
    app = messages_page("ts003", DM)
    app.text_area[0].input("Please start with the carry-overs").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert [s.value for s in app.success] == ["Message sent.", ui.EMAIL_NOTES["Sent"][1]]
    assert delivered == ["inbox@x.test"]


def test_a_failed_email_keeps_the_chat_message(monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda *a: (_ for _ in ()).throw(OSError("network down")))
    app = messages_page("ts003", DM)
    app.text_area[0].input("Please start").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert not app.exception and app.error[0].value == ui.EMAIL_NOTES["Failed"][1]
    assert len(messages.list_messages(DM, "TS003")) == 1
    assert fetch_one("SELECT status FROM APP.EMAIL_LOG")["status"] == "Failed"


def test_polish_works_in_a_direct_chat(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "please call me about the carry-over outlets")
    app = messages_page("ts003", DM)
    app.text_area[0].input("Please call me about the carry-over outlets").run()
    click(app, "Polish with AI")
    assert not app.error and app.text_area[0].value == "please call me about the carry-over outlets"


# ---------------------------------------------------------------- nudge reply
def test_a_waiting_nudge_is_answered_as_a_nudge_reply_in_the_same_thread():
    nudge = messages.send_nudge("TS003", "DS005", "Please check in before 10")
    app = messages_page("ds005", nudge["thread_id"])
    assert nudge["thread_id"] == DM
    assert app.text_area[0].value == suggested("DS005", "TS003", "nudge_reply", nudge["message_id"]) != ""
    app.text_area[0].input("On my way, I check in now").run()
    click(app, "Send")
    assert not app.exception and not app.error and app.success[0].value == "Message sent."
    sent = messages.list_messages(DM, "DS005")
    assert [m["type"] for m in sent] == ["Nudge", "Reply"] and sent[1]["reply_to"] == nudge["message_id"]
    assert sent[0]["acknowledged_at"] is not None                                          # the reply acknowledged the nudge


def test_after_the_reply_the_next_message_is_a_plain_chat(monkeypatch):
    calls = []
    real_reply, real_send = a11.reply_to_nudge, a11.send_message
    monkeypatch.setattr(a11, "reply_to_nudge", lambda *a, **k: calls.append("reply_to_nudge") or real_reply(*a, **k))
    monkeypatch.setattr(a11, "send_message", lambda *a, **k: calls.append("send_message") or real_send(*a, **k))
    nudge = messages.send_nudge("TS003", "DS005", "Please check in before 10")
    app = messages_page("ds005", nudge["thread_id"])
    app.text_area[0].input("On my way").run()
    click(app, "Send")
    app.text_area[0].input("Done, checked in").run()
    click(app, "Send")
    assert calls == ["reply_to_nudge", "send_message"]
    assert [m["body"] for m in messages.list_messages(DM, "DS005")][1:] == ["On my way", "Done, checked in"]


def test_the_nudge_sender_chats_normally_in_the_same_thread():
    messages.send_nudge("TS003", "DS005", "Please check in before 10")
    app = messages_page("ts003", DM)
    assert app.text_area[0].value == suggested("TS003", "DS005", "chat")


def test_send_to_gmail_on_a_nudge_reply(monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, subject, body: None)
    nudge = messages.send_nudge("TS003", "DS005", "Please check in before 10")
    app = messages_page("ds005", nudge["thread_id"])
    app.text_area[0].input("On my way").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert [s.value for s in app.success] == ["Message sent.", ui.EMAIL_NOTES["Sent"][1]]
    assert fetch_one("SELECT intended_to_persona, status FROM APP.EMAIL_LOG") == {"intended_to_persona": "TS003", "status": "Sent"}


# ---------------------------------------------------------------- the nudge dialog pre-fills too
def header_app(login_name: str) -> AppTest:
    def script():
        import streamlit as st
        from core import ui
        ui.header(st.session_state["user"])

    app = AppTest.from_function(script, default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    return app.run()


def open_dialog(app: AppTest, target: str) -> AppTest:
    click(app, "Nudge")
    app.selectbox[0].set_value(target)
    return click(app, "Nudge")


def test_the_nudge_dialog_is_pre_filled_once_per_recipient():
    app = open_dialog(header_app("ts003"), "DS005")
    assert app.text_area[0].value == suggested("TS003", "DS005", "nudge") != ""
    app.text_area[0].input("My own words").run()
    click(app, "Nudge")
    assert app.text_area[0].value == "My own words"                                        # never overwritten


def test_the_nudge_dialog_clear_stays_cleared_and_suggest_still_works():
    app = open_dialog(header_app("ts003"), "DS005")
    click(app, "Clear")
    assert app.text_area[0].value == ""
    click(app, "Nudge")
    assert app.text_area[0].value == ""
    click(app, "Suggest text")
    assert app.text_area[0].value == suggested("TS003", "DS005", "nudge")


def test_the_nudge_dialog_still_sends_only_when_send_is_pressed():
    app = open_dialog(header_app("ts003"), "DS005")
    assert messages.list_messages(DM, "TS003") == [] and fetch("SELECT 1 FROM APP.NOTIFICATIONS WHERE persona_code = 'DS005' AND notif_type = 'Nudge'") == []
    click(app, "Nudge")
    click(app, "Send")
    assert len(messages.list_messages(DM, "TS003")) == 1
