"""A10b: suggestions relevant to what was typed, each one really answers; a named person; no eager rule-book passage;
templated top-rows sentence. The two question sets and their expected topics are fixed: they are not edited to pass."""
import pytest

from ai import ask, intents, llm, rag, suggest
from engine import kpi
from engine._util import fetch, fetch_one
from engine.errors import AIError

ROLE = {"GT001": "GT", "CH002": "CH", "TS003": "TSE", "DS006": "DSR"}

# ---------------------------------------------------------------- set 1: written by Claude (11 per asker)
OWN = [
    ("GT001", "which team sold the most", "sales"), ("GT001", "total revenue this month", "sales"),
    ("GT001", "who was missing from work", "absence"), ("GT001", "are there any unresolved complaints", "escalations"),
    ("GT001", "how many outlets were covered", "visits"), ("GT001", "which rep has the worst performance", "score"),
    ("GT001", "plans awaiting approval", "plans"), ("GT001", "any suspicious check-ins", "quality"),
    ("GT001", "how many people report to me", "people"), ("GT001", "what tasks are pending", "tasks"),
    ("GT001", "explain the geo-fence limit", "rules"),
    ("CH002", "sales achievement of my reps", "sales"), ("CH002", "who took leave", "absence"),
    ("CH002", "complaints raised to me", "escalations"), ("CH002", "how many visits have been made", "visits"),
    ("CH002", "who is underperforming", "score"), ("CH002", "plans that need my approval", "plans"),
    ("CH002", "fake gps visits", "quality"), ("CH002", "list my team members", "people"),
    ("CH002", "my open tasks", "tasks"), ("CH002", "what is the minimum duration of a visit", "rules"),
    ("CH002", "how many invoices were billed", "sales"),
    ("TS003", "sales of my reps this month", "sales"), ("TS003", "who is off today", "absence"),
    ("TS003", "any open escalations", "escalations"), ("TS003", "how many outlets did we visit today", "visits"),
    ("TS003", "who has the best score", "score"), ("TS003", "which plans need approval", "plans"),
    ("TS003", "mock gps visits", "quality"), ("TS003", "who works under me", "people"),
    ("TS003", "what should I do first", "tasks"), ("TS003", "what is a valid visit", "rules"),
    ("TS003", "who started late", "absence"),
    ("DS006", "how are my sales", "sales"), ("DS006", "was I marked absent", "absence"),
    ("DS006", "any escalations about me", "escalations"), ("DS006", "how many visits do I have left", "visits"),
    ("DS006", "what is my score", "score"), ("DS006", "is my plan approved", "plans"),
    ("DS006", "were my visits flagged", "quality"), ("DS006", "how am I doing", "score"),
    ("DS006", "what work is pending", "tasks"), ("DS006", "how long should I stay at a shop", "rules"),
    ("DS006", "what counts as a genuine visit", "rules")]

# ---------------------------------------------------------------- set 2: written by the user (not to be edited)
USER = [
    ("GT001", "which region sold the least", "sales"), ("GT001", "anyone bunking work", "absence"),
    ("GT001", "any complaints pending with seniors", "escalations"), ("GT001", "outlets covered so far", "visits"),
    ("GT001", "who is dragging the team down", "score"), ("GT001", "approvals stuck", "plans"),
    ("GT001", "dodgy check-ins", "quality"), ("GT001", "who reports to me", "people"), ("GT001", "pending to-dos", "tasks"),
    ("CH002", "revenue by rep", "sales"), ("CH002", "who skipped work this week", "absence"),
    ("CH002", "unresolved issues escalated", "escalations"), ("CH002", "how many calls made", "visits"),
    ("CH002", "weakest performer", "score"), ("CH002", "waiting for sign off", "plans"), ("CH002", "gps cheating", "quality"),
    ("TS003", "who is not showing up", "absence"), ("TS003", "sales numbers of my reps", "sales"),
    ("TS003", "my pending actions", "tasks"), ("TS003", "today's progress", "visits"),
    ("DS006", "how many shops left today", "visits"), ("DS006", "am I on track", "score"),
    ("DS006", "my pending work", "tasks"), ("DS006", "what is the minimum visit time", "rules"),
    ("DS006", "what counts as a real visit", "rules")]


def evaluate(questions):
    """[(viewer, question, expected, [topics of the 4 suggestions], matches)]."""
    rows = []
    for viewer, question, expected in questions:
        got = suggest.suggest_detailed(question, ROLE[viewer], viewer)
        topics = [g["topic"] for g in got]
        rows.append((viewer, question, expected, topics, sum(t == expected for t in topics), [g["text"] for g in got]))
    return rows


def summary_line(label, rows):
    total, ok = 4 * len(rows), sum(r[4] for r in rows)
    good = sum(r[4] >= 3 for r in rows)
    return (f"{label}: {len(rows)} questions, share of matching suggestions {ok}/{total} = {100 * ok / total:.1f}%, "
            f"questions with 3 of 4 or more {good}/{len(rows)} = {100 * good / len(rows):.1f}%")


def show(label, rows):
    print(f"\n=== {label}")
    for viewer, q, expected, topics, n, texts in rows:
        print(f"{viewer} | {q!r} | expected {expected} | {n}/4 | " + ", ".join(topics))
    print(summary_line(label, rows))
    for viewer, q, expected, topics, n, texts in rows:
        if n < 3:
            print(f"  BELOW 3 OF 4: {viewer} {q!r} expected {expected}: {texts}")


def test_the_two_sets_are_the_agreed_size():
    assert len(OWN) == 44 and len(USER) == 25 and {v for v, _, _ in OWN + USER} == set(ROLE)


def test_relevance_of_the_suggestions(test_db):
    own, user = evaluate(OWN), evaluate(USER)
    show("SET 1 (Claude, 44 questions)", own)
    show("SET 2 (user, 25 questions)", user)
    both = own + user
    print("\n" + summary_line("SET 1", own) + "\n" + summary_line("SET 2", user) + "\n" + summary_line("COMBINED", both))
    assert sum(r[4] for r in both) / (4 * len(both)) >= 0.80
    assert sum(r[4] >= 3 for r in both) / len(both) >= 0.90


# ---------------------------------------------------------------- every suggestion really answers
@pytest.fixture
def counted(monkeypatch):
    seen = []
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def down(prompt, system=None):
        seen.append(prompt)
        raise AIError("LLM is down in this test")
    monkeypatch.setattr(llm, "complete", down)
    return seen


def scope(viewer):
    return {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}


@pytest.mark.parametrize("viewer", list(ROLE))
def test_every_suggestion_the_ranking_can_return_really_answers(test_db, counted, viewer):
    role, checked = ROLE[viewer], 0
    for cand in suggest.candidates():
        if not suggest._allowed(cand, role):
            continue
        examples = suggest.examples(cand, viewer, role)
        assert examples or cand.name == "compare", cand.name                       # compare needs two people in scope
        for text in examples:
            checked += 1
            if cand.name.startswith("rule:"):
                res = rag.answer(text)
                assert res["confident"] and res["source"] and not res["llm_used"] and res["answer"], text      # fast path, no LLM
                assert counted == [], text
            elif cand.name == "area":
                res = intents.area_answer(text, viewer)
                assert res and "missing" not in res and res["table"] and res["source"] == "intent:area", text
                assert {r["persona_code"] for r in res["table"]} <= scope(viewer), text
            elif cand.name == "compare":
                kind, codes = intents.compare_match(text, viewer)
                assert kind == "found" and set(codes) <= scope(viewer), text
                assert intents.compare_answer(viewer, codes)["table"], text
            elif cand.name == "person":
                kind, code = intents.person_match(text, viewer)
                assert kind == "found" and code in scope(viewer), text
                res = intents.person_answer(viewer, code, text)
                assert res["answer"] and res["table"] and res["table"][0]["persona_code"] == code
            else:
                intent = intents.match(text)
                assert intent is not None and intent.name == cand.name, (text, intent and intent.name)
                res = intents.answer(intent, viewer, text)
                assert res["answer"].strip() and res["answer"] != intents.NO_TEAM and "Exception" not in res["answer"], text
                codes = {r[k] for r in res["table"] for k in ("persona_code", "subject_persona") if k in r}
                assert codes <= scope(viewer), text
    assert checked >= 30


def test_a_dsr_is_offered_no_team_question(test_db):
    team = {i.name for i in intents.INTENTS if i.needs_team}
    seen = {c.name for c in suggest.candidates() if suggest._allowed(c, "DSR")}
    assert not seen & team and {"my_score", "person", "absent"} <= seen
    for viewer, q, _ in OWN + USER:
        if viewer == "DS006":
            assert all(s["name"] not in team for s in suggest.suggest_detailed(q, "DSR", "DS006")), q


def test_suggestions_come_with_a_clean_error_and_with_the_no_answer_text(fresh_db, counted, monkeypatch):
    bad = "SELECT persona_code, no_such_column FROM V_DSR_DAY"
    monkeypatch.setattr(llm, "complete", lambda p, s=None: bad)
    question = "list the planned outlets by person please"
    with pytest.raises(AIError) as err:
        ask.ai_ask("GT001", question)
    assert err.value.suggestions == suggest.suggest(question, "GT", "GT001") and 1 <= len(err.value.suggestions) <= 4
    assert "Binder" not in err.value.message
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "NOT_DATA")
    res = ask.ai_ask("CH002", "any complaints pending with seniors and bosses please explain")
    assert res["suggestions"] == suggest.suggest("any complaints pending with seniors and bosses please explain", "CH", "CH002")


def test_nothing_scores_gives_the_role_list(test_db):
    assert suggest.suggest("zzz qqq", "GT", "GT001") == intents.suggestions("GT")
    assert suggest.suggest("zzz qqq", "DSR", "DS006") == intents.suggestions("DSR")


# ---------------------------------------------------------------- a named person
def pc(x):
    return None if x is None else round(100 * float(x), 1)


@pytest.mark.parametrize("viewer,question,code", [
    ("GT001", "why is DS008 low", "DS008"), ("GT001", "how is DS006 doing", "DS006"), ("GT001", "what about Ganesh", "DS006"),
    ("CH002", "how is Mahesh Rao doing", "DS005"), ("TS003", "how is DS005 doing", "DS005"), ("DS006", "how is DS006 doing", "DS006"),
    ("GT001", "tell me about CH002", "CH002")])
def test_a_named_person_is_answered_from_kpi_summary(test_db, counted, viewer, question, code):
    kind, found = intents.person_match(question, viewer)
    assert (kind, found) == ("found", code)
    res = intents.person_answer(viewer, code, question)
    s = kpi.kpi_summary(viewer, code)
    row = res["table"][0]
    assert row["score_pct"] == pc(s["score_pct"]) and row["completion_done_pct"] == pc(s["completion_done_pct"])
    assert row["invalid_visits"] == s["invalid_visits"] and (row["days_at_target"], row["completed_days"]) == (s.get("score_days_met"), s.get("score_days"))
    assert row["trend_points"] == (None if s["score_trend_pts"] is None else round(s["score_trend_pts"], 1))
    assert res["answer"].startswith(f"{code} (") and counted == []
    assert ("The data has no reasons" in res["answer"]) == question.startswith("why")


def test_person_numbers_for_ds008(test_db):
    row = intents.person_answer("GT001", "DS008", "why is DS008 low")["table"][0]
    days = kpi.attendance_days("GT001", "DS008")
    assert row["score_pct"] == 16.7 and (row["days_at_target"], row["completed_days"]) == (1, 6)
    assert row["absent_days"] == sum(d["status"] == "Absent" for d in days) == 1
    assert row["late_starts"] == sum(bool(d["late_start"]) for d in days)
    assert row["behind_pace"] == (kpi.today_progress("GT001", "DS008")["behind_pace"])
    held = next(r for r in kpi.escalation_counts("GT001") if r["persona_code"] == "DS008")["received_open"]
    assert row["open_escalations"] == held == 0                               # a DSR holds no escalations


def test_a_code_outside_the_team_and_an_unknown_name_give_the_same_message(fresh_db, counted):
    outside = ask.ai_ask("TS003", "why is DS008 low")                        # DS008 reports to TS004
    unknown = ask.ai_ask("GT001", "how is Zorro doing")
    wrong_code = ask.ai_ask("GT001", "how is DS999 doing")
    for res in (outside, unknown, wrong_code):
        assert res["answer"].startswith("I can't find that person in your team.") and res["source"] is None
        assert res["table"] == [] and 1 <= len(res["suggestions"]) <= 4
    assert outside["answer"] == unknown["answer"] == wrong_code["answer"]
    assert "DS008" not in outside["answer"] and counted == []                 # nothing said about who exists elsewhere


def test_ambiguous_name_asks_for_the_code(test_db):
    kind, codes = intents.person_match("what about Rao", "GT001")
    assert kind == "ambiguous" and len(codes) >= 2
    assert "Ask again with the code" in intents.person_ambiguous(codes, "GT001")["answer"]


@pytest.mark.parametrize("question", ["How many outlets did DS005 not visit on 3 Dec?", "compare CH001 and CH002",
                                      "how many visits did DS005 make this month", "who is dragging the team down",
                                      "which DSR is worst", "show me the sales"])
def test_the_person_intent_does_not_take_other_questions(test_db, question):
    assert intents.person_match(question, "GT001") is None


# ---------------------------------------------------------------- the rule book is not shown for a count / who / which / list
def test_how_many_outlets_gets_the_no_answer_text_and_the_outlet_note(fresh_db, counted):
    res = ask.ai_ask("GT001", "how many outlets do we have")
    assert res["answer"].startswith("1000 outlets in your scope") and res["source"] == "intent:outlet_counts" and counted == []   # A12: V_KPI_OUTLETS
    assert "re-plan" not in res["answer"].lower()


def test_the_allowed_views_hold_no_outlet_count():
    import re
    words = set(re.findall(r"\b\w*outlet\w*\b", ask.SCHEMA))
    assert words - {"outlets"} == {"billed_outlets", "target_billed_outlets", "planned_outlets",     # billed / planned per beat
                                   "active_outlets", "closed_outlets", "outlet_type", "outlet_class", "outlet"}    # A12: V_KPI_OUTLETS counts outlets


def test_a_who_which_question_needs_a_confident_passage_with_its_own_topic_words(fresh_db, monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "NOT_DATA")
    res = ask.ai_ask("GT001", "which beat has the most outlets")
    assert res["source"] is None and res["answer"].startswith(ask.NO_ANSWER)
    for question in ("who approves a plan", "who gets an escalation from a TSE", "how many outlets can be in a plan",
                     "which plans are waiting for approval"):
        out = ask.ai_ask("GT001", question)
        assert out["source"], question                                      # rule book or intent: still answered


@pytest.mark.parametrize("question", ["who approves a plan", "who gets an escalation from a TSE", "who gets the escalation when a DSR does not check in",
                                      "who approves the changed beat", "how many visits make a market day",
                                      "how many outlets can be in a plan"])
def test_real_rule_questions_that_start_with_who_or_how_many_still_get_the_rule_book(fresh_db, counted, question):
    res = ask.ai_ask("GT001", question)
    assert res["source"] and res["source"].startswith("rag:"), (question, res["answer"][:80])


# ---------------------------------------------------------------- the top-rows sentence
NAMES = ["Alpha", "Bravo", "Charlie", "Delta"]


def people(values):
    return [{"persona_code": f"DS00{i + 1}", "persona_name": NAMES[i], "score_pct": v} for i, v in enumerate(values)]


def test_ascending_rows_say_lowest_descending_say_highest_never_top():
    low = ask.answer_from_rows(people([16.7, 50.0, 85.7, 100.0]))
    assert low == "Lowest 3 by score pct: DS001 (Alpha) 16.7; DS002 (Bravo) 50.0; DS003 (Charlie) 85.7. 4 rows in all."
    high = ask.answer_from_rows(people([100.0, 85.7, 50.0]))
    assert high == "Highest 3 by score pct: DS001 (Alpha) 100.0; DS002 (Bravo) 85.7; DS003 (Charlie) 50.0."
    mixed = ask.answer_from_rows(people([50.0, 100.0, 16.7]))
    assert mixed.startswith("First 3 by score pct:")
    for text in (low, high, mixed):
        assert "Top" not in text


def test_one_person_row_and_other_tables_keep_their_shape():
    assert ask.answer_from_rows(people([16.7])) == "DS001 (Alpha): score pct 16.7."
    assert ask.answer_from_rows([{"beat_code": "BT026", "avg": 63}]) == "Result: beat code BT026, avg 63."
    assert ask.answer_from_rows([]) == "No data was found for that question."
    equal = ask.answer_from_rows(people([50.0, 50.0]))
    assert equal.startswith("First 2 by score pct:")                          # equal values: no order claim


def test_the_sentence_is_checked_by_the_number_guard(monkeypatch):
    from ai import guard
    rows = people([16.7, 50.0])
    monkeypatch.setattr(guard, "unknown_numbers", lambda text, data: [99])
    assert ask.answer_from_rows(rows).startswith("2 row(s) found")              # the guard objects: the plain template is used


def test_a_sql_answer_names_the_rows(fresh_db, monkeypatch):
    sql = ("SELECT x.persona_code, x.persona_name, ROUND(x.score_pct * 100, 1) AS score_pct FROM V_KPI_BY_REPORT x "
           "WHERE x.reports_to = 'GT001' ORDER BY x.score_pct")
    monkeypatch.setattr(llm, "complete", lambda p, s=None: sql)
    assert intents.match("give me clusters in ascending order please") is None and intents.person_match("give me clusters in ascending order please", "GT001") is None
    res = ask.ai_ask("GT001", "give me clusters in ascending order please")
    assert res["answer"] == "Lowest 2 by score pct: CH002 (Priya Nair) 63.1; CH001 (Suresh Iyer) 100."
