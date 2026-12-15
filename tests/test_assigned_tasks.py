"""engine/actions.py: assigned_tasks (docs/executive_signatures.md block D), the read-only version that works without the action tables.

Hand-built tasks on a private copy of the CSV-built test database (never data/srtm.duckdb, no model, no open demo check-in).
Today latest_comment is always None and the status "Accepted" is never shown; as_of is validated and otherwise ignored.
"""
import pytest

from core import db
from engine import action_store as store
from engine import actions as ac
from engine import clock, tasks
from engine.errors import BadInput, NotAllowed, NotFound

KEYS = ["task_id", "title", "assigned_to", "assigned_to_name", "due_at", "status", "latest_comment", "is_overdue"]
NOW = "2026-12-10 12:00:00"


@pytest.fixture
def board(fresh_db):
    """CH002 assigned six tasks in every state; GT001 and CH001 one each; one stale task assigned outside CH001's scope."""
    clock.set_now(NOW)
    ids = {}
    ids["open_future"] = tasks.create_task("CH002", "AS004", "Meet TS004", "2026-12-14 17:00:00")["task_id"]
    ids["open_overdue"] = tasks.create_task("CH002", "TS004", "Send plan", "2026-12-09 17:00:00")["task_id"]
    ids["done"] = tasks.create_task("CH002", "TS003", "Confirm leave", "2026-12-09 10:00:00")["task_id"]
    tasks.update_task(ids["done"], "CH002", "done")
    ids["snoozed_future"] = tasks.create_task("CH002", "DS005", "Beat cover", "2026-12-08 17:00:00")["task_id"]
    tasks.update_task(ids["snoozed_future"], "CH002", "snooze", hours=24)                      # until 11 Dec 12:00
    ids["snoozed_past"] = tasks.create_task("CH002", "DS006", "Back-fill", "2026-12-08 17:00:00")["task_id"]
    tasks.update_task(ids["snoozed_past"], "CH002", "snooze", hours=24)
    db.execute("UPDATE APP.TASKS SET snoozed_until = '2026-12-09 08:00:00' WHERE task_id = ?", [ids["snoozed_past"]])
    ids["escalated"] = tasks.create_task("CH002", "AS003", "Review DS008", "2026-12-08 17:00:00")["task_id"]
    tasks.escalate_task(ids["escalated"], "CH002")
    ids["gt"] = tasks.create_task("GT001", "CH002", "Cluster plan", "2026-12-12 17:00:00")["task_id"]
    ids["ch1"] = tasks.create_task("CH001", "AS001", "Cover DS002", "2026-12-11 17:00:00")["task_id"]
    ids["stale"] = "TK999999"
    db.execute("INSERT INTO APP.TASKS (task_id, title, assigned_by, assigned_to, created_at, due_at, status, updated_at) "
               "VALUES (?, 'Stale', 'CH001', 'TS004', ?, '2026-12-13 17:00:00', 'Open', ?)", [ids["stale"], NOW, NOW])
    return ids


def by_id(rows):
    return {r["task_id"]: r for r in rows}


# ---------------------------------------------------------------- shape and ownership
def test_the_keys_are_exactly_the_sheets_in_order_with_no_extras(board):
    rows = ac.assigned_tasks("CH002")
    assert rows and all(list(r) == KEYS for r in rows)
    assert ac.TASK_KEYS == KEYS


def test_only_the_tasks_the_viewer_assigned_are_returned(board):
    ch2 = by_id(ac.assigned_tasks("CH002"))
    assert set(ch2) == {board[k] for k in ("open_future", "open_overdue", "done", "snoozed_future", "snoozed_past", "escalated")}
    assert set(by_id(ac.assigned_tasks("GT001"))) == {board["gt"]}
    assert ac.assigned_tasks("GT001")[0]["assigned_to"] == "CH002" and ac.assigned_tasks("GT001")[0]["assigned_to_name"] == "Priya Nair"


def test_rows_are_ordered_by_due_at_then_task_id(board):
    rows = ac.assigned_tasks("CH002")
    assert [(r["due_at"], r["task_id"]) for r in rows] == sorted((r["due_at"], r["task_id"]) for r in rows)
    assert rows[0]["due_at"] == "2026-12-08 17:00:00" and rows[-1]["task_id"] == board["open_future"]


def test_a_task_assigned_outside_the_viewers_scope_is_not_returned(board):
    ch1 = by_id(ac.assigned_tasks("CH001"))
    assert set(ch1) == {board["ch1"]}                                    # the stale task to TS004 (CL002) is dropped
    assert any(t["task_id"] == board["stale"] for t in tasks.list_tasks("CH001", "assigned_by_me"))     # list_tasks alone would return it


def test_an_escalated_task_stays_listed_for_the_assigner_with_the_original_assignee(board):
    row = by_id(ac.assigned_tasks("CH002"))[board["escalated"]]
    assert (row["status"], row["assigned_to"], row["assigned_to_name"]) == ("Escalated", "AS003", "Arjun Singh")


# ---------------------------------------------------------------- today's gaps against the sheet
def test_latest_comment_is_always_none_and_accepted_is_never_shown(board):
    rows = ac.assigned_tasks("CH002")
    assert all(r["latest_comment"] is None for r in rows)
    assert {r["status"] for r in rows} == {"Open", "Done", "Snoozed", "Escalated"} and "Accepted" not in {r["status"] for r in rows}
    assert by_id(rows)[board["open_future"]]["status"] == "Open"          # a stored Open stays Open


def test_the_two_helpers_return_empty_results_when_no_event_exists(board):
    assert store.latest_comments(list(board.values())) == {} and store.accepted_task_ids(list(board.values())) == set()
    assert store.latest_comments([]) == {} and store.accepted_task_ids([]) == set()


def test_display_status_turns_only_a_stored_open_task_into_accepted():
    accepted = {"T1", "T2", "T3", "T4"}
    got = [ac.display_status({"task_id": f"T{i}", "status": s}, accepted) for i, s in
           enumerate(["Open", "Snoozed", "Escalated", "Done"], start=1)]
    assert got == ["Accepted", "Snoozed", "Escalated", "Done"]           # Snoozed, Escalated and Done win over Accepted
    assert ac.display_status({"task_id": "T9", "status": "Open"}, accepted) == "Open"


def test_the_accepted_display_status_appears_when_the_helper_reports_acceptance(board, monkeypatch):
    monkeypatch.setattr(store, "accepted_task_ids", lambda ids: {board["open_future"], board["done"]})
    monkeypatch.setattr(store, "latest_comments", lambda ids: {board["open_future"]: {"text": "Meeting set", "author": "AS004",
                                                                                     "author_name": "Meena Krishnan",
                                                                                     "at": "2026-12-10 14:20:00"}})
    rows = by_id(ac.assigned_tasks("CH002"))
    assert rows[board["open_future"]]["status"] == "Accepted" and rows[board["done"]]["status"] == "Done"
    assert rows[board["open_future"]]["latest_comment"]["author_name"] == "Meena Krishnan"
    assert [r["task_id"] for r in ac.assigned_tasks("CH002", status="Accepted")] == [board["open_future"]]
    assert board["open_future"] not in {r["task_id"] for r in ac.assigned_tasks("CH002", status="Open")}


# ---------------------------------------------------------------- status filter
@pytest.mark.parametrize("status, key", [("Open", ["open_future", "open_overdue"]), ("Done", ["done"]),
                                         ("Snoozed", ["snoozed_future", "snoozed_past"]), ("Escalated", ["escalated"])])
def test_the_status_filter_returns_the_matching_rows(board, status, key):
    assert {r["task_id"] for r in ac.assigned_tasks("CH002", status=status)} == {board[k] for k in key}


def test_accepted_filter_is_valid_and_empty_today_and_none_returns_all(board):
    assert ac.assigned_tasks("CH002", status="Accepted") == [] and len(ac.assigned_tasks("CH002", status=None)) == 6


@pytest.mark.parametrize("bad", ["open", "Pending", "", "Overdue"])
def test_an_unknown_status_is_bad_input(board, bad):
    with pytest.raises(BadInput):
        ac.assigned_tasks("CH002", status=bad)


# ---------------------------------------------------------------- is_overdue equals list_tasks
def test_is_overdue_for_each_state(board):
    rows = by_id(ac.assigned_tasks("CH002"))
    assert {k: rows[board[k]]["is_overdue"] for k in ("open_future", "open_overdue", "done", "snoozed_future", "snoozed_past",
                                                      "escalated")} == {
        "open_future": False, "open_overdue": True, "done": False, "snoozed_future": False, "snoozed_past": True,
        "escalated": True}


def test_is_overdue_always_equals_the_value_list_tasks_computes(board):
    expected = {t["task_id"]: t["is_overdue"] for t in tasks.list_tasks("CH002", "assigned_by_me")}
    assert {r["task_id"]: r["is_overdue"] for r in ac.assigned_tasks("CH002")} == expected


def test_a_later_demo_clock_changes_is_overdue_through_list_tasks(board):
    clock.set_now("2026-12-15 09:00:00")
    assert by_id(ac.assigned_tasks("CH002"))[board["open_future"]]["is_overdue"] is True


# ---------------------------------------------------------------- as_of is validated and ignored
@pytest.mark.parametrize("as_of", [None, "2026-12-01", "2026-12-10", "2027-03-01"])
def test_as_of_does_not_change_the_result(board, as_of):
    assert ac.assigned_tasks("CH002", as_of=as_of) == ac.assigned_tasks("CH002")


@pytest.mark.parametrize("bad", ["2026-13-45", "tomorrow", "26-12-01", 20261210])
def test_a_bad_as_of_is_bad_input(board, bad):
    with pytest.raises(BadInput):
        ac.assigned_tasks("CH002", as_of=bad)


# ---------------------------------------------------------------- errors, empty, read-only
def test_errors_match_block_a(board):
    with pytest.raises(NotFound):
        ac.assigned_tasks("XX999")
    for code in ("RS004", "AS004", "TS004", "DS008"):
        with pytest.raises(NotAllowed):
            ac.assigned_tasks(code)


def test_a_viewer_with_no_tasks_gets_an_empty_list(fresh_db):
    assert ac.assigned_tasks("GT001") == [] and ac.assigned_tasks("CH001", status="Done") == []


def test_the_function_writes_nothing(board):
    count = lambda table: db.query(f"SELECT COUNT(*) AS n FROM APP.{table}")["n"][0]
    before = (count("TASKS"), count("NOTIFICATIONS"), count("DAILY_CHECKLIST"))
    ac.assigned_tasks("CH002")
    ac.assigned_tasks("GT001", status="Open")
    assert (count("TASKS"), count("NOTIFICATIONS"), count("DAILY_CHECKLIST")) == before
