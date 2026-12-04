"""A3 jobs + escalation + checklist, real cases from the data (DS005 / TS003 / AS003, 10 Dec 2026)."""
import pytest

from engine import clock, jobs, messages, notifications, plans, tasks, visits
from engine._util import fetch, fetch_one
from engine.errors import BadInput, NotAllowed


def count(sql, params=None):
    return fetch_one(sql, params)["n"]


# ---- the headline case
def test_0730_twice_gives_one_escalation_and_one_email(fresh_db):
    first = jobs.run_job("0730", "GT001")
    assert first["job"] == "0730" and first["ran_at"] == "2026-12-10 12:00:00"        # clock never goes back
    assert first["escalations_created"] == 1 and first["emails"] == {"Sent": 0, "Skipped": 1, "Failed": 0}
    assert first["checklist_items_created"] > 0 and first["notifications_created"] >= 3
    second = jobs.run_job("0730", "GT001")
    assert second["escalations_created"] == 0 and second["checklist_items_created"] == 0
    assert second["duplicates_skipped"] >= 1 and second["emails"] == {"Sent": 0, "Skipped": 0, "Failed": 0}

    esc = fetch("SELECT rule_code, subject_type, subject_id, subject_persona, from_persona, to_persona, step, "
                "status, email_id FROM APP.ESCALATION_LOG")
    assert esc == [{"rule_code": "R6", "subject_type": "Plan", "subject_id": "PH000800", "subject_persona": "TS003",
                    "from_persona": "TS003", "to_persona": "AS003", "step": 1, "status": "Open",
                    "email_id": "EM000001"}]
    mail = fetch("SELECT intended_to_persona, status, trigger_type, trigger_ref FROM APP.EMAIL_LOG")
    assert mail == [{"intended_to_persona": "AS003", "status": "Skipped", "trigger_type": "Escalation",
                     "trigger_ref": "ES000001"}]
    for who in ("TS003", "AS003"):                                   # notification for both people
        assert count("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE persona_code = ? AND notif_type = "
                     "'Escalation' AND ref_id = 'ES000001'", [who]) == 1
    assert count("SELECT COUNT(*) AS n FROM APP.PLAN_APPROVAL_LOG WHERE action = 'Escalated'") == 1


def test_0730_does_not_escalate_an_approved_plan(fresh_db):
    plans.approve_plan("PH000800", "TS003")
    assert jobs.run_job("0730", "GT001")["escalations_created"] == 0


def test_job_rules(fresh_db):
    with pytest.raises(NotAllowed):
        jobs.run_job("0730", "TS003")
    with pytest.raises(BadInput):
        jobs.run_job("0800", "GT001")


# ---- checklist
def test_checklist_build_ds005(fresh_db):
    jobs.run_job("0730", "GT001")
    d = visits.my_day("DS005")
    assert d["built"] is True and len(d["items"]) == 29
    assert d["items"][0]["outlet_code"] == "OL000572" and d["items"][0]["is_carry_over"] is True
    by_status = {}
    for i in d["items"]:
        by_status[i["status"]] = by_status.get(i["status"], 0) + 1
    assert by_status["Done"] == 7 and by_status["Open"] == 21          # 7 visited; 17 open + 4 awaiting approval
    assert sum(by_status.values()) == 29
    tse = visits.my_day("TS003")
    assert [i["item_type"] for i in tse["items"]].count("Approval") == 1
    asm = visits.my_day("AS003")["items"]
    assert [i["item_type"] for i in asm] == ["Approval"]               # added by R6


def test_checklist_status_mapping(fresh_db):
    from engine import checklist
    checklist.build("2026-12-09")                                      # a finished day with all outcomes
    rows = fetch("SELECT c.status, j.visit_status, j.miss_reason FROM APP.DAILY_CHECKLIST c JOIN CORE.JOURNEY_PLAN j "
                 "ON j.plan_id = c.ref_id WHERE c.item_type = 'Visit'")
    for r in rows:
        if r["visit_status"] == "Visited":
            assert r["status"] == "Done"
        elif (r["miss_reason"] or "").startswith("Invalid visit"):
            assert r["status"] == "Flagged"
        elif r["miss_reason"] in ("Shop closed", "Owner not available", "Ran out of time", "Office / review work"):
            assert r["status"] == "Skipped"
        elif r["visit_status"] == "Missed":
            assert r["status"] == "Missed"
    assert {r["status"] for r in rows} >= {"Done", "Missed"}


def test_team_completion_and_table(fresh_db):
    from engine import checklist, team
    assert checklist.team_completion("AS003")["completion_pct"] is None
    jobs.run_job("0730", "GT001")
    tc = checklist.team_completion("AS003")
    assert tc["items_total"] > 0 and 0 < tc["completion_pct"] < 1
    rows = {r["persona_code"]: r for r in team.team_table("AS003", "2026-12-10")}
    assert set(rows) == {"TS003", "DS005", "DS006"}
    assert rows["DS005"]["planned"] == 29 and rows["DS005"]["genuine_visits"] == 7
    assert rows["DS005"]["plan_status"] == "Pending" and rows["DS005"]["target_met"] is False
    assert rows["DS005"]["market_day"] is None and rows["TS003"]["market_day"] is False
    assert rows["DS005"]["checklist_pct"] == pytest.approx(7 / 29, abs=0.01)
    assert team.team_table("DS005") == []                                # nobody below a DSR


# ---- R4 (notification only)
def test_r4_not_checked_in_by_1100(fresh_db):
    from core import db
    db.execute("DELETE FROM CORE.VISIT_LOG WHERE persona_code = 'DS001' AND visit_date = '2026-12-10'")
    r = jobs.run_job("1100", "GT001")
    assert r["escalations_created"] == 1 and r["emails"] == {"Sent": 0, "Skipped": 0, "Failed": 0}
    esc = fetch("SELECT rule_code, subject_id, from_persona, to_persona, email_id FROM APP.ESCALATION_LOG")
    assert esc == [{"rule_code": "R4", "subject_id": "DS001|2026-12-10", "from_persona": "DS001",
                    "to_persona": "TS001", "email_id": None}]
    assert count("SELECT COUNT(*) AS n FROM APP.EMAIL_LOG") == 0
    assert notifications.unread_count("DS001") == 1 and notifications.unread_count("TS001") == 1
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0


def test_r4_waits_until_1100(fresh_db):
    from core import db
    db.execute("DELETE FROM CORE.VISIT_LOG WHERE persona_code = 'DS001' AND visit_date = '2026-12-10'")
    clock.set_now("2026-12-10 10:00")
    assert jobs.run_job("1100", "GT001")["ran_at"] == "2026-12-10 11:00:00"
    assert count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R4'") == 1


# ---- R5 (+ step 2)
def test_r5_at_1900_then_asm_after_24h(fresh_db):
    r = jobs.run_job("1900", "GT001")
    assert r["ran_at"] == "2026-12-10 19:00:00"
    ds005 = fetch("SELECT to_persona, step, email_id FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' "
                  "AND subject_id = 'DS005|2026-12-10'")
    assert ds005 == [{"to_persona": "TS003", "step": 1, "email_id": ds005[0]["email_id"]}] and ds005[0]["email_id"]
    assert jobs.run_job("1900", "GT001")["escalations_created"] == 0               # idempotent
    clock.set_now("2026-12-11 19:01")
    jobs.run_job("1900", "GT001")
    step2 = fetch("SELECT from_persona, to_persona FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' AND step = 2 "
                  "AND subject_id = 'DS005|2026-12-10'")
    assert step2 == [{"from_persona": "TS003", "to_persona": "AS003"}]


def test_r5_step2_skipped_when_tse_read_it(fresh_db):
    jobs.run_job("1900", "GT001")
    notifications.mark_read("TS003")
    clock.set_now("2026-12-11 19:01")
    jobs.run_job("1100", "GT001")
    assert count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' AND step = 2 "
                 "AND subject_id = 'DS005|2026-12-10'") == 0
    assert fetch_one("SELECT status FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' AND subject_id = "
                     "'DS005|2026-12-10'")["status"] == "Resolved"


# ---- 19:00: close + re-plan
def test_1900_closes_day_and_replans_tomorrow(fresh_db):
    jobs.run_job("0730", "GT001")
    jobs.run_job("1900", "GT001")
    assert count("SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE status = 'Open'") == 0
    assert count("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE plan_date = '2026-12-10' AND "
                 "visit_status IN ('Open', 'Awaiting approval')") == 0
    heads = fetch("SELECT * FROM CORE.PLAN_HEADER WHERE plan_date = '2026-12-11' ORDER BY persona_code")
    assert [h["persona_code"] for h in heads] == [f"DS00{i}" for i in range(1, 9)]
    for h in heads:
        assert h["total_outlets"] <= 30                                        # REPLAN_CAP
        assert (h["plan_status"] == "Pending") == (h["needs_approval_from"] is not None)
        seq = fetch("SELECT source FROM CORE.JOURNEY_PLAN WHERE plan_header_id = ? ORDER BY plan_seq",
                    [h["plan_header_id"]])
        sources = [s["source"] for s in seq]
        assert sources == sorted(sources, key=lambda s: 0 if s == "Carry-over" else 1)   # carry-overs first
    ds005 = next(h for h in heads if h["persona_code"] == "DS005")
    assert ds005["plan_status"] == "Pending" and ds005["needs_approval_from"] == "TS003"
    assert ds005["carry_outlets"] > 0 and ds005["beat_code"] == "BT025"
    from engine._util import haversine_m
    centre = fetch_one("SELECT centre_lat, centre_lon FROM CORE.BEAT_MASTER WHERE beat_code = 'BT025'")
    carry = fetch("SELECT j.carry_from_beat, o.latitude, o.longitude FROM CORE.JOURNEY_PLAN j JOIN CORE.OUTLET_MASTER o "
                  "ON o.outlet_code = j.outlet_code WHERE j.plan_header_id = ? AND j.source = 'Carry-over'",
                  [ds005["plan_header_id"]])
    assert len(carry) == ds005["carry_outlets"]
    for c in carry:                                                            # 2 km rule (CARRY_RADIUS_KM)
        assert c["carry_from_beat"] == "BT025" or haversine_m(c["latitude"], c["longitude"],
                                                              centre["centre_lat"], centre["centre_lon"]) <= 2000
    assert count("SELECT COUNT(*) AS n FROM APP.PLAN_APPROVAL_LOG WHERE action = 'Submitted'") == 8
    ts003 = {(p["plan_date"], p["dsr_code"]) for p in plans.pending_plans("TS003")}
    assert ts003 == {("2026-12-10", "DS005"), ("2026-12-11", "DS005"), ("2026-12-11", "DS006")}
    again = jobs.run_job("1900", "GT001")
    assert count("SELECT COUNT(*) AS n FROM CORE.PLAN_HEADER WHERE plan_date = '2026-12-11'") == 8
    assert again["duplicates_skipped"] >= 8


def test_advance_day_then_0730_builds_new_day(fresh_db):
    jobs.run_job("1900", "GT001")
    assert clock.advance_day()["now"] == "2026-12-11 07:00:00"
    r = jobs.run_job("0730", "GT001")
    assert r["ran_at"] == "2026-12-11 07:30:00" and r["checklist_items_created"] > 0
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R6' AND "
                     "subject_persona = 'TS003'")["n"] >= 1


# ---- R1 / R2 / R3
def test_r1_overdue_task_escalates_to_manager(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Visit the 4 carry-over outlets first", "2026-12-10 11:00:00")
    r = jobs.run_job("1100", "GT001")
    assert r["escalations_created"] == 1 and r["emails"]["Skipped"] == 1
    assert fetch_one("SELECT status, escalated_to FROM APP.TASKS WHERE task_id = ?", [t["task_id"]]) == \
        {"status": "Escalated", "escalated_to": "TS003"}
    assert fetch_one("SELECT rule_code, from_persona, to_persona FROM APP.ESCALATION_LOG") == \
        {"rule_code": "R1", "from_persona": "DS005", "to_persona": "TS003"}
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0


def test_r1_ignores_snoozed_until_snooze_ends(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Call outlet", "2026-12-10 11:00:00")
    tasks.update_task(t["task_id"], "DS005", "snooze", hours=2)            # due 11:00 +2 h... from now (12:00) = 14:00
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0
    clock.set_now("2026-12-10 14:30")
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 1


def test_r1_not_for_done_tasks(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Call outlet", "2026-12-10 11:00:00")
    tasks.update_task(t["task_id"], "DS005", "done")
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0


def test_r2_unacknowledged_nudge_after_24h(fresh_db):
    n = messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    clock.set_now("2026-12-11 11:59")
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0          # 23 h 59 min
    clock.set_now("2026-12-11 12:01")
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 1
    assert fetch_one("SELECT rule_code, subject_id, to_persona FROM APP.ESCALATION_LOG") == \
        {"rule_code": "R2", "subject_id": n["message_id"], "to_persona": "TS003"}


def test_r2_not_when_acknowledged(fresh_db):
    n = messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    messages.acknowledge_nudge(n["message_id"], "DS005")
    clock.set_now("2026-12-11 12:01")
    assert jobs.run_job("1100", "GT001")["escalations_created"] == 0


def test_r3_chain_one_level_per_hop_stops_at_gt001(fresh_db):
    tasks.create_task("TS003", "DS005", "Call outlet", "2026-12-10 11:00:00")
    jobs.run_job("1100", "GT001")                                              # R1: DS005 -> TS003
    holders = ["TS003"]
    for hop in range(1, 7):
        clock.set_now(f"2026-12-{10 + 2 * hop} 12:30")                         # +48 h each time
        jobs.run_job("1100", "GT001")
        row = fetch_one("SELECT to_persona FROM APP.ESCALATION_LOG ORDER BY escalation_id DESC LIMIT 1")
        holders.append(row["to_persona"])
    assert holders[:6] == ["TS003", "AS003", "RS003", "CH002", "GT001", "GT001"]      # stops at GT001
    assert count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R3'") == 4
    assert fetch_one("SELECT escalated_to FROM APP.TASKS")["escalated_to"] == "GT001"


def test_r3_resolved_when_task_done(fresh_db):
    t = tasks.create_task("TS003", "DS005", "Call outlet", "2026-12-10 11:00:00")
    jobs.run_job("1100", "GT001")
    tasks.update_task(t["task_id"], "DS005", "done")
    clock.set_now("2026-12-12 13:00")
    jobs.run_job("1100", "GT001")
    assert count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R3'") == 0
    assert fetch_one("SELECT status FROM APP.ESCALATION_LOG")["status"] == "Resolved"


def test_r3_does_not_follow_r4(fresh_db):
    from core import db
    db.execute("DELETE FROM CORE.VISIT_LOG WHERE persona_code = 'DS001' AND visit_date = '2026-12-10'")
    jobs.run_job("1100", "GT001")
    clock.set_now("2026-12-12 13:00")
    jobs.run_job("1100", "GT001")
    assert count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R3'") == 0
