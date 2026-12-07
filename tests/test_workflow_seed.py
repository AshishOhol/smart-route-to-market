"""A5 workflow seed: idempotent, deterministic, rules respected, PH000800 left for the live demo."""
import shutil

import pytest

from core import db
from engine import clock, jobs, notifications, plans
from engine._util import fetch, fetch_one
from generator import workflow_seed

CORE_CHECK = ["JOURNEY_PLAN", "VISIT_LOG", "ATTENDANCE_LOG", "PLAN_HEADER"]


def _count(sql, params=None):
    return fetch_one(sql, params)["n"]


def _core_fingerprint():
    return {t: fetch_one(f"SELECT COUNT(*) AS n, SUM(HASH(t)) AS h FROM CORE.{t} t") for t in CORE_CHECK}


@pytest.fixture(scope="module")
def seeded_template(test_db, tmp_path_factory):
    """Seed once into a private copy; return (path, counts after run 1, counts after run 2, core before/after)."""
    path = tmp_path_factory.mktemp("seed") / "seeded.duckdb"
    db.close()
    shutil.copy(test_db, path)
    original = db.duckdb_path
    db.duckdb_path = lambda: path
    db.close()
    try:
        before = _core_fingerprint()
        first = workflow_seed.seed()
        second = workflow_seed.seed()
        after = _core_fingerprint()
        clock_after = clock.now()
    finally:
        db.close()
        db.duckdb_path = original
    return {"path": path, "first": first, "second": second, "before": before, "after": after,
            "clock": clock_after}


@pytest.fixture
def seeded(seeded_template, tmp_path):
    """A function-scoped copy of the seeded database (tests may write)."""
    copy = tmp_path / "s.duckdb"
    shutil.copy(seeded_template["path"], copy)
    original = db.duckdb_path
    db.duckdb_path = lambda: copy
    db.close()
    yield seeded_template
    db.close()
    db.duckdb_path = original


def test_rows_were_seeded_in_every_table(seeded_template):
    for table, n in seeded_template["first"].items():
        assert n > 0, table


def test_seeding_twice_gives_same_row_counts(seeded_template):
    assert seeded_template["first"] == seeded_template["second"]


def test_clock_restored_and_core_untouched(seeded_template):
    assert seeded_template["clock"] == "2026-12-10 12:00:00"
    assert seeded_template["before"] == seeded_template["after"]


def test_all_timestamps_before_demo_clock(seeded):
    for sql in ["SELECT COUNT(*) AS n FROM APP.TASKS WHERE created_at > '2026-12-10 12:00:00'",
                "SELECT COUNT(*) AS n FROM APP.MESSAGES WHERE created_at > '2026-12-10 12:00:00'",
                "SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE created_at > '2026-12-10 12:00:00'",
                "SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE escalated_at > '2026-12-10 12:00:00'",
                "SELECT COUNT(*) AS n FROM APP.EMAIL_LOG WHERE created_at > '2026-12-10 12:00:00'",
                "SELECT COUNT(*) AS n FROM APP.PLAN_APPROVAL_LOG WHERE acted_at > '2026-12-10 12:00:00'"]:
        assert _count(sql) == 0, sql


def test_ds005_plan_still_pending_with_no_r6_or_r3(seeded):
    assert _count("SELECT COUNT(*) AS n FROM CORE.PLAN_HEADER WHERE plan_header_id = 'PH000800' "
                  "AND plan_status = 'Pending'") == 1
    assert _count("SELECT COUNT(*) AS n FROM APP.PLAN_APPROVAL_LOG WHERE plan_header_id = 'PH000800' "
                  "AND action <> 'Submitted'") == 0
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE subject_id = 'PH000800'") == 0
    assert [p["plan_header_id"] for p in plans.pending_plans("TS003")] == ["PH000800"]
    assert plans.pending_plans("AS003") == []                       # until R6 fires live
    unread = notifications.list_notifications("TS003", unread_only=True)
    assert any(n["ref_id"] == "PH000800" and n["notif_type"] == "Plan" for n in unread)


def test_live_0730_creates_exactly_one_r6_and_one_skipped_email(seeded):
    first = jobs.run_job("0730", "GT001")
    assert first["escalations_created"] == 1
    assert first["emails"] == {"Sent": 0, "Skipped": 1, "Failed": 0}
    again = jobs.run_job("0730", "GT001")
    assert again["escalations_created"] == 0 and again["emails"] == {"Sent": 0, "Skipped": 0, "Failed": 0}
    esc = fetch("SELECT rule_code, subject_id, from_persona, to_persona FROM APP.ESCALATION_LOG "
                "WHERE subject_id = 'PH000800'")
    assert esc == [{"rule_code": "R6", "subject_id": "PH000800", "from_persona": "TS003", "to_persona": "AS003"}]
    assert _count("SELECT COUNT(*) AS n FROM APP.EMAIL_LOG e JOIN APP.ESCALATION_LOG g ON g.email_id = e.email_id "
                  "WHERE g.subject_id = 'PH000800' AND e.status = 'Skipped'") == 1
    assert [p["plan_header_id"] for p in plans.pending_plans("AS003")] == ["PH000800"]


def test_no_email_is_marked_sent(seeded):
    assert _count("SELECT COUNT(*) AS n FROM APP.EMAIL_LOG WHERE status <> 'Skipped'") == 0
    assert _count("SELECT COUNT(*) AS n FROM APP.EMAIL_LOG") > 0


def test_every_persona_code_is_real(seeded):
    people = {r["persona_code"] for r in fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER")} | {"SYSTEM"}
    checks = {"TASKS": ["assigned_by", "assigned_to", "escalated_to"],
              "MESSAGES": ["sender", "recipient"],
              "ESCALATION_LOG": ["subject_persona", "from_persona", "to_persona"],
              "NOTIFICATIONS": ["persona_code"], "DAILY_CHECKLIST": ["persona_code"],
              "PLAN_APPROVAL_LOG": ["dsr_code", "acted_by"],
              "EMAIL_LOG": ["intended_to_persona"]}
    for table, cols in checks.items():
        for col in cols:
            used = {r["v"] for r in fetch(f"SELECT DISTINCT {col} AS v FROM APP.{table} WHERE {col} IS NOT NULL")}
            assert used <= people, (table, col, used - people)
    for r in fetch("SELECT mentions FROM APP.MESSAGES WHERE mentions IS NOT NULL"):
        assert set(r["mentions"].split(",")) <= people


def test_planted_stories_present(seeded):
    ds004 = {r["subject_id"] for r in fetch("SELECT subject_id FROM APP.ESCALATION_LOG WHERE rule_code = 'R4'")}
    assert {"DS004|2026-12-07", "DS004|2026-12-08", "DS004|2026-12-09", "DS002|2026-12-03"} == ds004
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R4' AND email_id IS NOT NULL") == 0
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R5' AND step = 1") == 15
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE subject_persona = 'DS006' "
                  "AND subject_id LIKE 'DS006|2026-12-0_' AND subject_id >= 'DS006|2026-12-07'") == 0   # absent 7-9 Dec
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE subject_id = 'DS005|2026-12-03'") == 1
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE rule_code = 'R1' "
                  "AND subject_persona = 'DS004'") == 1                                              # overdue task
    assert _count("SELECT COUNT(*) AS n FROM APP.TASKS WHERE assigned_to = 'TS004' AND assigned_by = 'AS004' "
                  "AND title = 'Explain low market-day visits and share a recovery plan'") == 1
    nudges = fetch("SELECT sender, recipient, acknowledged_at FROM APP.MESSAGES WHERE msg_type = 'Nudge'")
    assert len(nudges) == 3
    assert sum(n["acknowledged_at"] is None for n in nudges) == 1
    assert _count("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE subject_persona = 'TS004' "
                  "AND rule_code <> 'R1'") == 0              # no invented escalation for TS004


def test_approval_history_backfilled(seeded):
    assert _count("SELECT COUNT(*) AS n FROM APP.PLAN_APPROVAL_LOG WHERE action = 'Approved'") == 36
    assert _count("SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE item_type = 'Approval' "
                  "AND status = 'Done'") == 36


def test_scoped_views_still_work(seeded):
    assert _count("SELECT COUNT(*) AS n FROM APP.V_SCOPE WHERE viewer_code = 'AS003'") == 4
    rows = fetch("SELECT s.persona_code FROM APP.V_TEAM_CHECKLIST k JOIN APP.V_SCOPE s ON s.persona_code = "
                 "k.persona_code WHERE s.viewer_code = 'AS003' AND k.checklist_date = '2026-12-09'")
    assert {r["persona_code"] for r in rows} <= {"TS003", "DS005", "DS006", "AS003"} and rows
    assert _count("SELECT COUNT(*) AS n FROM APP.V_DSR_DAY d JOIN APP.V_SCOPE s ON s.persona_code = d.persona_code "
                  "WHERE s.viewer_code = 'DS005'") > 0


def test_refuses_when_clock_is_not_as_of(seeded):
    clock.set_now("2026-12-11 07:00:00")
    with pytest.raises(workflow_seed.SeedError):
        workflow_seed.seed()
