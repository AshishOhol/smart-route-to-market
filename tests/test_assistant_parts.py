"""The six-part answer in the floating assistant (core/assistant_parts.py, put around assistant_panel.draw_reply by core/ui.py).

Real answers come from ask.ai_ask on a temporary database (no model is called); the shapes that data cannot produce on demand
(a null part, a label, a banner, a very long text) are written by hand in the CONTRACT 3.14 shape.
"""
import inspect
import re
from html import unescape

import pytest
from streamlit.testing.v1 import AppTest

from ai import ask, assistant_panel, llm
from core import assistant_parts, ui

BANNER = "Not certified: written by the AI model"
PERSONAS = {"GT001": "GT", "CH001": "CH", "RS001": "RSM", "AS001": "ASM", "TS004": "TSE", "DS006": "DSR"}
SALES, ATTENDANCE = ui.WHY_CHIPS
NEWER = {"billing_conversion": "Why is billing conversion low?", "cluster_performance": "Why is my cluster behind?",
         "outlet_coverage": "Why is coverage low?", "recommended_actions": "What are the recommended actions?"}


def never(prompt, system=None):
    raise AssertionError("the LLM must not be called here")


@pytest.fixture(autouse=True)
def original_draw_reply(monkeypatch):
    """Put draw_reply back after each test, so the wrapper is installed afresh."""
    monkeypatch.setattr(assistant_panel, "draw_reply", assistant_panel.draw_reply)


@pytest.fixture
def answers(fresh_db, monkeypatch):
    """ai_ask on a private database."""
    monkeypatch.setattr(llm, "complete", never)
    return ask.ai_ask


def script():
    """One chat answer, drawn the way the floating assistant draws it."""
    import streamlit as st
    from ai import assistant_panel
    from core import ui
    ui.install_parts_drawing(assistant_panel)
    assistant_panel.draw_reply(st.session_state["res"])


def drawn(res: dict) -> AppTest:
    at = AppTest.from_function(script, default_timeout=60)
    at.session_state["res"] = res
    at.run()
    assert not at.exception, at.exception
    return at


def html_of(at) -> str:
    """Every st.html body, without its style block."""
    return "".join(re.sub(r"<style>.*?</style>", "", h.proto.body, flags=re.S) for h in at.get("html"))


def headings(at) -> list:
    return [re.sub(r"<.*", "", part).strip() for part in html_of(at).split('<div class="ap-h">')[1:]]


def boxes(at) -> list:
    return [e.label for e in at.expander]


def by_class(at, name: str) -> list:
    return [unescape(x) for x in re.findall(rf'<(?:div|span) class="(?:ap-tag )?{name}">(.*?)</', html_of(at))]


def six(**changes) -> dict:
    """A result in the CONTRACT 3.14 B shape, written by hand."""
    parts = {"what_happened": "Sales are behind.",
             "why": [{"link": "outcome", "tag": "observed", "text": "Seen in the data."},
                     {"link": "issue", "tag": "plausible", "text": "An inference."}],
             "business_impact": {"text": "Rs 1,000 is at risk.", "label": "ESTIMATE"},
             "recommended_action": "Visit the outlets.", "owner": "Priya Nair (CH002)",
             "evidence": [{"figure": "invoiced_value", "value": 1234567, "source": "function:sales_performance", "window": "1 Dec to 10 Dec"}]}
    parts.update(changes)
    return {"answer": "joined text", "table": [{"a": 1}], "sql": None, "source": "function:sales_performance", "tier": "rule",
            "parts": parts, "sources": [{"id": "S1"}], "highlights": []}


# ---- the wrapper ---------------------------------------------------------------------------------------------------
def test_lane_a_still_draws_every_turn_through_draw_reply():
    message = ("ai.assistant_panel no longer draws its turns with draw_reply: the six-part answer and the 'Not certified' strip "
               "are silently off (core/ui.py: install_parts_drawing)")
    assert callable(getattr(assistant_panel, "draw_reply", None)), message
    assert inspect.getsource(assistant_panel.render_chat).count("draw_reply(") == 2, message     # saved turns and the new one


def test_the_wrapper_is_installed_once_and_a_module_without_draw_reply_is_left_alone():
    ui.install_parts_drawing(assistant_panel)
    once = assistant_panel.draw_reply
    ui.install_parts_drawing(assistant_panel)
    assert once.draws_parts and assistant_panel.draw_reply is once
    import types
    stub = types.ModuleType("stub")
    ui.install_parts_drawing(stub)
    assert not hasattr(stub, "draw_reply")


# ---- the layout ----------------------------------------------------------------------------------------------------
def test_gt001_gets_the_full_chain(answers):
    res = answers("GT001", SALES)
    at = drawn(res)
    assert headings(at) == ["What happened", "Why", "Business impact", "Recommended action", "Owner"]
    assert by_class(at, "ap-estimate") == ["ESTIMATE"] and res["parts"]["business_impact"]["label"] == "ESTIMATE"
    assert by_class(at, "ap-reduced") == [] and res["parts"]["owner"] in unescape(html_of(at))
    assert boxes(at) == [f"Evidence ({len(res['parts']['evidence'])})", "Sources"]
    assert [e.proto.expanded for e in at.expander] == [False, False]                    # both closed
    text = unescape(html_of(at))
    assert text.count("function:sales_performance · Fixed rule, not recomputed") == 1 and text.count("not recomputed") == 1
    assert "Target achieved</b> · " in text and "%" in text and "Invoiced so far</b> · ₹" in text


@pytest.mark.parametrize("viewer,own", [("DS006", True), ("TS004", False)])
def test_the_reduced_chain_has_no_action_and_owner_and_the_sentence_is_small_and_grey(answers, viewer, own):
    res = answers(viewer, SALES)
    at = drawn(res)
    assert res["parts"]["recommended_action"] is None and res["parts"]["owner"] is None
    assert "Recommended action" not in headings(at) and "Owner" not in headings(at) and "ap-quiet" not in html_of(at)
    note = by_class(at, "ap-reduced")
    assert len(note) == 1 and note[0].startswith("This is a reduced chain: it uses your " + ("own" if own else "team's"))
    assert unescape(html_of(at)).count("This is a reduced chain") == 1
    assert by_class(at, "ap-estimate") == []


def test_each_why_line_carries_the_tag_of_its_entry(answers):
    res = answers("GT001", SALES)
    tags = [e["tag"] for e in res["parts"]["why"]]
    at = drawn(res)
    assert len(by_class(at, "ap-observed")) == tags.count("observed") > 0
    assert len(by_class(at, "ap-plausible")) == tags.count("plausible")
    made = drawn(six())
    assert by_class(made, "ap-observed") == ["observed"] and by_class(made, "ap-plausible") == ["plausible"]
    assert "text-transform:uppercase" in assistant_parts.CSS                         # shown as OBSERVED and PLAUSIBLE


def test_estimate_shows_only_when_the_part_is_labelled():
    assert by_class(drawn(six()), "ap-estimate") == ["ESTIMATE"]
    counted = drawn(six(business_impact={"text": "Rs 1,000 is still to be invoiced.", "label": None}))
    assert by_class(counted, "ap-estimate") == [] and "Business impact" in headings(counted)


def test_the_banner_shows_only_when_the_result_has_one():
    assert ask.MODEL_BANNER == BANNER
    plain = {"answer": "Model text.", "table": [], "sql": "SELECT 1", "source": "sql", "tier": "model"}
    assert by_class(drawn(plain), "ap-banner") == [] and by_class(drawn(six()), "ap-banner") == []
    at = drawn({**plain, "banner": BANNER})
    assert by_class(at, "ap-banner") == [BANNER]
    assert [m.value for m in at.markdown] == ["Model text."]                          # the usual drawing is still under it
    assert at.get("html")[0].proto.body.count("ap-banner") and BANNER in at.get("html")[0].proto.body      # first thing drawn
    with_sources = drawn({**plain, "banner": BANNER, "sources": [{"id": "S1", "tier": "model", "checked": True}], "highlights": []})
    assert by_class(with_sources, "ap-banner") == [BANNER] and boxes(with_sources) == ["Sources"]


def test_no_table_is_drawn_and_used_table_html_is_never_called(answers, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("used_table_html must not be called for a six-part answer")
    res = answers("GT001", SALES)
    assert res["table"] and res["sources"][0]["rows"]                                  # there are rows that could make a table
    monkeypatch.setattr(ui, "used_table_html", forbidden)
    at = drawn(res)
    assert "<table" not in html_of(at) and not at.dataframe and not at.table


def test_an_answer_without_parts_is_drawn_as_before(answers):
    at = drawn({"answer": "Plain words.", "table": [], "sql": None, "source": "intent:x"})
    assert [m.value for m in at.markdown] == ["Plain words."] and "ap-h" not in html_of(at)
    res = answers("GT001", "How is my team doing?")                                    # a real fixed-rule answer
    assert "parts" not in res
    old = drawn(res)
    assert "ap-h" not in html_of(old) and "ai-text" in html_of(old)
    refused = drawn({"error": "Type a question first"})
    assert [e.value for e in refused.error] == ["Type a question first"]


@pytest.mark.parametrize("function", NEWER)
def test_the_four_newer_functions_draw_their_parts(answers, function):
    res = answers("GT001", NEWER[function])
    assert res["source"] == f"function:{function}" and res.get("parts"), function
    at = drawn(res)
    assert headings(at)[:2] == ["What happened", "Why"] and boxes(at)[-1] == "Sources"
    assert f"function:{function}" in html_of(at) and "<table" not in html_of(at)


def test_a_null_part_is_left_out():
    at = drawn(six(business_impact=None, recommended_action=None, owner=None))
    assert headings(at) == ["What happened", "Why"] and "ap-quiet" not in html_of(at)
    assert "None" not in html_of(at)
    assert headings(drawn(six(what_happened=None, why=[], owner=None))) == ["Business impact", "Recommended action"]
    assert boxes(drawn(six(evidence=[]))) == ["Sources"]


def test_a_very_long_text_is_drawn_whole_and_wraps():
    long = "word " * 800 + "x" * 2000
    at = drawn(six(what_happened=long, recommended_action=long))
    assert unescape(html_of(at)).count("x" * 2000) == 2 and "overflow-wrap:anywhere" in assistant_parts.CSS


def test_text_from_the_data_is_escaped():
    at = drawn(six(what_happened="<script>alert(1)</script> & more"))
    assert "<script>" not in html_of(at) and "&lt;script&gt;" in html_of(at)


def test_evidence_labels_and_formats():
    shown = assistant_parts.figure_value
    assert shown("achievement_pct", 0.5714) == "57.1%" and shown("coverage", 1) == "100.0%"
    assert shown("target_value", 12048600) == "₹12,048,600" and shown("bills", 1234.0) == "1,234"
    assert shown("rank_1_action", "AC1") == "AC1" and shown("conversion", None) == "No data"
    assert assistant_parts.figure_label("rank_3_action") == "Top action 3"
    assert assistant_parts.figure_label("a_new_key") == "A new key"
    assert assistant_parts.SHARES.isdisjoint(assistant_parts.RUPEES)


@pytest.mark.parametrize("viewer", PERSONAS)
def test_both_why_chips_get_a_six_part_answer_for_every_role_and_every_figure_has_its_words(answers, viewer):
    for question, function in ((SALES, "sales_performance"), (ATTENDANCE, "attendance_summary")):
        res = answers(viewer, question)
        assert res["source"] == f"function:{function}" and res.get("parts"), (viewer, question)
        assert [e["figure"] for e in res["parts"]["evidence"]
                if e["figure"] not in assistant_parts.LABELS and not e["figure"].startswith("rank_")] == []
        drawn(res)


@pytest.mark.parametrize("function", NEWER)
@pytest.mark.parametrize("viewer", PERSONAS)
def test_every_evidence_figure_of_the_newer_functions_has_its_words(answers, viewer, function):
    parts = answers(viewer, NEWER[function]).get("parts") or {}
    unknown = [e["figure"] for e in parts.get("evidence", [])
               if e["figure"] not in assistant_parts.LABELS and not e["figure"].startswith("rank_")]
    assert unknown == []


# ---- in the chat ---------------------------------------------------------------------------------------------------
def body():
    import streamlit as st
    from core import ui
    ui._assistant_body(st.session_state["user"])


def test_a_why_chip_shows_the_six_parts_in_the_chat_and_the_turn_is_unchanged(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", never)
    at = AppTest.from_function(body, default_timeout=60)
    at.session_state["user"] = {"persona_code": "GT001", "role": "GT"}
    at.run()
    next(b for b in at.button if b.label == SALES).click().run()
    assert not at.exception and not at.error
    turn = at.session_state["asst_chat_GT001"][0]
    assert set(turn) == {"question", "res"} and turn["question"] == SALES and turn["res"]["parts"]
    assert [m.name for m in at.chat_message] == ["user", "assistant"] and "What happened" in headings(at)
    assert "Why are sales" in " ".join(m.value for m in at.markdown) and "Recommended action:" not in " ".join(m.value for m in at.markdown)
    at.run()                                                                          # a redraw of the saved turn
    assert "What happened" in headings(at)
