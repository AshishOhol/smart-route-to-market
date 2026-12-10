"""A17: fixes from the 41-question run, written as general rules and tested with other phrasings too.

1 empty results say so; 2 definition questions go to the glossary / guide, never a data intent; 3 a DSR's "my visits" are
their own rows; 4 off-topic subjects are refused with no model call; 5 guide content and retrieval (no model call);
6 the question path has its own time slices (Ollama 45 s, then Gemini 20 s) and an honest reply when both fail.
No real model calls: llm.complete or requests.post is replaced in every test.
"""
import re
from pathlib import Path

import pytest
import requests

from ai import ask, guide_questions, intents, intents_more, llm, polish, rag
from engine import clock
from engine._util import fetch, fetch_one

POLICY_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"


@pytest.fixture
def no_llm(monkeypatch):
    """Keywords backend; any model call fails the test."""
    calls = []

    def boom(prompt, system=None):
        calls.append(prompt)
        raise AssertionError("no model call expected")
    monkeypatch.setattr(llm, "complete", boom)
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    return calls


def sql_model(monkeypatch, sql):
    """The SQL writer returns this query; the rule book never needs the model."""
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: sql)
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


# ------------------------------------------------------------------ 1: empty results say so
@pytest.mark.parametrize("rows", [[], [{"invalid": None}], [{"total": None, "avg": None}], [{"a": None}, {"a": None}]])
def test_no_rows_or_only_nulls_say_no_data_never_result_dot(rows):
    text = ask.answer_from_rows(rows)
    assert text == ask.NO_ROWS and "Result: ." not in text


def test_a_count_of_zero_is_stated():
    assert ask.answer_from_rows([{"unanswered": 0}]) == "Result: unanswered 0."


@pytest.mark.parametrize("sql", [
    "SELECT SUM(invalid) AS invalid_visits FROM V_VISIT_QUALITY WHERE visit_date > DATE '2030-01-01'",      # one all-NULL row
    "SELECT persona_code, invalid FROM V_VISIT_QUALITY WHERE visit_date > DATE '2030-01-01'",               # no rows
])
def test_model_sql_with_nothing_found_says_so_with_its_source(fresh_db, monkeypatch, sql):
    sql_model(monkeypatch, sql)
    res = ask.ai_ask("AS003", "list the planned outlets by person please")
    assert res["answer"] == ask.NO_ROWS and res["source"] == "sql"
    assert res["sources"] and res["sources"][0]["tier"] == "model" and res["sources"][0]["view"] == "V_VISIT_QUALITY"


def test_model_sql_count_of_zero_gives_zero(fresh_db, monkeypatch):
    sql_model(monkeypatch, "SELECT COUNT(*) AS invalid_visits FROM V_VISIT_QUALITY WHERE visit_date > DATE '2030-01-01'")
    res = ask.ai_ask("AS003", "list the planned outlets by person please")
    assert res["answer"] == "Result: invalid visits 0." and res["sources"][0]["tier"] == "model"


@pytest.mark.parametrize("question", ["how many nudges has my team not answered", "which nudges were never acknowledged",
                                      "how many unread nudges are there", "who has not replied to my nudges"])
def test_unanswered_nudge_counts_get_an_honest_reply_with_no_model_call(fresh_db, no_llm, question):
    res = ask.ai_ask("AS003", question)
    assert res["answer"] == intents_more.NO_NUDGE_DATA and res["sources"] == [] and not no_llm


@pytest.mark.parametrize("question", ["what happens when a nudge is not read", "how do I send a nudge", "what is a nudge"])
def test_nudge_rule_and_how_to_questions_are_not_the_no_data_reply(question):
    assert intents_more.no_data(question) is None


# ------------------------------------------------------------------ 2: definition questions
LATE = ["what is the cut-off for a late start", "what time counts as a late start", "what is the threshold for a late start",
        "what does late start mean"]
INVALID = ["what counts as an invalid visit", "what qualifies as an invalid visit", "what is the definition of an invalid visit",
           "what is counted as invalid"]


@pytest.mark.parametrize("question", LATE + INVALID)
def test_definition_questions_never_reach_a_data_intent(question):
    assert intents.match(question) is None


@pytest.mark.parametrize("question", LATE)
def test_late_start_definition_comes_from_the_glossary_with_the_config_key(fresh_db, no_llm, question):
    res = ask.ai_ask("RS001", question)
    assert res["source"] == "rag:docs/policies/glossary.md", (question, res["source"])
    assert "10:30" in res["answer"] and "LATE_START_AFTER" in res["answer"]
    assert res["sources"][0]["tier"] == "guide" and res["highlights"] == []


def test_the_glossary_cut_off_is_the_config_value(test_db):
    cfg = fetch_one("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'LATE_START_AFTER'")["value"]
    assert cfg in (POLICY_DIR / "glossary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("question", INVALID)
def test_invalid_visit_definition_lists_the_four_conditions(fresh_db, no_llm, question):
    res = ask.ai_ask("RS001", question)
    assert res["source"].startswith("rag:") and res["sources"][0]["tier"] == "guide", (question, res["source"])
    text = res["answer"].lower()
    assert "100 m" in text and "3 minutes" in text and "mock gps" in text and "outcome" in text


@pytest.mark.parametrize("question,intent", [("who started late", "late"), ("how many invalid visits this month", "invalid_visits"),
                                             ("show me late starts", "late"), ("who has mock gps visits", "invalid_by_reason")])
def test_data_questions_still_reach_their_intents(question, intent):
    assert intents.match(question).name == intent


# ------------------------------------------------------------------ 3: a DSR's own rows
def test_the_sql_prompt_tells_the_model_a_dsr_means_their_own_rows():
    text = ask._sql_prompt("which of my visits were not genuine", "DS008")
    assert "persona_code = 'DS008'" in text and "never rows WHERE reports_to = 'DS008'" in text
    assert "persona_code = 'GT001'" not in ask._sql_prompt("which of my visits were not genuine", "GT001")


def _own_invalid(code: str) -> int:
    start = clock.today()[:8] + "01"
    return fetch_one("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG WHERE persona_code = ? AND is_genuine = FALSE "
                     "AND visit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)", [code, start, clock.today()])["n"]


@pytest.mark.parametrize("question", ["which of my visits were not genuine", "which visits of mine weren't genuine",
                                      "show my non-genuine visits", "how many of my visits were never genuine"])
def test_not_genuine_is_invalid_and_a_dsr_gets_their_own_count(fresh_db, no_llm, question):
    res = ask.ai_ask("DS008", question)
    assert res["source"] == "intent:invalid_by_reason", (question, res["source"])
    assert f"Invalid visits this month: {_own_invalid('DS008')} of" in res["answer"]
    assert {r["persona_code"] for r in res["table"]} <= {"DS008"}


# ------------------------------------------------------------------ 4: off-topic subjects
@pytest.mark.parametrize("question", ["tell me about cricket", "who won the football world cup", "recommend a good movie",
                                      "what do you think about the elections", "should I buy bitcoin", "how is the stock market today",
                                      "give me a biryani recipe", "what is the capital of France", "who invented the telephone",
                                      "latest celebrity news"])
def test_off_topic_is_refused_at_once_with_no_model_call(fresh_db, no_llm, question):
    res = ask.ai_ask("TS003", question)
    assert res["answer"] == intents_more.OUT_OF_SCOPE and res["sources"] == [] and not no_llm


@pytest.mark.parametrize("question", ["how many visits today", "what is my team's score", "which visits were not genuine",
                                      "how many no order visits were stock sufficient", "what is the invalid share of my team",
                                      "who has the most invalid visits", "how is my team doing", "show the ranking",
                                      "how do I check in at an outlet", "which beats does DS005 cover", "who missed the target this week",
                                      "what is a market day", "how many outlets were closed"])
def test_normal_app_questions_are_not_refused(question):
    res = intents_more.no_data(question)
    assert res is None or res["answer"] != intents_more.OUT_OF_SCOPE, question


# ------------------------------------------------------------------ 5: guide content and retrieval, no model call
GUIDE_CASES = [
    ("DS005", "how do I start my day", "guide-my-day.md", "How to work through the day"),
    ("DS005", "how can I begin my day", "guide-my-day.md", "How to work through the day"),
    ("DS005", "how should I start the working day", "guide-my-day.md", "How to work through the day"),
    ("DS002", "how do I change a beat after approval", "guide-beat-plan-and-approval.md", "Who can change a plan"),
    ("DS002", "can I edit my plan once it is approved", "guide-beat-plan-and-approval.md", "Who can change a plan"),
    ("DS002", "how do I modify my route", "guide-beat-plan-and-approval.md", "Who can change a plan"),
    ("TS003", "how do I approve a beat plan", "guide-beat-plan-and-approval.md", "How to approve on the Plans page"),
    ("TS003", "where do I approve my DSR's plan", "guide-beat-plan-and-approval.md", "How to approve on the Plans page"),
    ("TS003", "how do I reject a plan", "guide-beat-plan-and-approval.md", "How to approve on the Plans page"),
    ("DS005", "what if I forget to check out", "guide-check-in.md", "If you forget to check out"),
    ("DS005", "what happens if I never press check out", "guide-check-in.md", "If you forget to check out"),
    ("DS005", "why is something red on my checklist", "guide-checklist.md", "Colours of the checklist"),
    ("DS005", "what do the colours on my checklist mean", "guide-checklist.md", "Colours of the checklist"),
    ("AS003", "what do the colours on the Team page mean", "guide-team.md", "Colours on the Team page"),
    ("AS003", "why are there no colours on the Team page", "guide-team.md", "Colours on the Team page"),
    ("AS003", "what happens when an escalation is resolved", "guide-escalations.md", "When an escalation is resolved"),
    ("AS003", "what happens when an escalation gets cleared", "guide-escalations.md", "When an escalation is resolved"),
]


@pytest.mark.parametrize("viewer,question,file,heading", GUIDE_CASES)
def test_guide_questions_reach_the_right_section_without_a_model_call(fresh_db, no_llm, viewer, question, file, heading):
    res = ask.ai_ask(viewer, question)
    assert res["source"] == f"rag:docs/policies/{file}", (question, res["source"])
    assert heading in res["answer"].splitlines()[0], (question, res["answer"][:120])
    assert res["sources"][0]["tier"] == "guide" and not no_llm


def test_the_guide_path_never_combines_two_sections_with_the_model(monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    monkeypatch.setattr(llm, "complete", lambda p, s=None: (_ for _ in ()).throw(AssertionError("no model call")))
    res = rag.answer("how do I approve or reject a plan", only="guide-", combine=False)
    assert res["source"] and res["llm_used"] is False


def test_new_guide_sections_state_what_the_code_does():
    text = {n: (POLICY_DIR / n).read_text(encoding="utf-8") for n in
            ("guide-check-in.md", "guide-checklist.md", "guide-team.md", "guide-escalations.md", "guide-beat-plan-and-approval.md")}
    assert "Check out of your open visit first" in text["guide-check-in.md"] and "outcome not recorded" in text["guide-check-in.md"]
    page = (POLICY_DIR.parent.parent / "pages" / "1_My_Day.py").read_text(encoding="utf-8")
    for status, colour in (("Flagged", "red"), ("Missed", "red"), ("Done", "green"), ("Open", "blue"), ("Awaiting approval", "orange")):
        assert f'"{status}": "{colour}"' in page and f"{colour} {status}" in text["guide-checklist.md"].replace(" or Missed", ", red Missed")
    team_page = (POLICY_DIR.parent.parent / "pages" / "4_Team.py").read_text(encoding="utf-8")
    assert "badge" not in team_page and "color" not in team_page and "no colours" in text["guide-team.md"]
    assert "Resolved" in text["guide-escalations.md"] and "Pending" in text["guide-beat-plan-and-approval.md"]
    assert "A DSR cannot change" in text["guide-beat-plan-and-approval.md"]


def test_every_hint_key_names_a_heading_of_its_file():
    for name, sections in guide_questions.GUIDE_QUESTIONS.items():
        headings = re.findall(r"(?m)^## (.+)$", (POLICY_DIR / name).read_text(encoding="utf-8"))
        for key in sections:
            assert any(key.lower() in h.lower() for h in headings), (name, key)


# ------------------------------------------------------------------ 6: question-path time slices
SECTIONS = {"ollama": {"host": "http://localhost:11434", "model": "qwen2.5:7b"},
            "gemini": {"api_key": "test-key", "model": "gemini-3.5-flash-lite"}}
SQL = "SELECT persona_code, SUM(planned) AS planned FROM V_DSR_DAY GROUP BY persona_code ORDER BY persona_code"


class Resp:
    def __init__(self, data):
        self.data, self.status_code, self.ok, self.headers, self.text = data, 200, True, {}, ""

    def json(self):
        return self.data


class Net:
    """requests.post stand-in with simulated delays: a delay above the timeout raises Timeout. Records (provider, timeout)."""

    def __init__(self, ollama_delay, gemini_delay, text=SQL):
        self.delay, self.text, self.calls = {"ollama": ollama_delay, "gemini": gemini_delay}, text, []

    def post(self, url, headers=None, json=None, timeout=None):
        provider = "ollama" if "11434" in url else "gemini"
        self.calls.append((provider, timeout))
        if self.delay[provider] > timeout:
            raise requests.Timeout()
        if provider == "ollama":
            return Resp({"message": {"content": self.text}})
        return Resp({"candidates": [{"content": {"parts": [{"text": self.text}]}}]})


@pytest.fixture
def net(monkeypatch):
    monkeypatch.setattr(llm, "_section", lambda name: dict(SECTIONS.get(name, {})))
    monkeypatch.setattr(llm, "_mode", lambda: "gemini")          # even with Gemini configured first, questions start on Ollama
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def use(ollama_delay, gemini_delay):
        n = Net(ollama_delay, gemini_delay)
        monkeypatch.setattr(llm.requests, "post", n.post)
        return n
    return use


def test_the_slices_are_one_constant():
    assert llm.QUESTION_ORDER == ["ollama", "gemini"] and llm.QUESTION_SLICES == {"ollama": 45, "gemini": 20}


def test_a_question_asks_ollama_first_with_45_s(fresh_db, net):
    n = net(ollama_delay=30, gemini_delay=1)
    res = ask.ai_ask("AS003", "list the planned outlets by person please")
    assert res["source"] == "sql" and n.calls == [("ollama", 45)]


def test_a_slow_ollama_is_cut_at_45_s_then_gemini_has_20_s(fresh_db, net):
    n = net(ollama_delay=200, gemini_delay=5)
    res = ask.ai_ask("AS003", "list the planned outlets by person please")
    assert res["source"] == "sql" and n.calls == [("ollama", 45), ("gemini", 20)]


def test_when_both_time_out_the_answer_is_honest_with_no_model_text(fresh_db, net):
    n = net(ollama_delay=200, gemini_delay=200)
    res = ask.ai_ask("AS003", "list the planned outlets by person please")
    assert res["answer"].startswith("I could not answer this") and res["answer"] == ask.COULD_NOT_ANSWER
    assert res["sources"] == [] and res["highlights"] == [] and res["table"] == [] and res["sql"] is None
    assert 1 <= len(res["suggestions"]) <= 4 and n.calls == [("ollama", 45), ("gemini", 20)]
    row = fetch("SELECT status, error FROM APP.CHAT_LOG ORDER BY chat_id DESC LIMIT 1")[0]
    assert row["status"] == "Error" and "Timeout" in row["error"]


def test_the_slices_end_with_the_question(fresh_db, net):
    net(ollama_delay=1, gemini_delay=1)
    ask.ai_ask("AS003", "list the planned outlets by person please")
    assert llm.chain() == ["gemini", "ollama"] and llm._timeout("ollama") == 300 and llm._timeout("gemini") == 60


def test_summary_and_polish_keep_their_own_settings(net, monkeypatch):
    n = net(ollama_delay=100, gemini_delay=3)
    assert llm.complete("summary prompt") == SQL                       # plain call (the summary path): Gemini 60 s
    monkeypatch.setattr(polish, "fetch_one", lambda sql, params=None: {"persona_name": "Thanuja K"})
    monkeypatch.setattr(polish, "_universe", lambda: ["thanuja"])
    polish.polish_draft("Hi, can we talk?", {}, "TS004")
    assert n.calls == [("gemini", 60), ("gemini", polish.POLISH_SLICES["gemini"])]


def test_llm_unavailable_is_still_an_ai_error():
    assert issubclass(llm.LLMUnavailable, llm.AIError)
