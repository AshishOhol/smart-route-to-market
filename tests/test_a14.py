"""A14: NOT_DATA and small talk, guide routing (how-do-I without an app word, tie rules, formula questions), the guide hints,
forecast no-data, 'how many are at target', sales by area, 'which person' answers that must name someone, 'my team' meaning the
whole scoped team, and the viewer's own row in lists.

Every pattern has a positive test and a "must still be answered the old way" test. Phrasings are written by category.
Numbers were checked with direct queries on the CORE tables (ATTENDANCE_LOG, JOURNEY_PLAN, VISIT_LOG, INVOICE_LINE, TASKS).
"""
import math
import re
from pathlib import Path

import pytest

from ai import ask, guide_questions, intents, intents_more, rag
from engine._util import fetch, fetch_one
from engine.errors import AIError

POLICY_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"


def known(viewer, question):
    res = ask._known(viewer, question)
    assert res is not None, (viewer, question)
    return res


def guide(question):
    res = ask._guide_answer(question)
    return res["source"].split("/")[-1] if res else None


# ------------------------------------------------------------------ c: the NOT_DATA marker and small talk
@pytest.mark.parametrize("raw", ["NOT_DATA", "SELECT 'NOT_DATA' AS result", "select 'not_data'"])
def test_the_not_data_marker_is_never_run_or_shown(fresh_db, monkeypatch, raw):
    ran = []
    monkeypatch.setattr(ask.llm, "complete", lambda prompt, system=None: raw)
    monkeypatch.setattr(ask, "_run", lambda *a, **k: ran.append(a))
    with pytest.raises(ask.NotData):
        ask.generate_sql("how many donkeys are in the stable", "GT001")
    assert not ran


def test_a_model_that_says_not_data_gives_the_plain_no_answer_text(fresh_db, monkeypatch):
    monkeypatch.setattr(ask.llm, "complete", lambda prompt, system=None: "SELECT 'NOT_DATA' AS result")
    res = ask.ai_ask("GT001", "how many donkeys visited the outlets")
    assert "NOT_DATA" not in res["answer"] and res["answer"].startswith(ask.NO_ANSWER)


@pytest.mark.parametrize("question", ["tell me something funny", "what is the temperature outside", "good morning", "thanks", "who are you"])
def test_small_talk_gets_a_one_line_out_of_scope_reply(question):
    res = intents_more.no_data(question)
    assert res and res["answer"] == intents_more.OUT_OF_SCOPE and "\n" not in res["answer"]


@pytest.mark.parametrize("question", ["hello team how many visits today", "how are things", "what was last week's score", "how many visits today"])
def test_real_questions_are_not_small_talk(question):
    assert intents_more.no_data(question) is None


@pytest.mark.parametrize("question", ["how much will I sell next month", "predict next week's score", "what is the forecast for the team"])
def test_forecast_questions_get_an_honest_no_forecast_reply(question):
    res = intents_more.no_data(question)
    assert res and "no forecast" in res["answer"]


@pytest.mark.parametrize("question", ["what was the sales last week", "how many visits will be left tomorrow", "sales so far this month"])
def test_questions_about_known_figures_are_not_forecasts(question):
    res = intents_more.no_data(question)
    assert res is None or "no forecast" not in res["answer"]


# ------------------------------------------------------------------ revert + d: guide routing
@pytest.mark.parametrize("question,file", [
    ("how do I record that I finished a visit", "guide-my-day.md"),
    ("what do I do if the outlet is shut when I get there", "guide-my-day.md"),
    ("how can I chase up a person who reports to me", "guide-nudges-and-bell.md"),
    ("how do I remind someone who works for me", "guide-nudges-and-bell.md"),
    ("how do I raise an escalation", "guide-escalations.md"),
])
def test_how_do_i_questions_without_an_app_word_reach_the_right_guide(question, file):
    assert guide(question) == file, question


@pytest.mark.parametrize("question,file", [
    ("how is the score computed", "guide-dashboard.md"),
    ("how is the daily target worked out", "guide-dashboard.md"),
])
def test_how_is_it_calculated_goes_to_the_guide_not_to_a_number(question, file):
    assert guide(question) == file, question
    assert ask._known("GT001", question)["source"].startswith("rag:docs/policies/guide-")


@pytest.mark.parametrize("question", [
    "how long must a visit last",
    "what is a market day",
    "what happens if a plan is not approved by 07:30",
    "can a visit count as genuine from 300 m away",
    "how many visits today",
])
def test_rule_and_data_questions_are_still_answered_the_old_way(question):
    assert guide(question) is None, question


def test_a_guide_hit_beats_a_glossary_or_roles_hit_but_a_tie_with_a_real_rule_file_goes_to_the_rule_book():
    assert ask._guide_beats_rules("how can I chase up a person who reports to me") is True
    assert ask._guide_beats_rules("what happens if a plan is not approved by 07:30") is False


def test_every_guide_hint_points_at_a_real_guide_section():
    for file, sections in guide_questions.GUIDE_QUESTIONS.items():
        text = (POLICY_DIR / file).read_text(encoding="utf-8")
        headings = re.findall(r"(?m)^## (.+)$", text)
        for key, phrases in sections.items():
            assert any(key.lower() in h.lower() for h in headings), (file, key)
            assert phrases and all(isinstance(p, str) and p for p in phrases)


def test_the_hints_are_never_shown_to_the_user():
    res = rag.answer("how do I register my arrival at an outlet", only="guide-")
    assert "register my arrival" not in res["answer"]


def test_extra_stop_words_do_not_change_what_the_words_mean():
    assert rag._tokens("one of my reps") == rag._tokens("reps")


# ------------------------------------------------------------------ b: at target, sales by area
def _core_scores(codes):
    out = {}
    for code in codes:
        days = fetch("SELECT att_date, status FROM CORE.ATTENDANCE_LOG WHERE persona_code = ? AND att_date >= DATE '2026-12-01' "
                     "AND att_date < DATE '2026-12-10'", [code])
        met = total = 0
        for d in days:
            if d["status"] != "Present":
                continue
            planned = fetch_one("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = ? AND plan_date = ?", [code, d["att_date"]])["n"]
            genuine = fetch_one("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG WHERE persona_code = ? AND visit_date = ? AND is_genuine",
                                [code, d["att_date"]])["n"]
            if planned:
                total += 1
                met += genuine >= math.ceil(0.66 * planned)
        out[code] = met / total if total else None
    return out


def test_how_many_are_at_target_counts_the_whole_scoped_team(test_db):
    res = known("AS003", "how many people are at the score target")
    assert res["source"] == "intent:at_target_count"
    assert res["answer"].startswith("2 of 3 people under you are at or above the 66% score target")
    scores = _core_scores(["DS005", "DS006"])
    assert scores["DS005"] >= 0.66 > scores["DS006"]                         # the app agrees with the CORE tables


def test_how_many_people_at_target_is_not_the_team_size(test_db):
    assert known("RS001", "how many dsrs are on target")["source"] == "intent:at_target_count"
    assert known("RS001", "how many people report to me")["source"] == "intent:team_size"
    assert known("CH002", "how many people are below target")["source"] == "intent:below_target"


def test_sales_by_area_and_one_area_cannot_be_compared(test_db):
    two = known("CH001", "sales by area")["answer"]
    assert "AS002" in two and "AS001" in two and "2,126,337" in two
    one = known("RS001", "compare my areas on sales")["answer"]
    assert "only one area" in one and "nothing to compare" in one and "AS001" in one


def test_sales_by_region_keeps_its_old_grain(fresh_db):
    res = ask._known("GT001", "which region sold the least")
    assert {r["role"] for r in res["table"]} == {"CH"}


# ------------------------------------------------------------------ a: names, whole team, own row
def test_my_team_ranking_covers_everyone_in_scope_not_only_the_tse(test_db):
    res = known("AS003", "which of my team is furthest from target")
    assert res["source"] == "intent:worst"
    assert res["answer"].startswith("Lowest scores among everyone in your team: DS006 (Ganesh Nayak) 50.0%")
    assert res["answer"].index("DS006") < res["answer"].index("TS003")       # the DSR at 50% comes before the TSE at 67.9%
    assert _core_scores(["DS006"])["DS006"] == 0.5


def test_without_my_team_the_ranking_is_still_the_direct_reports(test_db):
    res = known("AS003", "who is the worst performer")
    assert "directly under you" in res["answer"] and "TS003" in res["answer"] and "DS006" not in res["answer"]


def test_a_which_dsr_question_gets_names_not_only_a_total(test_db):
    res = known("TS003", "which of my dsrs missed the most outlets this week")
    assert res["source"] == "intent:missed_outlets" and "By person: DS005 (Mahesh Rao) 11 of 78" in res["answer"]
    assert known("DS005", "how many outlets did I miss this week")["answer"].startswith("You missed 11 of 78")


def test_listing_outlets_missed_is_an_honest_no_data_reply(test_db):
    assert known("TS003", "which outlets did my team skip yesterday")["source"] == "no_data"
    assert known("DS005", "which outlets are left to visit today")["source"] == "intent:outlets_left"   # the old way


def test_the_names_guard_drops_a_total_but_keeps_nobody_and_named_answers():
    assert ask._names_guard("which dsr did well", {"answer": "5 of 78 outlets"}) is None
    kept = {"answer": "Every working DSR has checked in."}
    assert ask._names_guard("who hasnt checked in", kept) is kept
    named = {"answer": "DS005 (Mahesh Rao) 11 of 78"}
    assert ask._names_guard("which dsr missed most", named) is named
    total = {"answer": "5 of 78 outlets"}
    assert ask._names_guard("how many outlets were missed", total) is total          # not a who/which question


def test_a_dsr_has_nobody_below_so_a_who_answer_about_themselves_is_kept(test_db):
    res = ask._known("DS005", "who needs attention")
    assert res is not None and res["source"] == "intent:attention"


@pytest.mark.parametrize("viewer,question", [
    ("GT001", "who is on leave today"), ("GT001", "who hasnt checked in yet"), ("RS001", "who is my manager"),
    ("GT001", "who are the top 3 performers overall"), ("TS003", "who has the most invalid visits"),
    ("GT001", "which dsr has the most invalid visits this month"), ("AS003", "who needs attention"),
    ("CH001", "who is below target"), ("TS003", "which dsrs are behind pace"), ("GT001", "who started late the most days"),
])
def test_who_questions_that_were_answered_are_still_answered(test_db, viewer, question):
    assert ask._known(viewer, question) is not None, (viewer, question)


def test_the_viewers_own_row_is_in_the_open_task_list(fresh_db):
    from engine import tasks
    tasks.create_task("AS003", "TS003", "Check the beat sheet", "2026-12-10 17:00:00")
    tasks.create_task("TS003", "DS005", "Update the outlet list", "2026-12-10 17:00:00")
    tasks.create_task("TS003", "DS006", "Send the claim form", "2026-12-10 17:00:00")
    res = ask._known("TS003", "which dsr has the most pending tasks")
    codes = {r["persona_code"] for r in res["table"]}
    direct = {r["assigned_to"] for r in fetch("SELECT assigned_to FROM APP.TASKS WHERE status <> 'Done' AND assigned_to IN ('DS005','DS006','TS003')")}
    assert codes == direct == {"DS005", "DS006", "TS003"}
    assert "TS003 (1)" in res["answer"] and res["answer"].startswith("3 tasks are open")


def test_the_sql_prompt_says_my_team_means_everyone_in_scope():
    prompt = ask._sql_prompt("anything", "AS003")
    assert "'My team'" in prompt and "EVERYONE in V_SCOPE" in prompt
