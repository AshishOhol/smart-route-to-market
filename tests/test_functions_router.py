"""Router and six-part answer, phase 1 (CONTRACT 3.14 A to F): no Ollama, no model; llm.complete fails the test if it is called."""
import re

import pytest

from ai import ask, functions, guard, intents, llm, why_parts
from engine import actions, clock, kpi
from engine._util import fetch
from engine.errors import AIError

PARTS = ["what_happened", "why", "business_impact", "recommended_action", "owner", "evidence"]


@pytest.fixture(autouse=True)
def private_db(fresh_db, monkeypatch):
    """A private database, and a model that must never be called on a function path."""
    def never(*args, **kwargs):
        raise AssertionError("the model was called on a function path")
    monkeypatch.setattr(llm, "complete", never)


def texts(result: dict) -> list:
    """Every piece of text of the six parts."""
    p = result["parts"]
    out = [p["what_happened"]] + [e["text"] for e in p["why"]]
    out += [p["business_impact"]["text"]] if p["business_impact"] else []
    out += [x for x in (p["recommended_action"], p["owner"]) if x]
    return [t for t in out if t]


# ---------------------------------------------------------------- the keyword table
@pytest.mark.parametrize("question,name", [
    ("why are sales low this month", "sales_performance"), ("why did billing fall", "sales_performance"),
    ("why are we behind target", "sales_performance"), ("why is attendance down", "attendance_summary"),
    ("why are so many people absent", "attendance_summary"), ("why is outlet coverage low", "outlet_coverage"),
    ("why is conversion low", "billing_conversion"), ("why is one cluster weaker", "cluster_performance"),
    ("sales performance", "sales_performance"), ("attendance summary", "attendance_summary"), ("outlet coverage", "outlet_coverage"),
    ("outlets not reached", "outlet_coverage"), ("billing conversion", "billing_conversion"), ("ordered vs invoiced", "billing_conversion"),
    ("compare clusters", "cluster_performance"), ("how is each cluster doing", "cluster_performance"),
    ("recommended actions", "recommended_actions"), ("what is the next best action", "recommended_actions"),
    ("show the top actions", "recommended_actions"), ("what should we do about the gap", "recommended_actions")])
def test_questions_that_go_to_a_function(question, name):
    assert functions.match(question, "GT001") == name


@pytest.mark.parametrize("question", [
    "how much did we sell", "sales", "show me the sales", "who was absent", "who is on leave", "how many dsrs do I have",
    "what should I do today", "who is below target", "which cluster has the lowest score", "ranking of all clusters",
    "recommend a good movie", "how are things", "who is behind", "what is the geo-fence rule", "how is DS008 doing",
    "why is DS008 low", "why was DS006 absent", "compare DS008 and DS006"])
def test_plain_questions_and_named_people_stay_with_the_existing_branches(question):
    assert functions.match(question, "GT001") is None


@pytest.mark.parametrize("question,source", [("how much did we sell", "intent:sales"), ("who was absent", "intent:absent"),
                                             ("what should I do today", "intent:what_today"), ("sales", "intent:sales")])
def test_plain_questions_keep_their_intent_source(question, source):
    assert ask.ai_ask("GT001", question)["source"] == source


# ---------------------------------------------------------------- why or rule
@pytest.mark.parametrize("question", [
    "why are sales low this month", "why did billing fall", "why is attendance down", "why is outlet coverage low",
    "why is conversion low", "why are we behind target", "why is one cluster weaker", "why are so many people absent",
    "why are sales reduced this month", "why is the sales table low", "how come attendance fell", "what is driving the sales gap"])
def test_a_why_about_data_is_a_why(question):
    assert functions.is_why(question)


@pytest.mark.parametrize("question", [
    "why was my visit rejected", "why is my plan pending", "why can I not check in", "why was my check-in marked invalid",
    "why is an item shown in red", "why was a visit flagged outside the geo-fence", "why did the escalation go to my manager",
    "why is the team table not coloured", "why is the page red", "why is the tab empty", "why are sales not allowed",
    "how are sales", "who was absent"])
def test_a_rule_or_app_why_and_a_plain_question_are_not(question):
    assert not functions.is_why(question)


def test_block_list_terms_match_whole_words_only():
    assert functions.is_why("why are sales reduced")              # "red" is not in "reduced"
    assert functions.is_why("why is the sales table low")         # "tab" is not in "table"
    assert not functions.is_why("why are sales red")
    assert not functions.is_why("why is the sales tab empty")
    assert functions.RULE_BLOCK.search("tabs") is None and functions.RULE_BLOCK.search("tab")


# ---------------------------------------------------------------- the six parts
def test_gt001_sales_why_shape_and_values():
    r = ask.ai_ask("GT001", "why are sales low this month")
    assert r["source"] == "function:sales_performance" and r["tier"] == "rule" and r["sql"] is None and "banner" not in r
    assert list(r["parts"]) == PARTS and r["table"] == functions.sales_performance("GT001")["rows"]
    p = r["parts"]
    assert p["what_happened"].startswith("Invoiced so far this month is Rs 4,039,291 against a target of Rs 12,048,600 (33.5% of target)")
    assert [e["link"] for e in p["why"]][0] == "outcome" and {e["tag"] for e in p["why"]} <= {"observed", "plausible"}
    assert p["business_impact"]["label"] == "ESTIMATE" and "month-end estimate" in p["business_impact"]["text"]
    assert p["recommended_action"] and p["owner"] == "Suresh Iyer (CH001)"
    assert {"figure", "value", "source", "window"} == set(p["evidence"][0])
    assert r["answer"].startswith("What happened: ") and "\nWhy:\n- " in r["answer"] and "\nBusiness impact: ESTIMATE: " in r["answer"]
    assert r["sources"][0]["tier"] == "rule" and r["sources"][0]["path"] == "function" and r["highlights"] == []


def test_every_number_in_every_part_is_a_displayed_form_of_a_fact():
    from engine import executive as ex
    r = ask.ai_ask("GT001", "why are sales low this month")
    sales, att, summ = functions.sales_performance("GT001"), functions.attendance_summary("GT001"), kpi.kpi_summary("GT001")
    q, per = kpi.kpi_quality("GT001", "GT001")[0], ex.period_for()
    card = ex.card_facts("GT001")["month_end_forecast"]
    allowed = why_parts.forms(sales["facts"], sales["rows"], att["facts"], q, summ, card, {"done": per["completed"], "days": per["month_days"],
                                                                                        "gap": sales["facts"]["target_value"] - sales["facts"]["invoiced_value"]})
    for text in texts(r):
        assert guard.unknown_numbers(text, allowed) == [], text
    text = r["parts"]["what_happened"]
    assert f"{sales['facts']['achievement_pct'] * 100:.1f}%" in text and f"Rs {sales['facts']['invoiced_value']:,}" in text
    assert f"{q['invalid_pct'] * 100:.1f}%" in " ".join(texts(r))                 # the displayed percentage of the real invalid share
    assert round(q["invalid_pct"] * 100, 1) in why_parts.forms({"x": q["invalid_pct"]})
    assert [e["value"] for e in r["parts"]["evidence"] if e["figure"] == "invalid_pct"] == [q["invalid_pct"]]   # unrounded: the same value the text prints


def test_the_guard_accepts_displayed_forms_and_rejects_others():
    allowed = why_parts.forms({"achievement_pct": 0.2277, "invoiced_value": 138307, "bills": 37})
    assert why_parts.clean("22.8% of target, Rs 138,307, 37 bills", allowed, "t") == "22.8% of target, Rs 138,307, 37 bills"
    assert why_parts.clean("Rs 138,308 invoiced", allowed, "t") is None
    assert why_parts.clean("23.9% of target", allowed, "t") is None


def test_a_failing_part_is_null_and_the_other_parts_stay(monkeypatch):
    monkeypatch.setattr(why_parts, "rs", lambda v: "Rs 987,654,321")             # a template that prints an invented figure
    p = ask.ai_ask("GT001", "why are sales low this month")["parts"]
    assert p["what_happened"] is None and p["business_impact"] is None
    assert p["why"] and p["evidence"] and p["owner"]


@pytest.mark.parametrize("viewer", ["GT001", "CH002", "RS003", "AS004", "TS004", "DS006"])
@pytest.mark.parametrize("question", ["why are sales low this month", "why is attendance down"])
def test_wording_never_mixes_invoiced_so_far_and_month_end_estimate(viewer, question):
    r = ask.ai_ask(viewer, question)
    assert r["source"].startswith("function:") and list(r["parts"]) == PARTS
    own = [t for t in texts(r) if t != r["parts"]["recommended_action"]]      # the action title is the engine's own text (top_actions)
    for block in texts(r) + [r["answer"]]:
        for sentence in re.split(r"(?<=[.;])\s+|\n", block):
            low = sentence.lower()
            assert not ("invoiced so far this month" in low and "month-end estimate" in low), sentence
    for block in own:
        assert not re.search(r"month-end(?! estimate)", block.lower()), block
    impact = r["parts"]["business_impact"]
    if impact:
        assert ("ESTIMATE" == impact["label"]) == ("month-end estimate" in impact["text"])
        assert impact["label"] is None or "invoiced so far this month" not in impact["text"]


@pytest.mark.parametrize("viewer,sentence", [("RS003", functions and why_parts.REDUCED_TEAM), ("AS004", why_parts.REDUCED_TEAM),
                                             ("TS004", why_parts.REDUCED_TEAM), ("DS006", why_parts.REDUCED_OWN)])
@pytest.mark.parametrize("question", ["why are sales low this month", "why is attendance down"])
def test_reduced_chain_for_lower_roles(viewer, sentence, question):
    r = ask.ai_ask(viewer, question)
    p = r["parts"]
    assert p["what_happened"].startswith(sentence) and p["recommended_action"] is None and p["owner"] is None
    assert p["business_impact"] is None or p["business_impact"]["label"] is None
    assert "your own KPI" in why_parts.REDUCED_OWN and "your team's KPI" in why_parts.REDUCED_TEAM


def test_leaders_get_the_full_chain_without_the_reduced_sentence():
    for viewer in ("GT001", "CH002"):
        r = ask.ai_ask(viewer, "why are sales low this month")
        assert not r["parts"]["what_happened"].startswith("This is a reduced chain") and r["parts"]["recommended_action"]


def test_a_ch_never_names_the_other_cluster():
    other = {r["persona_name"] for r in fetch("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code IN ('CH001', 'RS001', 'RS002', 'DS001')")}
    for question in ("why are sales low this month", "why is attendance down"):
        answer = ask.ai_ask("CH002", question)["answer"]
        assert not any(name in answer for name in other)


def test_attendance_is_the_cannot_establish_case():
    r = ask.ai_ask("GT001", "why is attendance down")
    why = r["parts"]["why"]
    assert len(why) == 1 and why[0]["link"] == "checked" and why[0]["tag"] == "observed"
    assert why[0]["text"].startswith("The data shows what happened but not why")
    assert r["parts"]["business_impact"] is None
    top = [a for a in actions.top_actions("GT001") if a["kpi"] == "not_working_share"]          # an attendance action, else none
    assert r["parts"]["recommended_action"] == (top[0]["title"] if top else None)
    assert r["parts"]["owner"] == (f"{top[0]['owner_name']} ({top[0]['owner_code']})" if top else None)
    assert "Recover the CL001 month-end gap" not in r["answer"]


def test_sales_with_no_explaining_figure_is_the_cannot_establish_case(monkeypatch):
    att = functions.attendance_summary("GT001")
    att["facts"] = {**att["facts"], "absent_days": 0}
    monkeypatch.setattr(functions, "attendance_summary", lambda *a, **k: att)
    monkeypatch.setattr(kpi, "kpi_summary", lambda *a, **k: {"completion_done_pct": 0.9, "score_through": "2026-12-09", "planned_done": 10, "genuine_done": 9})
    monkeypatch.setattr(kpi, "kpi_quality", lambda *a, **k: [{"invalid_pct": 0.0, "invalid": 0, "visits": 10}])
    why = ask.ai_ask("GT001", "why are sales low this month")["parts"]["why"]
    assert len(why) == 1 and why[0]["text"] == ("The data shows what happened but not why: I checked absences, invalid visits and "
                                                 "plan completion for these people and none explains it.")


# ---------------------------------------------------------------- the other functions: six-part answers (their plain questions still give plain facts)
@pytest.mark.parametrize("question,name", [("why is outlet coverage low", "outlet_coverage"), ("why is conversion low", "billing_conversion"),
                                           ("why is one cluster weaker", "cluster_performance"), ("recommended actions", "recommended_actions")])
def test_phase_two_functions_answer_with_the_six_parts(question, name):
    r = ask.ai_ask("GT001", question)
    assert r["source"] == f"function:{name}" and list(r["parts"]) == PARTS and r["tier"] == "rule" and r["sources"][0]["tier"] == "rule"


def test_conversion_above_one_says_so_in_plain_words():
    r = ask.ai_ask("GT001", "why is conversion low")
    assert functions.CONVERSION_ABOVE_ONE in r["answer"] and not re.search(r"\d", functions.CONVERSION_ABOVE_ONE)
    assert "higher than ordered" in r["answer"] and "not an error" in r["answer"] and "confirmed with the manager" in r["answer"]


def test_conversion_below_one_has_no_such_sentence(monkeypatch):
    res = functions.billing_conversion("GT001")
    res["facts"] = {**res["facts"], "conversion": 0.9}
    assert functions.CONVERSION_ABOVE_ONE not in functions.plain_answer(res)


# ---------------------------------------------------------------- ASSISTANT_SQL_FALLBACK, cache, banner
def set_fallback(value):
    from core import db
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = ? WHERE param_name = 'ASSISTANT_SQL_FALLBACK'", [value])


@pytest.mark.parametrize("value,on", [("on", True), (" ON ", True), ("off", False), (" Off", False), ("maybe", True), ("", True)])
def test_the_sql_stage_setting(value, on, caplog):
    set_fallback(value)
    assert ask.sql_stage_on("how many visits were made on 3 Dec") is on
    assert ("treated as 'on'" in caplog.text) == (value.strip().lower() not in ("on", "off"))


def test_off_and_why_questions_skip_the_model_sql_stage(monkeypatch):
    def no_sql(*a, **k):
        raise AssertionError("the model-written SQL stage ran")
    monkeypatch.setattr(ask, "_data_answer", no_sql)
    set_fallback("off")
    r = ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")
    assert r["answer"].startswith(ask.NO_ANSWER) and r["source"] is None and "banner" not in r
    set_fallback("on")
    r = ask.ai_ask("GT001", "why is completion low")                  # a data why that no function takes
    assert r["source"] != "sql" and "banner" not in r


def test_on_lets_a_plain_data_question_reach_the_sql_stage(monkeypatch):
    monkeypatch.setattr(ask, "_data_answer", lambda v, q: {"answer": "x", "table": [], "sql": None, "source": "sql", "tier": "model"})
    assert ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")["source"] == "sql"


def test_a_stored_model_answer_is_not_served_to_a_why_question(monkeypatch):
    for question in ("why is completion low", "how many outlets did DS005 not visit on 3 Dec"):
        ask._log("GT001", question, {"answer": "old", "sql": "WITH x", "source": "sql"}, "OK")
    called = []
    monkeypatch.setattr(ask, "unwrap_sql", lambda shown: called.append(shown))
    assert ask._cached("GT001", "why is completion low") is None and called == []
    ask._cached("GT001", "how many outlets did DS005 not visit on 3 Dec")
    assert called == ["WITH x"]                                       # a plain question still goes through the cache path


STORED = "how many outlets did DS005 not visit on 3 Dec"


def stub_stored_sql(monkeypatch):
    """A stored model-SQL answer that the cache can replay: the rebuild steps of _cached are stubbed, no model, no real query."""
    ask._log("GT001", STORED, {"answer": "old", "sql": "WITH x", "source": "sql"}, "OK")
    monkeypatch.setattr(ask, "unwrap_sql", lambda shown: "select 1")
    monkeypatch.setattr(ask, "validate_sql", lambda sql: sql)
    monkeypatch.setattr(ask, "scope_sql", lambda sql, viewer: (sql, []))
    monkeypatch.setattr(ask, "_run", lambda scoped, params: [{"n": 1}])
    monkeypatch.setattr(ask, "shown_sql", lambda scoped, viewer: "shown sql")
    monkeypatch.setattr(ask.fit, "check_result", lambda q, sql, rows: type("V", (), {"ok": True, "problems": [], "topics": []})())


def test_setting_on_still_serves_a_stored_model_sql_answer(monkeypatch):
    stub_stored_sql(monkeypatch)
    set_fallback("on")
    hit = ask._cached("GT001", STORED)
    assert hit is not None and hit["source"] == "sql" and hit["tier"] == "model" and hit["banner"] == ask.MODEL_BANNER
    again = ask.ai_ask("GT001", STORED)                                # through ai_ask: the cache answers, no model stage
    assert again["source"] == "sql" and again["table"] == [{"n": 1}]


@pytest.mark.parametrize("value", ["off", " OFF "])
def test_setting_off_serves_no_stored_model_sql_answer_to_any_question(monkeypatch, value):
    stub_stored_sql(monkeypatch)
    set_fallback(value)
    assert ask._cached("GT001", STORED) is None                        # a plain data question, not a why-question
    monkeypatch.setattr(ask, "_data_answer", lambda v, q: pytest.fail("the model-written SQL stage ran"))
    res = ask.ai_ask("GT001", STORED)
    assert res["source"] is None and res["answer"].startswith(ask.NO_ANSWER) and "banner" not in res


def test_a_garbage_setting_counts_as_on_for_the_cache(monkeypatch):
    stub_stored_sql(monkeypatch)
    set_fallback("maybe")
    assert ask._cached("GT001", STORED)["source"] == "sql"


@pytest.mark.parametrize("value", ["on", "off"])
def test_rule_book_and_function_cached_answers_are_unaffected_by_the_setting(monkeypatch, value):
    set_fallback(value)
    ask._log("GT001", "what is the geo-fence rule", {"answer": "rule text", "source": "rag:docs/policies/geofence.md"}, "OK")
    ask._log("GT001", "why are sales low this month", {"answer": "old", "source": "function:sales_performance"}, "OK")
    assert ask._cached("GT001", "what is the geo-fence rule") == {"answer": "rule text", "table": [], "sql": None,
                                                                   "source": "rag:docs/policies/geofence.md"}
    assert ask._cached("GT001", "why are sales low this month") is None        # a function answer is always run again, as before


def test_the_banner_is_on_the_model_stage_only(monkeypatch):
    monkeypatch.setattr(ask, "_model_rows", lambda v, q, problem=None, attempts=2: ("select 1", "select 1", [{"n": 1}]))
    monkeypatch.setattr(ask.fit, "check_result", lambda q, sql, rows: type("V", (), {"ok": True, "problems": [], "topics": []})())
    r = ask._data_answer("GT001", "how many x")
    assert r["banner"] == "Not certified: written by the AI model" and r["tier"] == "model"
    for question in ("how many dsrs do I have", "why are sales low this month", "what is the geo-fence rule"):
        assert "banner" not in ask.ai_ask("GT001", question)


def test_a_function_answer_is_logged_and_never_served_from_the_cache():
    first = ask.ai_ask("GT001", "why are sales low this month")
    again = ask.ai_ask("GT001", "why are sales low this month")
    assert again["source"] == "function:sales_performance" and again["answer"] == first["answer"]
    assert fetch("SELECT COUNT(*) AS n FROM APP.CHAT_LOG WHERE source = 'function:sales_performance'")[0]["n"] == 2


def test_function_source_for_the_panel():
    src = ask.ai_ask("GT001", "why are sales low this month")["sources"][0]
    assert src["id"] == "S1" and src["tier"] == "rule" and src["sql"] is None and src["view"] is None and src["rows"]
    assert src["row_key"] == "persona_code" and "Fixed function 'sales_performance'" in src["logic"]
