"""B-A11 drafts UI, step 1: the draft box in the nudge dialog (Suggest text, Polish with AI, Clear, Send, Send to Gmail)."""
import re
import smtplib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ai import llm
from core import a11, auth, drafts, ui
from engine import emailer, messages
from engine._util import fetch, fetch_one
from engine.errors import AIError

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"host": "smtp.test", "port": 587, "user": "sender@x.test", "app_password": "NOT-A-REAL-PASSWORD",
          "route_to": "inbox@x.test"}
THREAD = ui.dm_thread("TS003", "DS005")


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def box_app(sender="TS003", recipient="DS005", context="nudge") -> AppTest:
    """Only the draft box, for one sender and recipient (the real dialog is covered in test_auth)."""
    def script(sender, recipient, context):
        from core import a11, drafts
        drafts.draft_box(sender, recipient, context, "t",
                         lambda text: a11.send_nudge(sender, recipient, text), "Nudge sent.")

    app = AppTest.from_function(script, args=(sender, recipient, context), default_timeout=60)
    return app.run()


def click(app: AppTest, label: str) -> AppTest:
    return next(b for b in app.button if b.label == label).click().run()


def captions(app: AppTest) -> str:
    return " | ".join(c.value for c in app.caption)


def test_the_box_shows_four_buttons_and_the_gmail_tick_and_sends_nothing_by_itself():
    app = box_app()
    assert [b.label for b in app.button] == ["Suggest text", "Polish with AI", "Clear", "Send"]
    assert [c.label for c in app.checkbox] == ["Send to Gmail too"]
    assert app.text_area[0].value == "" and not messages.list_messages(THREAD, "TS003")


def test_suggest_text_fills_the_box_with_the_rule_text_and_does_not_send():
    app = click(box_app(), "Suggest text")
    want = a11.suggest_draft("TS003", "DS005", "nudge")
    assert app.text_area[0].value == want["text"] and want["text"]
    assert f"Suggested from rule {want['rule_id']}" in captions(app)
    assert not messages.list_messages(THREAD, "TS003")


def test_the_sender_can_edit_the_suggestion_before_sending():
    app = click(box_app(), "Suggest text")
    app.text_area[0].input("Please call me about the carry-over outlets")
    click(app, "Send")
    assert app.success[0].value == "Nudge sent."
    assert [m["body"] for m in messages.list_messages(THREAD, "TS003")] == ["Please call me about the carry-over outlets"]
    assert app.text_area[0].value == ""                       # a fresh box after sending


def test_a_refused_suggestion_is_a_note_not_a_crash():
    app = click(box_app("DS005", "TS003", "nudge"), "Suggest text")      # a nudge only goes down the line
    assert not app.exception and not app.error
    assert [w.value for w in app.warning] == ["You can only nudge people below you"]
    assert app.text_area[0].value == ""


def test_clear_empties_the_box_and_the_saved_draft():
    app = click(box_app(), "Suggest text")
    click(app, "Clear")
    assert app.text_area[0].value == "" and app.session_state["draft_store_t"] == ""
    assert not messages.list_messages(THREAD, "TS003")


def test_the_draft_is_kept_for_a_reopened_dialog():
    app = box_app()
    app.text_area[0].input("Start with the carry-overs").run()
    assert app.session_state["draft_store_t"] == "Start with the carry-overs"


def test_polish_replaces_the_text_when_the_rewrite_is_accepted(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "please start with the carry-over outlets today")
    app = box_app()
    app.text_area[0].input("Please start with the carry-over outlets today").run()
    click(app, "Polish with AI")
    assert not app.exception and not app.error and not app.warning
    assert app.text_area[0].value == "please start with the carry-over outlets today"
    assert "Polished by" in captions(app)


def test_polish_falls_back_to_the_rule_text_with_a_grey_note_and_no_error(monkeypatch):
    def down(prompt, system=None):
        raise AIError("LLM is down in this test")
    monkeypatch.setattr(llm, "complete", down)
    app = click(box_app(), "Suggest text")
    before = app.text_area[0].value
    click(app, "Polish with AI")
    assert not app.exception and not app.error and not app.warning
    assert app.text_area[0].value == before
    assert drafts.POLISH_FELL_BACK in captions(app)


def test_polish_with_an_empty_box_asks_for_text_first():
    app = click(box_app(), "Polish with AI")
    assert "Write or suggest some text first." in captions(app) and not app.error


def test_send_saves_the_nudge_once_and_the_bell_gets_it():
    app = box_app()
    app.text_area[0].input("Please check in").run()
    click(app, "Send")
    assert len(messages.list_messages(THREAD, "TS003")) == 1


def test_send_to_gmail_sends_after_saving_and_reports_sent(monkeypatch):
    delivered = []
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, subject, body: delivered.append(cfg["route_to"]))
    app = box_app()
    app.text_area[0].input("Please check in").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert [s.value for s in app.success] == ["Nudge sent.", ui.EMAIL_NOTES["Sent"][1]]
    assert delivered == ["inbox@x.test"]
    assert fetch_one("SELECT status FROM APP.EMAIL_LOG")["status"] == "Sent"


def test_without_the_tick_no_email_is_made():
    app = box_app()
    app.text_area[0].input("Please check in").run()
    click(app, "Send")
    assert fetch("SELECT 1 FROM APP.EMAIL_LOG") == []


def test_email_not_set_up_says_which_settings_to_check():
    app = box_app()
    app.text_area[0].input("Please check in").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert app.success[0].value == "Nudge sent."
    assert app.warning[0].value == ui.EMAIL_NOTES["Skipped"][1]
    assert len(messages.list_messages(THREAD, "TS003")) == 1


@pytest.mark.parametrize("error", [smtplib.SMTPAuthenticationError(535, b"bad login"), OSError("network down"),
                                   ValueError("bad port")])
def test_a_failed_email_keeps_the_nudge_and_shows_failed_without_a_crash(monkeypatch, error):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: CONFIG)

    def refuse(cfg, subject, body):
        raise error
    monkeypatch.setattr(emailer, "_deliver", refuse)
    app = box_app()
    app.text_area[0].input("Please check in").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert not app.exception and app.success[0].value == "Nudge sent."
    assert app.error[0].value == ui.EMAIL_NOTES["Failed"][1]
    assert "NOT-A-REAL-PASSWORD" not in str(app.error[0].value)
    assert len(messages.list_messages(THREAD, "TS003")) == 1


def test_a_bad_port_is_caught_too(monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: (_ for _ in ()).throw(ValueError("invalid literal for int()")))
    app = box_app()
    app.text_area[0].input("Please check in").run()
    app.checkbox[0].check().run()
    click(app, "Send")
    assert not app.exception and app.error[0].value == ui.EMAIL_NOTES["Failed"][1]
    assert len(messages.list_messages(THREAD, "TS003")) == 1


def test_an_empty_nudge_shows_the_engine_message_and_saves_nothing():
    app = click(box_app(), "Send")
    assert app.error[0].value == "A nudge needs text" and not messages.list_messages(THREAD, "TS003")


def test_pages_reach_the_draft_functions_only_through_core_a11():
    names = r"(suggest_draft|polish_draft|email_message|reply_to_nudge|reply_to_escalation|thread_of_notification)\("
    pattern = re.compile(rf"(?<!a11\.)\b{names}")
    for path in [*(ROOT / "core").glob("*.py"), *(ROOT / "pages").glob("*.py"), ROOT / "app.py"]:
        if path.name == "a11.py":
            continue
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name
        assert "engine.drafts" not in path.read_text(encoding="utf-8") and "ai.polish" not in path.read_text(encoding="utf-8"), path.name
        assert "messages.send_nudge(" not in path.read_text(encoding="utf-8"), path.name
