"""A15 checkpoint 1: own-level sales, V_KPI_OUTLETS off the SQL writer, missed outlets (by person and by area),
a refused model combine, whole-company ranking, and the no-visit-note guide line.

Every pattern has a positive test and a "must still be answered the old way" test. Phrasings are written by category.
Figures (DS008 71 of 166, Yelahanka 21, Hebbal 14) are planned minus genuine on completed working days up to 9 Dec,
as agreed with the user; the AS003 sales total is the sum of INVOICE_LINE for the team this month.
"""
import re
from pathlib import Path

import pytest

from ai import ask, rag
from engine._util import fetch, fetch_one

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "policies" / "guide-my-day.md"


def known(viewer, question):
    res = ask._known(viewer, question)
    assert res is not None, (viewer, question)
    return res


# ------------------------------------------------------------------ item 2: "my area" sales means invoiced value
def test_area_manager_total_sales_is_the_team_invoiced_value(test_db):
    res = known("AS003", "what are the total sales of my area")
    assert res["source"].startswith("intent:sales")
    assert "Your team's invoiced value this month is 735,851" in res["answer"] and "34% of target" in res["answer"]


def test_sales_by_area_for_a_cluster_head_still_lists_the_areas(test_db):
    res = known("CH001", "sales by area")
    assert "AS001" in res["answer"] and "AS002" in res["answer"]


def test_a_dsr_sales_text_is_unchanged(test_db):
    res = known("DS006", "what are my total sales")
    assert "Your team's" not in res["answer"] and "invoiced" in res["answer"].lower()


# ------------------------------------------------------------------ item 1: V_KPI_OUTLETS and missed outlets
def test_v_kpi_outlets_is_not_an_allowed_view_for_the_sql_writer(test_db):
    assert "V_KPI_OUTLETS" not in ask.VIEWS and "V_KPI_OUTLETS(" not in ask.SCHEMA
    with pytest.raises(Exception):
        ask.validate_sql("SELECT beat_code, closed_outlets FROM V_KPI_OUTLETS")


def test_outlet_counts_still_answers_from_that_view(test_db):
    res = known("GT001", "how many outlets do we cover")
    assert res["source"] == "intent:outlet_counts" and res["answer"].startswith("1000 outlets in your scope")


def test_the_sql_prompt_says_what_missed_means(test_db):
    prompt = ask._sql_prompt("how many visits were missed", "GT001")
    assert "planned minus genuine" in prompt and "completed days only" in prompt


def test_a_dsr_missed_outlets_this_month(test_db):
    res = known("DS008", "how many outlets did I miss this month")
    assert "71 of 166" in res["answer"] and res["source"] == "intent:missed_outlets"


def test_missed_outlets_by_area_for_one_area_manager(test_db):
    res = known("RS001", "which area has the most missed outlets")
    assert "Yelahanka 21 of 154" in res["answer"] and "Hebbal 14 of 176" in res["answer"]
    assert {r["area"]: r["missed"] for r in res["table"]}["Yelahanka"] == 21


def test_missed_outlets_by_area_for_the_head_lists_every_area(test_db):
    res = known("GT001", "missed outlets by area")
    areas = fetch_one("SELECT COUNT(DISTINCT area) AS n FROM APP.V_KPI_AREA")["n"]
    assert len(res["table"]) == areas and res["table"][0]["missed"] >= res["table"][-1]["missed"]


def test_area_breakdown_is_scoped_to_the_viewer(test_db):
    res = known("AS003", "missed outlets by area")
    assert {r["area"] for r in res["table"]} <= {r["area"] for r in fetch(
        "SELECT DISTINCT k.area FROM APP.V_KPI_AREA k JOIN APP.V_SCOPE s ON s.persona_code = k.persona_code WHERE s.viewer_code = 'AS003'")}


def test_which_outlets_were_skipped_is_still_honest_no_data(test_db):
    assert known("GT001", "which outlets did the team skip")["source"] == "no_data"


def test_outlets_left_today_is_not_taken_as_a_missed_total(test_db):
    res = known("DS008", "how many outlets are left today")
    assert res["source"] != "intent:missed_outlets" and "missed" not in res["answer"].lower()


# ------------------------------------------------------------------ item 5: a model non-answer is no answer
@pytest.mark.parametrize("text", [
    "The text does not answer this question. [docs/policies/escalation.md]",
    "The passages do not provide the number of days. [docs/policies/escalation.md]",
    "There is no information about that in the rules.",
])
def test_refusal_wording_is_detected(text):
    assert rag.REFUSAL.search(text)


@pytest.mark.parametrize("text", [
    "An item open for 48 hours moves to the next manager. [docs/policies/escalation.md]",
    "Check-in is not allowed until the plan is approved. [docs/policies/beat-plan.md]",
])
def test_ordinary_answers_are_not_taken_for_refusals(text):
    assert not rag.REFUSAL.search(text)


def _close():
    return [{"file": "docs/policies/escalation.md", "text": "An escalated item open for 48 hours moves up."},
            {"file": "docs/policies/beat-plan.md", "text": "A changed plan waits for approval."}]


def test_a_refused_combine_is_not_cited(monkeypatch):
    monkeypatch.setattr(rag.llm, "complete", lambda p, s=None: "The text does not answer this. [docs/policies/escalation.md]")
    assert rag._combine("what happens after 48 hours", _close()) is rag.REFUSED


def test_a_normal_combine_still_cites(monkeypatch):
    monkeypatch.setattr(rag.llm, "complete", lambda p, s=None: "It moves up to the next manager. [docs/policies/escalation.md]")
    text, file = rag._combine("what happens after 48 hours", _close())
    assert file == "docs/policies/escalation.md" and "next manager" in text


# ------------------------------------------------------------------ item 3: whole company means the whole scope
def test_whole_company_ranking_covers_everyone_in_scope(test_db):
    res = known("GT001", "which person has the lowest score in the whole company")
    assert "everyone in your team" in res["answer"] and "DS008" in res["answer"].split(";")[0]


def test_plain_weakest_still_ranks_direct_reports(test_db):
    res = known("GT001", "who is the weakest")
    assert "DS008" not in res["answer"].split(";")[0]


def test_cluster_ranking_is_unchanged(test_db):
    res = known("GT001", "which cluster has the weakest score")
    assert re.search(r"CH00[12]", res["answer"])


def test_a_dsr_asking_overall_still_gets_nobody_under_you(test_db):
    res = known("DS006", "who is the worst overall")
    assert "no one" in res["answer"].lower() or "nobody" in res["answer"].lower() or "under you" in res["answer"].lower()


# ------------------------------------------------------------------ the guide line
def test_the_guide_says_there_is_no_visit_note_feature():
    text = GUIDE.read_text(encoding="utf-8")
    assert "no visit-note feature" in text
    assert 100 <= len(text.split()) <= 320 and "Written from:" in text


def test_the_page_really_has_no_free_text_box():
    page = (Path(__file__).resolve().parent.parent / "pages" / "1_My_Day.py").read_text(encoding="utf-8")
    assert "text_input" not in page and "text_area" not in page


def test_a_note_question_finds_the_my_day_guide():
    res = ask._guide_answer("where can I type a note for a visit")
    assert res is not None and "guide-my-day" in res["source"]
