"""B-A11 step 1: email of a saved message (real email_message through core.a11), and the result text the pages show."""
import smtplib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import a11, auth, ui
from engine import emailer, messages
from engine._util import fetch, fetch_one
from engine.errors import NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"host": "smtp.test", "port": 587, "user": "sender@x.test", "app_password": "NOT-A-REAL-PASSWORD",
          "route_to": "inbox@x.test"}


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


@pytest.fixture
def delivered(monkeypatch):
    """SMTP configured, nothing leaves the laptop: every 'delivery' is recorded."""
    sent = []
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, subject, body: sent.append((cfg["route_to"], subject, body)))
    return sent


def test_example_secrets_has_the_route_key_above_the_sections():
    text = (ROOT / ".streamlit" / "secrets.toml.example").read_text(encoding="utf-8")
    assert text.index("EMAIL_ROUTE_TO") < text.index("[duckdb]")
    assert 'app_password = ""' in text and "EMAIL_MODE" in text


def test_skipped_when_email_is_not_set_up():
    nudge = messages.send_nudge("TS003", "DS005", "Start with the carry-over outlets")
    res = a11.email_message("TS003", nudge["message_id"])
    assert res["status"] == "Skipped" and res["email_id"]
    row = fetch_one("SELECT trigger_type, trigger_ref, intended_to_persona, status FROM APP.EMAIL_LOG")
    assert row == {"trigger_type": "Message", "trigger_ref": nudge["message_id"], "intended_to_persona": "DS005",
                   "status": "Skipped"}
    assert fetch_one("SELECT sent_as_email, email_id FROM APP.MESSAGES WHERE message_id = ?", [nudge["message_id"]]) == {
        "sent_as_email": True, "email_id": res["email_id"]}


def test_sent_goes_to_the_test_inbox_once(delivered):
    nudge = messages.send_nudge("TS003", "DS005", "Start with the carry-over outlets")
    first = a11.email_message("TS003", nudge["message_id"])
    again = a11.email_message("TS003", nudge["message_id"])
    assert first["status"] == "Sent" and again == first and first["error"] is None
    assert len(delivered) == 1 and delivered[0][0] == "inbox@x.test" and "carry-over" in delivered[0][2]
    assert len(fetch("SELECT 1 FROM APP.EMAIL_LOG")) == 1


def test_a_failed_email_leaves_the_message_saved(monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)

    def refuse(cfg, subject, body):
        raise smtplib.SMTPAuthenticationError(535, b"bad login")
    monkeypatch.setattr(emailer, "_deliver", refuse)
    nudge = messages.send_nudge("TS003", "DS005", "Start now")
    res = a11.email_message("TS003", nudge["message_id"])
    assert res["status"] == "Failed" and "SMTPAuthenticationError" in res["error"]
    log = fetch_one("SELECT status, error FROM APP.EMAIL_LOG")
    assert log["status"] == "Failed" and "SMTPAuthenticationError" in log["error"] and "NOT-A-REAL-PASSWORD" not in log["error"]
    assert [m["body"] for m in messages.list_messages(nudge["thread_id"], "TS003")] == ["Start now"]


def test_a_direct_chat_reply_is_emailed_to_the_other_person(delivered):
    thread = ui.dm_thread("DS005", "TS003")
    reply = messages.send_message("DS005", thread, "On my way")
    res = a11.email_message("DS005", reply["message_id"])
    assert res["status"] == "Sent"
    assert fetch_one("SELECT trigger_type, intended_to_persona FROM APP.EMAIL_LOG") == {
        "trigger_type": "Message", "intended_to_persona": "TS003"}


def test_only_the_sender_can_email_and_an_unknown_message_is_refused():
    nudge = messages.send_nudge("TS003", "DS005", "Start now")
    with pytest.raises(NotAllowed):
        a11.email_message("DS005", nudge["message_id"])
    with pytest.raises(NotFound):
        a11.email_message("TS003", "MS999999")


@pytest.mark.parametrize("status, level, words", [
    ("Sent", "success", "emailed to the test inbox"), ("Skipped", "warning", "check EMAIL_MODE and the [smtp] settings"),
    ("Failed", "error", "email failed")])
def test_result_text_for_each_status(status, level, words):
    assert ui.EMAIL_NOTES[status][0] == level and words in ui.EMAIL_NOTES[status][1]
    assert "Message sent" in ui.EMAIL_NOTES[status][1]


def messages_page(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "pages" / "5_Messages.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    return app.run()


def send_with_email(app: AppTest, text: str) -> AppTest:
    app.selectbox(key="thread_group").set_value("GRP:TSE:TS003").run()
    app.text_area[0].input(text)
    app.checkbox[0].check()
    next(b for b in app.button if b.label == "Send").click().run()
    return app


def test_page_shows_sent_and_the_message_is_saved(delivered):
    app = send_with_email(messages_page("ts003"), "please call")
    assert not app.exception and app.success[0].value == ui.EMAIL_NOTES["Sent"][1]
    assert messages.list_messages("GRP:TSE:TS003", "TS003")[0]["body"] == "please call"


def test_page_shows_failed_and_keeps_the_message(monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda *a: (_ for _ in ()).throw(OSError("network down")))
    app = send_with_email(messages_page("ts003"), "please call")
    assert not app.exception and app.error[0].value == ui.EMAIL_NOTES["Failed"][1]
    assert messages.list_messages("GRP:TSE:TS003", "TS003")[0]["body"] == "please call"
