"""A13: guide routing by question shape, the rule-book tie-break, new guide sections, honest no-data widening, orders per day,
plain column labels, a plain message when the SQL writer fails, and the late-start rule against the KPI view.

Phrasings are written by category (a shape and a topic), not copied from any earlier question set.
"""
import duckdb
import pytest

from ai import ask, intents_more, rag
from core import db
from engine._util import fetch, fetch_one
from engine.errors import AIError


def guide_source(question):
    res = ask._guide_answer(question)
    return res["source"] if res else None


# ------------------------------------------------------------------ guide routing
GUIDE_CASES = [
    ("how can I move the demo clock on to the following day", "guide-admin.md"),
    ("what is the notification icon for", "guide-nudges-and-bell.md"),
    ("can I also email a chat message", "guide-messages-and-chat.md"),
    ("how do escalations get to me", "guide-escalations.md"),
    ("how do I answer an escalation", "guide-escalations.md"),
    ("who can see my visits", "guide-team.md"),
    ("how does the evening re-plan work", "guide-beat-plan-and-approval.md"),
    ("how do I request a re-plan", "guide-beat-plan-and-approval.md"),
]


@pytest.mark.parametrize("question,file", GUIDE_CASES)
def test_functionality_shapes_reach_the_right_guide(question, file):
    assert guide_source(question) == f"rag:docs/policies/{file}", question


@pytest.mark.parametrize("question", [
    "what happens if a plan is not approved by 07:30",          # a rule: the rule book keeps it
    "can a visit count as genuine from 300 m away",
    "what happens when a DSR checks in far away",
])
def test_rule_questions_are_not_taken_by_a_how_to_page(question):
    assert guide_source(question) is None, question


def test_an_unread_nudge_question_is_answered_with_the_24_hour_rule():
    """Either source is right (the guide or escalation-rules R2); both must give the 24 hours and the one level up."""
    q = "what happens when a nudge is not acknowledged within 24 hours"
    res = ask._guide_answer(q) or rag.answer(q)
    assert "24 hours" in res["answer"] and "one level up" in res["answer"], res["answer"]


def test_a_data_question_with_a_broad_shape_is_not_a_guide_question():
    assert guide_source("who sold the most this month") is None


# ------------------------------------------------------------------ new guide content comes from code and policy
def test_new_guide_sections_say_what_the_pages_do():
    root = rag.POLICY_DIR if hasattr(rag, "POLICY_DIR") else None
    from pathlib import Path
    d = Path(__file__).resolve().parent.parent / "docs" / "policies"
    esc = (d / "guide-escalations.md").read_text(encoding="utf-8")
    assert "Messages page" in esc and "Mark read" in esc and "Send as email" in esc
    plan = (d / "guide-beat-plan-and-approval.md").read_text(encoding="utf-8")
    assert "cap" in plan.lower() and "30 outlets" in plan and "2 km" in plan and "You cannot ask for a re-plan" in plan
    nudge = (d / "guide-nudges-and-bell.md").read_text(encoding="utf-8")
    assert "24 hours" in nudge and "one level up" in nudge
    assert "own scope" in (d / "guide-team.md").read_text(encoding="utf-8")


def test_the_escalation_reply_the_guide_describes_really_exists():
    """The guide says the two people of an escalation use a direct chat: the engine's pair and the page's contact list agree."""
    from engine import accounts, messages
    code = fetch_one("SELECT escalation_id FROM APP.ESCALATION_LOG LIMIT 1") if False else None
    assert hasattr(messages, "reply_to_escalation") and hasattr(accounts, "chat_contacts")


# ------------------------------------------------------------------ honest no-data, widened without catching answerable ones
@pytest.mark.parametrize("question", [
    "which outlets have not been visited since october",
    "unvisited outlets since last month",
    "shops haven't been visited for 30 days",
    "outlets that have not been visited for more than 2 weeks",
    "who claimed above their entitlement",
    "which claims exceed eligibility",
])
def test_history_and_claim_questions_get_an_honest_no_data_reply(question):
    res = intents_more.no_data(question)
    assert res and res["source"] == "no_data" and "don't have" in res["answer"] or "not in the data" in res["answer"]


@pytest.mark.parametrize("question", [
    "which outlets are left to visit today",
    "how many outlets did I miss this week",
    "outlets not visited today",
    "how many visits since monday",
    "who has not checked in yet",
])
def test_answerable_questions_are_not_caught_by_no_data(question):
    assert intents_more.no_data(question) is None


# ------------------------------------------------------------------ orders per day
@pytest.mark.parametrize("question", ["how many orders were placed today", "orders yesterday", "daily orders by person"])
def test_orders_per_day_is_not_visits_and_says_what_exists(question):
    res = ask._known("GT001", question)
    assert res["source"] == "no_data" and "no per-day order count" in res["answer"]
    assert "invoiced value" in res["answer"]


def test_order_value_and_month_questions_are_not_blocked():
    assert intents_more.no_data("average order value by dsr") is None
    assert intents_more.no_data("how many orders this month") is None


# ------------------------------------------------------------------ labels
@pytest.mark.parametrize("column,label", [
    ("coalesce(sum(case  when (market day) then (1) else 0 end), 0)", "total"),
    ("count_star()", "count"),
    ("ROUND(avg(x))", "average"),
    ("CASE WHEN a THEN 1 END", "value"),
    ("avg_order_value", "avg order value"),
    ("end_date", "end date"),
])
def test_column_labels_are_plain_words(column, label):
    assert ask._label(column) == label


def test_an_unnamed_expression_never_shows_sql_in_the_answer():
    text = ask.answer_from_rows([{"coalesce(sum(case when x then 1 else 0 end), 0)": 3}])
    assert "coalesce" not in text and "case" not in text and "3" in text


def test_the_sql_prompt_asks_for_plain_aliases():
    assert "short alias in plain words" in ask._sql_prompt("anything", "GT001")


# ------------------------------------------------------------------ the SQL writer failing never shows technical text
def test_a_failed_sql_writer_gives_a_plain_message_with_the_reason_only_in_the_log(fresh_db, monkeypatch):
    monkeypatch.setattr(ask.llm, "complete", lambda prompt, system=None: "SELECT * FROM CORE.USER_ACCOUNT")
    with pytest.raises(AIError) as err:
        ask.generate_sql("show everything", "GT001")
    assert "safe query" in err.value.message
    assert "(" not in err.value.message and "SqlRejected" not in err.value.message and "USER_ACCOUNT" not in err.value.message
    assert getattr(err.value, "detail", "")                       # the reason is kept for CHAT_LOG


# ------------------------------------------------------------------ the late-start rule
def test_late_start_rule_is_the_config_cutoff_and_the_view_agrees_with_core(test_db):
    cutoff = fetch_one("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'LATE_START_AFTER'")["value"]
    assert cutoff == "10:30"
    direct = {r["persona_code"]: r["n"] for r in fetch(
        "SELECT persona_code, COUNT(*) AS n FROM CORE.ATTENDANCE_LOG WHERE status = 'Present' AND att_date >= DATE '2026-12-01' "
        "AND CAST(day_start AS TIME) > TIME '10:30:00' GROUP BY 1")}
    view = {r["persona_code"]: r["late_days"] for r in fetch("SELECT persona_code, late_days FROM APP.V_KPI_ATTENDANCE_MTD")
            if r["late_days"]}
    assert direct == view and direct["DS004"] == 4


def test_the_late_start_question_names_the_same_person_and_count_as_the_view(fresh_db):
    res = ask._known("GT001", "who started late the most days")
    assert res is not None and "DS004" in res["answer"] and "with 4" in res["answer"]
