"""Six-part answers for recommended_actions, billing_conversion, cluster_performance and outlet_coverage (CONTRACT 3.14 B, C, D).

Private CSV-built database, no Ollama, no model: llm.complete fails the test if it is called. Expected values come from the
engine and function results of the same database, never from the real one.
"""
import re

import pytest

from ai import ask, functions, guard, llm, why_parts
from engine import actions, kpi
from engine import executive as ex
from engine._util import fetch

PARTS = ["what_happened", "why", "business_impact", "recommended_action", "owner", "evidence"]
ROLES = ["GT001", "CH002", "RS003", "AS004", "TS004", "DS006"]
LEADERS = ("GT001", "CH002")
LOWER = ("RS003", "AS004", "TS004", "DS006")
QUESTION = {"recommended_actions": "recommended actions", "billing_conversion": "why is conversion low",
            "cluster_performance": "why is one cluster weaker", "outlet_coverage": "why is outlet coverage low"}
EVIDENCE_SOURCES = {"function:recommended_actions", "function:billing_conversion", "function:cluster_performance", "function:outlet_coverage",
                    "function:sales_performance", "function:attendance_summary", "kpi.kpi_summary", "kpi.kpi_quality", "kpi.attendance_counts",
                    "actions.top_actions", "executive.card_facts(month_end_forecast)", "executive.card_facts(no_tse_outlets)"}
BOTH = pytest.mark.parametrize("name", list(QUESTION))
EVERY = pytest.mark.parametrize("viewer", ROLES)


@pytest.fixture(autouse=True)
def private_db(fresh_db, monkeypatch):
    """A private database, and a model that must never be called on a function path."""
    def never(*args, **kwargs):
        raise AssertionError("the model was called on a function path")
    monkeypatch.setattr(llm, "complete", never)


def ask_for(viewer: str, name: str) -> dict:
    """The ai_ask result of the standard question for the function."""
    return ask.ai_ask(viewer, QUESTION[name])


def texts(result: dict) -> list:
    """Every piece of text of the six parts."""
    p = result["parts"]
    out = [p["what_happened"]] + [e["text"] for e in p["why"]]
    out += [p["business_impact"]["text"]] if p["business_impact"] else []
    out += [x for x in (p["recommended_action"], p["owner"]) if x]
    return [t for t in out if t]


def allowed_for(viewer: str, name: str) -> list:
    """Every number the answer may print, collected from the engine and function results (not from why_parts)."""
    res = getattr(functions, name)(viewer)
    sales = functions.sales_performance(viewer)
    items = [res["facts"], res["rows"], sales["facts"], sales["rows"], functions.attendance_summary(viewer)["facts"],
             kpi.kpi_summary(viewer), kpi.kpi_quality(viewer)]
    people = [r["persona_code"] for r in res["rows"] if "persona_code" in r]
    for code in people:
        items += [kpi.kpi_summary(viewer, code), kpi.kpi_quality(viewer, code), functions.attendance_summary(viewer, code)["facts"]]
    items.append(kpi.attendance_counts(viewer, persona_codes=people or [viewer]))
    per = ex.period_for()
    gaps = [(d["target_value"] or 0) - (d["invoiced_value"] or 0) for d in (res["facts"], sales["facts"]) if "target_value" in d]
    ordered = res["facts"].get("ordered_value")
    if ordered:
        gaps.append(ordered - res["facts"]["invoiced_value"])
    items.append({"gaps": gaps, "done": per["completed"], "days": per["month_days"], "floor": 0.66, "alert": 0.05})
    extra = []
    if viewer in LEADERS:
        items.append(ex.card_facts(viewer))
        for row in actions.top_actions(viewer):
            items.append({"v": row["expected_impact"]["value"]})
            extra += guard.numbers_in_text(" ".join([row["title"], row["action"], row["problem"], row["expected_impact"].get("caption") or ""]))
            extra += [n for c in row["chips"] for n in guard.numbers_in_text(c["text"])]
    return why_parts.forms(*items) + extra


# ---------------------------------------------------------------- shape, for every function and every role
@BOTH
@EVERY
def test_shape_of_the_six_parts_for_every_function_and_role(name, viewer):
    r = ask_for(viewer, name)
    assert r["source"] == f"function:{name}" and r["tier"] == "rule" and r["sql"] is None and "banner" not in r
    assert set(r) == {"answer", "table", "sql", "source", "tier", "parts", "sources", "highlights"}
    assert list(r["parts"]) == PARTS and r["table"] == getattr(functions, name)(viewer)["rows"]
    p = r["parts"]
    assert p["what_happened"] and p["why"] and all(e["link"] in ("outcome", "driver", "issue", "entities", "checked") for e in p["why"])
    assert {e["tag"] for e in p["why"]} <= {"observed", "plausible"} and p["evidence"] is not None
    assert all(set(e) == {"figure", "value", "source", "window"} and e["source"] in EVIDENCE_SOURCES for e in p["evidence"])
    assert p["business_impact"] is None or p["business_impact"]["label"] in (None, "ESTIMATE")
    assert r["answer"].startswith("What happened: ") and "\nWhy:\n- " in r["answer"]
    assert r["sources"][0]["tier"] == "rule" and r["sources"][0]["path"] == "function" and r["highlights"] == []


@BOTH
@EVERY
def test_no_part_is_dropped_and_every_number_is_an_allowed_form(name, viewer):
    r = ask_for(viewer, name)
    allowed = allowed_for(viewer, name)
    for text in texts(r):
        assert guard.unknown_numbers(text, allowed) == [], text


@BOTH
def test_a_template_that_prints_an_invented_figure_is_dropped_by_the_guard(name, monkeypatch):
    monkeypatch.setattr(why_parts, "rs", lambda v: "Rs 987,654,321")
    monkeypatch.setattr(why_parts.ex, "pct", lambda v: "98765.4%")
    p = ask_for("GT001", name)["parts"]
    dropped = p["business_impact"] if name == "recommended_actions" else p["what_happened"]       # that answer prints no rupee in its first part
    assert dropped is None and p["why"] and p["evidence"]


# ---------------------------------------------------------------- the reduced chain (CONTRACT C)
@BOTH
@pytest.mark.parametrize("viewer", LOWER)
def test_reduced_chain_for_lower_roles(name, viewer):
    r = ask_for(viewer, name)
    p = r["parts"]
    sentence = why_parts.REDUCED_OWN if viewer == "DS006" else why_parts.REDUCED_TEAM
    assert p["what_happened"].startswith(sentence) and p["recommended_action"] is None and p["owner"] is None
    assert p["business_impact"] is None or p["business_impact"]["label"] is None
    assert not any(e["source"].startswith("executive.card_facts") or e["source"] == "actions.top_actions" for e in p["evidence"])


@BOTH
@pytest.mark.parametrize("viewer", LEADERS)
def test_leaders_get_the_full_chain_without_the_reduced_sentence(name, viewer):
    r = ask_for(viewer, name)
    assert not r["parts"]["what_happened"].startswith("This is a reduced chain")


@pytest.mark.parametrize("viewer", LOWER)
def test_recommended_actions_for_lower_roles_say_they_are_not_shown_and_use_kpi_figures(viewer):
    r = ask_for(viewer, "recommended_actions")
    assert functions.recommended_actions(viewer)["rows"] == [] and r["table"] == []
    assert "not shown at your level" in r["parts"]["what_happened"] and {e["source"] for e in r["parts"]["evidence"]} <= {
        "function:recommended_actions", "function:sales_performance", "function:attendance_summary", "kpi.kpi_quality", "kpi.kpi_summary"}


# ---------------------------------------------------------------- recommended_actions
@pytest.mark.parametrize("viewer", LEADERS)
def test_recommended_actions_rank_one_is_explained(viewer):
    top = actions.top_actions(viewer)[0]
    r = ask_for(viewer, "recommended_actions")
    p = r["parts"]
    assert top["title"] in p["what_happened"] and p["recommended_action"] == top["action"]
    assert p["owner"] == f"{top['owner_name']} ({top['owner_code']})"
    assert str(functions.recommended_actions(viewer)["facts"]["count"]) in p["what_happened"]
    assert p["business_impact"]["label"] == ("ESTIMATE" if top["expected_impact"]["kind"] == "ESTIMATE" else None)
    assert any(e["figure"] == "rank_1_action" and e["value"] == top["action_id"] and e["source"] == "actions.top_actions" for e in p["evidence"])
    assert top["problem"] in [e["text"] for e in p["why"]]


@pytest.mark.parametrize("question", ["recommended actions", "what are the next best actions", "top actions", "what should we do about sales"])
def test_recommended_actions_gets_parts_on_its_plain_patterns(question):
    r = ask.ai_ask("GT001", question)
    assert r["source"] == "function:recommended_actions" and list(r["parts"]) == PARTS


def test_a_bare_what_should_i_do_today_stays_with_its_intent():
    r = ask.ai_ask("GT001", "what should I do today")
    assert r["source"].startswith("intent:") and "parts" not in r


def test_no_why_word_routes_to_recommended_actions():
    assert all(name != "recommended_actions" for name, _pattern in functions.WHY_PICK)


def fake_row(**over):
    """A top_actions row with the keys the function and the chain read."""
    row = {"rank": 1, "action_id": "AC000001", "title": "Fix the thing", "problem": "The thing is 7 over.", "evidence": "1,234 of 5,678 and 999",
           "action": "Priya Nair (CH002) fixes it.", "owner_code": "CH002", "owner_name": "Priya Nair", "priority": 1, "due_date": "2026-12-11",
           "expected_impact": {"key": "gap", "value": 7, "unit": "INR", "kind": "FACT", "label": None, "method": None, "caption": "Gap"},
           "kpi": "mjp_adherence", "status": "Open", "task_id": None, "chips": [{"text": "7 days", "kind": "FACT"}], "assignable": True}
    return {**row, **over}


def test_engine_text_the_guard_rejects_is_left_out_and_the_title_stays(monkeypatch):
    monkeypatch.setattr(actions, "top_actions", lambda *a, **k: [fake_row()])
    p = ask.ai_ask("GT001", "recommended actions")["parts"]
    assert [e["text"] for e in p["why"]] == ["The thing is 7 over."]                 # the evidence text holds numbers no figure backs
    assert "Fix the thing" in p["what_happened"] and p["recommended_action"] == "Priya Nair (CH002) fixes it."


def test_when_all_engine_text_is_rejected_the_why_is_the_title_alone(monkeypatch):
    monkeypatch.setattr(actions, "top_actions", lambda *a, **k: [fake_row(problem="It is 4,321 over.")])
    p = ask.ai_ask("GT001", "recommended actions")["parts"]
    assert [e["text"] for e in p["why"]] == ["Action: Fix the thing"]


def test_no_action_today_is_the_cannot_establish_case(monkeypatch):
    monkeypatch.setattr(actions, "top_actions", lambda *a, **k: [])
    p = ask.ai_ask("GT001", "recommended actions")["parts"]
    assert len(p["why"]) == 1 and p["why"][0]["text"].startswith("The data shows what happened but not why")
    assert p["recommended_action"] is None and p["owner"] is None and p["business_impact"] is None


# ---------------------------------------------------------------- billing_conversion
@EVERY
def test_billing_has_no_recommended_action_and_no_owner_for_any_role(viewer):
    p = ask_for(viewer, "billing_conversion")["parts"]
    assert p["recommended_action"] is None and p["owner"] is None


@EVERY
def test_billing_wording_follows_the_conversion(viewer):
    f = functions.billing_conversion(viewer)["facts"]
    p = ask_for(viewer, "billing_conversion")["parts"]
    if f["conversion"] > 1:
        assert functions.CONVERSION_ABOVE_ONE in p["what_happened"] and p["business_impact"] is None
    else:
        assert functions.CONVERSION_ABOVE_ONE not in p["what_happened"] and f"{f['conversion'] * 100:.1f}%" in p["what_happened"]
        assert p["business_impact"] == {"text": f"Rs {f['ordered_value'] - f['invoiced_value']:,} of the ordered value is not invoiced so far this month.",
                                        "label": None}


def stub_billing(monkeypatch, **facts):
    """Make billing_conversion return these facts (and one row) instead of the database's."""
    real = functions.billing_conversion("GT001")
    monkeypatch.setattr(functions, "billing_conversion", lambda viewer, *a, **k: {**real, "facts": {**real["facts"], **facts}})


def test_conversion_below_one_has_a_counted_unlabelled_gap(monkeypatch):
    stub_billing(monkeypatch, ordered_value=1000000, invoiced_value=900000, conversion=0.9)
    p = ask.ai_ask("GT001", "why is conversion low")["parts"]
    assert "a billing conversion of 90.0%" in p["what_happened"] and p["business_impact"]["text"].startswith("Rs 100,000 of the ordered value")
    assert p["business_impact"]["label"] is None and functions.CONVERSION_ABOVE_ONE not in p["what_happened"]


def test_conversion_above_one_uses_the_plain_sentence_exactly(monkeypatch):
    stub_billing(monkeypatch, ordered_value=1000000, invoiced_value=1100000, conversion=1.1)
    p = ask.ai_ask("GT001", "why is conversion low")["parts"]
    assert p["what_happened"].startswith(functions.CONVERSION_ABOVE_ONE) and p["business_impact"] is None
    assert functions.CONVERSION_ABOVE_ONE == ("Invoiced is higher than ordered this month. This is not an error: the definition of billing "
                                              "conversion is still to be confirmed with the manager.")


def test_nothing_ordered_is_the_cannot_establish_case(monkeypatch):
    stub_billing(monkeypatch, ordered_value=0, invoiced_value=0, conversion=None)
    p = ask.ai_ask("GT001", "why is conversion low")["parts"]
    assert "Nothing is ordered so far this month" in p["what_happened"] and p["business_impact"] is None
    assert len(p["why"]) == 1 and p["why"][0]["text"].startswith("The data shows what happened but not why")


def test_outside_app_share_is_a_counted_observation_for_leaders_only(monkeypatch):
    stub_billing(monkeypatch, outside_app_share=0.0415)
    lead = ask.ai_ask("GT001", "why is conversion low")["parts"]
    line = next(e["text"] for e in lead["why"] if "outside the app" in e["text"])
    assert "4.2%" in line and "not a cause" in line and not re.search(r"because|caused|due to|explains|leads to", line)
    assert any(e["figure"] == "outside_app_share" for e in lead["evidence"])
    for viewer in LOWER:
        low = ask_for(viewer, "billing_conversion")
        assert "outside the app" not in low["answer"] and all(e["figure"] != "outside_app_share" for e in low["parts"]["evidence"])


# ---------------------------------------------------------------- cluster_performance
def test_cluster_weakest_report_comes_first_and_is_deterministic():
    res = functions.cluster_performance("GT001")
    weakest = sorted((r for r in res["rows"] if r["achievement_pct"] is not None), key=lambda r: (r["achievement_pct"], r["persona_code"]))
    why = ask_for("GT001", "cluster_performance")["parts"]["why"]
    entry = next(e["text"] for e in why if e["link"] == "entities")
    assert entry.startswith(f"Furthest from target: {weakest[0]['persona_name']} ({weakest[0]['persona_code']})")
    assert ask_for("GT001", "cluster_performance")["parts"]["why"] == why


def test_a_dsr_has_nobody_below_and_gets_the_cannot_establish_case():
    p = ask_for("DS006", "cluster_performance")["parts"]
    assert "You have no one under you to compare." in p["what_happened"] and p["what_happened"].startswith(why_parts.REDUCED_OWN)
    assert len(p["why"]) == 1 and p["why"][0]["text"].startswith("The data shows what happened but not why")
    assert p["business_impact"]["label"] is None


def test_cluster_counts_use_the_singular_for_one_report():
    assert why_parts.plural(1, "direct report") == "1 direct report" and why_parts.plural(2, "direct report") == "2 direct reports"
    assert "1 direct report " in ask_for("RS003", "cluster_performance")["parts"]["what_happened"]


def test_cluster_impact_is_an_estimate_for_leaders_and_counted_for_the_rest():
    assert ask_for("GT001", "cluster_performance")["parts"]["business_impact"]["label"] == "ESTIMATE"
    for viewer in LOWER:
        impact = ask_for(viewer, "cluster_performance")["parts"]["business_impact"]
        assert impact is not None and impact["label"] is None and "invoiced so far this month" in impact["text"]


def test_cluster_with_no_explaining_link_is_the_cannot_establish_case(monkeypatch):
    monkeypatch.setattr(why_parts, "kpi_links", lambda *a, **k: ([], []))
    why = ask_for("GT001", "cluster_performance")["parts"]["why"]
    assert len(why) == 1 and why[0]["text"].startswith("The data shows what happened but not why: I checked planned-visit completion")


# ---------------------------------------------------------------- outlet_coverage
@pytest.mark.parametrize("viewer", ["GT001", "CH002", "RS003", "AS004", "TS004"])
def test_coverage_text_matches_the_function(viewer):
    f = functions.outlet_coverage(viewer)["facts"]
    what = ask_for(viewer, "outlet_coverage")["parts"]["what_happened"]
    assert f"{f['outlets_reached']} of {f['outlets_owned']} outlets" in what and f"coverage {f['coverage'] * 100:.1f}%" in what
    assert f"{f['outlets_not_reached']} have not" in what


def test_a_dsr_has_no_tse_outlets_and_gets_the_cannot_establish_case():
    res = functions.outlet_coverage("DS006")
    p = ask_for("DS006", "outlet_coverage")["parts"]
    assert res["rows"] == [] and res["unavailable"][0] in p["what_happened"] and p["business_impact"] is None
    assert len(p["why"]) == 1 and p["why"][0]["text"].startswith("The data shows what happened but not why")


def test_coverage_estimate_is_for_leaders_and_only_when_a_patch_exists(monkeypatch):
    card = ex.card_facts("GT001")["no_tse_outlets"]
    p = ask_for("GT001", "outlet_coverage")["parts"]
    if card["outlets"]:
        assert p["business_impact"]["label"] == "ESTIMATE" and "a risk, not a loss" in p["business_impact"]["text"]
        assert any(e["source"] == "executive.card_facts(no_tse_outlets)" for e in p["evidence"])
    monkeypatch.setattr(ex, "card_facts", lambda *a, **k: {"no_tse_outlets": {**card, "outlets": 0}, "month_end_forecast": {}})
    impact = ask_for("GT001", "outlet_coverage")["parts"]["business_impact"]
    assert impact["label"] is None and "have had no genuine TSE visit" in impact["text"]
    for viewer in LOWER[:3]:
        assert ask_for(viewer, "outlet_coverage")["parts"]["business_impact"]["label"] is None


def test_coverage_lowest_tse_and_its_market_days_are_named():
    res = functions.outlet_coverage("GT001")
    low = sorted((r for r in res["rows"] if r["coverage"] is not None), key=lambda r: (r["coverage"], r["persona_code"]))[0]
    summ = kpi.kpi_summary("GT001", low["persona_code"])
    why = [e["text"] for e in ask_for("GT001", "outlet_coverage")["parts"]["why"]]
    assert any(t.startswith(f"Lowest coverage: {low['persona_name']} ({low['persona_code']})") for t in why)
    if summ["tse_market_days"] < summ["tse_working_days"]:
        assert any(f"{summ['tse_market_days']} market days of {summ['tse_working_days']} working days" in t for t in why)
        assert any("this is an inference" in t for t in why)


def test_coverage_with_no_explaining_figure_is_the_cannot_establish_case(monkeypatch):
    real = kpi.kpi_summary
    monkeypatch.setattr(kpi, "kpi_summary", lambda *a, **k: {**real(*a, **k), "tse_market_days": 8, "tse_working_days": 8})
    monkeypatch.setattr(kpi, "attendance_counts", lambda *a, **k: [])
    why = ask_for("GT001", "outlet_coverage")["parts"]["why"]
    assert len(why) == 1 and why[0]["text"].startswith("The data shows what happened but not why: I checked market days and absences")


def test_coverage_action_is_the_patch_action_or_null():
    top = [a for a in actions.top_actions("GT001") if a["kpi"] == "no_tse_outlets"]
    p = ask_for("GT001", "outlet_coverage")["parts"]
    assert p["recommended_action"] == (top[0]["title"] if top else None)
    assert p["owner"] == (f"{top[0]['owner_name']} ({top[0]['owner_code']})" if top else None)


# ---------------------------------------------------------------- wording, scope, routing
@BOTH
@EVERY
def test_wording_never_mixes_invoiced_so_far_and_month_end_estimate(name, viewer):
    r = ask_for(viewer, name)
    for block in texts(r) + [r["answer"]]:
        for sentence in re.split(r"(?<=[.;])\s+|\n", block):
            low = sentence.lower()
            assert not ("invoiced so far this month" in low and "month-end estimate" in low), sentence
    impact = r["parts"]["business_impact"]
    if impact and impact["label"] == "ESTIMATE" and name == "cluster_performance":
        assert "month-end estimate" in impact["text"] and "invoiced so far this month" not in impact["text"]


@BOTH
def test_a_ch_never_names_the_other_cluster(name):
    other = {r["persona_name"] for r in fetch("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code IN ('CH001', 'RS001', 'RS002', 'DS001')")}
    answer = ask_for("CH002", name)["answer"]
    assert not any(person in answer for person in other)


@pytest.mark.parametrize("question,name", [("what is the billing conversion", "billing_conversion"), ("what is the outlet coverage", "outlet_coverage"),
                                           ("how is each cluster doing", "cluster_performance")])
def test_a_plain_question_on_the_other_three_still_answers_plain_facts(question, name):
    r = ask.ai_ask("GT001", question)
    assert r["source"] == f"function:{name}" and "parts" not in r and r["tier"] == "rule"


def test_why_questions_reach_the_four_functions_with_parts():
    for question, name in [("why is conversion low", "billing_conversion"), ("why is outlet coverage low", "outlet_coverage"),
                           ("why is one cluster weaker", "cluster_performance")]:
        assert functions.match(question) == name and ask.ai_ask("GT001", question)["source"] == f"function:{name}"
        assert list(ask.ai_ask("GT001", question)["parts"]) == PARTS
