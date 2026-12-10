"""AI source panel (core/ui.py) and its use on pages/6_AI.py: pointer dots, source line, used-rows table, collapsed logic."""
import re
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from core import charts, ui

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "6_AI.py")
ROLE = {"GT001": "GT", "CH001": "CH", "CH002": "CH"}

SOURCE = {"id": "S1", "tier": "certified", "path": "engine/kpi.py", "view": "V_KPI_SUMMARY",
          "base_tables": ["V_DSR_DAY", "HIERARCHY_MASTER"], "logic": "Score = days at target / completed days.",
          "sql": "SELECT persona_code, score_pct\nFROM APP.V_KPI_SUMMARY ...", "guide_file": None, "checked": True,
          "reconciled": True, "columns": ["persona_code", "persona_name", "score_pct", "genuine_done", "planned_done", "x"],
          "row_key": "persona_code",
          "rows": [{"persona_code": c, "persona_name": f"Name {c}", "score_pct": 0.5, "genuine_done": 10, "planned_done": 20, "x": 1}
                   for c in ("DS001", "DS002", "DS003", "DS004", "DS005", "DS006", "DS007", "DS008")]}
POINTERS = [{"text": "DS005 is at 50% of days on target.", "status": "verified", "source_id": "S1",
             "cells": [{"row": "DS005", "col": "score_pct"}]},
            {"text": "DS002 did 10 genuine visits.", "status": "not_verified", "source_id": "S1",
             "cells": [{"row": "DS002", "col": "genuine_done"}]},
            {"text": "DS007 missed 75% of plans.", "status": "withheld", "source_id": "S1",
             "cells": [{"row": "DS007", "col": "score_pct"}]}]


def tds(html: str) -> list:
    """Rows of the rendered table as lists of (cell html)."""
    return [re.findall(r"<td[^>]*>.*?</td>", row) for row in re.findall(r'<tr class="used">(.*?)</tr>', html)]


# ---------------------------------------------------------------- the table: only used rows, matched by key
def test_cells_are_matched_by_row_key_and_column_never_by_text():
    marks = ui.cell_marks([{"index": 0, "source_id": "S1", "cells": [{"row": "DS005", "col": "score_pct"}]}], "S1")
    html = ui.used_table_html(SOURCE, marks)
    rows = tds(html)
    assert len(rows) == 1 and "DS005" in rows[0][0]                  # every row has score 0.5: only DS005 is shown
    coloured = [c for c in rows[0] if "background" in c]
    assert len(coloured) == 1 and "0.5" in coloured[0] and "<sup>1</sup>" in coloured[0]
    assert ui.colour(0)[1] in coloured[0]


def test_the_table_keeps_at_most_six_rows_and_five_columns_key_and_used_columns_first():
    cells = [{"row": f"DS00{i}", "col": "planned_done"} for i in range(1, 9)]
    html = ui.used_table_html(SOURCE, ui.cell_marks([{"index": 0, "source_id": "S1", "cells": cells}], "S1"))
    heads = re.findall(r"<th[^>]*>(.*?)</th>", html)
    assert len(tds(html)) == 6 and len(heads) == 5
    assert heads == ["persona_code", "persona_name", "score_pct", "genuine_done", "planned_done"]   # source order, "x" cut
    xs = ui.used_table_html(SOURCE, ui.cell_marks([{"index": 0, "source_id": "S1", "cells": [{"row": "DS001", "col": "x"}]}], "S1"))
    assert re.findall(r"<th[^>]*>(.*?)</th>", xs) == ["persona_code", "persona_name", "score_pct", "genuine_done", "x"]
    assert '<th class="used">planned_done</th>' in html and '<th class="">persona_code</th>' in html


def test_each_pointer_keeps_its_own_colour_by_order():
    refs = [{"index": 0, "source_id": "S1", "cells": [{"row": "DS005", "col": "score_pct"}]},
            {"index": 1, "source_id": "S1", "cells": [{"row": "DS002", "col": "genuine_done"}]}]
    html = ui.used_table_html(SOURCE, ui.cell_marks(refs, "S1"))
    assert ui.colour(0)[1] in html and ui.colour(1)[1] in html
    assert len(ui.POINTER_COLOURS) == 4 and ui.colour(4) == ui.colour(0)


# ---------------------------------------------------------------- source line and pointers
def test_source_line_names_view_tables_tier_and_badge_only_when_checked():
    line = ui.source_line_html(SOURCE)
    assert "V_KPI_SUMMARY" in line and "built from V_DSR_DAY, HIERARCHY_MASTER" in line and "Certified rule" in line
    assert "checked" in line
    model = ui.source_line_html({**SOURCE, "tier": "model", "checked": False})
    assert "Model-written query, not certified" in model and "src-badge" not in model
    assert "src-badge" not in ui.source_line_html({**SOURCE, "checked": "yes"})


def test_a_guide_shows_only_its_file_name():
    line = ui.source_line_html({"id": "G", "tier": "guide", "guide_file": "geo_fence.md", "view": "V_X"})
    assert "geo_fence.md" in line and "Guide" in line and "V_X" not in line


def test_a_withheld_pointer_never_shows_a_number():
    html = ui.pointer_html(2, POINTERS[2])
    text = re.sub(r"<[^>]+>", "", html).removeprefix("3")             # the dot's own pointer number is not a figure
    assert "Could not verify" in text and not re.search(r"\d", text)


def test_a_not_verified_pointer_keeps_its_figure_with_a_note():
    html = ui.pointer_html(1, POINTERS[1])
    assert "10 genuine visits" in html and "(not verified)" in html


def test_highlights_tint_the_answer_numbers_and_never_match_inside_markup():
    html = ui.highlight_html("DS005 scored 1 of 1 <days>", [{"text": "1", "source_id": "A1"}, {"text": "1", "source_id": "A1"}])
    assert html.count("<sup>1</sup>") == 1 and html.count("<sup>2</sup>") == 1 and "&lt;days&gt;" in html


# ---------------------------------------------------------------- the mock is off unless asked for
def test_the_mock_is_off_by_default(monkeypatch):
    monkeypatch.delenv("SRTM_MOCK_SOURCES", raising=False)
    assert not charts.mock_sources_on()
    monkeypatch.setenv("SRTM_MOCK_SOURCES", "1")
    assert charts.mock_sources_on()


def test_mock_summary_uses_real_engine_rows(fresh_db):
    from engine import kpi
    res = charts.mock_summary("CH002", {"bullets": ["a", "b", "c", "d"]})
    assert [r["persona_code"] for r in res["sources"][0]["rows"]] == [r["persona_code"] for r in kpi.kpi_people("CH002", "DSR")]
    assert [p["status"] for p in res["pointers"]] == ["verified", "verified", "not_verified", "withheld"]


# ---------------------------------------------------------------- the page
@pytest.fixture
def page(fresh_db, monkeypatch):
    stub = types.ModuleType("core.auth")
    stub.require_login = lambda roles=None: st.stop() if st.session_state.get("persona_code") is None else None
    monkeypatch.setitem(sys.modules, "core.auth", stub)
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "- Coach the lowest scoring DSRs first.")
    monkeypatch.delenv("SRTM_MOCK_SOURCES", raising=False)

    def run(persona, summary=None, answer=None):
        import ai.ask
        import ai.summary
        if summary is not None:
            monkeypatch.setattr(ai.summary, "ai_summary_cached", lambda viewer: summary)
        if answer is not None:
            monkeypatch.setattr(ai.ask, "ai_ask", lambda viewer, question: answer)
        at = AppTest.from_file(PAGE, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = persona, ROLE[persona]
        return at.run()
    return run


def htmls(at) -> str:
    return " ".join(h.proto.body for h in at.get("html"))


def saved(**extra) -> dict:
    return {"bullets": ["Coach the lowest scoring DSRs first."], "numbers": {"dsrs": {}},
            "generated_at": "2026-12-10 09:00", "cached": True, "fallback": False, **extra}


def test_a_saved_summary_without_sources_shows_nothing_extra(page):
    at = page("GT001", summary=saved())
    assert not at.exception and not at.error
    assert [m.value for m in at.markdown if m.value.startswith("- ")] == ["- Coach the lowest scoring DSRs first."]
    assert "How this was calculated" not in [e.label for e in at.expander]
    assert '<table class="src-tab"' not in htmls(at)


@pytest.mark.parametrize("persona", ["GT001", "CH001", "CH002"])
def test_pointers_show_dots_source_line_used_rows_and_collapsed_logic(page, persona):
    at = page(persona, summary=saved(pointers=POINTERS, sources=[SOURCE]))
    assert not at.exception and not at.error
    html = htmls(at)
    assert html.count('class="dot"') == 3 and "Could not verify" in html and "(not verified)" in html
    assert "DS007 missed 75%" not in html                                   # the withheld figure is never shown
    assert "built from V_DSR_DAY, HIERARCHY_MASTER" in html and "Certified rule" in html
    table = re.search(r'<table class="src-tab">.*?</table>', html).group(0)
    assert len(tds(table)) == 2 and "DS007" not in table                    # used rows only (the withheld one is out)
    logic = [e for e in at.expander if e.label == "How this was calculated"]
    assert len(logic) == 1 and not logic[0].proto.expanded
    assert [c.value for c in logic[0].code] == [SOURCE["sql"]]


def test_one_source_line_per_distinct_source(page):
    second = {**SOURCE, "id": "S2", "view": "V_KPI_SALES", "tier": "model", "checked": False}
    pointers = POINTERS[:2] + [{**POINTERS[0], "source_id": "S2"}]
    html = htmls(page("GT001", summary=saved(pointers=pointers, sources=[SOURCE, second])))
    assert html.count('class="src"') >= 2 and "V_KPI_SALES" in html and "Model-written query, not certified" in html


def test_an_answer_with_sources_highlights_and_hides_the_full_sql(page):
    answer = {"answer": "DS005 has a score of 50%.", "table": [{"persona_code": "DS005", "score_pct": 0.5}],
              "sql": "SELECT ... FULL QUERY", "source": "sql",
              "sources": [{**SOURCE, "tier": "model", "checked": False}],
              "highlights": [{"text": "50%", "source_id": "S1", "cells": [{"row": "DS005", "col": "score_pct"}]}]}
    at = page("GT001", answer=answer)
    at.text_input(key="ai_question").input("What is the score of DS005?")
    next(b for b in at.button if b.key == "ai_ask_button").click().run()
    assert not at.exception and not at.error
    html = htmls(at)
    assert "50%<sup>1</sup>" in html and "Model-written query, not certified" in html and 'class="src-badge"' not in html
    assert "Show SQL" not in [e.label for e in at.expander]
    assert all("FULL QUERY" not in c.value for c in at.code)


def test_a_guide_answer_shows_only_the_file_name(page):
    answer = {"answer": "Check in within 100 m.", "table": [], "sql": None, "source": "rag:geo_fence.md",
              "sources": [{"id": "G1", "tier": "guide", "guide_file": "geo_fence.md"}], "highlights": []}
    at = page("CH002", answer=answer)
    at.text_input(key="ai_question").input("What is the geo-fence rule?")
    next(b for b in at.button if b.key == "ai_ask_button").click().run()
    html = htmls(at)
    assert not at.exception and "geo_fence.md" in html and '<table class="src-tab"' not in html
    assert "How this was calculated" not in [e.label for e in at.expander]


def test_every_score_level_shows_the_source_line(page):
    at = page("GT001", summary=saved())
    assert "V_KPI_SUMMARY" in htmls(at)
    next(b for b in at.button if b.key == "drill_open_saved_0_CH002").click().run()
    assert not at.exception and "V_KPI_SUMMARY" in htmls(at) and "Certified rule" in htmls(at)


def test_with_the_mock_on_the_page_labels_the_sample_and_draws_the_panel(page, monkeypatch):
    monkeypatch.setenv("SRTM_MOCK_SOURCES", "1")
    at = page("CH002", summary=saved(bullets=["a", "b", "c", "d"]))
    assert not at.exception and not at.error
    assert any("sample data" in c.value for c in at.caption)
    assert htmls(at).count('class="dot"') == 4 and '<table class="src-tab"' in htmls(at)


def test_the_missed_target_case_colours_the_ds008_row_and_its_cells(page, monkeypatch):
    monkeypatch.setenv("SRTM_MOCK_SOURCES", "1")
    at = page("GT001", summary=saved())
    at.text_input(key="ai_question").input("Who missed their target this week?")
    next(b for b in at.button if b.key == "ai_ask_button").click().run()
    assert not at.exception and not at.error
    html = htmls(at)
    assert "66%<sup>1</sup>" in html and "DS008<sup>2</sup>" in html and "1 day<sup>3</sup>" in html
    assert "V_DSR_DAY" in html and "built from VISIT_LOG" in html and "Certified rule" in html
    assert not [c for c in at.caption if c.value.startswith("Source: intent")]       # the plain line is replaced
    table = next(t for t in re.findall(r'<table class="src-tab">.*?</table>', html) if "genuine_visits" in t)
    row = tds(table)                                                     # the answer's table (the summary has its own)
    assert len(row) == 1 and "DS008" in row[0][0]
    for text, index in (("13", 1), ("17", 0), ("52", 2)):                            # each cell in its figure's colour
        cell = next(c for c in row[0] if f">{text}<sup>" in c)
        assert ui.colour(index)[1] in cell and f"<sup>{index + 1}</sup>" in cell
    assert "planned" in table and ">25<" in table and 'style' not in next(c for c in row[0] if ">25<" in c)
    logic = [e for e in at.expander if e.label == "How this was calculated"]
    assert len(logic) == 2 and "66%" in logic[-1].caption[0].value and not logic[-1].proto.expanded   # summary + answer
