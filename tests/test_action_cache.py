"""The candidate cache of engine/actions.py: one build for the calls of one dashboard click, never a stale or shared list.

Private CSV-built databases only (never data/srtm.duckdb); no model; the demo clock, never the laptop clock.
"""
import copy
import shutil
import threading
import types

import pytest

from core import db
from engine import actions as ac
from engine import clock
from engine.errors import NotFound

NOW = "2026-12-10 12:00:00"


@pytest.fixture(autouse=True)
def day(fresh_db):
    """A private database, the demo clock at 10 Dec 12:00, and an empty cache before and after every test."""
    clock.set_now(NOW)
    ac.clear_candidate_cache()
    yield
    ac.clear_candidate_cache()


@pytest.fixture
def builds(monkeypatch):
    """A counter of how many times ranked_candidates really builds a list."""
    real, count = ac.ranked_candidates, [0]

    def counting(*args, **kwargs):
        count[0] += 1
        return real(*args, **kwargs)
    monkeypatch.setattr(ac, "ranked_candidates", counting)
    return count


def pick(viewer="CH002"):
    """The first action the viewer can assign, and the whole list."""
    rows = ac.top_actions(viewer)
    return next(r for r in rows if r["assignable"]), rows


# ---------------------------------------------------------------- one build for a click
def test_one_build_for_the_calls_of_one_click(builds):
    row, _ = pick()
    assert builds[0] == 1
    assert ac.find_action("CH002", row["action_id"])["action_id"] == row["action_id"]
    assert [p["code"] for p in ac.assignable_people("CH002", row["action_id"])]
    assert ac.action_comments("CH002", row["action_id"]) == []
    assert builds[0] == 1, "top_actions, find_action, assignable_people and action_comments must share one build"


@pytest.mark.parametrize("save", ["assign", "comment", "done"])
def test_a_save_does_not_change_the_list(builds, save):
    row, _ = pick()
    held = ac.candidates("CH002")
    before = copy.deepcopy(held)
    assert ac._CACHE and builds[0] == 1
    if save == "assign":
        ac.assign_action("CH002", row["action_id"])
    elif save == "comment":
        ac.comment_action("CH002", row["action_id"], "a note")
    else:
        ac.mark_action_done("CH002", row["action_id"])
    assert builds[0] == 1 and ac._CACHE                # the save used the cached list and left it in place
    assert ac.candidates("CH002") is held and held == before
    after = ac.top_actions("CH002", limit=50)
    assert builds[0] == 1                              # the next read is served from the same build
    mine = next((r for r in after if r["action_id"] == row["action_id"]), None)
    if save == "assign":
        assert mine["status"] == "Assigned" and mine["task_id"]      # the fresh saved_latest read shows the save
    elif save == "done":
        assert mine is None                                          # a Done action leaves the list without a rebuild
    else:
        assert mine["status"] == "Open"
    others = {r["action_id"] for r in after} - {row["action_id"]}
    assert others <= {c_id for c_id in held[1].values()}


def test_a_failed_save_leaves_a_valid_cache(builds):
    row, _ = pick()
    with pytest.raises(NotFound):
        ac.comment_action("CH002", "AC999999", "x")
    assert builds[0] == 1 and ac.top_actions("CH002")                 # nothing was written: the list is still good
    assert builds[0] == 1


# ---------------------------------------------------------------- the key
def test_two_databases_do_not_share_an_entry(builds, fresh_db, tmp_path, monkeypatch):
    ac.top_actions("CH002")
    other = tmp_path / "other.duckdb"
    db.close()
    shutil.copy(fresh_db, other)
    monkeypatch.setattr(db, "duckdb_path", lambda: other)
    db.close()
    ac.top_actions("CH002")
    assert builds[0] == 2 and len(ac._CACHE) == 2
    ac.top_actions("CH002")
    assert builds[0] == 2                                              # each database keeps its own entry
    db.close()


def test_viewer_and_day_are_part_of_the_key(builds):
    ac.top_actions("CH002")
    ac.top_actions("GT001")
    assert builds[0] == 2
    ac.top_actions("CH002", as_of="2026-12-10")                        # an explicit date is its own entry
    assert builds[0] == 3
    ac.top_actions("CH002")
    ac.top_actions("GT001")
    ac.top_actions("CH002", as_of="2026-12-10")
    assert builds[0] == 3


def test_a_moved_demo_clock_does_not_serve_an_old_day(builds):
    first = ac.top_actions("CH002", limit=50)
    clock.set_now("2026-12-10 12:01:00")
    ac.top_actions("CH002", limit=50)
    assert builds[0] == 2                                              # any change of demo time is a new entry
    clock.advance_day()
    later = ac.top_actions("CH002", limit=50)
    assert builds[0] == 3
    assert {r["action_id"] for r in later}.isdisjoint({r["action_id"] for r in first})     # a new day, new derived ids
    assert {r["due_date"] for r in later} != {r["due_date"] for r in first}


def test_the_cache_expires_after_thirty_seconds(builds, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ac, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    ac.top_actions("CH002")
    now[0] += 29.9
    ac.top_actions("CH002")
    assert builds[0] == 1
    now[0] += 0.2                                                      # 30.1 s after the build
    ac.top_actions("CH002")
    assert builds[0] == 2 and len(ac._CACHE) == 1                      # the old entry was dropped, not kept beside the new one
    assert ac.CANDIDATE_CACHE_SECONDS == 30


# ---------------------------------------------------------------- same results, same errors
@pytest.mark.parametrize("viewer", ["CH002", "GT001"])
def test_results_are_identical_with_and_without_the_cache(viewer, monkeypatch):
    cached = ac.top_actions(viewer, limit=50)
    again = ac.top_actions(viewer, limit=50)                           # served from the cache
    ac.clear_candidate_cache()
    fresh = ac.top_actions(viewer, limit=50)                           # a new build
    assert cached == again == fresh and cached
    items_cached = [ac.find_action(viewer, r["action_id"]) for r in cached]
    monkeypatch.setattr(ac, "candidates", lambda v, as_of=None: ac.ranked_candidates(v, as_of))      # the cache bypassed
    assert ac.top_actions(viewer, limit=50) == cached
    assert [ac.find_action(viewer, r["action_id"]) for r in cached] == items_cached


def test_unknown_and_next_day_ids_keep_their_errors_and_results():
    row, _ = pick()
    with pytest.raises(NotFound, match="not in today's list"):
        ac.action_comments("CH002", "AC999999")
    with pytest.raises(NotFound, match="not in today's list"):
        ac.assign_action("CH002", "AC999999")
    assert ac.action_comments("CH002", row["action_id"]) == []        # an unsaved action: no comments, today's list still checked
    ac.comment_action("CH002", row["action_id"], "first day")
    clock.advance_day()
    new = next(r for r in ac.top_actions("CH002", limit=50) if r["title"] == row["title"])
    assert new["action_id"] != row["action_id"]
    assert [c["body"] for c in ac.action_comments("CH002", new["action_id"])] == ["first day"]      # carried over from the earlier day
    with pytest.raises(NotFound):
        ac.action_comments("CH002", "AC999999")


def test_saved_rows_are_read_fresh_not_from_the_cache(builds):
    row, _ = pick()
    ac.assign_action("CH002", row["action_id"])
    mine = next(r for r in ac.top_actions("CH002") if r["action_id"] == row["action_id"])
    assert mine["status"] == "Assigned" and mine["task_id"]
    ac.top_actions("CH002")
    assert builds[0] == 1                                              # the save did not rebuild the list: one build in all
    ac.mark_action_done("CH002", row["action_id"])
    assert row["action_id"] not in {r["action_id"] for r in ac.top_actions("CH002", limit=50)}


# ---------------------------------------------------------------- the cached rows are never changed
def test_no_save_function_and_no_caller_changes_the_cached_rows():
    held = ac.candidates("CH002")
    before = copy.deepcopy(held)
    rows = ac.top_actions("CH002", limit=50)
    assignable = [r for r in rows if r["assignable"]]
    ac.find_action("CH002", rows[0]["action_id"])
    ac.assignable_people("CH002", assignable[0]["action_id"])
    ac.action_comments("CH002", rows[0]["action_id"])
    assert held == before
    ac.comment_action("CH002", assignable[0]["action_id"], "a note")
    if len(assignable) > 1:
        ac.assign_action("CH002", assignable[1]["action_id"])
    ac.mark_action_done("CH002", assignable[0]["action_id"])
    assert held == before                                              # same object, same content after every save function


def test_a_caller_changing_a_returned_row_does_not_change_the_cache():
    first = ac.top_actions("CH002", limit=50)
    pristine = copy.deepcopy(first)
    first[0]["chips"].append({"text": "added", "kind": "FACT"})
    first[0]["chips"][0]["text"] = "changed"
    first[0]["title"] = "changed"
    assert ac.top_actions("CH002", limit=50) == pristine               # served from the cache: still the original


def test_threads_asking_together_get_the_same_list(builds):
    results, errors = [], []

    def ask():
        try:
            results.append(ac.top_actions("CH002", limit=50))
        except Exception as err:                                       # a thread must report, not hide, its failure
            errors.append(err)
    threads = [threading.Thread(target=ask) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(results) == 4 and all(r == results[0] for r in results)
    assert 1 <= builds[0] <= 4 and len(ac._CACHE) == 1
