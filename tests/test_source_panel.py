"""AI source panel (core/ui.py) on pages/6_AI.py, driven by the CONTRACT 3.10 addendum A16 shape.

Fixtures are plain dicts shaped like the contract and like the real ai_summary / ai_ask output; no model is called.
"""
import re
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import llm
from core import ui

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "6_AI.py")
ROLE = {"GT001": "GT", "CH001": "CH", "CH002": "CH"}
SCORE_TABLES = ["CORE.ATTENDANCE_LOG", "CORE.CONFIG_THRESHOLD", "CORE.HIERARCHY_MASTER"]


def source(sid, view, columns, rows, tier="certified", reconciled="re-derivation", **extra) -> dict:
    """A source exactly as CONTRACT A16 lists it (path rule)."""
    return {"id": sid, "tier": tier, "path": "rule", "view": view, "base_tables": SCORE_TABLES,
            "logic": f"How {view} is counted.", "sql": None, "guide_file": None, "checked": True,
            "reconciled": reconciled, "columns": columns, "row_key": "persona_code", "rows": rows, **extra}


# GT001's real summary (ai.summary.fact_items + provenance on the demo data), trimmed to three fact bullets + one action line.
BULLETS = ["Team score 81.5% of days at target, above the 66% target (average of the scores directly under you), "
           "about flat (0.1 points) since the previous day.",
           "Lowest DSR: DS008 (Basava Raj) at 16.7%, 1 of 6 days at target.",
           "Open items: plans pending approval 1, open escalations 0.",
           "Coach the lowest scoring DSRs first."]
SOURCES = [source("S1", "V_KPI_SUMMARY", ["persona_code", "score_pct", "score_trend_pts"],
                  [{"persona_code": "GT001", "score_pct": 81.5, "score_trend_pts": -0.1}]),
           source("S2", "V_KPI_SUMMARY", ["persona_code", "score_pct", "score_days_met", "score_days"],
                  [{"persona_code": "DS008", "score_pct": 16.7, "score_days_met": 1, "score_days": 6}]),
           source("S3", "V_KPI_OPEN", ["persona_code", "pending_plans", "open_escalations"],
                  [{"persona_code": "GT001", "pending_plans": 1, "open_escalations": 0}], reconciled="independent")]


def pointer(bullet, text, sid, *cells, verified="re-derivation") -> dict:
    return {"bullet": bullet, "text": text, "source_id": sid,
            "cells": [{"row": r, "col": c, "verified": verified} for r, c in cells]}


POINTERS = [pointer(0, "81.5%", "S1", ("GT001", "score_pct")), pointer(0, "0.1", "S1", ("GT001", "score_trend_pts")),
            pointer(1, "16.7%", "S2", ("DS008", "score_pct")),
            pointer(1, "1 of 6", "S2", ("DS008", "score_days_met"), ("DS008", "score_days")),
            pointer(2, "1", "S3", ("GT001", "pending_plans"), verified="independent"),
            pointer(2, "0", "S3", ("GT001", "open_escalations"), verified="independent")]


def plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def tds(table: str) -> list:
    return [re.findall(r"<td[^>]*>.*?</td>", row) for row in re.findall(r"<tr class=\"[^\"]*\">(.*?)</tr>", table)]


def tables(html: str) -> list:
    return re.findall(r'<table class="src-tab">.*?</table>', html)


# ---------------------------------------------------------------- tiers and reconciled words
@pytest.mark.parametrize("tier,words", [("certified", "Certified rule"), ("rule", "Fixed rule, not recomputed"),
                                        ("model", "Model-written query, not certified"), ("guide", "Guide")])
def test_every_contract_tier_has_plain_words(tier, words):
    assert ui.tier_words(tier) == words


def test_rule_is_never_called_certified():
    line = ui.source_line_html(source("S1", "V_DSR_DAY", [], [], tier="rule", reconciled="none"))
    assert "Fixed rule, not recomputed" in line and "Certified" not in line and "not recomputed" in line


def test_an_unknown_tier_or_reconciled_value_is_written_as_plain_text():
    line = ui.source_line_html(source("S1", "V_X", [], [], tier="experimental", reconciled="partly"))
    assert "experimental" in line and "partly" in line
    assert ui.tier_words(None) == "Unknown tier"


@pytest.mark.parametrize("value,words", [("independent", "recomputed independently"),
                                         ("re-derivation", "recomputed with the same logic"), ("none", "not recomputed"),
                                         ("not_verified", "the check could not run"), ("mismatch", "did not match")])
def test_the_five_reconciled_values_in_words(value, words):
    assert words in ui.source_line_html(source("S1", "V_KPI_SUMMARY", [], [], reconciled=value))


def test_source_line_view_tables_and_checked_badge_only_when_true():
    line = ui.source_line_html(SOURCES[0])
    assert line.startswith('<div class="src">Source: <code>V_KPI_SUMMARY</code> ← <code>V_DSR_DAY</code>')
    assert "tables <code>ATTENDANCE_LOG</code>" in line and 'class="src-badge"' in line   # same chain as the Score tab
    assert 'class="src-badge"' not in ui.source_line_html({**SOURCES[0], "checked": False})


def test_a_guide_names_its_file_only():
    line = ui.source_line_html({"id": "S1", "tier": "guide", "path": "guide", "view": None, "base_tables": [],
                                "guide_file": "docs/policies/geofence.md", "checked": True, "reconciled": "none"})
    assert "docs/policies/geofence.md" in line and "Guide" in line and "built from" not in line


# ---------------------------------------------------------------- the table: matched by row key + column
def test_cells_are_matched_by_row_key_and_column_never_by_text():
    rows = [{"persona_code": "DS005", "missed": 39}, {"persona_code": "DS006", "missed": 39}]   # same value twice
    src = source("S1", "V_DSR_DAY", ["persona_code", "missed"], rows)
    html = ui.used_table_html(src, {("DS006", "missed"): 0})
    first, second = tds(html)
    assert "background" not in first[1] and ui.colour(0)[1] in second[1] and '<tr class="used">' in html


def test_composite_row_key_matches_person_and_day():
    rows = [{"persona_code": "DS008", "plan_date": "2026-12-09", "planned": 25, "genuine_visits": 13, "target": 17,
             "completion_pct": 52.0}]
    src = {**source("S1", "V_DSR_DAY", list(rows[0]), rows), "row_key": "persona_code|plan_date"}
    marks = ui.cell_marks([{"index": 0, "source_id": "S1", "cells": [
        {"row": "DS008|2026-12-09", "col": c, "verified": "independent"} for c in ("genuine_visits", "target")]}], "S1")
    html = ui.used_table_html(src, marks)
    heads = re.findall(r"<th[^>]*>(.*?)</th>", html)
    assert heads[:2] == ["persona_code", "plan_date"] and {"genuine_visits", "target"} <= set(heads)
    coloured = [plain(c) for c in tds(html)[0] if "background" in c]
    assert coloured == ["13", "17"]                                       # colour only: no dot number inside a cell


def test_at_most_six_rows_and_five_columns_with_the_key_and_used_columns_kept():
    rows = [{"persona_code": f"DS00{i}", "a": i, "b": i, "c": i, "d": i, "e": i} for i in range(1, 9)]
    html = ui.used_table_html(source("S1", "V", ["persona_code", "a", "b", "c", "d", "e"], rows), {("DS001", "e"): 0})
    assert len(tds(html)) == 6 and re.findall(r"<th[^>]*>(.*?)</th>", html) == ["persona_code", "a", "b", "c", "e"]


def test_a_mismatched_source_hides_figures_that_no_shown_pointer_carries():
    src = source("S1", "V_KPI_QUALITY", ["persona_code", "invalid_visits", "invalid_pct"],
                 [{"persona_code": "DS008", "invalid_visits": 41, "invalid_pct": 28}], reconciled="mismatch")
    cells = tds(ui.used_table_html(src, {("DS008", "invalid_visits"): 0}))[0]
    assert "41" in cells[1] and plain(cells[2]) == "–" and "DS008" in cells[0]


# ---------------------------------------------------------------- summary pointers
def test_figures_are_tinted_in_their_bullet_and_never_inside_a_longer_number():
    html = ui.mark_text("64 of 1153 visits were invalid (6%), 3 of them on mock GPS.",
                        [("64", 0, None), ("1153", 1, None), ("6%", 2, None), ("3", 3, None)])
    assert plain(html) == "641 of 11532 visits were invalid (6%3), 34 of them on mock GPS."


def test_the_same_highlight_text_twice_gets_one_tint_and_both_dots():
    text = "Leave days this month: TS002 (1), DS007 (1)."
    html = ui.mark_text(text, [(text, 0, None), (text, 1, None)])
    assert html.count('class="fig"') == 1 and html.count('class="dot"') == 2


def test_nothing_is_withheld_when_every_pointer_is_there():
    assert ui.withheld_bullets(BULLETS, POINTERS, SOURCES) == set()


def test_a_bullet_whose_only_pointer_was_withheld_is_hidden():
    assert ui.withheld_bullets(BULLETS, [p for p in POINTERS if p["bullet"] != 1], SOURCES) == {1}


def test_a_bullet_with_a_pointer_from_a_mismatched_source_is_hidden():
    sources = [SOURCES[0], {**SOURCES[1], "reconciled": "mismatch"}, SOURCES[2]]
    kept = [p for p in POINTERS if p["text"] != "16.7%"]                 # 16.7% withheld, 1 of 6 still listed
    assert ui.withheld_bullets(BULLETS, kept, sources) == {1}


def test_a_mismatched_source_that_lost_every_pointer_hides_where_it_can_sit():
    bullets = ["Quality 64 of 1153; most at DS008: 41 of 144 (28%).", "Open items: plans pending approval 1."]
    sources = [source("S1", "V_KPI_QUALITY", [], []), source("S2", "V_KPI_QUALITY", [], [], reconciled="mismatch"),
               source("S3", "V_KPI_OPEN", [], [])]
    pointers = [pointer(0, "64", "S1", ("GT001", "invalid_visits")), pointer(1, "1", "S3", ("GT001", "pending_plans"))]
    assert ui.withheld_bullets(bullets, pointers, sources) == {0, 1}      # never shows the unchecked 41 of 144 / 28%


def test_a_summary_without_sources_withholds_nothing():
    assert ui.withheld_bullets(BULLETS, [], []) == set()


# ---------------------------------------------------------------- the page
@pytest.fixture
def page(fresh_db, monkeypatch):
    stub = types.ModuleType("core.auth")
    stub.require_login = lambda roles=None: st.stop() if st.session_state.get("persona_code") is None else None
    monkeypatch.setitem(sys.modules, "core.auth", stub)

    def no_model(prompt, system=None):
        raise AssertionError("no model is called in these tests")
    monkeypatch.setattr(llm, "complete", no_model)

    def run(persona, summary=None, answer=None, question="Who missed their target this week?"):
        import ai.ask
        import ai.summary
        if summary is not None:
            monkeypatch.setattr(ai.summary, "ai_summary_cached", lambda viewer: summary)
        at = AppTest.from_file(PAGE, default_timeout=60)
        at.session_state["persona_code"], at.session_state["role"] = persona, ROLE[persona]
        at.run()
        if answer is not None:
            monkeypatch.setattr(ai.ask, "ai_ask", lambda viewer, q: answer)
            at.text_input(key="ai_question").input(question)
            next(b for b in at.button if b.key == "ai_ask_button").click().run()
        return at
    return run


def saved(**extra) -> dict:
    return {"bullets": BULLETS, "numbers": {"dsrs": {}}, "sources": [], "pointers": [],
            "generated_at": "2026-12-10 09:00", "cached": True, "fallback": False, "notice": None, **extra}


def htmls(at) -> str:
    return " ".join(h.proto.body for h in at.get("html"))


def logic(at) -> list:
    return [e for e in at.expander if e.label == "How this was calculated"]


def sources_box(at) -> list:
    return [e for e in at.expander if e.label == "Sources"]


def inside(block) -> str:
    """The st.html bodies drawn inside one expander."""
    return " ".join(h.proto.body for h in block.get("html"))


def bullet_html(at) -> str:
    """The st.html block that holds the summary bullets."""
    return next(h.proto.body for h in at.get("html") if 'class="ai-text">•' in h.proto.body)


def test_a_saved_summary_without_sources_draws_as_before(page):
    at = page("GT001", summary=saved())
    assert not at.exception and not at.error
    assert [m.value for m in at.markdown if m.value.startswith("- ")] == [f"- {b}" for b in BULLETS]
    assert not logic(at) and not tables(htmls(at))
    assert [c.value for c in at.caption if c.value == ui.NO_SOURCES_NOTE] == [ui.NO_SOURCES_NOTE]


@pytest.mark.parametrize("persona", ["GT001", "CH001", "CH002"])
def test_summary_figures_are_plain_and_the_sources_sit_in_one_collapsed_expander(page, persona):
    at = page(persona, summary=saved(sources=SOURCES, pointers=POINTERS))
    assert not at.exception and not at.error
    html = htmls(at)
    assert 'class="dot"' not in html and 'class="fig"' not in html      # no chip, no numbered dot
    assert 'style="background' not in html and 'class="used"' not in html     # no tinted cell, row or header
    assert ui.LEGEND not in html
    text = plain(bullet_html(at))
    assert all(p["text"] in text for p in POINTERS) and "Coach the lowest scoring DSRs first." in text
    assert 'class="src"' not in bullet_html(at) and "not verified" not in html
    labels = [e.label for e in at.expander]
    assert labels.index("How this was calculated") == labels.index("Sources") + 1      # side by side, Sources first
    box = sources_box(at)
    assert len(box) == 1 and not box[0].proto.expanded
    lines = inside(box[0])
    assert lines.count('class="src"') == 3 and "recomputed independently" in lines and "Certified rule" in lines
    assert len(tables(lines)) == 3
    from core import charts
    outside = [h.proto.body for h in at.get("html") if h.proto.body not in {b.proto.body for b in box[0].get("html")}]
    assert not [b for b in outside if 'class="src"' in b or 'class="kpi-src"' in b]   # no source line outside it (charts included)
    assert ui.SOURCE_CSS + ui.source_line_html(charts.SCORE_SOURCE) not in outside
    assert len(logic(at)) == 1 and not logic(at)[0].proto.expanded
    assert "<code>V_KPI_OPEN</code> is a view of open work right now" in html


def test_a_fixed_rule_source_keeps_its_tier_words_inside_sources(page):
    sources = [SOURCES[0], {**SOURCES[1], "tier": "rule", "reconciled": "none"}, SOURCES[2]]
    lines = inside(sources_box(page("GT001", summary=saved(sources=sources, pointers=POINTERS)))[0])
    assert "Fixed rule, not recomputed" in lines and "Certified rule" in lines


def test_the_untinted_table_keeps_every_number_and_row():
    for src in SOURCES:
        marks = ui.cell_marks([{"index": n, "source_id": p["source_id"], "cells": p["cells"]} for n, p in enumerate(POINTERS)],
                              src["id"])
        tinted, flat = ui.used_table_html(src, marks), ui.used_table_html(src, marks, tint=False)
        assert [[plain(c) for c in r] for r in tds(flat)] == [[plain(c) for c in r] for r in tds(tinted)]
        assert "background" not in flat and 'class="used"' not in flat


def test_a_not_verified_pointer_keeps_its_figure_with_a_note(page):
    pointers = POINTERS[:2] + [pointer(1, "16.7%", "S2", ("DS008", "score_pct"), verified="not_verified")] + POINTERS[3:]
    sources = [SOURCES[0], {**SOURCES[1], "reconciled": "not_verified"}, SOURCES[2]]
    html = htmls(page("GT001", summary=saved(sources=sources, pointers=pointers)))
    assert "16.7%" in plain(html) and "(not verified)" in html and "the check could not run" in html


def test_a_withheld_pointer_says_could_not_verify_and_shows_no_number(page):
    sources = [SOURCES[0], {**SOURCES[1], "reconciled": "mismatch"}, SOURCES[2]]
    pointers = [p for p in POINTERS if p["bullet"] != 1]                  # both DS008 pointers withheld
    at = page("GT001", summary=saved(sources=sources, pointers=pointers))
    text = plain(htmls(at))
    assert not at.exception and "Could not verify this point" in text
    assert "16.7" not in text and "1 of 6" not in text and "Basava Raj" not in text
    assert "a figure did not match the check and is withheld" in plain(inside(sources_box(at)[0]))


MISSED_ROW = {"persona_code": "DS008", "persona_name": "Basava Raj", "plan_date": "2026-12-09", "planned": 25,
              "genuine_visits": 13, "target": 17, "completion_pct": 52.0}
MISSED_ANSWER = ("1 DSR missed the 66% daily target on completed days this week (2026-12-07 to 2026-12-09): DS008 (1 day). "
                 "Today is still in progress and is not counted.")


def missed(verified="independent", tier="certified", reconciled="independent") -> dict:
    """The real ai_ask result for GT001 'Who missed their target this week?' (CONTRACT A16 shape)."""
    head = MISSED_ANSWER.split(" Today")[0]
    return {"answer": MISSED_ANSWER, "table": [MISSED_ROW], "sql": None, "source": "intent:missed_target",
            "sources": [{**source("S1", "V_DSR_DAY", list(MISSED_ROW), [MISSED_ROW], tier=tier, reconciled=reconciled),
                         "row_key": "persona_code|plan_date"}],
            "highlights": [{"text": head, "source_id": "S1", "cells": [
                {"row": "DS008|2026-12-09", "col": c, "verified": verified}
                for c in ("planned", "genuine_visits", "target", "completion_pct")]}]}


def test_an_intent_answer_is_highlighted_and_its_cells_tinted_by_key(page):
    at = page("GT001", summary=saved(), answer=missed())
    assert not at.exception and not at.error
    html = htmls(at)
    assert not [c for c in at.caption if c.value.startswith("Source:")]  # the plain source line is replaced
    assert "V_DSR_DAY" in html and "Certified rule" in html and "recomputed independently" in html
    (table,) = tables(html)
    cells = tds(table)[0]
    tinted = [plain(c) for c in cells if "background" in c]              # colour only, no dot number in a cell
    assert tinted == ["25", "13", "17", "52"] and '<tr class="used">' in table
    answer_html = next(h for h in re.findall(r'<div class="ai-text">.*?</div>', html) if "DSR missed" in h)
    assert answer_html.count('class="fig"') == 1 and '>DS008</span><span class="dot"' in answer_html   # the sentence is not tinted
    assert all(ui.colour(0)[1] in c for c in cells if "background" in c)
    assert len(logic(at)) == 1 and not logic(at)[0].proto.expanded


def test_a_not_verified_highlight_has_a_note(page):
    html = htmls(page("GT001", summary=saved(), answer=missed(verified="not_verified", reconciled="not_verified")))
    assert "(not verified)" in html and "the check could not run" in html


def test_tier_rule_answer_says_fixed_rule_and_has_no_table(page):
    answer = {"answer": "Every DSR under you met the 66% daily target on completed days this week (2026-12-07 to 2026-12-09).",
              "table": [], "sql": None, "source": "intent:missed_target",
              "sources": [{**source("S1", "V_DSR_DAY", [], [], tier="rule", reconciled="none"), "row_key": "persona_code|plan_date"}],
              "highlights": []}
    at = page("CH001", summary=saved(), answer=answer)
    html = htmls(at)
    lines = re.findall(r'<div class="src">.*?</div>', html)
    assert not at.exception and any("Fixed rule, not recomputed" in line for line in lines)
    (own,) = [line for line in lines if line.startswith('<div class="src">Source: <code>V_DSR_DAY</code>')]
    assert "Fixed rule, not recomputed" in own and "Certified rule" not in own
    assert not tables(html) and len(logic(at)) == 1


def test_an_unknown_tier_does_not_crash_the_page(page):
    at = page("CH002", summary=saved(), answer=missed(tier="experimental", reconciled="partly"))
    assert not at.exception and "experimental" in htmls(at) and "partly" in htmls(at)


def test_a_mismatched_answer_figure_is_not_highlighted_and_says_so(page):
    answer = {**missed(reconciled="mismatch"), "highlights": []}
    at = page("GT001", summary=saved(), answer=answer)
    assert not at.exception and any("did not match the check" in c.value for c in at.caption)
    assert 'class="fig"' not in htmls(at)


def test_a_guide_answer_shows_only_the_file_name(page):
    answer = {"answer": "A visit is genuine only within 100 m.", "table": [], "sql": None, "source": "rag:docs/policies/geofence.md",
              "sources": [{"id": "S1", "tier": "guide", "path": "guide", "view": None, "base_tables": [],
                           "logic": "Text of a company policy.", "sql": None, "guide_file": "docs/policies/geofence.md",
                           "checked": True, "reconciled": "none", "columns": [], "row_key": None, "rows": []}],
              "highlights": []}
    at = page("CH002", summary=saved(), answer=answer, question="What is the geo-fence rule?")
    html = htmls(at)
    assert not at.exception and "docs/policies/geofence.md" in html and not tables(html) and not logic(at)


def test_a_model_query_shows_trimmed_sql_only(page):
    sql = "\n".join(["SELECT persona_code, missed"] + [f"  , c{i}" for i in range(30)] + ["FROM APP.V_DSR_DAY"])
    rows = [{"persona_code": "DS005", "missed": 39}]
    answer = {"answer": "DS005 missed 39 outlets.", "table": rows, "sql": sql, "source": "sql",
              "sources": [{**source("S1", "V_DSR_DAY", ["persona_code", "missed"], rows, tier="model", reconciled="none"),
                           "path": "sql", "sql": sql}], "highlights": []}
    at = page("GT001", summary=saved(), answer=answer)
    shown = [c.value for c in logic(at)[0].code]
    assert not at.exception and "Model-written query, not certified" in htmls(at) and len(tables(htmls(at))) == 1
    assert shown and shown[0].count("\n") <= ui.SQL_LINES and "FROM APP.V_DSR_DAY" not in shown[0]
    assert "Show SQL" not in [e.label for e in at.expander]


def test_no_chart_under_the_summary_shows_a_source_line_while_the_switch_is_off(page):
    assert ui.SHOW_SOURCE_LINES is False
    at = page("GT001", summary=saved())
    assert not at.exception and (at.get("arrow_vega_lite_chart") or at.get("vega_lite_chart"))   # the charts are still drawn
    assert 'class="src"' not in htmls(at) and 'class="kpi-src"' not in htmls(at)
    next(b for b in at.button if b.key == "drill_open_saved_0_CH002").click().run()
    assert not at.exception and 'class="src"' not in htmls(at)


def test_every_score_level_shows_the_source_line_when_switched_on(page, monkeypatch):
    monkeypatch.setattr(ui, "SHOW_SOURCE_LINES", True)
    at = page("GT001", summary=saved())
    assert "V_KPI_SUMMARY" in htmls(at)
    next(b for b in at.button if b.key == "drill_open_saved_0_CH002").click().run()
    assert not at.exception and "V_KPI_SUMMARY" in htmls(at) and "Certified rule" in htmls(at)


@pytest.mark.parametrize("persona", ["GT001", "CH001", "CH002"])
def test_the_real_summary_shape_draws_every_bullet_with_its_figures(page, persona):
    from ai import summary
    items = summary.fact_items(summary.compute_numbers(persona), persona)      # no model: fact bullets only
    sources, pointers = summary.provenance(persona, items)
    bullets = [text for text, _cells in items]
    assert ui.withheld_bullets(bullets, pointers, sources) == set()
    at = page(persona, summary=saved(bullets=bullets, sources=sources, pointers=pointers))
    html = htmls(at)
    assert not at.exception and not at.error and "Could not verify" not in html
    assert 'class="fig"' not in html and 'class="dot"' not in html                              # figures are plain text
    text = plain(bullet_html(at))
    assert all(p["text"] in text for p in pointers) and all(b in text for b in bullets)
    assert len(logic(at)) == 1 and len(sources_box(at)) == 1 and len(tables(inside(sources_box(at)[0]))) == len(sources)


# ---------------------------------------------------------------- figure chips, plain words, names, roles
def test_only_the_figure_is_tinted_and_its_dot_sits_next_to_it():
    html = ui.mark_text("Lowest DSR: DS008 (Basava Raj) at 16.7%, 1 of 6 days at target.", [("16.7%", 0, None), ("1 of 6", 1, None)])
    assert re.findall(r'<span class="fig"[^>]*>(.*?)</span><span class="dot"[^>]*>(\d)</span>', html) == [("16.7%", "1"), ("1 of 6", "2")]
    assert html.startswith("Lowest DSR: DS008 (Basava Raj) at ")      # the sentence itself carries no tint


def test_answer_figures_are_found_by_key_inside_their_sentence_part():
    rows = [{"persona_code": "DS005", "planned": 187, "genuine": 148, "missed": 39},
            {"persona_code": "DS006", "planned": 108, "genuine": 80, "missed": 39}]
    src = source("S1", "V_DSR_DAY", list(rows[0]), rows)
    answer = "By person: DS005 (Mahesh Rao) 39 of 187; DS006 (Ganesh Nayak) 39 of 108."
    hl = [{"text": "By person: DS005 (Mahesh Rao) 39 of 187", "source_id": "S1",
           "cells": [{"row": "DS005", "col": c, "verified": "independent"} for c in ("planned", "genuine", "missed")]},
          {"text": "DS006 (Ganesh Nayak) 39 of 108.", "source_id": "S1",
           "cells": [{"row": "DS006", "col": c, "verified": "independent"} for c in ("planned", "genuine", "missed")]}]
    spans = sorted(ui.answer_marks(answer, [src], hl))
    assert [(answer[s:e], i) for s, e, i, _n in spans] == [("39", 0), ("187", 0), ("39", 1), ("108", 1)]


def test_names_are_drawn_as_code_so_underscores_show():
    assert ui.code("V_KPI_SUMMARY") == "<code>V_KPI_SUMMARY</code>"
    assert "<code>V_KPI_SUMMARY</code>" in ui.dash_source_html("V_KPI_SUMMARY")
    assert "_" in plain(ui.source_line_html(SOURCES[0])) and "V KPI" not in plain(ui.source_line_html(SOURCES[0]))


def test_plain_words_block_has_the_four_parts_in_order():
    html = ui.how_html(SOURCES[0], ["score_pct"])
    parts = [html.index(k) for k in ("What it is:", "Where the data comes from:", "How it is worked out:", "Technical:")]
    assert parts == sorted(parts)
    assert "<code>visit.csv</code>" in html and "synthetic demo data" in html and "simple average" in html
    assert "feeds <code>score_pct</code>" in html


def test_a_view_missing_from_the_dict_shows_only_name_tables_and_tier():
    html = ui.how_html(source("S1", "V_NEW_THING", [], [], tier="model"), [])
    assert "What it is:" not in html and "How it is worked out:" not in html
    assert "<code>ATTENDANCE_LOG</code>" in html and "Model-written query, not certified" in html


def test_every_view_in_the_dict_reaches_only_known_names():
    for name, info in ui.SOURCE_TEXT.items():
        for item in info.get("from", []):
            assert item in ui.SOURCE_TEXT, f"{name} is built from {item}, which has no plain-words entry"


def test_the_labels_are_explained_once_in_the_logic(page):
    at = page("GT001", summary=saved(sources=SOURCES, pointers=POINTERS))
    html = htmls(at)
    assert html.count("What the labels mean") == 1 and "worked the number out a second time" in html


def test_the_score_list_shows_plain_role_names(page):
    at = page("GT001", summary=saved())
    captions = [c.value for c in at.caption]
    assert "Cluster Head" in captions and "CH" not in captions
