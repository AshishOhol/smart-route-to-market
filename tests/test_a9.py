"""A9: RAG hardening. Minimum score, no filler chunks, source = the file shown, fast path without an LLM call,
synonyms, the router, and the two new policy documents. The LLM is a counting stub that always fails."""
import pytest

from ai import ask, rag
from ai import llm
from engine._util import fetch_one
from engine.errors import AIError

# (question, files that really answer it). The glossary and the dedicated rule file are both acceptable where
# they both contain the answer.
Q12 = [
    ("what is the geo-fence rule", "geofence"),
    ("how long must a visit last", "geofence"),
    ("what is a market day", "tse-market-day|glossary"),
    ("what is the DSR target", "dsr-daily-target|glossary"),
    ("why is my plan pending", "replan-and-approval|glossary"),
    ("who approves a plan", "replan-and-approval|roles|glossary"),
    ("what happens at 07:30 if a plan is not approved", "replan-and-approval|escalation-rules"),
    ("what is a genuine visit", "geofence|glossary"),
    ("what does mock GPS mean", "glossary|geofence"),
    ("when is a task escalated", "escalation-rules"),
    ("what is an invalid visit", "glossary"),
    ("who gets an escalation from a TSE", "escalation-rules|roles"),
]
VARIANTS = [
    ("how many minutes should a visit be", "geofence|glossary"),
    ("can I check in if my plan is waiting", "replan-and-approval|roles|glossary"),
    ("what if my TSE doesn't approve my plan", "replan-and-approval|escalation-rules"),
    ("how far from the shop do I have to be", "geofence|glossary"),
    ("what is the difference between absent and leave", "glossary"),
    ("how many outlets can be in a plan", "replan-and-approval"),
    ("what is a carry-over", "glossary|replan-and-approval"),
    ("what does the ASM do", "roles"),
    ("who gets the escalation when a DSR does not check in", "escalation-rules|roles"),
    ("what is a nudge", "glossary"),
    ("why was my visit not counted", "geofence|glossary"),
    ("when does a plan need approval by", "replan-and-approval|escalation-rules|glossary"),
    ("how many visits make a market day", "tse-market-day|glossary"),
    ("what is a target day", "glossary|dsr-daily-target"),
    ("what does fake GPS mean", "glossary|geofence"),
    ("who approves the changed beat", "replan-and-approval|roles"),
    ("how long can a plan wait before it escalates", "escalation-rules|replan-and-approval|glossary"),
    pytest.param("what is the goal for a DSR each day", "dsr-daily-target|glossary", marks=pytest.mark.xfail(
        reason="router: 'each' is a data word, so this goes to the data path", strict=True)),
]
NOT_IN_BOOK = ["what is the weather today", "who won the cricket match", "how do I reset my password",
               "what is the price of soap", "what is the weather in Bangalore", "what is the discount on soap",
               "who is the CEO of the company", "what is the refund policy", "what is the lunch break"]
DATA = ["What is the absentees among the DSRs", "How many DSRs were absent in December",
        "Which DSR had the most invalid visits in December?", "Who missed the target yesterday",
        "List the DSRs below 66% this month", "How many outlets did DS005 not visit on 3 Dec?",
        "Who was absent on 7 Dec?", "Show the top 3 DSRs by sales"]


@pytest.fixture
def calls(monkeypatch):
    """Keywords backend, and an LLM that fails and records every prompt it is given."""
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    seen = []

    def down(prompt, system=None):
        seen.append(prompt)
        raise AIError("LLM is down in this test")

    monkeypatch.setattr(llm, "complete", down)
    return seen


def _file(hit: dict) -> str:
    return hit["file"].removeprefix("docs/policies/").removesuffix(".md")


# ------------------------------------------------------------------ the 12 questions and the variants
@pytest.mark.parametrize("question,files", Q12)
def test_twelve_questions_route_to_rules_and_find_the_right_file(calls, question, files):
    assert ask.classify(question) == "rule" and calls == []              # clear wording: no LLM call for the router
    res = rag.answer(question)
    assert res["confident"] and res["source"].removeprefix("rag:docs/policies/").removesuffix(".md") in files.split("|")
    assert len(calls) == (1 if res["llm_used"] else 0)                   # an LLM call only for two close passages
    assert res["answer"].endswith(f"[{res['source'].removeprefix('rag:')}]")      # the LLM is down: the passage + its file


def test_most_of_the_twelve_need_no_llm_at_all(calls):
    used = [rag.answer(q)["llm_used"] for q, _ in Q12]
    assert sum(not u for u in used) >= 10 and len(calls) == sum(used)


@pytest.mark.parametrize("question,files", VARIANTS)
def test_plain_language_variants(calls, question, files):
    assert ask.classify(question) == "rule"
    res = rag.answer(question)
    assert res["confident"] and res["source"].removeprefix("rag:docs/policies/").removesuffix(".md") in files.split("|")


# ------------------------------------------------------------------ minimum score, filler, source
@pytest.mark.parametrize("question", NOT_IN_BOOK)
def test_nothing_confident_says_not_in_the_rule_book(calls, question):
    res = rag.answer(question)
    assert res["answer"] == rag.NOT_FOUND and res["source"] is None and res["files"] == [] and not res["confident"]
    assert calls == []                                                   # no LLM call for an unanswerable question
    assert "docs/policies/glossary.md" in res["answer"] and "docs/policies/roles.md" in res["answer"]
    assert "data question" in res["answer"]


def test_no_zero_score_chunks_and_the_absentees_case(calls):
    for question, _ in Q12 + [("What is the absentees among the DSRs", "")] + [(q, "") for q in NOT_IN_BOOK]:
        for hit in rag.search(question):
            assert hit["rank"] > 0 and hit["score"] > 0
    # the old bug: one chunk matched on the word DSR and two zero-score chunks filled the top 3
    res = rag.answer("What is the absentees among the DSRs")
    assert res["source"] in (None, "rag:docs/policies/glossary.md")      # never the TSE market-day file


def test_source_is_the_file_that_is_shown(monkeypatch, calls):
    two = [h for h in rag.search("what is a market day") if h["confident"]]
    assert {_file(h) for h in two} == {"glossary", "tse-market-day"} and rag.answer("what is a market day")["llm_used"]
    shown = {"glossary": "docs/policies/glossary.md", "tse": "docs/policies/tse-market-day.md"}
    # 1. the LLM cites the second chunk: the answer and the source are that file
    monkeypatch.setattr(llm, "complete", lambda p, s=None: f"A market day is 10 genuine visits. [{shown['tse']}]")
    res = rag.answer("what is a market day")
    assert res["source"] == f"rag:{shown['tse']}" and res["answer"].startswith("A market day is 10")
    # 2. no valid citation, or a number that is not in the passages -> the best passage, with its own file
    for text in ("A market day is 10 genuine visits.", f"It is 12 visits. [{shown['tse']}]",
                 "See [docs/policies/geofence.md]"):
        monkeypatch.setattr(llm, "complete", lambda p, s=None, t=text: t)
        res = rag.answer("what is a market day")
        top = rag.search("what is a market day")[0]["file"]
        assert res["source"] == f"rag:{top}" and res["answer"].endswith(f"[{top}]")
    # 3. one clear passage: the LLM is not called even though it would answer
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "x [docs/policies/geofence.md]")
    calls.clear()
    assert rag.answer("how long must a visit last")["source"] == "rag:docs/policies/geofence.md" and calls == []


def test_synonyms_find_the_same_passage():
    for a, b in [("absentee", "absent"), ("fake GPS", "mock GPS"), ("goal", "target"), ("approval", "approve"),
                 ("waiting", "pending"), ("reminder", "nudge")]:
        assert rag._tokens(a) == rag._tokens(b), (a, b)
    assert _file(rag.search("fake gps")[0]) == _file(rag.search("mock gps")[0])
    assert _file(rag.search("who is absent for the whole week")[0]) == "glossary"


def test_backend_argument(calls):
    assert rag.search("what is a nudge", backend="keywords")[0]["method"] == "keywords"
    with pytest.raises(AIError):
        rag.search("x", backend="nope")
    if not rag.embeddings_available():
        with pytest.raises(AIError):
            rag.search("what is a nudge", backend="embeddings")


@pytest.mark.skipif(not rag.embeddings_available(), reason="sentence-transformers is not installed")
@pytest.mark.parametrize("question,files", Q12)
def test_minilm_backend_on_the_twelve(question, files):
    top = rag.search(question, backend="embeddings")[0]
    assert top["method"] == "embeddings" and top["confident"] and _file(top) in files.split("|")


# ------------------------------------------------------------------ router
@pytest.mark.parametrize("question", DATA)
def test_counts_lists_and_who_missed_go_to_data(calls, question):
    assert ask.classify(question) == "data" and calls == []


def test_router_asks_the_llm_only_on_a_tie(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: seen.append(p) or "rule")
    assert ask.classify("hello there") == "rule" and len(seen) == 1
    assert ask.classify("what is the geo-fence rule") == "rule" and len(seen) == 1


# ------------------------------------------------------------------ ai_ask end to end
def test_ai_ask_fast_path_and_not_found_are_logged_and_cached(fresh_db, calls):
    res = ask.ai_ask("GT001", "How long must a visit last?")
    assert res["source"] == "rag:docs/policies/geofence.md" and res["table"] == [] and calls == []
    miss = ask.ai_ask("GT001", "What is the price of soap?")
    assert miss["answer"].startswith(ask.NO_ANSWER) and miss["source"] is None and calls == []   # A10: not the bare "policy" text
    assert 1 <= len(miss["suggestions"]) <= 4
    assert ask.ai_ask("GT001", "What is the price of soap?") == miss                      # repeat: cached, still no call
    log = fetch_one("SELECT source, status, answer FROM APP.CHAT_LOG WHERE question = 'What is the price of soap?' "
                    "ORDER BY chat_id DESC LIMIT 1")
    assert log["source"] is None and log["status"] == "OK" and log["answer"].startswith(ask.NO_ANSWER)


# ------------------------------------------------------------------ documents
def _doc(name: str) -> str:
    return (rag.POLICY_DIR / name).read_text(encoding="utf-8")


def test_glossary_has_the_requested_terms_and_does_not_define_adherence():
    text = _doc("glossary.md")
    heads = [line[3:] for line in text.splitlines() if line.startswith("## ")]
    for need in ("Genuine visit", "Invalid visit", "Mock GPS", "Visit completion", "Target day", "Days at target",
                 "Market day", "Absent and leave", "Carry-over", "Plan status: Pending", "Plan status: Approved",
                 "Plan status: Auto", "Escalation", "Nudge"):
        assert need in heads, need
    assert "adherence" not in text.lower()
    assert "geo-fence" in text and "too short" in text and "mock GPS" in text      # the three causes of an invalid visit


def test_roles_has_all_six_roles_and_no_leader_target_figure():
    text = _doc("roles.md")
    heads = [line[3:] for line in text.splitlines() if line.startswith("## ")]
    assert heads == ["Head of GT", "Cluster Head", "RSM", "ASM", "TSE", "DSR"]
    assert "80" not in text and "KPI_TEAM_TARGET" not in text


def test_escalation_rules_stay_marked_as_proposed():
    text = _doc("escalation-rules.md")
    assert "proposed" in text and "await manager confirmation" in text
    for rule in ("R1", "R2", "R3", "R4", "R5", "R6"):
        assert rule in text
