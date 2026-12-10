"""A11: rule-based drafts, AI polish with a guard, replies in the same thread, notification -> thread, email_message.

Real cases from our data: DS008 (score 16.7%, 41 of 144 visits invalid) gets a shortfall draft from TS004, DS007 (100%)
an acknowledgement, TS004 and DS008 talk in DM:DS008|TS004, TS003 may not draft for DS008.
"""
import re
import time

import pytest

from ai import guard, llm, polish
from engine import accounts, clock, drafts, emailer, escalation, jobs, kpi, messages
from engine._util import fetch, fetch_one
from engine.errors import AIError, BadInput, NotAllowed, NotFound


@pytest.fixture
def no_mail(monkeypatch):
    """Every email is 'sent' without touching SMTP; the sent ones are counted."""
    sent = []
    monkeypatch.setattr(emailer, "_send_status", lambda subject, body: (sent.append((subject, body)) or "Sent", None))
    return sent


def counts():
    return {t: fetch_one(f"SELECT COUNT(*) AS n FROM APP.{t}")["n"] for t in ("MESSAGES", "NOTIFICATIONS", "EMAIL_LOG", "ESCALATION_LOG")}


def escalate_ds008(subject_id="DS008|2026-12-09"):
    res = escalation.raise_escalation("R5", "DSR_Day", subject_id, "DS008", "DS008", "TS004", 1,
                                      "Basava Raj: 8 of 25 planned outlets visited genuinely", channel="Notification")
    assert res["created"]
    return res["escalation_id"]


# ---------------------------------------------------------------- config cells (proposed, pending manager)
def test_the_four_alert_cells_exist_once_after_apply_sql_twice(fresh_db):
    from loader import apply_sql
    apply_sql.apply_all()
    apply_sql.apply_all()
    got = {r["param_name"]: r["value"] for r in fetch(
        "SELECT param_name, value FROM CORE.CONFIG_THRESHOLD WHERE param_name IN "
        "('INVALID_PCT_ALERT', 'ABSENT_DAYS_ALERT', 'UNCHECKED_ITEMS_ALERT', 'PLAN_PENDING_ALERT_HOURS')")}
    assert got == {"INVALID_PCT_ALERT": "0.05", "ABSENT_DAYS_ALERT": "2", "UNCHECKED_ITEMS_ALERT": "3", "PLAN_PENDING_ALERT_HOURS": "12"}


# ---------------------------------------------------------------- suggest_draft: shortfall, on target, neutral
def test_ds008_gets_a_shortfall_draft_built_from_kpi_numbers(test_db):
    d = drafts.suggest_draft("TS004", "DS008", "nudge")
    s, f = kpi.kpi_summary("TS004", "DS008"), d["facts"]
    quality = fetch_one("SELECT SUM(visits) AS v, SUM(invalid) AS i FROM APP.V_VISIT_QUALITY WHERE persona_code = 'DS008' "
                        "AND visit_date >= DATE '2026-12-01'")
    assert d["kind"] == "shortfall" and d["rule_id"] == "D1_SHORTFALL_SCORE" and d["recipient_code"] == "DS008"
    assert d["thread_id"] == "DM:DS008|TS004" and d["text"].startswith("Hi Basava, ")
    assert f["score_pct"] == round(100 * s["score_pct"], 1) == 16.7 and f["target_pct"] == 66
    assert (f["visits"], f["invalid_visits"]) == (quality["v"], quality["i"]) == (144, 41) and f["invalid_pct"] == 28.5
    assert {"D1_SHORTFALL_SCORE", "D4_INVALID"} <= set(f["alerts"])
    assert "score is 16.7% (" in d["text"] and "below the 66% target" in d["text"]
    assert "41 of your 144 visits this month (28.5%) were invalid" in d["text"]
    assert d["text"].endswith("how I can help?") and d["text"] == drafts.suggest_draft("TS004", "DS008", "chat")["text"]


def test_ds007_on_target_gets_a_short_acknowledgement_not_a_nag(test_db):
    d = drafts.suggest_draft("TS004", "DS007", "chat")
    assert d["kind"] == "ok" and d["rule_id"] == "D0_OK" and d["facts"]["alerts"] == []
    assert d["text"] == "Hi Venkat, your score is 100% , above the 66% target. Thank you, keep it up.".replace("100% ,", "100%,")
    assert "noticed" not in d["text"] and len(d["text"]) < 100


def test_a_manager_or_a_peer_gets_a_neutral_draft_with_no_performance_facts(test_db):
    for sender, other in (("DS008", "TS004"), ("DS008", "DS007"), ("TS004", "AS004")):
        d = drafts.suggest_draft(sender, other, "chat")
        assert d["rule_id"] == "D8_NEUTRAL" and d["kind"] == "ok"
        assert set(d["facts"]) == {"recipient_code", "recipient_name", "role"} and "score" not in d["text"]
    with pytest.raises(NotAllowed):
        drafts.suggest_draft("DS008", "DS007", "nudge")                         # a nudge goes down only
    with pytest.raises(NotAllowed):
        drafts.suggest_draft("TS004", "AS004", "nudge")


def test_a_person_outside_the_scope_is_refused(test_db):
    for sender, other in (("TS003", "DS008"), ("TS004", "DS005"), ("DS005", "DS008"), ("TS001", "TS004")):
        for context in ("chat", "nudge"):
            with pytest.raises(NotAllowed):
                drafts.suggest_draft(sender, other, context)
    with pytest.raises(BadInput):
        drafts.suggest_draft("TS004", "TS004", "chat")
    with pytest.raises(NotFound):
        drafts.suggest_draft("TS004", "XX999", "chat")
    with pytest.raises(BadInput):
        drafts.suggest_draft("TS004", "DS008", "email")


def test_a_draft_is_never_empty_and_writes_nothing(test_db):
    before = counts()
    for sender in ("GT001", "CH002", "AS003", "TS003", "DS006"):
        below = [r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code <> ?", [sender, sender])]
        for person in below:
            d = drafts.suggest_draft(sender, person, "chat")
            assert d["text"].strip() and d["kind"] in ("shortfall", "ok") and d["rule_id"] and d["facts"]
    assert counts() == before


def test_a_pending_plan_draft_says_whose_approval(test_db):
    d = drafts.suggest_draft("TS003", "DS005", "chat")                          # PH000800 pending since 9 Dec 19:05
    assert "D5_PLAN_PENDING" in d["facts"]["alerts"] and d["facts"]["plan_pending_hours"] == 16
    assert "your plan for 10 Dec has been waiting 16 hours for my approval" in d["text"]


ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def test_the_plan_rule_writes_the_date_as_10_dec_and_stores_the_same_string(test_db):
    d = drafts.suggest_draft("TS003", "DS005", "chat")                          # PH000800, plan date 2026-12-10
    assert d["facts"]["plan_date"] == "10 Dec"
    assert f"your plan for {d['facts']['plan_date']} has been" in d["text"]
    assert not ISO_DATE.search(d["text"]) and not ISO_DATE.search(str(d["facts"]))


def test_the_unchecked_rule_writes_the_date_as_9_dec_and_stores_the_same_string(fresh_db):
    clock.set_now("2026-12-09 07:00")                                           # build and close 9 Dec: DS008 gets 4 Missed items
    jobs.run_job("0730", "GT001")
    clock.set_now("2026-12-09 18:00")
    jobs.run_job("1900", "GT001")
    clock.set_now("2026-12-10 12:00")
    d = drafts.suggest_draft("TS004", "DS008", "chat")
    assert "D6_UNCHECKED" in d["facts"]["alerts"] and d["facts"]["unchecked_date"] == "9 Dec"
    assert f"4 checklist items were left unchecked on {d['facts']['unchecked_date']}" in d["text"]
    assert not ISO_DATE.search(d["text"]) and not ISO_DATE.search(str(d["facts"]))


# ---------------------------------------------------------------- replies in the same thread
def test_send_nudge_returns_thread_text_and_recipient(fresh_db):
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    assert n["thread_id"] == "DM:DS008|TS004" and n["text"] == "Please start with the carry-over outlets"
    assert n["recipient_code"] == "DS008" and n["message_id"].startswith("MS")


def test_a_nudge_reply_continues_the_same_thread_and_acknowledges(fresh_db):
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    draft = drafts.suggest_draft("DS008", None, "nudge_reply", nudge_id=n["message_id"])
    assert draft["kind"] == "reply" and draft["rule_id"] == "R1_NUDGE_REPLY" and draft["recipient_code"] == "TS004"
    assert draft["thread_id"] == n["thread_id"] and "Please start with the carry-over outlets" in draft["text"]
    open_n = draft["facts"]["open_items_today"]
    assert (f"I have {open_n} checklist items still open today" in draft["text"]) if open_n else ("All my checklist items for today are done" in draft["text"])
    reply = messages.reply_to_nudge("DS008", n["message_id"], draft["text"])
    assert reply["thread_id"] == n["thread_id"] and reply["recipient_code"] == "TS004" and reply["text"] == draft["text"]
    assert n["message_id"] in reply["acknowledged_nudges"]
    follow = drafts.suggest_draft("TS004", "DS008", "nudge_reply", nudge_id=n["message_id"])
    assert follow["rule_id"] == "R1_NUDGE_FOLLOWUP" and "I can see you have seen it." in follow["text"]
    messages.reply_to_nudge("TS004", n["message_id"], follow["text"])
    assert [m["sender"] for m in messages.list_messages(n["thread_id"], "DS008")][-2:] == ["DS008", "TS004"]
    with pytest.raises(NotAllowed):
        messages.reply_to_nudge("TS003", n["message_id"], "hello")
    with pytest.raises(NotAllowed):
        drafts.suggest_draft("TS003", None, "nudge_reply", nudge_id=n["message_id"])
    with pytest.raises(NotAllowed):
        drafts.suggest_draft("DS008", "DS007", "nudge_reply", nudge_id=n["message_id"])
    with pytest.raises(BadInput):
        drafts.suggest_draft("DS008", None, "nudge_reply")


def test_ts004_replies_to_an_escalation_in_the_thread_with_ds008(fresh_db):
    esc_id = escalate_ds008()
    assert messages.escalation_pair(esc_id)["thread_id"] == "DM:DS008|TS004"
    draft = drafts.suggest_draft("TS004", "DS008", "escalation_reply", escalation_id=esc_id)
    assert draft["rule_id"] == "R2_ESC_HOLDER" and draft["kind"] == "reply" and draft["thread_id"] == "DM:DS008|TS004"
    assert "8 of 25 planned outlets visited genuinely" in draft["text"] and "My concern is that" in draft["text"]
    sent = messages.reply_to_escalation("TS004", esc_id, draft["text"])
    assert sent["thread_id"] == "DM:DS008|TS004" and sent["recipient_code"] == "DS008" and sent["text"] == draft["text"]
    back = drafts.suggest_draft("DS008", "TS004", "escalation_reply", escalation_id=esc_id)
    assert back["rule_id"] == "R2_ESC_SUBJECT" and "thank you for flagging" in back["text"]
    messages.reply_to_escalation("DS008", esc_id, back["text"])                         # the subject may reply too
    assert [m["sender"] for m in messages.list_messages("DM:DS008|TS004", "TS004")][-2:] == ["TS004", "DS008"]
    for who in ("TS003", "AS004"):
        with pytest.raises(NotAllowed):
            messages.reply_to_escalation(who, esc_id, "hello")
        with pytest.raises(NotAllowed):
            drafts.suggest_draft(who, None, "escalation_reply", escalation_id=esc_id)
    with pytest.raises(NotFound):
        messages.escalation_pair("ES999999")


def test_an_escalation_held_one_level_up_still_opens_a_thread_with_the_subject(fresh_db):
    res = escalation.raise_escalation("R5", "DSR_Day", "DS008|2026-12-08", "DS008", "TS004", "AS004", 2, "second step", channel="Notification")
    pair = messages.escalation_pair(res["escalation_id"])
    assert (pair["holder"], pair["subject"], pair["thread_id"]) == ("AS004", "DS008", "DM:AS004|DS008")
    sent = messages.reply_to_escalation("DS008", res["escalation_id"], "I am on it")        # DS008 may write to AS004 (not a contact before)
    assert sent["recipient_code"] == "AS004"
    assert "AS004" in {c["persona_code"] for c in accounts.chat_contacts("DS008")}
    assert "DS008" in {c["persona_code"] for c in accounts.chat_contacts("AS004")}


def test_a_notification_points_at_its_thread_without_changing_ref_fields(fresh_db):
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    esc_id = escalate_ds008()
    note = {r["notif_type"]: r for r in fetch("SELECT * FROM APP.NOTIFICATIONS WHERE persona_code = 'DS008' AND ref_id IN (?, ?)", [n["message_id"], esc_id])}
    assert (note["Nudge"]["ref_type"], note["Nudge"]["ref_id"]) == ("Message", n["message_id"])
    assert messages.thread_of_notification("DS008", note["Nudge"]["notification_id"]) == {"thread_id": "DM:DS008|TS004", "ref_type": "Message", "ref_id": n["message_id"]}
    esc = messages.thread_of_notification("DS008", note["Escalation"]["notification_id"])
    assert esc == {"thread_id": "DM:DS008|TS004", "ref_type": "Escalation", "ref_id": esc_id}
    holder_note = fetch_one("SELECT notification_id FROM APP.NOTIFICATIONS WHERE persona_code = 'TS004' AND ref_id = ?", [esc_id])
    assert messages.thread_of_notification("TS004", holder_note["notification_id"])["thread_id"] == "DM:DS008|TS004"
    with pytest.raises(NotAllowed):
        messages.thread_of_notification("DS007", note["Nudge"]["notification_id"])
    with pytest.raises(NotFound):
        messages.thread_of_notification("DS008", "NT999999")
    other = fetch_one("SELECT notification_id FROM APP.NOTIFICATIONS WHERE ref_type = 'Task' LIMIT 1")
    if other:
        owner = fetch_one("SELECT persona_code FROM APP.NOTIFICATIONS WHERE notification_id = ?", [other["notification_id"]])["persona_code"]
        assert messages.thread_of_notification(owner, other["notification_id"])["thread_id"] is None


# ---------------------------------------------------------------- email_message
def test_email_message_sends_a_nudge_a_chat_and_a_reply_once(fresh_db, no_mail):
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    first = messages.email_message("TS004", n["message_id"])
    again = messages.email_message("TS004", n["message_id"])
    assert first["status"] == "Sent" and again["email_id"] == first["email_id"] and len(no_mail) == 1
    row = fetch_one("SELECT * FROM APP.EMAIL_LOG WHERE email_id = ?", [first["email_id"]])
    assert (row["trigger_type"], row["trigger_ref"], row["intended_to_persona"]) == ("Message", n["message_id"], "DS008")
    assert row["subject"] == "Nudge from Lakshmi Bhat" and "Please start with the carry-over outlets" in row["body"]
    flag = fetch_one("SELECT sent_as_email, email_id FROM APP.MESSAGES WHERE message_id = ?", [n["message_id"]])
    assert flag["sent_as_email"] and flag["email_id"] == first["email_id"]
    reply = messages.reply_to_nudge("DS008", n["message_id"], "Noted, starting now")
    out = messages.email_message("DS008", reply["message_id"])
    assert out["status"] == "Sent" and fetch_one("SELECT intended_to_persona AS p FROM APP.EMAIL_LOG WHERE email_id = ?", [out["email_id"]])["p"] == "TS004"
    chat = messages.send_message("TS004", "DM:DS008|TS004", "Thanks")
    assert messages.email_message("TS004", chat["message_id"])["status"] == "Sent"


def test_email_message_is_scope_checked(fresh_db, no_mail):
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    with pytest.raises(NotAllowed):
        messages.email_message("DS008", n["message_id"])                          # only the sender
    with pytest.raises(NotAllowed):
        messages.email_message("TS003", n["message_id"])
    with pytest.raises(NotFound):
        messages.email_message("TS004", "MS999999")
    group = messages.send_message("TS004", "GRP:TSE:TS004", "Good morning team")
    with pytest.raises(BadInput):
        messages.email_message("TS004", group["message_id"])
    system = messages.send_nudge("SYSTEM", "DS008", "Plan pending")
    with pytest.raises(BadInput):
        messages.email_message("SYSTEM", system["message_id"])
    assert no_mail == []


def test_email_message_keeps_the_skipped_behaviour(fresh_db, monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: None)
    monkeypatch.setattr(emailer.db, "get_secret", lambda name, default=None: "smtp" if name == "EMAIL_MODE" else default)
    n = messages.send_nudge("TS004", "DS008", "Please start with the carry-over outlets")
    out = messages.email_message("TS004", n["message_id"])
    assert out["status"] == "Skipped" and "SMTP not configured" in out["error"] and out["email_id"]


# ---------------------------------------------------------------- polish
FACTS_TEXT = None


def a_draft():
    return drafts.suggest_draft("TS004", "DS008", "chat")


def test_a_good_polish_is_used_after_exactly_one_call(test_db, monkeypatch):
    d, calls = a_draft(), []
    new = "Hi Basava, your score is 16.7%, below the 66% target, and 41 of your 144 visits were invalid. Can we talk today?"
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or new)
    monkeypatch.setattr(llm, "provider_name", lambda: "stub")
    out = polish.polish_draft(d["text"], d["facts"], "TS004")
    assert out == {"text": new, "polished": True, "provider": "stub"} and len(calls) == 1


def test_a_failing_model_gives_the_rule_text_back(test_db, monkeypatch):
    d = a_draft()

    def down(prompt, system=None):
        raise AIError("LLM is down")
    monkeypatch.setattr(llm, "complete", down)
    assert polish.polish_draft(d["text"], d["facts"], "TS004") == {"text": d["text"], "polished": False, "provider": None}
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "   ")
    assert polish.polish_draft(d["text"], d["facts"], "TS004")["polished"] is False


@pytest.mark.parametrize("bad", [
    "Hi Basava, your score is 92% and you must fix it. Can we talk?",                       # a number that is not in the facts
    "Hi Basava, your score is 16.7%. Ganesh did better, can we talk?",                      # a name that is not there
    "Hi Basava, your score is 16.7%, see DS006 for how. Can we talk?",                      # a person code that is not there
    "Ganesh, your score is 16.7%. Can we talk about it today?",                             # an invented name at the start of a sentence
    "Hi Basava, " + "your score is 16.7% " * 30])                                           # far longer than the original
def test_a_polish_that_adds_a_number_a_name_or_a_code_is_rejected(test_db, monkeypatch, bad):
    d = a_draft()
    monkeypatch.setattr(llm, "complete", lambda p, s=None: bad)
    assert polish.polish_draft(d["text"], d["facts"], "TS004") == {"text": d["text"], "polished": False, "provider": None}


def test_a_slow_model_is_cut_off_by_the_time_budget(test_db, monkeypatch):
    d = a_draft()
    monkeypatch.setattr(polish, "POLISH_BUDGET_S", 0.2)
    monkeypatch.setattr(llm, "complete", lambda p, s=None: time.sleep(1.5) or "Hi Basava, can we talk?")
    start = time.time()
    out = polish.polish_draft(d["text"], d["facts"], "TS004")
    assert out["polished"] is False and out["text"] == d["text"] and time.time() - start < 1.0


def test_the_default_budget_fits_a_slow_local_model():
    assert polish.POLISH_BUDGET_S >= 45          # ollama needed about 35 s for a 230-character draft on a laptop


def test_typed_text_with_no_facts_is_polished_when_it_adds_nothing(test_db, monkeypatch):
    typed = "need explanation for the 3 missed visits on Monday"
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "Can you explain the 3 missed visits on Monday?")
    out = polish.polish_draft(typed, {}, "TS004")
    assert out["polished"] is True and out["text"] == "Can you explain the 3 missed visits on Monday?"


def test_polish_writes_nothing_and_never_polishes_empty_text(test_db, monkeypatch):
    d, before = a_draft(), counts()
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "Hi Basava, can we talk?")
    polish.polish_draft(d["text"], d["facts"], "TS004")
    assert counts() == before
    assert polish.polish_draft("", {}, "TS004") == {"text": "", "polished": False, "provider": None}


# ---------------------------------------------------------------- the name guard
def test_unknown_names_catches_names_and_codes_only_when_they_are_new():
    facts = {"recipient_name": "Basava Raj", "recipient_code": "DS008"}
    assert guard.unknown_names("Hi Basava, DS008 is fine.", facts) == []
    assert guard.unknown_names("Hi Basava, ask Ganesh about DS006.", facts) == ["DS006", "Ganesh"]
    assert guard.unknown_names("Ganesh, hello.", facts, ["ganesh"]) == ["Ganesh"]
    assert guard.unknown_names("Thanks, see you soon.", facts, ["ganesh"]) == []
