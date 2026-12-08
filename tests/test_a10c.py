"""A10c: leave/absence ranking, no future leave data, area questions (V_KPI_AREA), sales answered from sales numbers,
compare and person counts, suggestions that follow the nearest topic, and a third blind question set.

SET 3 (the blind set) and its expected topics were written and fixed BEFORE the scoring was changed for A10c; the
baseline measured on the unchanged ranking is printed in NOTES.md. The questions and topics are not edited to pass.
"""
import pytest

from tests.test_a10b import ROLE, evaluate, show, summary_line

# ---------------------------------------------------------------- set 3: 40 blind questions, 10 per asker
SET3 = [
    ("GT001", "who is covering BTM Layout", "area"), ("GT001", "which beats fall under Koramangala", "area"),
    ("GT001", "who has taken the most leaves", "absence"), ("GT001", "name the person with maximum absences", "absence"),
    ("GT001", "which dsr brought in the highest sales", "sales"), ("GT001", "total invoiced value by dsr", "sales"),
    ("GT001", "who is our best performer", "score"), ("GT001", "which complaints are still open with managers", "escalations"),
    ("GT001", "which beat plans are yet to be approved", "plans"), ("GT001", "headcount under me", "people"),
    ("CH002", "who handles Jayanagar", "area"), ("CH002", "who took the fewest leaves", "absence"),
    ("CH002", "who was on holiday yesterday", "absence"), ("CH002", "top seller this month", "sales"),
    ("CH002", "which rep earned the most revenue", "sales"), ("CH002", "how many outlets are still pending today", "visits"),
    ("CH002", "invalid visits by rep", "quality"), ("CH002", "what is due today", "tasks"),
    ("CH002", "who all are in my team", "people"), ("CH002", "which rep is the weakest", "score"),
    ("TS003", "which area does DS005 cover", "area"), ("TS003", "who is working in Marathahalli", "area"),
    ("TS003", "who is on leave tomorrow", "absence"), ("TS003", "who was absent the most this month", "absence"),
    ("TS003", "sales by dsr in rupees", "sales"), ("TS003", "who is performing better", "score"),
    ("TS003", "who has not visited any shop yet today", "visits"), ("TS003", "escalations pending with me", "escalations"),
    ("TS003", "any bad gps check-ins", "quality"), ("TS003", "tasks I need to finish", "tasks"),
    ("DS006", "which area do I cover today", "area"), ("DS006", "how many leaves have I taken", "absence"),
    ("DS006", "was I late this month", "absence"), ("DS006", "how much have I sold this month", "sales"),
    ("DS006", "what is my sales target", "sales"), ("DS006", "how am I performing against the target", "score"),
    ("DS006", "how many outlets do I still have to visit", "visits"),
    ("DS006", "how close must I be to the outlet to check in", "rules"),
    ("DS006", "how many minutes should a visit take", "rules"), ("DS006", "has my plan for tomorrow been approved", "plans")]


def test_set3_is_forty_questions_ten_per_asker():
    assert len(SET3) == 40 and all(sum(v == viewer for v, _, _ in SET3) == 10 for viewer in ROLE)


def test_relevance_on_the_blind_set(test_db, capsys):
    rows = evaluate(SET3)
    with capsys.disabled():
        show("SET 3 (blind, 40 questions)", rows)
        print(summary_line("SET 3", rows))
    hits = sum(r[4] for r in rows)
    assert hits / (4 * len(rows)) >= 0.80, "set 3 share of matching suggestions is below 80%"
    assert sum(r[4] >= 3 for r in rows) / len(rows) >= 0.90


# ================================================================ behaviour tests (A10c)
from ai import ask, guard, intents, llm, rag, suggest      # noqa: E402
from engine import kpi                                     # noqa: E402
from engine._util import fetch, fetch_one                  # noqa: E402
from engine.errors import AIError                          # noqa: E402


@pytest.fixture
def no_llm(monkeypatch):
    """Every LLM call fails and is counted: these questions must be answered without the model."""
    seen = []
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def down(prompt, system=None):
        seen.append(prompt)
        raise AIError("LLM is down in this test")
    monkeypatch.setattr(llm, "complete", down)
    return seen


def scope(viewer):
    return {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}


# ---------------------------------------------------------------- no future leave data
@pytest.mark.parametrize("question", ["who is on leave tomorrow", "which dsr is on leave tomorow", "who will be absent next week",
                                      "who is on leave on 15 Dec", "is DS006 on leave tomorrow", "anyone off next monday",
                                      "who is on holiday on 2026-12-20"])
def test_future_leave_says_plainly_there_is_no_future_data(fresh_db, no_llm, question):
    res = ask.ai_ask("GT001", question)
    assert res["source"] == "intent:future_leave" and "no future leave data" in res["answer"] and "10 Dec 2026" in res["answer"]
    assert "On leave today" not in res["answer"] and res["table"] == [] and no_llm == []
    assert 1 <= len(res["suggestions"]) <= 4


@pytest.mark.parametrize("question", ["who is on leave today", "who was on leave on 5 Dec", "Can I take leave tomorrow?",
                                      "who took the most leaves", "who is on leave"])
def test_past_and_rule_questions_are_not_future_leave(test_db, question):
    assert not intents.future_leave(question)


# ---------------------------------------------------------------- most / least leave and absence
def test_most_leaves_lists_ties_and_the_whole_window(fresh_db, no_llm):
    res = ask.ai_ask("GT001", "who took the most leaves")
    month, whole = kpi.attendance_counts("GT001"), kpi.attendance_counts("GT001", whole_window=True)
    top_m = max(r["leave_days"] for r in month)
    tied = sorted(r["persona_code"] for r in month if r["leave_days"] == top_m)
    top_w = max(r["leave_days"] for r in whole)
    assert res["source"] == "intent:leave_ranking" and no_llm == []
    assert all(c in res["answer"] for c in tied) and f"with {top_m} each" in res["answer"]
    assert f"since 1 Sep (up to 10 Dec): " in res["answer"] and f"with {top_w}" in res["answer"] and "DS006" in res["answer"]
    assert {r["persona_code"]: r["leave_days_this_month"] for r in res["table"]} == {r["persona_code"]: r["leave_days"] for r in month}
    assert {r["persona_code"]: r["leave_days_since_start"] for r in res["table"]} == {r["persona_code"]: r["leave_days"] for r in whole}


@pytest.mark.parametrize("question", ["Can u give me the person who took the most leaves?", "who has taken the highest number of leaves this month",
                                      "who took maximum leaves", "which dsr is the biggest absentee", "who is bunking the most"])
def test_leave_wording_variants_go_to_the_ranking_not_to_best(test_db, question):
    assert intents.match(question).name == "leave_ranking"


def test_absent_the_most_and_fewest(fresh_db, no_llm):
    res = ask.ai_ask("GT001", "who was absent the most this month")
    assert res["source"] == "intent:leave_ranking" and "DS006 (Ganesh Nayak) with 3" in res["answer"] and "absent days" in res["answer"]
    low = ask.ai_ask("GT001", "who took the fewest leaves")
    assert low["answer"].startswith("Fewest leave days this month") and "with 0 each" in low["answer"]
    only = ask.ai_ask("DS006", "who took the most leaves")                    # a DSR: only themselves
    assert only["source"] == "intent:leave_ranking" and only["answer"].startswith("DS006 (Ganesh Nayak): 0 leave days this month")


def test_the_ranking_is_not_taken_by_other_questions(test_db):
    for q in ["who skipped the most visits", "who has the most invalid visits", "who is the best", "who started late",
              "who is on leave", "who sold the most"]:
        match = intents.match(q)
        assert match is None or match.name != "leave_ranking", q


# ---------------------------------------------------------------- sales from sales numbers
def test_which_dsr_sold_the_most_answers_with_invoiced_value_not_a_score(fresh_db, no_llm):
    rows = fetch("SELECT m.persona_code, m.invoiced_value FROM APP.V_SALES_MTD m JOIN APP.V_SCOPE s ON s.persona_code = m.persona_code "
                 "WHERE s.viewer_code = 'GT001' AND m.month_start = DATE '2026-12-01' ORDER BY m.invoiced_value DESC")
    for question in ["which DSR sold the most", "show me the top seller this month", "which rep earned the most revenue"]:
        res = ask.ai_ask("GT001", question)
        assert res["source"] == "intent:sales" and no_llm == [], question
        assert f"{round(rows[0]['invoiced_value']):,}" in res["answer"] and rows[0]["persona_code"] in res["answer"], question
        assert res["answer"].startswith("Highest invoiced value") and "%" not in res["answer"], question


def test_sales_of_regions_and_a_dsr_own_sales(fresh_db, no_llm):
    res = ask.ai_ask("GT001", "which region sold the least")
    assert res["answer"].startswith("Lowest invoiced value") and {r["role"] for r in res["table"]} == {"CH"}
    own = ask.ai_ask("DS006", "how much have I sold this month")
    row = fetch_one("SELECT invoiced_value, target_value FROM APP.V_SALES_MTD WHERE persona_code = 'DS006' AND month_start = DATE '2026-12-01'")
    assert own["source"] == "intent:person_fact" and f"{round(row['invoiced_value']):,}" in own["answer"] and f"{round(row['target_value']):,}" in own["answer"]
    tgt = ask.ai_ask("DS006", "what is my sales target")
    assert tgt["source"] == "intent:sales" and f"{round(row['target_value']):,}" in tgt["answer"]


# ---------------------------------------------------------------- compare
def test_compare_two_people_side_by_side(fresh_db, no_llm):
    res = ask.ai_ask("GT001", "compare DS005 and DS006")
    s5, s6 = kpi.kpi_summary("GT001", "DS005"), kpi.kpi_summary("GT001", "DS006")
    assert res["source"] == "intent:compare" and no_llm == []
    by = {r["measure"]: r for r in res["table"]}
    assert by["score %"]["DS005"] == round(100 * s5["score_pct"], 1) and by["score %"]["DS006"] == round(100 * s6["score_pct"], 1)
    assert by["invoiced value"]["DS005"] > by["invoiced value"]["DS006"] and "(DS005 higher)" in res["answer"]
    assert by["absent days this month"]["DS006"] == 3 and "absent days this month 0 vs 3" in res["answer"]
    assert ask.ai_ask("GT001", "Mahesh vs Ganesh")["source"] == "intent:compare"


def test_compare_outside_the_team_and_with_one_person(fresh_db, no_llm):
    res = ask.ai_ask("TS003", "compare DS001 and DS005")
    assert res["answer"].startswith(intents.NO_PERSON) and res["source"] is None and res["suggestions"]
    assert intents.compare_match("compare DS005", "GT001") is None and intents.compare_match("who is better than DS005", "GT001") is None


# ---------------------------------------------------------------- one person, one fact
def test_a_count_of_leaves_for_one_person(fresh_db, no_llm):
    res = ask.ai_ask("GT001", "how many leaves has Ganesh taken")
    assert res["source"] == "intent:person_fact" and "DS006 (Ganesh Nayak) took 0 leave days this month" in res["answer"]
    assert "5 in all since 1 Sep" in res["answer"] and res["table"][0]["leave_days_since_start"] == 5
    me = ask.ai_ask("DS006", "how many leaves have I taken")
    assert me["answer"].startswith("You took 0 leave days this month") and "5 in all" in me["answer"]
    late = ask.ai_ask("DS006", "was I late this month")
    assert late["source"] == "intent:person_fact" and late["answer"].startswith("You started late ")
    gone = ask.ai_ask("GT001", "how many times was DS006 absent")
    assert "DS006 (Ganesh Nayak) was absent 3 days this month" in gone["answer"]
    assert ask.ai_ask("TS003", "how many leaves has DS001 taken")["answer"].startswith(intents.NO_PERSON)


# ---------------------------------------------------------------- areas and beats
def test_the_area_view_is_the_beat_master_scoped_by_v_scope(test_db):
    for viewer in ("GT001", "TS003", "DS006"):
        got = {(r["beat_code"], r["persona_code"], r["tse_code"], r["weekday_iso"]) for r in kpi.area_rows(viewer)}
        exp = {(r["beat_code"], r["dsr_code"], r["tse_code"], r["weekday_iso"]) for r in fetch(
            "SELECT beat_code, dsr_code, tse_code, weekday_iso FROM CORE.BEAT_MASTER WHERE dsr_code IN "
            "(SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?)", [viewer])}
        assert got == exp and got
    assert len(kpi.area_rows("GT001")) == 40 and {r["persona_code"] for r in kpi.area_rows("DS006")} == {"DS006"}
    cols = set(fetch_one("SELECT * FROM APP.V_KPI_AREA LIMIT 1"))
    assert {"persona_code", "beat_code", "beat_name", "locality", "area", "weekday_iso", "weekday_name", "tse_code", "planned_outlets"} <= cols
    assert "V_KPI_AREA" in ask.VIEWS and "V_KPI_AREA(" in ask.SCHEMA


def test_who_is_covering_btm_layout(fresh_db, no_llm):
    beat = fetch_one("SELECT beat_code, beat_name, dsr_code, tse_code, weekday_iso FROM CORE.BEAT_MASTER WHERE locality LIKE 'BTM%'")
    res = ask.ai_ask("GT001", "Who is covering BTM Layout")
    assert res["source"] == "intent:area" and no_llm == [] and len(res["table"]) == 1
    assert res["table"][0]["beat_code"] == beat["beat_code"] and res["table"][0]["persona_code"] == beat["dsr_code"]
    assert beat["beat_name"] in res["answer"] and beat["dsr_code"] in res["answer"] and beat["tse_code"] in res["answer"]
    assert ask.ai_ask("TS003", "Who is covering BTM Layout")["table"][0]["beat_code"] == beat["beat_code"]


@pytest.mark.parametrize("viewer", ["TS001", "DS006", "TS004"])
def test_an_area_outside_the_team_and_an_unknown_area_get_the_same_message(fresh_db, no_llm, viewer):
    for question in ["Who is covering BTM Layout", "who covers Atlantis", "whos working in Koramangla Layout"]:
        if viewer == "DS006" and "Koramangla" in question:
            continue                                                  # DS006 does cover Koramangala (a typo still finds it)
        res = ask.ai_ask(viewer, question)
        assert res["answer"].startswith("I can't find that area in your team.") and res["source"] is None, (viewer, question)
        assert 1 <= len(res["suggestions"]) <= 4 and no_llm == []


def test_a_person_beats_and_weekdays(fresh_db, no_llm):
    res = ask.ai_ask("TS003", "which area does DS005 cover")
    assert res["source"] == "intent:area" and len(res["table"]) == 5 and {r["persona_code"] for r in res["table"]} == {"DS005"}
    assert ask.ai_ask("TS001", "which area does DS005 cover")["answer"].startswith(intents.NO_PERSON)
    own = ask.ai_ask("DS006", "which area do I cover today")                    # demo day is a Thursday
    assert len(own["table"]) == 1 and own["table"][0]["weekday"] == "Thursday" and own["table"][0]["persona_code"] == "DS006"
    nxt = ask.ai_ask("DS006", "which beat am I on tomorrow")
    assert nxt["table"][0]["weekday"] == "Friday"
    tue = ask.ai_ask("GT001", "which beats are on tuesday")
    assert {r["weekday"] for r in tue["table"]} == {"Tuesday"} and len(tue["table"]) == 8
    assert len(ask.ai_ask("GT001", "list all beats in my team")["table"]) == 40


@pytest.mark.parametrize("question", ["how many are working today", "who is working in today", "how many outlets are covered", "what is a beat plan",
                                      "which beat plans are waiting for approval", "outlets covered so far", "how many visits did DS005 make"])
def test_the_area_path_does_not_take_other_questions(test_db, question):
    assert intents.area_answer(question, "GT001") is None


# ---------------------------------------------------------------- thin SQL answers, the cache, suggestions
def test_a_count_answer_is_labelled_count():
    assert ask.answer_from_rows([{"count_star()": 1}]) == "Result: count 1."


def test_a_vetted_answer_beats_an_older_cached_sql_answer(fresh_db, no_llm):
    question = "compare DS005 and DS006"
    ask._log("GT001", question, {"answer": "First 2 by achievement pct: DS005 38", "sql": None, "table": [], "source": "sql"}, "OK")
    assert ask.ai_ask("GT001", question)["source"] == "intent:compare"


def test_no_answer_suggestions_follow_the_nearest_topic_not_the_role_list(test_db):
    got = suggest.suggest_detailed("Can u give me the person who took the most leaves?", "TSE", "TS003")
    assert [g["topic"] for g in got].count("absence") >= 3 and got[0]["name"] == "leave_ranking"
    assert suggest.weighted("person who took leaves")["@people"] == pytest.approx(0.3)
    for question, topic in [("sales by beat", "sales"), ("wich outlets did DS008 skip yesterday", "visits"), ("who tooks the most leavs", "absence"),
                            ("who has not clocked in yet", None)]:
        topics = [g["topic"] for g in suggest.suggest_detailed(question, "TSE", "TS003")]
        assert topic is None or topics.count(topic) >= 3, (question, topics)
    assert suggest.suggest("tell me a joke", "TSE", "TS003") == intents.suggestions("TSE")


def test_the_new_suggestions_all_answer_for_each_asker(test_db, no_llm):
    for viewer in ROLE:
        role = ROLE[viewer]
        for cand in suggest.candidates():
            if cand.name in ("area", "compare", "leave_ranking") and suggest._allowed(cand, role):
                for text in suggest.examples(cand, viewer, role):
                    if cand.name == "area":
                        res = intents.area_answer(text, viewer)
                        assert res and res["table"] and {r["persona_code"] for r in res["table"]} <= scope(viewer), (viewer, text)
                    elif cand.name == "compare":
                        assert intents.compare_match(text, viewer)[0] == "found", (viewer, text)
                    else:
                        res = intents.answer(intents.match(text), viewer, text)
                        assert res["source"] == "intent:leave_ranking" and res["answer"], (viewer, text)
    assert no_llm == []


def test_sql_on_the_area_view_is_scoped_like_every_other_view(test_db):
    sql = "SELECT beat_name, persona_name FROM V_KPI_AREA WHERE locality LIKE 'BTM%'"
    for viewer, n in (("GT001", 1), ("TS003", 1), ("TS001", 0), ("DS006", 0)):
        scoped, params = ask.scope_sql(ask.validate_sql(sql), viewer)
        assert len(ask._run(scoped, params)) == n, viewer
