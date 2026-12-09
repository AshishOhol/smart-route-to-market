"""A3: tasks, messages, notifications, emailer, accounts, replan parameters (real DS005 / TS003 cases)."""
import smtplib

import pytest

from core import db
from engine import accounts, clock, emailer, messages, notifications, replan, tasks
from engine._util import fetch, fetch_one
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound


# ---------------------------------------------------------------- tasks
def test_create_task_matches_contract(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Visit the 4 carry-over outlets first", "2026-12-10 17:00:00")
    assert t == {"task_id": "TK000001", "status": "Open", "assigned_by": "TS003", "assigned_to": "DS005",
                 "due_at": "2026-12-10 17:00:00", "escalated_to": None}
    n = notifications.list_notifications("DS005")
    assert n[0]["notif_type"] == "Task" and n[0]["ref_id"] == "TK000001"
    item = fetch_one("SELECT item_type, status, due_at FROM APP.DAILY_CHECKLIST WHERE ref_id = 'TK000001'")
    assert item == {"item_type": "Task", "status": "Open", "due_at": "2026-12-10 17:00:00"}


def test_create_task_only_downwards(fresh_db):
    with pytest.raises(NotAllowed):
        tasks.create_task("DS005", "TS003", "x", "2026-12-10 17:00:00")
    with pytest.raises(NotAllowed):
        tasks.create_task("TS003", "DS001", "x", "2026-12-10 17:00:00")      # another team
    with pytest.raises(NotAllowed):
        tasks.create_task("TS003", "TS003", "x", "2026-12-10 17:00:00")
    assert tasks.create_task("GT001", "DS008", "x", "2026-12-10 17:00:00")["task_id"] == "TK000001"
    with pytest.raises(BadInput):
        tasks.create_task("TS003", "DS005", " ", "2026-12-10 17:00:00")
    with pytest.raises(BadInput):
        tasks.create_task("TS003", "DS005", "x", "tomorrow")


def test_snooze_matches_contract_and_done(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Visit the 4 carry-over outlets first", "2026-12-10 17:00:00")
    s = tasks.update_task(t["task_id"], "DS005", "snooze", hours=2)
    assert s == {"task_id": "TK000001", "status": "Snoozed", "snoozed_until": "2026-12-10 19:00:00"}
    with pytest.raises(BadInput):
        tasks.update_task(t["task_id"], "DS005", "snooze")
    with pytest.raises(NotAllowed):
        tasks.update_task(t["task_id"], "DS006", "done")
    d = tasks.update_task(t["task_id"], "TS003", "done")
    assert d["status"] == "Done"
    with pytest.raises(InvalidState):
        tasks.update_task(t["task_id"], "DS005", "done")
    assert fetch_one("SELECT status FROM APP.DAILY_CHECKLIST WHERE ref_id = 'TK000001'")["status"] == "Done"


def test_list_tasks_views_and_overdue(fresh_db):
    tasks.create_task("TS003", "DS005", "Late one", "2026-12-10 11:00:00")
    tasks.create_task("TS003", "DS005", "Later one", "2026-12-10 17:00:00")
    mine = tasks.list_tasks("DS005")
    assert [(r["title"], r["is_overdue"]) for r in mine] == [("Late one", True), ("Later one", False)]
    assert mine[0]["assigned_by_name"] == "Kiran Naik" and mine[0]["assigned_to_name"] == "Mahesh Rao"
    assert len(tasks.list_tasks("TS003", "assigned_by_me")) == 2
    assert tasks.list_tasks("DS005", status="Done") == []
    assert tasks.list_tasks("TS003", "escalated_to_me") == []
    with pytest.raises(BadInput):
        tasks.list_tasks("DS005", "everything")


def test_manual_escalation_goes_up_and_stops_at_top(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Visit the 4 carry-over outlets first", "2026-12-10 17:00:00")
    first = tasks.escalate_task(t["task_id"], "DS005")
    assert first == {"task_id": "TK000001", "status": "Escalated", "escalated_to": "TS003",
                     "escalation_id": "ES000001"}
    row = fetch_one("SELECT rule_code, subject_persona, from_persona, to_persona, step, email_id "
                    "FROM APP.ESCALATION_LOG")
    assert row == {"rule_code": "MANUAL", "subject_persona": "DS005", "from_persona": "DS005",
                   "to_persona": "TS003", "step": 1, "email_id": "EM000001"}
    for expected in ("AS003", "RS003", "CH002", "GT001"):
        assert tasks.escalate_task(t["task_id"], "TS003" if expected == "AS003" else "DS005")["escalated_to"] == expected
    with pytest.raises(InvalidState, match="Already at the top"):
        tasks.escalate_task(t["task_id"], "DS005")
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.EMAIL_LOG")["n"] == 5


# ---------------------------------------------------------------- messages
def test_nudge_and_acknowledge(fresh_db):
    n = messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    assert n == {"message_id": "MS000001", "thread_id": "DM:DS005|TS003", "msg_type": "Nudge", "sender": "TS003",
                 "recipient": "DS005", "acknowledged_at": None,
                 "text": "Please start with the carry-over outlets", "recipient_code": "DS005"}  # A11 added text, recipient_code
    assert notifications.unread_count("DS005") == 1
    with pytest.raises(NotAllowed):
        messages.send_nudge("DS005", "TS003", "up?")
    with pytest.raises(NotAllowed):
        messages.acknowledge_nudge("MS000001", "TS003")
    ack = messages.acknowledge_nudge("MS000001", "DS005")
    assert ack["acknowledged_at"] == "2026-12-10 12:00:00" and notifications.unread_count("DS005") == 0


def test_reading_nudge_notification_acknowledges(fresh_db):
    messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    assert notifications.mark_read("DS005") == 1
    assert fetch_one("SELECT acknowledged_at FROM APP.MESSAGES")["acknowledged_at"] == "2026-12-10 12:00:00"


def test_system_nudge(fresh_db):
    n = messages.send_nudge("SYSTEM", "DS005", "You have not checked in yet")
    assert n["sender"] == "SYSTEM" and n["thread_id"] == "DM:DS005|SYSTEM"


def test_mention_notifies_and_email_logged(fresh_db):
    r = messages.send_message("TS003", "TEAM:TS003", "@DS005 please call OL000578 today", send_as_email=True)
    assert r["message_id"] == "MS000001" and r["mentions"] == ["DS005"] and r["sent_as_email"] is True
    assert r["email_id"] == "EM000001" and r["email_status"] == "Skipped"
    n = notifications.list_notifications("DS005", unread_only=True)
    assert [(x["notif_type"], x["ref_id"]) for x in n] == [("Mention", "MS000001")]
    assert notifications.unread_count("DS006") == 0                         # not tagged
    mail = fetch("SELECT intended_to_persona, intended_to_email, status FROM APP.EMAIL_LOG ORDER BY email_id")
    assert [m["intended_to_persona"] for m in mail] == ["DS005", "DS006"]
    assert mail[0]["intended_to_email"] == "ds005@srtm-demo.local"
    t = {x["thread_id"]: x for x in messages.chat_threads("DS005")}["GRP:TSE:TS003"]
    assert t["unread_mentions"] == 1 and t["members"] == ["TS003", "DS005", "DS006"]
    assert t["title"] == "TSE team - TS003 (Kiran Naik)" and t["last_message"] == "@DS005 please call OL000578 today"
    msgs = messages.list_messages("TEAM:TS003", "DS005")
    assert msgs[0]["sender_name"] == "Kiran Naik" and msgs[0]["sent_as_email"] is True


def test_message_rules(fresh_db):
    with pytest.raises(BadInput, match="DS001"):
        messages.send_message("TS003", "TEAM:TS003", "@DS001 hello")              # not in the thread
    with pytest.raises(BadInput):
        messages.send_message("TS003", "TEAM:TS003", "@XX999 hello")
    with pytest.raises(NotAllowed):
        messages.send_message("DS001", "TEAM:TS003", "hello")                     # not a member
    with pytest.raises(NotAllowed):
        messages.list_messages("TEAM:TS003", "DS001")
    with pytest.raises(NotAllowed):
        messages.send_message("DS005", "DM:DS001|DS005", "hi")                    # a DSR of another TSE is not a peer
    with pytest.raises(BadInput):
        messages.send_message("TS003", "TEAM:TS003", "  ")
    dm = messages.send_message("DS005", "DM:DS005|TS003", "Running late")
    assert dm["thread_id"] == "DM:DS005|TS003" and dm["mentions"] == []
    assert fetch_one("SELECT recipient FROM APP.MESSAGES WHERE message_id = ?", [dm["message_id"]])["recipient"] == "TS003"
    assert any(t["thread_id"] == "DM:DS005|TS003" for t in messages.chat_threads("TS003"))


# ---------------------------------------------------------------- notifications
def test_notifications_read_and_ignore_others(fresh_db):
    notifications.add("DS005", "System", "One", "b", "Visit", "x1")
    notifications.add("DS005", "System", "Two", "b", "Visit", "x2")
    other = notifications.add("DS006", "System", "Other", "b", "Visit", "x3")
    assert notifications.add("DS005", "System", "One", "b", "Visit", "x1") is None       # duplicate
    assert notifications.unread_count("DS005") == 2
    assert notifications.mark_read("DS005", [other]) == 0
    assert notifications.unread_count("DS006") == 1
    assert notifications.mark_read("DS005", ["NT000001"]) == 1
    assert notifications.mark_read("DS005") == 1 and notifications.mark_read("DS005") == 0
    assert notifications.mark_read("DS005", []) == 0
    assert [n["title"] for n in notifications.list_notifications("DS005")] == ["Two", "One"]
    assert notifications.list_notifications("DS005", unread_only=True) == []


# ---------------------------------------------------------------- emailer
def test_email_sent_routed_to_test_inbox(fresh_db, monkeypatch):
    sent = []
    monkeypatch.setattr(emailer, "_smtp_config", lambda: {"host": "h", "port": 587, "user": "me@x.test",
                                                          "app_password": "SECRET-PW", "route_to": "inbox@x.test"})
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, subject, body: sent.append((cfg["route_to"], subject, body)))
    monkeypatch.setattr(emailer, "_route_to", lambda: "inbox@x.test")
    r = emailer.send_email("Chat", "MS000001", "DS005", "Hello", "Body text")
    assert r["status"] == "Sent" and r["created"] is True
    assert sent[0][0] == "inbox@x.test" and "ds005@srtm-demo.local" in sent[0][2]
    row = fetch_one("SELECT intended_to_email, routed_to_email, status FROM APP.EMAIL_LOG")
    assert row == {"intended_to_email": "ds005@srtm-demo.local", "routed_to_email": "inbox@x.test", "status": "Sent"}
    again = emailer.send_email("Chat", "MS000001", "DS005", "Hello", "Body text")      # idempotent
    assert again["created"] is False and len(sent) == 1


def test_email_failure_is_logged_without_secret(fresh_db, monkeypatch):
    monkeypatch.setattr(emailer, "_smtp_config", lambda: {"host": "h", "port": 587, "user": "me@x.test",
                                                          "app_password": "SECRET-PW", "route_to": "inbox@x.test"})

    def boom(cfg, subject, body):
        raise smtplib.SMTPAuthenticationError(535, b"bad login")
    monkeypatch.setattr(emailer, "_deliver", boom)
    r = emailer.send_email("Chat", "MS000002", "DS005", "Hello", "Body")
    assert r["status"] == "Failed" and "SMTPAuthenticationError" in r["error"] and "SECRET-PW" not in r["error"]


def test_email_skipped_when_not_configured_logs_intended_recipient(fresh_db):
    r = emailer.send_email("Escalation", "ES000009", "AS003", "Subject", "Body")
    assert r["status"] == "Skipped"
    row = fetch_one("SELECT intended_to_persona, intended_to_email, status, error FROM APP.EMAIL_LOG")
    assert row["intended_to_persona"] == "AS003" and row["status"] == "Skipped" and row["error"]
    assert row["intended_to_email"] and row["intended_to_email"].startswith("as003")


def test_route_to_secret_precedence(fresh_db, monkeypatch):
    def fake(values):
        return lambda name, default=None: values.get(name, default)
    both = {"EMAIL_ROUTE_TO": "top@x.test", "smtp": {"user": "u", "app_password": "p", "demo_inbox": "demo@x.test"}}
    monkeypatch.undo()                                                         # drop the autouse "not configured" patch
    monkeypatch.setattr(db, "get_secret", fake(both))
    assert emailer._smtp_config()["route_to"] == "top@x.test"
    monkeypatch.setattr(db, "get_secret", fake({"smtp": both["smtp"]}))
    assert emailer._smtp_config()["route_to"] == "demo@x.test"
    monkeypatch.setattr(db, "get_secret", fake({"smtp": {"user": "u", "app_password": "p"}}))
    assert emailer._smtp_config() is None                                      # nowhere to send


# ---------------------------------------------------------------- accounts
def test_check_login_matches_contract(fresh_db):
    assert accounts.check_login("ds005", "Demo@123") == {
        "persona_code": "DS005", "persona_name": "Mahesh Rao", "role": "DSR", "reports_to": "TS003",
        "asm_code": "AS003", "tse_code": "TS003", "area": "Jayanagar", "email": "ds005@srtm-demo.local",
        "home_page": "My Day"}
    assert accounts.check_login(" GT001 ", "Demo@123")["home_page"] == "Team"
    assert accounts.check_login("ts003", "Demo@123")["home_page"] == "My Day"


def test_check_login_same_message_for_both_failures(fresh_db):
    with pytest.raises(NotAllowed, match="Wrong login or password"):
        accounts.check_login("ds005", "wrong")
    with pytest.raises(NotAllowed, match="Wrong login or password"):
        accounts.check_login("nobody", "Demo@123")
    with pytest.raises(NotAllowed):
        accounts.check_login("ds005", "")


def test_scope_and_chat_contacts(fresh_db):
    s = accounts.scope("AS003")
    assert [r["persona_code"] for r in s] == ["AS003", "TS003", "DS005", "DS006"] and s[0]["is_self"] is True
    assert len(accounts.scope("GT001")) == 23
    with pytest.raises(NotFound):
        accounts.scope("XX001")
    assert accounts.chat_contacts("DS005") == [
        {"persona_code": "TS003", "persona_name": "Kiran Naik", "role": "TSE", "relation": "manager"},
        {"persona_code": "DS006", "persona_name": "Ganesh Nayak", "role": "DSR", "relation": "peer"}]
    c = accounts.chat_contacts("TS003")
    assert [(x["persona_code"], x["relation"]) for x in c] == [("AS003", "manager"), ("DS005", "direct_report"),
                                                               ("DS006", "direct_report")]
    assert "TS004" not in [x["persona_code"] for x in accounts.chat_contacts("DS005")]       # other TSE's team is no peer


# ---------------------------------------------------------------- replan parameters
def test_replan_needs_thresholds_when_not_run_by_generator():
    with pytest.raises(ValueError, match="needs T"):
        replan.build_next_plan({}, [], [], {}, None, {}, {}, {})


def test_replan_uses_given_thresholds(fresh_db):
    from datetime import date
    T = {"SCORE_W_CLASS_A": 3, "SCORE_W_CLASS_B": 2, "SCORE_W_CLASS_C": 1, "REPLAN_CAP": 2, "CARRY_RADIUS_KM": 2}
    outlets = {c: {"outlet_code": c, "outlet_class": k, "beat_code": "B2", "route_seq": i, "latitude": 12.9,
                   "longitude": 77.6} for i, (c, k) in enumerate([("O1", "A"), ("O2", "B"), ("O3", "C")], 1)}
    outlets["M1"] = {"outlet_code": "M1", "outlet_class": "C", "beat_code": "B1", "route_seq": 1,
                     "latitude": 12.9, "longitude": 77.6}
    as_of = date(2026, 12, 11)
    rows, status, dropped = replan.build_next_plan(
        {"beat_code": "B2", "centre_lat": 12.9, "centre_lon": 77.6}, [outlets["O1"]], ["M1"], outlets, as_of,
        {c: date(2026, 12, 1) for c in outlets}, {c: date(2026, 12, 1) for c in outlets}, {},
        (), T=T, haversine_m=lambda a, b, c, d: 100.0)
    assert [r["outlet_code"] for r in rows] == ["M1", "O1"] and status == "Pending"          # carry-over first, cap 2
    assert rows[0]["priority_score"] == pytest.approx(1 + 10 / 7 + 10 / 7, abs=0.01) and dropped == []
