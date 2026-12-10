"""A16: the independent re-computation (engine/verify.py) agrees with what the AI summary and the intents show.

Golden values were checked by hand against the CSV data (planned minus genuine on completed days, late starts after 10:30,
visits by the rules in docs/policies/geofence.md): DS008 71 missed of 166, DS004 4 late days, DS008 41 of 144 invalid,
AS003 team sales 735,851, GT001 score 81.5, CH002 score 63.1.
"""
import json
import logging

import pytest

from ai import ask, intents, llm, rag, summary
from engine import verify
from engine._util import fetch, fetch_one


@pytest.fixture
def stub_llm(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "- Coach the lowest scoring DSRs first.")
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


@pytest.fixture(scope="module")
def facts(test_db):
    return verify.Facts()


# ------------------------------------------------------------------ golden values (by hand)
@pytest.mark.parametrize("code, metric, ctx, expected", [
    ("GT001", "score_pct", {}, 81.5), ("CH002", "score_pct", {}, 63.1),
    ("DS008", "missed_outlets", {}, 71), ("DS008", "planned_done", {}, 166),
    ("DS004", "att", {"kind": "late", "window": "month"}, 4),
    ("DS008", "invalid_visits", {}, 41), ("DS008", "visits", {}, 144),
    ("AS003", "invoiced_value", {}, 735851)])
def test_golden_values(facts, code, metric, ctx, expected):
    got = getattr(facts, "m_" + metric)(code, **ctx)
    assert abs(got - expected) <= 0.5, (code, metric, got)


def test_genuine_rule_recomputed_from_the_raw_columns_equals_the_stored_flag(test_db):
    """The independent genuine rule (100 m, 3 min, no mock, outcome) gives the stored is_genuine on every finished visit."""
    rows = fetch("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG WHERE check_out IS NOT NULL AND is_genuine <> "
                 "(distance_m <= 100 AND duration_min >= 3 AND NOT mock_location AND outcome IS NOT NULL)")
    assert rows[0]["n"] == 0


def test_a_wrong_figure_is_a_mismatch_and_a_broken_checker_is_an_error(facts, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="engine.verify"):
        assert verify.check(facts, "GT001", "score_pct", 82.5)["status"] == "mismatch"
    assert "MISMATCH" in caplog.text
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **_: 1 / 0)
    assert verify.check(facts, "GT001", "score_pct", 81.5)["status"] == "error"


def test_view_tables_are_read_from_the_sql_files(test_db):
    assert verify.view_tables("V_KPI_SUMMARY") == ["CORE.ATTENDANCE_LOG", "CORE.CONFIG_THRESHOLD", "CORE.HIERARCHY_MASTER",
                                                    "CORE.JOURNEY_PLAN", "CORE.PLAN_HEADER", "CORE.VISIT_LOG"]
    assert "APP.ESCALATION_LOG" in verify.view_tables("V_KPI_OPEN") and verify.view_tables("V_NOPE") == []


# ------------------------------------------------------------------ every summary fact
LEADERS = ["GT001", "CH001", "CH002", "RS001", "RS003", "AS001", "AS003"]


def _cell_in_sources(res, pointer):
    src = next(s for s in res["sources"] if s["id"] == pointer["source_id"])
    for cell in pointer["cells"]:
        row = next(r for r in src["rows"] if r[src["row_key"]] == cell["row"])
        assert cell["col"] in row and cell["col"] in src["columns"]
    return src


@pytest.mark.parametrize("viewer", LEADERS)
def test_every_summary_fact_is_reconciled(fresh_db, stub_llm, viewer):
    res = summary.ai_summary(viewer)
    assert res["sources"] and res["pointers"]
    for src in res["sources"]:
        assert src["tier"] == "certified" and src["path"] == "rule" and src["checked"] is True
        assert src["reconciled"] in ("independent", "re-derivation"), src
        assert src["base_tables"] and src["logic"] and src["sql"] is None and src["row_key"] == "persona_code"
        assert len(src["rows"]) <= 6
    for ptr in res["pointers"]:
        _cell_in_sources(res, ptr)
        assert all(c["verified"] in ("independent", "re-derivation") for c in ptr["cells"])
        assert 0 <= ptr["bullet"] < len(res["bullets"])
    assert "_sources" not in res["numbers"] and "_pointers" not in res["numbers"]


def test_a_summary_pointer_names_the_row_and_column_of_the_number(fresh_db, stub_llm):
    res = summary.ai_summary("GT001")
    score = next(p for p in res["pointers"] if p["bullet"] == 0 and p["text"] == "81.5%")
    assert score["cells"] == [{"row": "GT001", "col": "score_pct", "verified": "re-derivation"}]
    src = next(s for s in res["sources"] if s["id"] == score["source_id"])
    assert src["view"] == "V_KPI_SUMMARY" and src["rows"][0]["score_pct"] == 81.5
    invalid = [p for p in res["pointers"] if p["cells"][0]["row"] == "DS008" and p["cells"][0]["col"] == "invalid_visits"]
    assert invalid and invalid[0]["text"] == "41 of 144"


def test_summary_sources_are_saved_in_the_cache_and_returned_on_a_read(fresh_db, stub_llm):
    first = summary.ai_summary("GT001")
    saved = json.loads(fetch_one("SELECT numbers FROM APP.AI_SUMMARY WHERE persona_code = 'GT001'")["numbers"])
    assert saved["_sources"] == first["sources"] and saved["_pointers"] == first["pointers"]
    again = summary.ai_summary_cached("GT001")
    assert again["sources"] == first["sources"] and again["pointers"] == first["pointers"] and again["numbers"] == first["numbers"]


def test_an_old_cached_row_without_sources_still_works(fresh_db, stub_llm):
    summary.ai_summary("GT001")
    row = fetch_one("SELECT numbers FROM APP.AI_SUMMARY WHERE persona_code = 'GT001'")
    old = {k: v for k, v in json.loads(row["numbers"]).items() if not k.startswith("_")}
    from core import db
    db.execute("UPDATE APP.AI_SUMMARY SET numbers = ? WHERE persona_code = 'GT001'", [json.dumps(old)])
    res = summary.ai_summary("GT001")
    assert res["cached"] and res["sources"] == [] and res["pointers"] == [] and res["bullets"]


def test_a_real_mismatch_keeps_that_pointer_with_status_mismatch_and_logs_it(fresh_db, stub_llm, monkeypatch, caplog):
    """A18: the pointer is no longer withheld; it stays visible with status 'mismatch' (the other pointers stay 'ok')."""
    real = verify.Facts.m_score_pct
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 0.1 if code == "GT001" else real(self, code, **kw))
    with caplog.at_level(logging.WARNING):
        res = summary.ai_summary("GT001")
    score = [p for p in res["pointers"] if p["bullet"] == 0 and p["text"] == "81.5%"]
    assert len(score) == 1 and score[0]["status"] == "mismatch"
    assert any(p["bullet"] == 3 and p["status"] == "ok" for p in res["pointers"]) and res["bullets"][0].startswith("Team score 81.5%")
    assert "kept with status mismatch" in caplog.text
    team = next(s for s in res["sources"] if s["view"] == "V_KPI_SUMMARY" and s["rows"][0]["persona_code"] == "GT001")
    assert team["reconciled"] == "mismatch" and team["tier"] == "rule"


def test_a_broken_checker_shows_the_pointer_as_not_verified(fresh_db, stub_llm, monkeypatch, caplog):
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 1 / 0)
    with caplog.at_level(logging.WARNING):
        res = summary.ai_summary("GT001")
    score = next(p for p in res["pointers"] if p["bullet"] == 0 and p["text"] == "81.5%")
    assert score["cells"][0]["verified"] == "not_verified" and "verify score_pct" in caplog.text


def test_a_checker_that_cannot_start_never_hides_the_summary(fresh_db, stub_llm, monkeypatch):
    def boom(self):
        raise RuntimeError("tables missing")
    monkeypatch.setattr(verify.Facts, "__init__", boom)
    res = summary.ai_summary("GT001")
    assert res["bullets"] and res["pointers"] and all(c["verified"] == "not_verified" for p in res["pointers"] for c in p["cells"])
    assert all(s["reconciled"] == "not_verified" and s["tier"] == "rule" for s in res["sources"])


def test_the_template_summary_also_carries_sources(fresh_db, monkeypatch):
    def down(prompt, system=None):
        raise summary.AIError("down")
    monkeypatch.setattr(llm, "complete", down)
    res = summary.ai_summary("GT001")
    assert res["fallback"] and res["sources"] and res["pointers"]


# ------------------------------------------------------------------ every fixed-rule intent figure
# intent -> (viewer, a question the intent answers); the figures of the table it returns are re-computed
QUESTIONS = {
    "team_status": ("GT001", "how is my team doing"), "headline": ("GT001", "how are things"),
    "my_score": ("AS003", "what is my score"), "score_trend": ("GT001", "is my score improving"),
    "below_target": ("GT001", "who is below target"), "worst": ("GT001", "lowest score"), "best": ("GT001", "best performers"),
    "ranking": ("AS003", "ranking of my team"), "at_target_count": ("GT001", "how many dsrs are at target"),
    "missed_target": ("GT001", "who missed their target this month"), "behind": ("AS003", "who is behind"),
    "completion": ("GT001", "visit completion"), "visits_today": ("GT001", "visits today"),
    "target_gap_today": ("AS003", "how many left to reach target"), "outlets_left": ("GT001", "how many outlets left today"),
    "present_today": ("GT001", "how many are present today"), "not_checked_in": ("GT001", "who has not checked in"),
    "absent": ("GT001", "who was absent"), "leave": ("GT001", "who is on leave"), "late": ("GT001", "who was late"),
    "leave_ranking": ("GT001", "who took the most leaves"), "person_fact": ("GT001", "how many leaves has DS005 taken"),
    "open_escalations": ("GT001", "open escalations"), "escalations_resolved": ("GT001", "escalations resolved"),
    "oldest_escalation": ("GT001", "oldest escalation"), "pending_plans": ("GT001", "pending plans"),
    "open_tasks": ("GT001", "open tasks"), "invalid_visits": ("GT001", "invalid visits"),
    "invalid_by_reason": ("GT001", "invalid visits by reason"), "invalid_ranking": ("GT001", "who has the most invalid visits"),
    "market_day": ("GT001", "how many market days"), "sales": ("GT001", "sales"), "team_size": ("GT001", "how many dsrs do I have"),
    "person": ("GT001", "how is DS008 doing"), "compare": ("GT001", "compare DS008 and DS006"),
}


SEEDED = {"behind", "escalations_resolved", "not_checked_in", "oldest_escalation", "open_escalations", "open_tasks"}


def seed_open_items():
    """Open and resolved escalations, an open task, and the clock at 15:00 so that DSRs with no visits are behind the pace."""
    from core import db
    from engine import clock
    for esc_id, at, subject, frm, to, step, status, resolved in [
            ("ES900001", "2026-12-08 19:00", "DS008", "DS008", "TS004", 1, "Resolved", "2026-12-09 11:00"),
            ("ES900002", "2026-12-09 19:00", "DS008", "DS008", "TS004", 1, "Open", None),
            ("ES900003", "2026-12-10 07:30", "DS008", "TS004", "AS004", 2, "Open", None)]:
        db.execute("INSERT INTO APP.ESCALATION_LOG (escalation_id, rule_code, escalated_at, subject_type, subject_id, subject_persona, "
                   "from_persona, to_persona, step, reason, status, resolved_at, email_id) VALUES (?, 'R5', ?, 'DSR_Day', ?, ?, ?, ?, ?, "
                   "'test', ?, ?, NULL)", [esc_id, at, f"{subject}|{at[:10]}", subject, frm, to, step, status, resolved])
    db.execute("INSERT INTO APP.TASKS (task_id, title, assigned_by, assigned_to, created_at, due_at, status) VALUES "
               "('TK900001', 'Visit the closed outlets', 'AS004', 'TS004', '2026-12-09 10:00:00', '2026-12-09 18:00:00', 'Open')")
    db.execute("DELETE FROM CORE.VISIT_LOG WHERE persona_code IN ('DS005', 'DS006') AND visit_date = CAST('2026-12-10' AS DATE)")
    clock.set_now("2026-12-10 15:00:00")


@pytest.mark.parametrize("intent", sorted(QUESTIONS))
def test_every_fixed_rule_intent_figure_is_reconciled(request, stub_llm, intent):
    if intent in SEEDED:
        request.getfixturevalue("fresh_db")
        seed_open_items()
        facts = verify.Facts()
    else:
        request.getfixturevalue("test_db")
        facts = request.getfixturevalue("facts")
    viewer, question = QUESTIONS[intent]
    res = ask._known(viewer, question)
    assert res is not None and res["source"] == f"intent:{intent}", (intent, res and res["source"])
    rows = res["table"]
    assert rows, f"{intent}: the question returned no rows to check, pick another one"
    cells = verify.verify_compare(facts, rows) if intent == "compare" else verify.verify_table(facts, intent, rows, viewer)
    assert cells, f"{intent}: no figure of its table is re-computed"
    bad = [c for c in cells if c["status"] != "ok"]
    assert not bad, bad[:3]


def test_the_sales_figure_for_the_area_manager_is_735851(test_db, facts):
    res = ask._known("AS003", "what are the total sales of my area")
    cells = verify.verify_table(facts, "sales", res["table"], "AS003")
    inv = next(c for c in cells if c["col"] == "invoiced_value")
    assert res["table"][0]["invoiced_value"] == 735851 and inv["status"] == "ok" and inv["kind"] == "independent"


# the intent table plus the answers that come from the same handlers outside the table (person_fact, windows, future leave)
EXTRA_SOURCES = {"person_fact", "missed_outlets", "absent_window", "leave_window", "late_window", "future_leave"}


def test_every_intent_is_either_reconciled_or_listed_with_its_reason(test_db):
    names = {i.name for i in intents.INTENTS} | EXTRA_SOURCES
    no_figure = set(ask.NO_SOURCE)
    covered = set(verify.INTENT_FIGURES) | set(verify.UNVERIFIED) | no_figure
    assert names <= covered, sorted(names - covered)
    assert not set(verify.INTENT_FIGURES) & set(verify.UNVERIFIED), "an intent is both checked and unverified"
    assert set(verify.UNVERIFIED) <= names, sorted(set(verify.UNVERIFIED) - names)


def test_the_intent_count_is_reported_exactly(test_db):
    """43 rows in intents.INTENTS; 49 distinct `intent:<name>` sources in all (the 6 extra ones are in EXTRA_SOURCES)."""
    assert len(intents.INTENTS) == 43 and len({i.name for i in intents.INTENTS}) == 43
    assert len({i.name for i in intents.INTENTS} | EXTRA_SOURCES) == 49


# ------------------------------------------------------------------ kpi_children
def _children(viewer, person=None):
    from engine import kpi
    rows = kpi.kpi_children(viewer, person)
    facts = verify.Facts()
    return rows, facts, verify.verify_children(facts, viewer, person or viewer, rows)


@pytest.mark.parametrize("viewer, person, golden", [
    ("GT001", None, {"CH001": None, "CH002": 63.1}), ("CH002", None, {}), ("TS004", None, {"DS008": 16.7}),
    ("TS003", None, {"DS005": 85.7, "DS006": 50.0})])
def test_kpi_children_levels_and_scores_reconcile(test_db, viewer, person, golden):
    rows, facts, res = _children(viewer, person)
    assert res["problems"] == [] and res["cells"]
    assert verify.reconciled_label(res["cells"]) in ("re-derivation", "independent")
    for code, pct in golden.items():
        got = next(r for r in rows if r["persona_code"] == code)["score_pct"]
        if pct is not None:
            assert round(100 * got, 1) == pct


def test_kpi_children_gt001_score_and_leaf(test_db):
    from engine import kpi
    assert round(100 * kpi.kpi_summary("GT001")["score_pct"], 1) == 81.5
    assert kpi.kpi_children("GT001", "DS008") == []
    rows, _f, res = _children("GT001", "TS004")
    assert [r["persona_code"] for r in rows][0] == "DS008" and rows[0]["path"][0]["persona_code"] == "GT001" and res["problems"] == []


def test_kpi_children_wrong_rows_are_caught(test_db):
    rows, facts, _ = _children("GT001", "CH002")
    bad = [dict(r) for r in rows]
    bad[0]["score_pct"] = 0.99
    assert any(c["status"] == "mismatch" for c in verify.verify_children(facts, "GT001", "CH002", bad)["cells"])
    assert verify.verify_children(facts, "GT001", "CH002", rows[::-1])["problems"] or len(rows) < 2
    assert verify.verify_children(facts, "GT001", "CH002", rows[:-1])["problems"]


def test_kpi_children_errors(test_db):
    from engine import kpi
    from engine.errors import NotAllowed, NotFound
    with pytest.raises(NotFound):
        kpi.kpi_children("GT001", "XX999")
    with pytest.raises(NotAllowed):
        kpi.kpi_children("CH001", "CH002")
