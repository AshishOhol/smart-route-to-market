"""Multi-assignee actions and named groups (docs/SIGNATURES_multi_assign.md), on a private CSV-built DB (no Ollama, no real clock)."""
import json
import os

import pytest

from core import db
from engine import action_store as store
from engine import actions as ac
from engine import clock, messages, tasks
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

NOW = "2026-12-10 12:00:00"


@pytest.fixture
def day(fresh_db):
    clock.set_now(NOW)
    ac.clear_candidate_cache()
    return NOW


def count(table):
    return db.query(f"SELECT COUNT(*) AS n FROM {table}")["n"][0]


def pick(viewer="CH002"):
    """The first Top-5 action the viewer can assign."""
    return next(r for r in ac.top_actions(viewer) if r["assignable"])


def below(viewer, n):
    return [p["code"] for p in ac.assignable_people(viewer, pick(viewer)["action_id"]) if p["role"] == "DSR"][:n]


# ---------------------------------------------------------------- groups
def test_groups_gt001_all_and_cluster(day):
    gs = {g["group_id"]: g for g in messages.groups("GT001")}
    assert gs["GRP:ROLE:ASM"]["name"] == "All ASMs" and gs["GRP:ROLE:ASM"]["size"] == 4
    assert gs["GRP:ROLE:CH"]["name"] == "Cluster Heads" and gs["GRP:ROLE:CH"]["size"] == 2      # GT001 is not in his own group
    assert gs["GRP:ROLE:TSE:CH002"]["name"] == "TSEs · Cluster CH002" and gs["GRP:ROLE:TSE:CH002"]["size"] == 2
    assert "GRP:ROLE:CH:CH001" not in gs and not any(i.startswith("GRP:TSE") for i in gs)
    assert all(m["persona_code"] != "GT001" for g in gs.values() for m in g["members"])


def test_groups_ch002_only_cluster_form_and_same_set_as_assignable(day):
    gs = messages.groups("CH002")
    ids = [g["group_id"] for g in gs]
    assert ids == ["GRP:ROLE:RSM:CH002", "GRP:ROLE:ASM:CH002", "GRP:ROLE:TSE:CH002", "GRP:ROLE:DSR:CH002"]
    assert [g["name"] for g in gs][2] == "TSEs · Cluster CH002" and gs[0]["scope"] == "Cluster CH002"
    union = {m["persona_code"] for g in gs for m in g["members"]}
    assert union == {p["code"] for p in ac.assignable_people("CH002", pick()["action_id"])}


def test_groups_errors(day):
    with pytest.raises(NotFound):
        messages.groups("NOPE01")
    with pytest.raises(NotAllowed):
        messages.groups("DS001")
    with pytest.raises(NotAllowed):
        messages.group_by_id("CH002", "GRP:ROLE:TSE:CH001")           # a real group of the other cluster
    with pytest.raises(NotFound):
        messages.group_by_id("CH002", "GRP:TSE:TS003")                # a team group is not an assignment group
    with pytest.raises(NotFound):
        messages.group_by_id("GT001", "GRP:ROLE:XX")


def test_message_groups_keep_every_existing_group_with_new_names(day):
    for who in ("GT001", "CH002", "RS003", "AS003", "TS003", "DS005"):
        old = {g["thread_id"] for g in messages.chat_groups(who)}
        new = {g["thread_id"]: g for g in messages.message_groups(who)}
        assert old <= set(new)
    ds = {g["thread_id"]: g["name"] for g in messages.message_groups("DS005")}
    assert ds["GRP:ROLE:DSR"] == "All DSRs" and ds["GRP:TSE:TS003"] == "TSE team - TS003 (Kiran Naik)"
    assert ds["GRP:ASM:AS003"].startswith("ASM area - AS003")
    ch = {g["thread_id"]: g for g in messages.message_groups("CH002")}
    assert ch["GRP:ROLE:CH"]["name"] == "Cluster Heads" and ch["GRP:ROLE:TSE:CH002"]["kind"] == "role_cluster"
    assert "CH002" in [m["persona_code"] for m in ch["GRP:ROLE:TSE:CH002"]["members"]]
    assert "GRP:ROLE:TSE" not in {g["thread_id"] for g in messages.message_groups("GT001")}   # GT is not in the 'All TSEs' thread


def test_cluster_group_can_be_messaged_by_leader_and_members(day):
    sent = messages.send_message("CH002", "GRP:ROLE:TSE:CH002", "Please review the A-class list")
    assert sent["thread_id"] == "GRP:ROLE:TSE:CH002"
    assert [m["body"] for m in messages.list_messages("GRP:ROLE:TSE:CH002", "TS003")] == ["Please review the A-class list"]
    with pytest.raises(NotAllowed):
        messages.list_messages("GRP:ROLE:TSE:CH002", "TS001")         # a TSE of the other cluster
    with pytest.raises(NotFound):
        messages.thread_members("GRP:ROLE:CH:CH001", "CH001")


def test_message_people_is_only_one_to_one_and_covers_contacts(day):
    people = messages.message_people("CH002")
    assert all(p["kind"] == "dm" and p["thread_id"].startswith("DM:") for p in people)
    from engine import accounts
    assert {p["persona_code"] for p in people} >= {c["persona_code"] for c in accounts.chat_contacts("CH002")}


# ---------------------------------------------------------------- assign_action_multi
def test_three_individuals_one_task_each(day):
    row, dsrs = pick(), below("CH002", 3)
    before = {t: count(t) for t in ("APP.TASKS", "APP.NOTIFICATIONS", "APP.ACTION_ITEM", "APP.ACTION_EVENT")}
    res = ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs, note="Start Monday")
    assert res["status"] == "Assigned" and res["group_id"] is None and [t["assigned_to"] for t in res["tasks"]] == dsrs
    assert count("APP.TASKS") == before["APP.TASKS"] + 3 and count("APP.ACTION_ITEM") == before["APP.ACTION_ITEM"] + 1
    assert count("APP.ACTION_EVENT") == before["APP.ACTION_EVENT"] + 3
    assert count("APP.NOTIFICATIONS") == before["APP.NOTIFICATIONS"] + 3
    item = store.saved_by_id(row["action_id"])
    assert item["status"] == "Assigned" and item["task_id"] == res["tasks"][0]["task_id"] and item["assigned_to"] == dsrs[0]
    assert tasks._task(res["tasks"][2]["task_id"])["assigned_to"] == dsrs[2]


def test_group_expands_to_members_and_never_assigns_the_viewer(day):
    row = pick("GT001")
    res = ac.assign_action_multi("GT001", row["action_id"], group_id="GRP:ROLE:CH")
    assert res["group_id"] == "GRP:ROLE:CH" and [t["assigned_to"] for t in res["tasks"]] == ["CH001", "CH002"]
    row2 = next(r for r in ac.top_actions("CH002") if r["assignable"])
    res2 = ac.assign_action_multi("CH002", row2["action_id"], group_id="GRP:ROLE:TSE:CH002")
    assert [t["assigned_to"] for t in res2["tasks"]] == ["TS003", "TS004"]


def test_second_call_refused_and_assign_action_unchanged(day):
    row, dsrs = pick(), below("CH002", 2)
    ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs)
    n = count("APP.TASKS")
    with pytest.raises(InvalidState, match="already assigned"):
        ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs[:1])
    with pytest.raises(InvalidState):
        ac.assign_action("CH002", row["action_id"])
    assert count("APP.TASKS") == n


def test_assign_multi_errors_create_nothing(day):
    row, dsrs = pick(), below("CH002", 4)
    n = count("APP.TASKS")
    aid = row["action_id"]
    with pytest.raises(BadInput, match="at most 3"):
        ac.assign_action_multi("CH002", aid, assignees=dsrs)
    with pytest.raises(BadInput, match="not both"):
        ac.assign_action_multi("CH002", aid, assignees=dsrs[:1], group_id="GRP:ROLE:DSR:CH002")
    with pytest.raises(BadInput, match="at least one"):
        ac.assign_action_multi("CH002", aid)
    with pytest.raises(BadInput, match="twice"):
        ac.assign_action_multi("CH002", aid, assignees=[dsrs[0], dsrs[0]])
    with pytest.raises(BadInput, match="due_at"):
        ac.assign_action_multi("CH002", aid, assignees=dsrs[:1], due_at="tomorrow")
    with pytest.raises(NotAllowed, match="below you"):
        ac.assign_action_multi("CH002", aid, assignees=["CH001"])
    with pytest.raises(NotAllowed, match="below you"):
        ac.assign_action_multi("CH002", aid, assignees=["CH002"])          # no self-assignment
    with pytest.raises(NotAllowed):
        ac.assign_action_multi("CH002", aid, assignees=["DS001"])          # other cluster
    with pytest.raises(NotAllowed):
        ac.assign_action_multi("CH002", aid, group_id="GRP:ROLE:TSE:CH001")
    with pytest.raises(NotFound):
        ac.assign_action_multi("CH002", aid, assignees=["ZZ999"])
    with pytest.raises(NotFound):
        ac.assign_action_multi("CH002", aid, group_id="GRP:ROLE:NOPE")
    with pytest.raises(NotFound):
        ac.assign_action_multi("CH002", "AC999999", assignees=dsrs[:1])
    with pytest.raises(NotFound):
        ac.assign_action_multi("NOPE01", aid, assignees=dsrs[:1])
    with pytest.raises(NotAllowed):
        ac.assign_action_multi("DS001", aid, assignees=dsrs[:1])
    assert count("APP.TASKS") == n and store.saved_by_id(aid) is None


# ---------------------------------------------------------------- action_assignees: the assignee's side
def test_status_flow_from_the_assignee_side(day):
    row, dsrs = pick(), below("CH002", 3)
    res = ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs)
    t1, t2, t3 = (t["task_id"] for t in res["tasks"])
    out = ac.action_assignees("CH002", row["action_id"])
    assert out["total"] == 3 and out["summary"] == "0 of 3 done" and out["counts"]["Open"] == 3
    ac.accept_task(t1, dsrs[0])
    tasks.update_task(t2, dsrs[1], "snooze", hours=2)
    ac.comment_task(t1, dsrs[0], "On it")
    out = ac.action_assignees("CH002", row["action_id"])          # live: no cache clear in between
    by = {a["persona_code"]: a for a in out["assignees"]}
    assert by[dsrs[0]]["status"] == "Accepted" and by[dsrs[0]]["accepted"] and by[dsrs[0]]["last_comment"]["text"] == "On it"
    assert by[dsrs[1]]["status"] == "Snoozed" and by[dsrs[2]]["status"] == "Open"
    tasks.update_task(t1, dsrs[0], "done")
    tasks.escalate_task(t3, dsrs[2])
    out = ac.action_assignees("CH002", row["action_id"])
    assert out["summary"] == "1 of 3 done" and out["counts"] == {"Open": 0, "Accepted": 0, "Snoozed": 1, "Escalated": 1, "Done": 1}
    assert [a["persona_code"] for a in out["assignees"]] == dsrs and set(out["assignees"][0]) == {
        "task_id", "persona_code", "persona_name", "status", "accepted", "due_at", "last_comment"}


def test_action_assignees_for_single_assign_unassigned_and_errors(day):
    row = pick()
    assert ac.action_assignees("CH002", row["action_id"]) == {"action_id": row["action_id"], "total": 0, "done": 0,
        "summary": "not assigned", "counts": {s: 0 for s in ac.TASK_STATUSES}, "assignees": []}
    one = ac.assign_action("CH002", row["action_id"])             # a legacy single assignment shows up too
    out = ac.action_assignees("CH002", row["action_id"])
    assert [a["task_id"] for a in out["assignees"]] == [one["task_id"]]
    with pytest.raises(NotFound):
        ac.action_assignees("CH002", "AC999999")
    with pytest.raises(NotAllowed):
        ac.action_assignees("CH001", row["action_id"])            # the other cluster's head


def test_status_is_read_live_not_from_the_cache(day):
    row, dsrs = pick(), below("CH002", 2)
    res = ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs)
    ac.top_actions("CH002")                                        # fills the candidate cache
    cached = dict(ac._CACHE)
    tasks.update_task(res["tasks"][0]["task_id"], dsrs[0], "done")
    assert ac.action_assignees("CH002", row["action_id"])["summary"] == "1 of 2 done"
    assert ac._CACHE.keys() == cached.keys()                       # no save cleared or rebuilt the cache


def test_write_samples_when_asked(day):
    """Writes docs/samples/*.json from the CSV-built DB when SAMPLES=1 (never data/srtm.duckdb)."""
    if not os.environ.get("SAMPLES"):
        pytest.skip("set SAMPLES=1 to rewrite docs/samples")
    out = os.path.join(os.path.dirname(__file__), "..", "docs", "samples")
    os.makedirs(out, exist_ok=True)
    row, dsrs = pick(), below("CH002", 3)
    res = ac.assign_action_multi("CH002", row["action_id"], assignees=dsrs, due_at="2026-12-14 17:00:00", note="Start Monday")
    ac.accept_task(res["tasks"][0]["task_id"], dsrs[0])
    ac.comment_task(res["tasks"][0]["task_id"], dsrs[0], "On it")
    tasks.update_task(res["tasks"][1]["task_id"], dsrs[1], "snooze", hours=2)
    samples = {"groups_GT001": messages.groups("GT001"), "groups_CH002": messages.groups("CH002"), "assign_multi": res,
               "action_assignees": ac.action_assignees("CH002", row["action_id"])}
    for name, data in samples.items():
        with open(os.path.join(out, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False, default=str)
