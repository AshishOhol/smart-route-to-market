"""Saving actions (CONTRACT 3.12 blocks C and D): assign, comment, done, remind, accept, on a private CSV-built DB.

Never data/srtm.duckdb, never the laptop clock (a fixture makes every datetime.now()/today() call fail).
"""
import datetime as real_dt

import pytest

from core import db
from engine import action_store as store
from engine import actions as ac
from engine import clock, tasks
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

NOW = "2026-12-10 12:00:00"
LOOKS = ["APP.TASKS", "APP.ACTION_ITEM", "APP.ACTION_EVENT", "APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.MESSAGES"]


def count(table):
    return db.query(f"SELECT COUNT(*) AS n FROM {table}")["n"][0]


def counts():
    return {t: count(t) for t in LOOKS}


class NoNow(real_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        raise AssertionError("real clock used: datetime.now()")

    @classmethod
    def today(cls):
        raise AssertionError("real clock used: datetime.today()")

    @classmethod
    def utcnow(cls):
        raise AssertionError("real clock used: datetime.utcnow()")


class NoToday(real_dt.date):
    @classmethod
    def today(cls):
        raise AssertionError("real clock used: date.today()")


@pytest.fixture
def day(fresh_db, monkeypatch):
    """The demo clock at 10 Dec 12:00; any call to the real clock from an engine module fails the test."""
    clock.set_now(NOW)
    import sys
    for name, mod in list(sys.modules.items()):
        if name.startswith("engine.") and mod is not None:
            if getattr(mod, "datetime", None) is real_dt.datetime:
                monkeypatch.setattr(mod, "datetime", NoNow)
            if getattr(mod, "date", None) is real_dt.date:
                monkeypatch.setattr(mod, "date", NoToday)
    return NOW


def pick(viewer="CH002"):
    """The first action the viewer can assign, plus the whole list."""
    rows = ac.top_actions(viewer)
    return next(r for r in rows if r["assignable"]), rows


def test_assign_creates_exactly_one_task_and_one_event(day):
    row, _ = pick()
    before = counts()
    res = ac.assign_action("CH002", row["action_id"])
    after = counts()
    assert list(res) == ["action_id", "status", "task_id", "assigned_to", "assigned_to_name", "due_at"]
    assert res["status"] == "Assigned" and res["assigned_to"] == row["owner_code"]
    assert res["due_at"] == f"{row['due_date']} 17:00:00" and res["assigned_to_name"] == row["owner_name"]
    assert after["APP.TASKS"] == before["APP.TASKS"] + 1
    assert after["APP.ACTION_ITEM"] == before["APP.ACTION_ITEM"] + 1
    assert after["APP.ACTION_EVENT"] == before["APP.ACTION_EVENT"] + 1
    item = store.saved_by_id(row["action_id"])
    assert item["task_id"] == res["task_id"] and item["status"] == "Assigned" and item["assigned_by"] == "CH002"
    assert item["created_at"].startswith("2026-12-10 12:00")
    task = tasks._task(res["task_id"])
    assert task["assigned_to"] == row["owner_code"] and task["title"] == row["title"]


def test_second_assign_is_refused_and_creates_nothing(day):
    row, _ = pick()
    ac.assign_action("CH002", row["action_id"])
    before = counts()
    with pytest.raises(InvalidState, match="already assigned"):
        ac.assign_action("CH002", row["action_id"])
    assert counts() == before


def test_assigned_row_keeps_its_place_with_saved_values_and_new_keys(day):
    row, rows = pick()
    res = ac.assign_action("CH002", row["action_id"], due_at="2026-12-14 17:00:00", note="Please start Monday")
    now_rows = ac.top_actions("CH002")
    new = next(r for r in now_rows if r["action_id"] == row["action_id"])
    assert new["status"] == "Assigned" and new["task_id"] == res["task_id"] and new["due_at"] == "2026-12-14 17:00:00"
    assert new["assigned_to"] == res["assigned_to"] and new["assigned_to_name"] == res["assigned_to_name"]
    assert [r["action_id"] for r in now_rows] == [r["action_id"] for r in rows]
    unchanged = {k: v for k, v in new.items() if k not in ("status", "task_id", "assigned_to", "assigned_to_name", "due_at")}
    assert unchanged == {k: v for k, v in row.items() if k not in ("status", "task_id")}
    assert all(list(r) == ac_keys() for r in now_rows if r["status"] == "Open")


def ac_keys():
    return ["rank", "action_id", "title", "problem", "evidence", "action", "owner_code", "owner_name", "priority", "due_date",
            "expected_impact", "kpi", "status", "task_id", "chips", "assignable"]


def test_a_second_viewer_sees_assigned_and_cannot_assign(day):
    gt = {r["action_id"]: r for r in ac.top_actions("GT001", limit=50)}
    ch = {r["action_id"]: r for r in ac.top_actions("CH002")}
    shared = [i for i in ch if i in gt and ch[i]["assignable"]]
    assert shared
    ac.assign_action("CH002", shared[0])
    assert next(r for r in ac.top_actions("GT001", limit=50) if r["action_id"] == shared[0])["status"] == "Assigned"
    with pytest.raises(InvalidState):
        ac.assign_action("GT001", shared[0])


def test_done_leaves_the_list_and_the_next_one_moves_up(day):
    before = ac.top_actions("GT001")
    full = ac.top_actions("GT001", limit=50)
    assert len(before) == 5 and len(full) > 5
    res = ac.mark_action_done("GT001", before[0]["action_id"])
    assert res["status"] == "Done" and res["task_id"] is None and res["done_at"] == NOW
    after = ac.top_actions("GT001")
    assert len(after) == 5 and before[0]["action_id"] not in [r["action_id"] for r in after]
    assert [r["action_id"] for r in after] == [r["action_id"] for r in full[1:6]]
    assert [r["rank"] for r in after] == [1, 2, 3, 4, 5]
    with pytest.raises(InvalidState):
        ac.mark_action_done("GT001", before[0]["action_id"])
    with pytest.raises(InvalidState):
        ac.assign_action("GT001", before[0]["action_id"])


def test_done_on_an_assigned_action_closes_the_task(day):
    row, _ = pick()
    res = ac.assign_action("CH002", row["action_id"])
    done = ac.mark_action_done("CH002", row["action_id"])
    assert done["task_id"] == res["task_id"] and tasks._task(res["task_id"])["status"] == "Done"
    assert row["action_id"] not in [r["action_id"] for r in ac.top_actions("CH002")]


def test_reminder_twice_inside_24_hours_is_refused(day):
    row, _ = pick()
    tid = ac.assign_action("CH002", row["action_id"])["task_id"]
    before = counts()
    first = ac.remind_task(tid, "CH002")
    assert list(first) == ["task_id", "reminded", "message_id", "at"] and first["at"] == NOW
    assert counts()["APP.MESSAGES"] == before["APP.MESSAGES"] + 1
    clock.set_now("2026-12-11 11:59:59")
    with pytest.raises(InvalidState, match="24 hours"):
        ac.remind_task(tid, "CH002")
    assert counts()["APP.MESSAGES"] == before["APP.MESSAGES"] + 1
    clock.set_now("2026-12-11 12:00:00")
    second = ac.remind_task(tid, "CH002")
    ev = store.events("Task", tid, "Reminder")
    assert len(ev) == 2 and ev[0]["related_ref"] == first["message_id"] and ev[1]["related_ref"] == second["message_id"]


def test_the_reminder_window_reads_the_setting_with_a_24_hour_fallback(day):
    assert store.reminder_hours() == 24.0
    assert "ESCALATION_HOURS" not in open(store.__file__, encoding="utf-8").read().replace("ESCALATION_HOURS)", "")
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('ACTION_REMINDER_HOURS', '2')")
    assert store.reminder_hours() == 2.0


def test_remind_rules(day):
    row, _ = pick()
    tid = ac.assign_action("CH002", row["action_id"])["task_id"]
    with pytest.raises(NotAllowed):
        ac.remind_task(tid, row["owner_code"])
    with pytest.raises(NotFound):
        ac.remind_task("TK999999", "CH002")
    tasks.update_task(tid, "CH002", "done")
    with pytest.raises(InvalidState, match="done"):
        ac.remind_task(tid, "CH002")


def test_accept_and_comment_show_in_assigned_tasks(day):
    row, _ = pick()
    res = ac.assign_action("CH002", row["action_id"])
    tid, who = res["task_id"], res["assigned_to"]
    with pytest.raises(NotAllowed):
        ac.accept_task(tid, "CH002")
    first = ac.accept_task(tid, who)
    assert first == {"task_id": tid, "status": "Accepted", "at": NOW}
    assert ac.accept_task(tid, who) == first and len(store.events("Task", tid, "Accepted")) == 1
    clock.set_now("2026-12-10 14:20:00")
    c = ac.comment_task(tid, who, "  Meeting set for Friday ")
    assert list(c) == ["task_id", "event_id", "by", "at", "body"] and c["body"] == "Meeting set for Friday"
    mine = next(t for t in ac.assigned_tasks("CH002") if t["task_id"] == tid)
    assert mine["status"] == "Accepted"
    assert mine["latest_comment"] == {"text": "Meeting set for Friday", "author": who,
                                      "author_name": res["assigned_to_name"], "at": "2026-12-10 14:20:00"}
    assert [t["task_id"] for t in ac.assigned_tasks("CH002", status="Accepted")] == [tid]
    tasks.update_task(tid, who, "snooze", hours=2)
    assert next(t for t in ac.assigned_tasks("CH002") if t["task_id"] == tid)["status"] == "Snoozed"
    with pytest.raises(NotAllowed):
        ac.comment_task(tid, "DS001", "hello")
    with pytest.raises(BadInput):
        ac.comment_task(tid, who, "   ")


def test_action_comments_come_back_oldest_first(day):
    row, _ = pick()
    assert ac.action_comments("CH002", row["action_id"]) == []
    clock.set_now("2026-12-10 12:05:00")
    a = ac.comment_action("CH002", row["action_id"], "First")
    clock.set_now("2026-12-10 12:06:00")
    ac.comment_action("CH002", row["action_id"], "Second")
    got = ac.action_comments("CH002", row["action_id"])
    assert [g["body"] for g in got] == ["First", "Second"] and list(got[0]) == ["event_id", "by", "by_name", "at", "body"]
    assert a["at"] == "2026-12-10 12:05:00" and got[0]["by_name"]
    assert store.saved_by_id(row["action_id"])["status"] == "Open"
    with pytest.raises(BadInput):
        ac.comment_action("CH002", row["action_id"], "")


def test_scope_and_input_errors(day):
    row, _ = pick()
    with pytest.raises(NotFound, match="not in today's list"):
        ac.assign_action("CH002", "AC999999")
    with pytest.raises(NotFound):
        ac.assign_action("NOBODY", row["action_id"])
    with pytest.raises(BadInput):
        ac.assign_action("CH002", row["action_id"], due_at="tomorrow")
    with pytest.raises(NotAllowed):
        ac.assign_action("CH002", row["action_id"], assigned_to="GT001")
    with pytest.raises(NotAllowed):
        ac.assign_action("CH002", row["action_id"], assigned_to="CH002")
    with pytest.raises(NotAllowed):
        ac.assign_action("TS004", row["action_id"])                       # not a leader: the screen is GT and CH only
    ac.assign_action("CH002", row["action_id"])
    with pytest.raises(NotAllowed):
        ac.comment_action("CH001", row["action_id"], "peek")             # saved row, owner outside CH001's team
    with pytest.raises(NotAllowed):
        ac.mark_action_done("CH001", row["action_id"])


def test_a_viewer_below_the_owner_cannot_change_the_action(day):
    gt_rows = ac.top_actions("GT001", limit=50)
    own_gt = [r for r in gt_rows if r["owner_code"] == "GT001"]
    if own_gt:
        with pytest.raises(NotAllowed):
            ac.mark_action_done("CH002", own_gt[0]["action_id"])


def test_a_failure_between_the_task_and_the_link_leaves_nothing_behind(day, monkeypatch):
    row, _ = pick()
    before = counts()

    def boom(*a, **k):
        raise RuntimeError("simulated crash after the task was created")

    monkeypatch.setattr(store, "update_item", boom)
    with pytest.raises(RuntimeError):
        ac.assign_action("CH002", row["action_id"])
    assert counts() == before
    assert store.saved_by_id(row["action_id"]) is None
    monkeypatch.undo()
    clock.set_now(NOW)
    ac.assign_action("CH002", row["action_id"])                           # the connection is usable and a retry works
    assert count("APP.TASKS") == before["APP.TASKS"] + 1


def test_a_failure_while_writing_the_event_leaves_nothing_behind(day, monkeypatch):
    row, _ = pick()
    before = counts()
    monkeypatch.setattr(store, "add_event", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("event write failed")))
    with pytest.raises(RuntimeError):
        ac.assign_action("CH002", row["action_id"])
    assert counts() == before


def test_the_transaction_helper_rolls_back_and_nests(day):
    n = count("APP.TASKS")
    with pytest.raises(ValueError):
        with db.transaction():
            with db.transaction():
                tasks.create_task("CH002", "AS004", "inner", "2026-12-14 17:00:00")
            raise ValueError("outer fails")
    assert count("APP.TASKS") == n
    with db.transaction():
        tasks.create_task("CH002", "AS004", "kept", "2026-12-14 17:00:00")
    assert count("APP.TASKS") == n + 1


def test_advance_to_next_day_and_the_reminder_window(day):
    row, _ = pick()
    tid = ac.assign_action("CH002", row["action_id"])["task_id"]
    ac.remind_task(tid, "CH002")
    clock.advance_day()                                                   # 11 Dec 07:00, 19 h later
    with pytest.raises(InvalidState):
        ac.remind_task(tid, "CH002")
    clock.set_now("2026-12-11 12:00:00")
    assert ac.remind_task(tid, "CH002")["at"] == "2026-12-11 12:00:00"
    assert store.saved_by_id(row["action_id"])["status"] == "Assigned"     # found by id on the next day
    assert ac.action_comments("CH002", row["action_id"]) == []
    assert ac.comment_action("CH002", row["action_id"], "still on it")["at"] == "2026-12-11 12:00:00"


def test_an_unsaved_id_from_another_day_is_not_found(day):
    row, _ = pick()
    clock.advance_day()
    with pytest.raises(NotFound, match="reload"):
        ac.assign_action("CH002", row["action_id"])


def test_assignable_people_are_strictly_below_with_the_suggested_owner_first(day):
    row, _ = pick("GT001")
    people = ac.assignable_people("GT001", row["action_id"])
    assert all(list(p) == ["code", "name", "role", "suggested"] for p in people)
    codes = [p["code"] for p in people]
    assert "GT001" not in codes and len(codes) == 22 and len(set(codes)) == 22
    assert people[0]["code"] == row["owner_code"] and people[0]["suggested"] is True
    assert [p["suggested"] for p in people].count(True) == 1
    ch = ac.assignable_people("CH002", pick()[0]["action_id"])
    below = {r["persona_code"] for r in db_scope("CH002")} - {"CH002"}
    assert {p["code"] for p in ch} == below and "GT001" not in {p["code"] for p in ch}


def db_scope(viewer):
    from engine._util import fetch
    return fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])


def own_action(viewer):
    """An action whose suggested owner is the viewer himself/herself (or None)."""
    return next((r for r in ac.top_actions(viewer, limit=50) if r["owner_code"] == viewer), None)


def cl001(viewer):
    """The RUNRATE_GAP action on cluster CL001 as the viewer sees it."""
    rows = ac.top_actions(viewer, limit=50)
    return next(r for r in rows if "CL001" in r["title"] or r["action_id"] == ids_of(viewer)[("RUNRATE_GAP", "CL001")])


def ids_of(viewer):
    built = ac.ranked_candidates(viewer)
    return built[1]


def test_ch001_on_the_cl001_gap_has_no_suggested_person_and_gt001_assigns_to_ch001(day):
    row = cl001("CH001")
    assert row["owner_code"] == "CH001" and row["assignable"] is False
    people = ac.assignable_people("CH001", row["action_id"])
    assert people and not any(p["suggested"] for p in people) and "CH001" not in [p["code"] for p in people]
    before = counts()
    with pytest.raises(BadInput, match="choose an assignee"):
        ac.assign_action("CH001", row["action_id"])
    with pytest.raises(NotAllowed):                                      # no self-assignment
        ac.assign_action("CH001", row["action_id"], assigned_to="CH001")
    assert counts() == before
    gt_row = cl001("GT001")
    assert gt_row["action_id"] == row["action_id"] and gt_row["owner_code"] == "CH001"
    gt_people = ac.assignable_people("GT001", row["action_id"])
    assert gt_people[0]["code"] == "CH001" and gt_people[0]["suggested"] is True
    res = ac.assign_action("GT001", row["action_id"])
    assert res["assigned_to"] == "CH001" and tasks._task(res["task_id"])["assigned_to"] == "CH001"


def test_an_explicit_assignee_not_below_the_viewer_is_not_allowed(day):
    row, _ = pick()
    for who in ("CH002", "GT001", "CH001"):
        with pytest.raises(NotAllowed):
            ac.assign_action("CH002", row["action_id"], assigned_to=who)


def test_assignable_people_errors(day):
    row, _ = pick()
    with pytest.raises(NotFound):
        ac.assignable_people("NOBODY", row["action_id"])
    with pytest.raises(NotFound, match="not in today's list"):
        ac.assignable_people("CH002", "AC999999")
    ac.assign_action("CH002", row["action_id"])
    with pytest.raises(NotAllowed):
        ac.assignable_people("CH001", row["action_id"])                  # saved, owner outside CH001's team


def pair_of(viewer, action_id):
    built = ac.ranked_candidates(viewer)
    return next(k for k, v in built[1].items() if v == action_id)


def test_an_assignment_made_on_10_dec_is_still_assigned_on_11_dec(day):
    row, _ = pick()
    pair = pair_of("CH002", row["action_id"])
    res = ac.assign_action("CH002", row["action_id"], due_at="2026-12-14 17:00:00")
    clock.advance_day()
    today = ac.top_actions("CH002", limit=50)
    mine = next(r for r in today if (r["title"] == row["title"]))
    assert mine["status"] == "Assigned" and mine["task_id"] == res["task_id"]
    assert mine["assigned_to"] == res["assigned_to"] and mine["due_at"] == "2026-12-14 17:00:00"
    assert mine["action_id"] != row["action_id"]                          # a new day, a new derived id
    assert pair_of("CH002", mine["action_id"]) == pair
    before = counts()
    with pytest.raises(InvalidState, match="already assigned"):
        ac.assign_action("CH002", mine["action_id"])                      # the new id finds the saved row: no second task
    assert counts() == before
    assert [r["status"] for r in today if r["action_id"] != mine["action_id"]].count("Assigned") == 0


def test_a_done_action_stays_out_on_11_dec_and_the_next_one_moves_up(day):
    first = ac.top_actions("GT001")
    ac.mark_action_done("GT001", first[0]["action_id"])
    clock.advance_day()
    full = ac.top_actions("GT001", limit=50)
    titles = [r["title"] for r in full]
    assert first[0]["title"] not in titles
    again = ac.top_actions("GT001")
    assert [r["title"] for r in again] == titles[:len(again)] and [r["rank"] for r in again] == list(range(1, len(again) + 1))


def test_done_on_the_new_id_closes_the_saved_row_and_comments_follow_it(day):
    row, _ = pick()
    old = row["action_id"]
    ac.comment_action("CH002", old, "first day")
    clock.advance_day()
    new = next(r for r in ac.top_actions("CH002", limit=50) if r["title"] == row["title"])
    assert new["status"] == "Open"                                        # only Open: the comment saved it as Open
    assert [c["body"] for c in ac.action_comments("CH002", new["action_id"])] == ["first day"]
    ac.comment_action("CH002", new["action_id"], "second day")
    assert [c["body"] for c in ac.action_comments("CH002", old)] == ["first day", "second day"]
    assert ac.mark_action_done("CH002", new["action_id"])["action_id"] == new["action_id"]
    assert store.saved_by_id(old)["status"] == "Done" and count("APP.ACTION_ITEM") == 1
    assert row["title"] not in [r["title"] for r in ac.top_actions("CH002", limit=50)]


def test_another_rule_entity_pair_is_not_affected_and_the_latest_row_decides(day):
    full = ac.top_actions("GT001", limit=50)
    ac.mark_action_done("GT001", full[0]["action_id"])
    clock.advance_day()
    after = ac.top_actions("GT001", limit=50)
    assert full[0]["title"] not in [r["title"] for r in after]
    assert all(r["status"] == "Open" for r in after)
    latest = store.saved_latest()
    assert len(latest) == 1
    pair = next(iter(latest))
    db.execute("INSERT INTO APP.ACTION_ITEM (action_id, action_date, rule_code, entity_code, status, created_at, updated_at) "
               "VALUES ('AC000777', '2026-12-09', ?, ?, 'Assigned', '2026-12-09 08:00:00', '2026-12-09 08:00:00')", list(pair))
    assert store.saved_latest()[pair]["status"] == "Done"                 # the later updated_at wins over the older Assigned row


def test_a_statement_from_another_thread_waits_for_the_transaction(day):
    import threading
    import time as real_time
    seen = {}

    def other():
        started = real_time.monotonic()
        seen["n"] = db.query("SELECT COUNT(*) AS n FROM APP.TASKS")["n"][0]
        seen["waited"] = real_time.monotonic() - started

    n = count("APP.TASKS")
    with pytest.raises(ValueError):
        with db.transaction():
            tasks.create_task("CH002", "AS004", "inside", "2026-12-14 17:00:00")
            t = threading.Thread(target=other)
            t.start()
            real_time.sleep(0.5)
            assert "n" not in seen                                        # still waiting: it cannot see or join the open transaction
            raise ValueError("roll back")
    t.join(10)
    assert seen["n"] == n and seen["waited"] >= 0.4                       # it ran after the rollback and saw no trace of the task
