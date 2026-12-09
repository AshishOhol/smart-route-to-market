"""A10: summary numbers = dashboard numbers (engine/kpi.py), code-written fact bullets, model action lines, failed-SQL
logging with one retry, saved summary read, and the plain-language intent table (about 26 intents) with fallbacks.
The LLM is a stub that fails the test when it is called where it must not be."""
import json

import pytest

from ai import ask, guard, intents, llm, rag, suggest, summary
from engine import kpi
from engine._util import fetch, fetch_one
from engine.errors import AIError, NotAllowed


def pc(x):
    return None if x is None else round(100 * float(x), 1)


@pytest.fixture
def counted(monkeypatch):
    """Keywords backend; the LLM is down and every call is recorded."""
    seen = []
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def down(prompt, system=None):
        seen.append(prompt)
        raise AIError("LLM is down in this test")
    monkeypatch.setattr(llm, "complete", down)
    return seen


@pytest.fixture
def no_llm(monkeypatch):
    """Any LLM call fails the test (intents and the rule-book fast path need none)."""
    def boom(prompt, system=None):
        raise AssertionError("the LLM must not be called here")
    monkeypatch.setattr(llm, "complete", boom)
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


def scope(viewer):
    return {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}


# ================================================================== part 1: summary numbers = dashboard numbers
@pytest.mark.parametrize("viewer", ["GT001", "CH002", "TS003", "DS006"])
def test_summary_numbers_equal_the_engine_numbers(test_db, viewer):
    n = summary.compute_numbers(viewer)
    s = kpi.kpi_summary(viewer)
    assert n["team"]["score_pct"] == pc(s["score_pct"]) and n["score_target_pct"] == pc(s["score_target_pct"])
    assert n["team"]["completion_done_pct"] == pc(s["completion_done_pct"]) and n["score_through"] == s["score_through"]
    assert n["team"]["score_trend_pts"] == (None if s["score_trend_pts"] is None else round(s["score_trend_pts"], 1))
    assert {c: r["score_pct"] for c, r in n["reports"].items()} == {r["persona_code"]: pc(r["score_pct"]) for r in kpi.kpi_by_report(viewer)}
    assert {c: r["score_pct"] for c, r in n["dsrs"].items() if "score_pct" in r} == \
        {r["persona_code"]: pc(r["score_pct"]) for r in kpi.kpi_people(viewer, "DSR")}
    assert n["team"]["dsrs_behind_pace"] == len(kpi.behind_pace(viewer))
    assert set(n["dsrs"]) <= scope(viewer)


def test_the_four_numbers_in_the_brief(test_db):
    assert summary.compute_numbers("GT001")["team"]["score_pct"] == 81.5
    assert summary.compute_numbers("CH002")["team"]["score_pct"] == 63.1
    assert summary.compute_numbers("TS003")["team"]["score_pct"] == 67.9
    ds006 = summary.compute_numbers("GT001")["dsrs"]
    assert ds006["DS006"]["score_pct"] == 50.0 and ds006["DS008"]["score_pct"] == 16.7
    assert summary.compute_numbers("DS006")["team"]["score_pct"] == 50.0


def test_no_legacy_pooled_number_is_left(test_db):
    text = json.dumps(summary.compute_numbers("GT001"))
    for old in ("dsr_target_days_pct", "dsr_target_met_days", "dsr_working_days", "dsr_target_pct", "target_days_pct"):
        assert old not in text
    assert not hasattr(summary, "_dsr_numbers")


@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002", "RS003", "AS003"])
def test_fact_bullets_are_written_by_code_and_pass_the_guard(test_db, viewer):
    numbers = summary.compute_numbers(viewer)
    facts = summary.fact_bullets(numbers)
    assert 3 <= len(facts) <= 5 and facts == summary.fact_bullets(numbers)
    assert guard.unknown_pairs(facts, numbers) == []
    assert facts[0].startswith("Team score ") and "Open items:" in " ".join(facts)


def test_fact_bullets_state_the_engine_numbers(test_db):
    facts = summary.fact_bullets(summary.compute_numbers("GT001"))
    assert facts[0] == ("Team score 81.5% of days at target, above the 66% target (average of the scores directly under "
                        "you), about flat (0.1 points) since the previous day.")
    assert "Lowest score directly under you: CH002 (Priya Nair) at 63.1%." in facts
    assert "Lowest DSR: DS008 (Basava Raj) at 16.7%, 1 of 6 days at target." in facts


def test_the_model_sees_the_facts_and_writes_only_action_lines(fresh_db, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: seen.append((p, s)) or "- Coach the lowest scoring DSRs first.")
    res = summary.ai_summary("GT001")
    prompt, system = seen[0]
    assert "Facts:" in prompt and "JSON" not in prompt and "Never write a digit" in system
    assert res["bullets"][:-1] == summary.fact_bullets(res["numbers"]) and res["bullets"][-1] == "Coach the lowest scoring DSRs first."


@pytest.mark.parametrize("line,problem", [
    ("Reach 20 visits today.", "digit"), ("Ask DS008 to visit more outlets.", "code"), ("Get DS008 to 20 visits.", "code"),
    ("Talk to Ganesh about the plan.", "Ganesh"), ("Coach the Bangalore team.", "Bangalore"),
    ("Review MOCK usage.", "MOCK"), ("Coach the weakest DSRs and check mock GPS use.", None),
    ("Approve the plans that wait for the TSEs today.", None)])
def test_action_line_rules(line, problem):
    why = summary._line_problem(line)
    assert (why is None) if problem is None else (problem in why)


def test_bad_action_lines_are_dropped_good_ones_kept(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "- Call DS008 now.\n- Review the lowest scoring DSRs.\n"
                                                           "- Reach 80 percent.\n- Clear the plans waiting for approval.\n- Thank Ganesh.")
    res = summary.ai_summary("GT001")
    assert res["fallback"] is False
    assert res["bullets"][-2:] == ["Review the lowest scoring DSRs.", "Clear the plans waiting for approval."]


def test_at_most_three_action_lines(fresh_db, monkeypatch):
    five = "\n".join(f"- Review the {w} DSRs." for w in ("weakest", "slowest", "newest", "oldest", "busiest"))
    monkeypatch.setattr(llm, "complete", lambda p, s=None: five)
    res = summary.ai_summary("GT001")
    assert len(res["bullets"]) - len(summary.fact_bullets(res["numbers"])) == 3


def test_all_bad_lines_give_the_labelled_template_with_the_facts(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "- Call DS008 about 20 visits.")
    res = summary.ai_summary("GT001")
    assert res["fallback"] is True and res["notice"] == summary.FALLBACK_NOTICE
    assert res["bullets"] == summary.fact_bullets(res["numbers"])


def test_cached_summary_is_read_without_the_llm(fresh_db, monkeypatch, no_llm):
    assert summary.ai_summary_cached("GT001") is None
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "- Coach the lowest scoring DSRs first.")
    saved = summary.ai_summary("GT001")
    monkeypatch.setattr(llm, "complete", lambda p, s=None: (_ for _ in ()).throw(AssertionError("no call")))
    read = summary.ai_summary_cached("GT001")
    assert read["bullets"] == saved["bullets"] and read["cached"] is True
    with pytest.raises(NotAllowed):
        summary.ai_summary_cached("TS003")


# ================================================================== part 2: failed SQL is logged, retried once
BAD = "SELECT persona_code, no_such_column FROM V_DSR_DAY"
GOOD = "SELECT persona_code, planned FROM V_DSR_DAY ORDER BY persona_code LIMIT 3"


def test_a_binder_error_is_logged_and_retried_once_with_the_error(fresh_db, monkeypatch):
    prompts = iter([BAD, GOOD])
    seen = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: seen.append(p) or next(prompts))
    res = ask.ai_ask("GT001", "list the planned outlets by person please")
    assert res["source"] == "sql" and len(res["table"]) == 3
    assert "the database said: BinderException" in seen[1] and "no_such_column" in seen[1]
    rows = fetch("SELECT status, error, sql_text, question FROM APP.CHAT_LOG ORDER BY chat_id")
    assert [r["status"] for r in rows] == ["Error", "OK"]
    assert rows[0]["error"].startswith("BinderException:") and "no_such_column" in rows[0]["sql_text"]
    assert all(r["question"] == "list the planned outlets by person please" for r in rows)


def test_two_failures_give_a_clean_error_with_suggestions_and_two_log_rows(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: BAD)
    with pytest.raises(AIError) as err:
        ask.ai_ask("GT001", "list the planned outlets by person please")
    assert "Binder" not in err.value.message and "no_such_column" not in err.value.message
    assert 1 <= len(err.value.suggestions) <= 4
    rows = fetch("SELECT status, error, sql_text FROM APP.CHAT_LOG ORDER BY chat_id")
    assert len(rows) == 2 and all(r["status"] == "Error" and "BinderException" in r["error"] and "no_such_column" in r["sql_text"]
                                  for r in rows)


def test_a_rejected_query_is_logged_with_its_sql(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "DELETE FROM V_DSR_DAY")
    with pytest.raises(AIError):
        ask.ai_ask("GT001", "list the planned outlets by person please")
    rows = fetch("SELECT status, error, sql_text FROM APP.CHAT_LOG ORDER BY chat_id")
    assert len(rows) >= 2 and all(r["status"] == "Error" for r in rows)
    assert any("DELETE FROM V_DSR_DAY" in (r["sql_text"] or "") and r["error"].startswith("SqlRejected") for r in rows)


# The SQL below is what the real model (Gemini) wrote for this question in a real call on 2026-12-08, copied as it came.
REAL_SQL = """SELECT n.persona_name, d.persona_code, d.plan_date, ROUND(d.completion_pct * 100) AS completion_pct
FROM V_DSR_DAY d JOIN V_SCOPE n ON n.persona_code = d.persona_code
WHERE d.plan_date >= DATE '2026-12-07' AND d.plan_date <= DATE '2026-12-10' AND d.is_working_day = TRUE AND d.target_met = FALSE
ORDER BY d.plan_date DESC, n.persona_name;"""


def test_the_sql_the_real_model_wrote_runs_for_gt001(fresh_db):
    clean = ask.validate_sql(REAL_SQL)
    rows = ask._run(*ask.scope_sql(clean, "GT001"))
    assert rows and {r["persona_code"] for r in rows} <= scope("GT001")


def test_prompt_defines_this_week_and_completed_days():
    prompt = ask._sql_prompt("who missed their target this week?", "GT001")
    assert "'This week' means Monday of the demo week, 2026-12-07 to the demo day" in prompt
    assert "score_pct" in prompt and "completed working day" in prompt


def test_schema_text_points_to_score_pct_and_the_kpi_views():
    assert "THE SCORE is score_pct" in ask.SCHEMA and "Rank by score_pct" in ask.SCHEMA
    assert "V_KPI_SUMMARY" in ask.SCHEMA and "V_KPI_BY_REPORT" in ask.SCHEMA and "V_KPI_OPEN" in ask.SCHEMA


# ================================================================== part 3 (add-on): the intent table
BY_INTENT = {
    "missed_target": "who missed their target this week?", "below_target": "who is below target", "behind": "who is behind today",
    "worst": "which DSR is worst", "best": "who is the best", "ranking": "show me the ranking",
    "team_status": "how is my team doing", "score_trend": "is my score improving", "my_score": "what is my score",
    "completion": "what is the visit completion", "absent": "who was absent?", "leave": "who is on leave",
    "late": "who started late", "not_checked_in": "who has not checked in yet", "escalations_to_me": "escalations waiting for me",
    "open_escalations": "who has open escalations", "target_gap_today": "how many more visits do we need today",
    "visits_today": "how many visits today", "present_today": "how many are working today",
    "pending_plans": "which plans are waiting for approval", "open_tasks": "what are my open tasks",
    "what_today": "what should I do today", "invalid_visits": "who has invalid visits", "sales": "show me the sales",
    "market_day": "how many market days did the TSEs have", "team_size": "how many DSRs do I have",
    "leave_ranking": "who took the most leaves"}                                   # A10c
VIEWERS = ["GT001", "CH002", "TS003", "DS006"]


def test_there_are_about_26_intents_with_phrases_and_a_question_each():
    assert len(intents.INTENTS) >= 25
    own_function = {"person", "area", "compare"}                                    # answered by their own functions, no trigger phrases
    a12 = {"at_target_count", "headline", "attention", "overdue_tasks", "tasks_by_me", "escalations_resolved", "oldest_escalation", "invalid_by_reason",
           "invalid_ranking", "outlet_counts", "my_manager", "plan_tomorrow", "outlets_left"}        # A12: tested in tests/test_a12.py
    assert {i.name for i in intents.INTENTS} - own_function - a12 == set(BY_INTENT)
    assert all(i.doc and (i.patterns or i.name in own_function) for i in intents.INTENTS) and len({i.name for i in intents.INTENTS}) == len(intents.INTENTS)


@pytest.mark.parametrize("name", sorted(BY_INTENT))
def test_each_intent_matches_its_question(name):
    assert intents.match(BY_INTENT[name]).name == name


@pytest.mark.parametrize("viewer", VIEWERS)
@pytest.mark.parametrize("name", sorted(BY_INTENT))
def test_each_intent_answers_for_each_role_in_scope(test_db, viewer, name):
    res = intents.answer(intents.match(BY_INTENT[name]), viewer, BY_INTENT[name])
    assert res["source"] == f"intent:{name}" and res["sql"] is None and res["answer"]
    codes = {r[k] for r in res["table"] for k in ("persona_code", "subject_persona") if k in r}
    assert codes <= scope(viewer)


# ---- the numbers equal engine/kpi.py (or the allowed view) -------------------------------------------------------
def _ds(viewer):
    return sorted(c for c in scope(viewer) if c.startswith("DS") and c != viewer)


def check_team_status(v, res):
    s, t = kpi.kpi_summary(v), kpi.today_progress(v)
    row = res["table"][0]
    assert row["score_pct"] == pc(s["score_pct"]) and row["completion_done_pct"] == pc(s["completion_done_pct"])
    assert (row["genuine_today"], row["target_today"], row["remaining_to_target"]) == (t["genuine_today"], t["target_today"], t["remaining_to_target"])
    assert f"{pc(s['score_pct'])}%" in res["answer"]


def check_missed(v, res):
    rows = fetch("SELECT d.persona_code, CAST(d.plan_date AS VARCHAR) AS plan_date FROM APP.V_DSR_DAY d "
                 "WHERE d.persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ? AND role = 'DSR' AND persona_code <> ?) "
                 "AND d.is_working_day AND d.planned > 0 AND NOT d.target_met AND d.plan_date >= DATE '2026-12-07' "
                 "AND d.plan_date <= CAST(? AS DATE) ORDER BY 2, 1", [v, v, kpi.kpi_summary(v)["score_through"]])
    assert [(r["persona_code"], r["plan_date"]) for r in res["table"]] == [(r["persona_code"], r["plan_date"]) for r in rows]
    assert "2026-12-10" not in {r["plan_date"] for r in res["table"]}                # today is in progress


def check_behind(v, res):
    assert [r["persona_code"] for r in res["table"]] == [r["persona_code"] for r in kpi.behind_pace(v)]


def check_worst(v, res, question="which dsr"):
    exp = [r for r in kpi.kpi_people(v, intents._role_in(question.lower())) if r["score_pct"] is not None][:5]
    assert [(r["persona_code"], r["score_pct"]) for r in res["table"]] == [(r["persona_code"], pc(r["score_pct"])) for r in exp]


def check_best(v, res, question=""):
    exp = [r for r in kpi.kpi_by_report(v) if r["score_pct"] is not None][::-1][:5]
    assert [(r["persona_code"], r["score_pct"]) for r in res["table"]] == [(r["persona_code"], pc(r["score_pct"])) for r in exp]


def check_below(v, res):
    exp = [r for r in kpi.kpi_people(v) if r["score_on_target"] is False]
    assert [(r["persona_code"], r["score_pct"]) for r in res["table"]] == [(r["persona_code"], pc(r["score_pct"])) for r in exp]


def att_people(v):
    """Attendance rows below the viewer; a DSR (nobody below) their own, counted from their days (A10b)."""
    people = kpi.attendance_today(v)
    if people or kpi.kpi_summary(v)["role"] != "DSR":
        return people
    days = kpi.attendance_days(v, v)
    return [{"persona_code": v, "absent_days": sum(d["status"] == "Absent" for d in days), "absent_today": False,
             "leave_days": sum(d["status"] == "Leave" for d in days), "late_days": sum(bool(d["late_start"]) for d in days)}]


def check_absent(v, res):
    exp = {p["persona_code"]: p["absent_days"] for p in att_people(v) if p["absent_days"] or p["absent_today"]}
    assert {r["persona_code"]: r["absent_days"] for r in res["table"]} == exp


def check_leave(v, res):
    exp = {p["persona_code"]: p["leave_days"] for p in att_people(v) if p["leave_days"]}
    assert {r["persona_code"]: r["leave_days"] for r in res["table"]} == exp


def check_late(v, res):
    exp = {p["persona_code"]: p["late_days"] for p in att_people(v) if p["late_days"]}
    assert {r["persona_code"]: r["late_days"] for r in res["table"]} == exp


def check_visits(v, res):
    t, row = kpi.today_progress(v), res["table"][0]
    assert (row["planned_today"], row["genuine_today"], row["target_today"], row["remaining_to_target"]) == \
        (t["planned_today"], t["genuine_today"], t["target_today"], t["remaining_to_target"])


def check_gap(v, res):
    t = kpi.today_progress(v)
    assert res["table"][0]["remaining_to_target"] == t["remaining_to_target"] and f"{t['remaining_to_target']} more" in res["answer"]


def check_trend(v, res):
    s, row = kpi.kpi_summary(v), res["table"][0]
    assert row["score_pct"] == pc(s["score_pct"]) and row["trend_points"] == (None if s["score_trend_pts"] is None else round(s["score_trend_pts"], 1))


def check_open_esc(v, res):
    exp = {r["persona_code"]: r["received_open"] for r in kpi.escalation_counts(v) if r["received_open"]}
    assert {r["persona_code"]: r["received_open"] for r in res["table"]} == exp


def check_not_checked_in(v, res):
    assert sum(r["dsrs_not_checked_in"] for r in res["table"]) == sum(r["dsrs_not_checked_in"] for r in (kpi.today_by_report(v) or [kpi.today_progress(v)]))


def check_completion(v, res):
    s = kpi.kpi_summary(v)
    assert res["table"][0]["completion_done_pct"] == pc(s["completion_done_pct"]) and res["table"][0]["genuine_done"] == s["genuine_done"]


def check_present(v, res):
    t = kpi.today_progress(v)
    assert res["table"][0]["dsrs_working"] == t["dsrs_working"] and res["table"][0]["dsrs_absent"] == t["dsrs_absent"]


def check_leave_ranking(v, res):
    rows = kpi.attendance_counts(v)
    month = {r["persona_code"]: r["leave_days"] for r in rows}
    assert {r["persona_code"]: r["leave_days_this_month"] for r in res["table"]} == month
    top = max(month.values())
    if len(month) == 1:
        assert f": {top} leave day" in res["answer"]
    elif top == 0:
        assert "Nobody has any leave days this month" in res["answer"]
    else:
        assert f"with {top}" in res["answer"] and all(p in res["answer"] for p, n in month.items() if n == top)


def check_sales(v, res):
    inv = {r["persona_code"]: round(float(r["invoiced_value"])) for r in fetch(
        "SELECT persona_code, invoiced_value FROM APP.V_SALES_MTD WHERE month_start = DATE '2026-12-01' AND achievement_pct IS NOT NULL "
        "AND persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?)", [v])}
    assert {r["persona_code"]: r["invoiced_value"] for r in res["table"]} == inv                  # A10c: sales numbers, not only scores
    assert [r["invoiced_value"] for r in res["table"]] == sorted(inv.values(), reverse=True)
    exp = {r["persona_code"]: round(100 * float(r["achievement_pct"])) for r in fetch(
        "SELECT persona_code, achievement_pct FROM APP.V_SALES_MTD WHERE month_start = DATE '2026-12-01' AND achievement_pct IS NOT NULL "
        "AND persona_code IN (SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?)", [v])}
    assert {r["persona_code"]: r["achievement_pct"] for r in res["table"]} == exp


def check_team_size(v, res):
    assert sum(r["people"] for r in res["table"]) == len(scope(v)) - 1


CHECKS = {"team_status": check_team_status, "missed_target": check_missed, "behind": check_behind, "worst": check_worst,
          "best": check_best, "below_target": check_below, "absent": check_absent, "leave": check_leave, "late": check_late,
          "visits_today": check_visits, "target_gap_today": check_gap, "score_trend": check_trend,
          "open_escalations": check_open_esc, "not_checked_in": check_not_checked_in, "completion": check_completion,
          "present_today": check_present, "sales": check_sales, "team_size": check_team_size, "leave_ranking": check_leave_ranking}
NO_TEAM_ONLY = {i.name for i in intents.INTENTS if i.needs_team}


@pytest.mark.parametrize("viewer", VIEWERS)
@pytest.mark.parametrize("name", sorted(CHECKS))
def test_intent_numbers_equal_engine_numbers(test_db, viewer, name):
    question = BY_INTENT[name]
    res = intents.answer(intents.match(question), viewer, question)
    if kpi.kpi_summary(viewer)["role"] == "DSR" and name in NO_TEAM_ONLY:
        assert res["answer"] == intents.NO_TEAM and res["table"] == []
        return
    CHECKS[name](viewer, res) if name not in ("worst", "best") else CHECKS[name](viewer, res, question)


# ---- 40+ plain-language questions through ai_ask: route, scope, numbers -----------------------------------------
PLAIN = [
    ("GT001", "how is my team doing", "intent:team_status"), ("GT001", "who missed their target this week?", "intent:missed_target"),
    ("GT001", "who was absent?", "intent:absent"), ("GT001", "who is behind", "intent:behind"),
    ("GT001", "which DSR is the worst", "intent:worst"), ("GT001", "how many visits today", "intent:visits_today"),
    ("GT001", "what should I do today", "intent:what_today"), ("GT001", "who has open escalations", "intent:open_escalations"),
    ("GT001", "which cluster has the lowest score", "intent:worst"), ("GT001", "who is below the target", "intent:below_target"),
    ("GT001", "what is a geofence?", "rag:docs/policies/geofence.md"), ("GT001", "what is a market day", "rag:"),
    ("CH002", "how is my team doing", "intent:team_status"), ("CH002", "who missed their target this week?", "intent:missed_target"),
    ("CH002", "who was absent?", "intent:absent"), ("CH002", "who is behind today", "intent:behind"),
    ("CH002", "which DSR needs help", "intent:worst"), ("CH002", "how many visits so far today", "intent:visits_today"),
    ("CH002", "what needs my attention", "intent:what_today"), ("CH002", "any open escalations", "intent:open_escalations"),
    ("CH002", "who has not checked in", "intent:not_checked_in"), ("CH002", "who is on leave", "intent:leave"),
    ("CH002", "what is a geofence?", "rag:docs/policies/geofence.md"), ("CH002", "why is my plan pending", "rag:"),
    ("TS003", "how is my team doing", "intent:team_status"), ("TS003", "who missed their target this week?", "intent:missed_target"),
    ("TS003", "who was absent?", "intent:absent"), ("TS003", "who is behind", "intent:behind"),
    ("TS003", "which DSR is worst", "intent:worst"), ("TS003", "how many visits today", "intent:visits_today"),
    ("TS003", "what should I do today", "intent:what_today"), ("TS003", "is my score improving", "intent:score_trend"),
    ("TS003", "which plans are waiting for approval", "intent:pending_plans"), ("TS003", "show me the sales", "intent:sales"),
    ("TS003", "what is a geofence?", "rag:docs/policies/geofence.md"), ("TS003", "how many market days", "intent:market_day"),
    ("DS006", "how am I doing", "intent:team_status"), ("DS006", "what is my score", "intent:my_score"),
    ("DS006", "how many visits today", "intent:visits_today"), ("DS006", "what should I do today", "intent:what_today"),
    ("DS006", "is my score improving", "intent:score_trend"), ("DS006", "who missed their target this week?", "intent:missed_target"),
    ("DS006", "who was absent?", "intent:absent"), ("DS006", "what is a geofence?", "rag:docs/policies/geofence.md"),
    ("DS006", "how many more visits do I need today", "intent:target_gap_today")]


def test_at_least_40_plain_questions():
    assert len(PLAIN) >= 40 and {v for v, _, _ in PLAIN} == set(VIEWERS)


@pytest.mark.parametrize("viewer,question,route", PLAIN)
def test_plain_question_route_scope_and_numbers(test_db, counted, viewer, question, route):
    intent = intents.match(question)
    if route.startswith("intent:"):
        assert intent is not None and f"intent:{intent.name}" == route
        res = intents.answer(intent, viewer, question)
        codes = {r[k] for r in res["table"] for k in ("persona_code", "subject_persona") if k in r}
        assert codes <= scope(viewer)
        if intent.name in CHECKS and not (kpi.kpi_summary(viewer)["role"] == "DSR" and intent.name in NO_TEAM_ONLY):
            CHECKS[intent.name](viewer, res, question) if intent.name in ("worst", "best") else CHECKS[intent.name](viewer, res)
        assert counted == []                                                     # an intent never calls the LLM
    else:
        assert intent is None                                                    # a rule question never reaches an intent
        res = rag.answer(question)
        assert res["confident"] and res["source"].startswith(route) and len(counted) == (1 if res["llm_used"] else 0)


@pytest.mark.parametrize("viewer,question,route", [p for p in PLAIN if p[2].startswith(("intent:missed", "intent:absent", "intent:team"))][:6])
def test_ai_ask_answers_intents_without_the_llm_and_logs_them(fresh_db, no_llm, viewer, question, route):
    res = ask.ai_ask(viewer, question)
    assert res["source"] == route and res["sql"] is None
    log = fetch_one("SELECT status, source, answer FROM APP.CHAT_LOG ORDER BY chat_id DESC LIMIT 1")
    assert log["status"] == "OK" and log["source"] == route and log["answer"] == res["answer"]
    assert ask.ai_ask(viewer, question)["answer"] == res["answer"]              # a repeat runs the intent again, still no LLM


def test_who_missed_their_target_this_week_gt001_real_rows(test_db):
    res = intents.answer(intents.match("who missed their target this week?"), "GT001", "who missed their target this week?")
    assert res["answer"].startswith("1 DSR missed the 66% daily target on completed days this week (2026-12-07 to 2026-12-09): DS008")
    assert [(r["persona_code"], r["plan_date"]) for r in res["table"]] == [("DS008", "2026-12-09")] or res["table"][0]["persona_code"] == "DS008"


# ---- routing order and the fallbacks ------------------------------------------------------------------------------
def test_specific_questions_skip_the_intents_and_use_sql(fresh_db, monkeypatch):
    for q in ("How many outlets did DS005 not visit on 3 Dec?", "Who was absent on 7 Dec?",       # A12: "top 3" is now answered by the sales intent
              "Which DSR had the most invalid visits in December?", "List the DSRs below 66% this month"):
        assert intents.match(q) is None, q


def test_definition_questions_skip_the_intents():
    for q in ("what is a market day", "why is my plan pending", "who gets an escalation from a TSE", "what is a nudge",
              "how long must a visit last", "who approves a plan", "what does mock GPS mean", "what is a target day"):
        assert intents.match(q) is None, q


def test_a_vague_question_tries_sql_then_the_rule_book(fresh_db, counted):
    assert ask._route("minimum visit time") == "vague" and intents.match("minimum visit time") is None
    res = ask.ai_ask("GT001", "minimum visit time")
    assert len(counted) == 1 and "Question: minimum visit time" in counted[0]            # the SQL was tried first
    assert res["source"] == "rag:docs/policies/geofence.md"                                 # then the rule book answered


def test_nothing_found_lists_up_to_4_suggestions_for_the_role(fresh_db, counted):
    for viewer in ("GT001", "CH002", "TS003", "DS006"):
        res = ask.ai_ask(viewer, "purple monkey dishwasher")
        assert res["answer"].startswith(ask.NO_ANSWER) and res["source"] is None and res["table"] == []
        assert 1 <= len(res["suggestions"]) <= 4 and "policy" not in res["answer"].lower()
        assert res["suggestions"] == suggest.suggest("purple monkey dishwasher", kpi.kpi_summary(viewer)["role"], viewer)


def test_no_answer_is_never_built_from_a_zero_score_passage(monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    for q in ("tell me a joke about donkeys", "what is the weather today", "blue green yellow"):
        assert all(h["score"] > 0 and h["rank"] > 0 for h in rag.search(q))
        assert rag.answer(q)["source"] is None


@pytest.mark.parametrize("role", ["GT", "CH", "RSM", "ASM", "TSE", "DSR"])
def test_every_suggestion_is_answered_by_an_intent(test_db, role):
    viewer = {"GT": "GT001", "CH": "CH002", "RSM": "RS003", "ASM": "AS003", "TSE": "TS003", "DSR": "DS006"}[role]
    items = intents.suggestions(role, 5)
    assert 4 <= len(items) <= 5
    for q in items:
        intent = intents.match(q)
        assert intent is not None, q
        res = intents.answer(intent, viewer, q)
        assert res["answer"] and not (res["answer"] == intents.NO_TEAM and role != "DSR"), q


def test_intents_never_return_a_raw_exception_text(test_db):
    for name, q in BY_INTENT.items():
        for viewer in VIEWERS:
            text = intents.answer(intents.match(q), viewer, q)["answer"]
            assert "Exception" not in text and "Traceback" not in text and "None" not in text, (name, viewer, text)


# ---- found with the real model on 2026-12-08 ----------------------------------------------------------------------
def test_the_model_can_say_not_data_and_nothing_wrong_is_shown(fresh_db, counted, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: counted.append(p) or "NOT_DATA")
    res = ask.ai_ask("GT001", "how many donkeys visited the outlets")                       # before: a made-up score was shown
    assert res["answer"].startswith(ask.NO_ANSWER) and res["source"] is None and res["table"] == []
    assert 1 <= len(res["suggestions"]) <= 4 and len(counted) == 1
    assert fetch_one("SELECT status FROM APP.CHAT_LOG")["status"] == "OK"


def test_a_data_question_the_model_calls_not_data_gets_the_same_answer(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "NOT_DATA")
    res = ask.ai_ask("GT001", "which beats have the most outlets")
    assert res["answer"].startswith(ask.NO_ANSWER) and res["suggestions"]


@pytest.mark.parametrize("q", ["who failed the target last week", "who sold the most last month", "who was absent in the past 7 days",
                               "which beat is worst", "how many products do we sell"])
def test_windows_and_topics_the_intents_do_not_cover_go_to_sql(q):
    assert intents.match(q) is None


def test_sales_most_lists_the_highest_first(test_db):
    """A10c: sales questions are ranked by the sales numbers (invoiced value), not by the achievement score."""
    top = intents.answer(intents.match("who sold the most"), "GT001", "who sold the most")
    least = intents.answer(intents.match("who sold the least"), "GT001", "who sold the least")
    by_target = intents.answer(intents.match("which DSR has the best sales achievement"), "GT001", "which DSR has the best sales achievement")
    assert top["table"][0]["invoiced_value"] == max(r["invoiced_value"] for r in top["table"])
    assert least["table"][0]["invoiced_value"] == min(r["invoiced_value"] for r in least["table"])
    assert top["answer"].startswith("Highest invoiced value this month: ") and least["answer"].startswith("Lowest invoiced value")
    assert f"{top['table'][0]['invoiced_value']:,}" in top["answer"] and "%" not in top["answer"]          # a rupee number, not a score
    assert by_target["table"][0]["achievement_pct"] == max(r["achievement_pct"] for r in by_target["table"])
    assert by_target["answer"].startswith("Highest sales against target")


def test_how_far_from_target_is_an_intent_but_how_far_from_the_shop_is_a_rule():
    assert intents.match("how far are we from today's target").name == "target_gap_today"
    assert intents.match("how far from the shop do I have to be") is None
