"""The fit check (ai/fit.py) hooked into the model-SQL path of ai_ask, the roll-up note in the SQL prompt, and A18 status
on summary pointers and ask highlights (a mismatch is kept visible with status "mismatch").

A flagged query gets ONE repair retry with the fit message; a still-flagged repair gives the honest NOT_RELIABLE text and
never the flagged figure. GT001's December invoiced value: 4,039,291.30 (summing every row of V_KPI_SALES gives
24,235,747.80, six levels of the same sales). No real model calls: llm.complete is replaced in every test.
"""
import pytest

from ai import ask, fit, llm, rag

ROLLUP_SQL = "SELECT SUM(invoiced_value) AS total_sales FROM V_KPI_SALES WHERE is_current_month = TRUE"
RIGHT_SQL = "SELECT SUM(invoiced_value) AS total_sales FROM V_KPI_SALES WHERE is_current_month = TRUE AND role = 'DSR'"
QUESTION = "add up the invoiced_value column of V_KPI_SALES for december"
WRONG, RIGHT = 24235747.8, 4039291.3
NOTE = ("V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_SALES, V_KPI_TODAY, V_KPI_DAILY and V_KPI_OPEN have a row for every "
        "level and a leader's row already includes the team below, so never SUM, COUNT or AVG over their rows: to read one team's "
        "total take that leader's own row (WHERE persona_code = <leader>); to total over DSRs add WHERE role = 'DSR' on "
        "V_KPI_SUMMARY, V_KPI_BY_REPORT, V_KPI_QUALITY, V_KPI_SALES and V_KPI_TODAY (V_KPI_DAILY has no role column: sum "
        "V_DSR_DAY; for sales totals sum V_SALES_MTD) but NOT on V_KPI_OPEN, because a leader's own tasks and plans sit in no "
        "DSR row. ")


def model(monkeypatch, *replies):
    """The SQL writer answers with these queries in turn (the last one repeats); returns the prompts it was sent and the
    time slices that were active at each call."""
    calls = []

    def complete(prompt, system=None):
        calls.append({"prompt": prompt, "slices": llm._SLICES.get(), "order": llm._ORDER.get()})
        return replies[min(len(calls), len(replies)) - 1]
    monkeypatch.setattr(llm, "complete", complete)
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    return calls


def _numbers(res) -> list:
    """Every number anywhere in the answer, table, sources and highlights."""
    out = []

    def walk(x):
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            out.append(float(x))
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk({k: v for k, v in res.items() if k != "fit"})
    return out


def _a16_shape(res):
    assert isinstance(res["sources"], list) and isinstance(res["highlights"], list)
    for src in res["sources"]:
        assert {"id", "tier", "path", "view", "base_tables", "logic", "sql", "guide_file", "checked", "reconciled",
                "columns", "row_key", "rows"} <= set(src)
    for mark in res["highlights"]:
        assert {"text", "source_id", "cells"} <= set(mark)
        assert mark["source_id"] in {s["id"] for s in res["sources"]}


# ------------------------------------------------------------------ the prompt note
def test_the_sql_prompt_carries_the_rollup_note_after_the_closed_outlets_sentence(test_db):
    prompt = ask._sql_prompt("total sales", "GT001")
    assert NOTE in prompt and ask.ROLLUP_NOTE == NOTE
    assert "Closed outlets are not missed outlets. " + NOTE in prompt
    assert NOTE in ask._sql_prompt("my visits", "DS008")


# ------------------------------------------------------------------ the hook
def test_a_flagged_rollup_sum_gets_one_retry_with_the_fit_message(fresh_db, monkeypatch):
    calls = model(monkeypatch, ROLLUP_SQL, RIGHT_SQL)
    res = ask._data_answer("GT001", QUESTION)
    assert len(calls) == 2
    assert "V_KPI_SALES" in calls[1]["prompt"] and "Your last query was rejected: it does not fit the question" in calls[1]["prompt"]
    assert "role = 'DSR'" in calls[1]["prompt"]                              # the fit message names the fix
    assert res["table"] == [{"total_sales": RIGHT}] and res["source"] == "sql"
    assert res["tier"] == "model" and res["fit"]["ok"] is True and res["fit"]["retried"] is True


def test_a_clean_query_makes_no_retry(fresh_db, monkeypatch):
    calls = model(monkeypatch, RIGHT_SQL)
    res = ask._data_answer("GT001", QUESTION)
    assert len(calls) == 1
    assert res["table"] == [{"total_sales": RIGHT}]
    assert res["tier"] == "model" and res["fit"] == {"ok": True, "problems": [], "topics": ["sales"], "retried": False}


def test_a_still_flagged_retry_returns_the_honest_message_and_no_figure(fresh_db, monkeypatch):
    calls = model(monkeypatch, ROLLUP_SQL)                                   # the repair is the same roll-up sum
    res = ask._data_answer("GT001", QUESTION)
    assert len(calls) == 2
    assert res["answer"] == ask.NOT_RELIABLE and res["table"] == [] and res["sql"] is None and res["source"] is None
    assert res["tier"] == "model" and res["fit"]["ok"] is False and res["fit"]["retried"] is True
    assert res["fit"]["problems"] and res["suggestions"]
    assert WRONG not in _numbers(res)


def test_the_flagged_queries_are_logged_as_errors(fresh_db, monkeypatch):
    from engine._util import fetch
    model(monkeypatch, ROLLUP_SQL)
    ask.ai_ask("GT001", QUESTION)
    rows = fetch("SELECT status, error, sql_text FROM APP.CHAT_LOG WHERE persona_code = 'GT001' AND question = ? ORDER BY chat_id",
                 [QUESTION])
    errors = [r for r in rows if r["status"] == "Error"]
    assert [r["error"].split(":")[0] for r in errors] == ["FitCheck", "FitCheck after retry"]
    assert all("V_KPI_SALES" in r["sql_text"] for r in errors)
    assert rows[-1]["status"] == "OK" and rows[-1]["sql_text"] is None      # the honest reply carries no SQL


# ------------------------------------------------------------------ through ai_ask: shape, time slices, the GT001 number
def test_the_repair_retry_keeps_the_question_path_time_slices(fresh_db, monkeypatch):
    calls = model(monkeypatch, ROLLUP_SQL, RIGHT_SQL)
    res = ask.ai_ask("GT001", QUESTION)
    assert res["source"] == "sql" and len(calls) == 2
    assert all(c["slices"] == llm.QUESTION_SLICES and c["order"] == llm.QUESTION_ORDER for c in calls)


def test_the_a16_shape_is_intact_for_a_model_answer_and_for_the_honest_reply(fresh_db, monkeypatch):
    model(monkeypatch, RIGHT_SQL)
    ok = ask.ai_ask("GT001", QUESTION)
    _a16_shape(ok)
    src = ok["sources"][0]
    assert src["tier"] == "model" and src["path"] == "sql" and src["reconciled"] == "none" and src["view"] == "V_KPI_SALES"
    assert "role = 'DSR'" in src["sql"] and "V_SCOPE" not in src["sql"]
    model(monkeypatch, ROLLUP_SQL)
    bad = ask.ai_ask("GT001", QUESTION + " please")
    _a16_shape(bad)
    assert bad["sources"] == [] and bad["highlights"] == [] and bad["answer"] == ask.NOT_RELIABLE


@pytest.mark.parametrize("replies", [(ROLLUP_SQL,), (ROLLUP_SQL, RIGHT_SQL)])
def test_a_rollup_question_as_gt001_never_returns_the_double_counted_sales(fresh_db, monkeypatch, replies):
    model(monkeypatch, *replies)
    res = ask.ai_ask("GT001", QUESTION)
    assert WRONG not in _numbers(res) and "24,235,747" not in res["answer"] and "24235747" not in res["answer"]
    if res["table"]:
        assert res["table"] == [{"total_sales": RIGHT}]


def test_the_double_counted_number_is_real_on_this_data(fresh_db):
    """The guard above means something: the roll-up sum really is 24,235,747.80 and the right total 4,039,291.30."""
    scoped, params = ask.scope_sql(ask.validate_sql(ROLLUP_SQL), "GT001")
    assert ask._run(scoped, params) == [{"total_sales": WRONG}]
    scoped, params = ask.scope_sql(ask.validate_sql(RIGHT_SQL), "GT001")
    assert ask._run(scoped, params) == [{"total_sales": RIGHT}]
    assert fit.rollup_problems(ROLLUP_SQL) and not fit.rollup_problems(RIGHT_SQL)


def test_a_flagged_answer_cached_before_the_hook_is_not_replayed(fresh_db, monkeypatch):
    """CHAT_LOG may hold a roll-up answer logged OK earlier on the same demo day: the cache runs the fit check too."""
    scoped, params = ask.scope_sql(ask.validate_sql(ROLLUP_SQL), "GT001")
    ask._log("GT001", QUESTION, {"answer": "Result: total sales 24235747.8.", "sql": ask.shown_sql(scoped, "GT001"),
                                 "source": "sql", "table": [{"total_sales": WRONG}]}, "OK")
    assert ask._cached("GT001", QUESTION) is None
    calls = model(monkeypatch, RIGHT_SQL)
    res = ask.ai_ask("GT001", QUESTION)
    assert len(calls) == 1 and res["table"] == [{"total_sales": RIGHT}] and WRONG not in _numbers(res)


def test_a_clean_cached_answer_is_replayed_with_its_tier_and_fit(fresh_db, monkeypatch):
    model(monkeypatch, RIGHT_SQL)
    first = ask.ai_ask("GT001", QUESTION)
    again = ask._cached("GT001", QUESTION)
    assert again["table"] == first["table"] and again["tier"] == "model" and again["fit"]["ok"] is True


def test_the_certified_metrics_layer_is_not_called(fresh_db, monkeypatch):
    from ai import metrics
    monkeypatch.setattr(metrics, "answer", lambda *a, **k: (_ for _ in ()).throw(AssertionError("metrics.answer called")))
    model(monkeypatch, RIGHT_SQL)
    assert ask.ai_ask("GT001", QUESTION)["source"] == "sql"


# ------------------------------------------------------------------ A18: withheld summary pointers stay visible with a status
@pytest.fixture
def stub_summary_llm(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "- Coach the lowest scoring DSRs first.")
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


def test_every_summary_pointer_has_a_status_and_they_are_ok_on_the_demo_data(fresh_db, stub_summary_llm):
    from ai import summary
    res = summary.ai_summary("GT001")
    assert res["pointers"] and all(p["status"] == "ok" for p in res["pointers"])
    assert all({"bullet", "text", "source_id", "cells", "status"} == set(p) for p in res["pointers"])


def test_a_summary_mismatch_keeps_the_pointer_and_the_bullet_text(fresh_db, stub_summary_llm, monkeypatch):
    from ai import summary
    from engine import verify
    clean = summary.ai_summary("GT001", refresh=True)
    real = verify.Facts.m_score_pct
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 0.1 if code == "GT001" else real(self, code, **kw))
    res = summary.ai_summary("GT001", refresh=True)
    assert res["bullets"] == clean["bullets"]                                # the bullet text is unchanged
    assert [(p["bullet"], p["text"]) for p in res["pointers"]] == [(p["bullet"], p["text"]) for p in clean["pointers"]]
    bad = [p for p in res["pointers"] if p["status"] == "mismatch"]
    assert bad and all(c["row"] == "GT001" and c["col"] == "score_pct" for p in bad for c in p["cells"])
    assert all(p["status"] == "ok" for p in res["pointers"] if p not in bad)
    team = next(s for s in res["sources"] if s["id"] == bad[0]["source_id"])
    assert team["reconciled"] == "mismatch" and team["tier"] == "rule"      # the source label is unchanged from A16
    assert summary.ai_summary_cached("GT001")["pointers"] == res["pointers"]  # saved with the status


def test_a_summary_checker_error_keeps_not_verified(fresh_db, stub_summary_llm, monkeypatch):
    from ai import summary
    from engine import verify
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 1 / 0)
    res = summary.ai_summary("GT001")
    score = next(p for p in res["pointers"] if p["text"] == "81.5%")
    assert score["status"] == "not_verified" and score["cells"][0]["verified"] == "not_verified"


def test_an_old_cached_summary_without_status_reads_as_ok(fresh_db, stub_summary_llm):
    import json
    from ai import summary
    from core import db
    from engine._util import fetch_one
    summary.ai_summary("GT001")
    saved = json.loads(fetch_one("SELECT numbers FROM APP.AI_SUMMARY WHERE persona_code = 'GT001'")["numbers"])
    for ptr in saved["_pointers"]:
        ptr.pop("status")
    saved["_pointers"][0]["cells"][0]["verified"] = "not_verified"          # an old checker error stays not verified
    db.execute("UPDATE APP.AI_SUMMARY SET numbers = ? WHERE persona_code = 'GT001'", [json.dumps(saved)])
    res = summary.ai_summary_cached("GT001")
    assert res["cached"] and res["pointers"][0]["status"] == "not_verified"
    assert res["pointers"][1:] and all(p["status"] == "ok" for p in res["pointers"][1:])


@pytest.mark.parametrize("results, status", [
    ([{"status": "ok"}, {"status": "ok"}], "ok"), ([{"status": "ok"}, {"status": "mismatch"}], "mismatch"),
    ([{"status": "error"}], "not_verified"), ([{"status": "error"}, {"status": "mismatch"}], "mismatch")])
def test_pointer_status_takes_the_weakest_cell(results, status):
    from ai import summary
    assert summary.pointer_status(results) == status


# ------------------------------------------------------------------ A18: highlights of ai_ask carry the same status
def _no_model(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: (_ for _ in ()).throw(AssertionError("no model call expected")))
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


def test_reconciled_intent_highlights_are_ok(fresh_db, monkeypatch):
    _no_model(monkeypatch)
    res = ask.ai_ask("GT001", "lowest score")
    assert res["source"] == "intent:worst" and res["highlights"]
    assert all(m["status"] == "ok" for m in res["highlights"])
    _a16_shape(res)


def test_a_mismatched_intent_figure_keeps_its_highlight_with_status_mismatch(fresh_db, monkeypatch):
    from engine import verify
    _no_model(monkeypatch)
    clean = ask.ai_ask("GT001", "lowest score")
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 0.001)
    res = ask.ai_ask("GT001", "lowest score")
    assert res["answer"] == clean["answer"]                                  # the answer text is unchanged
    assert [m["text"] for m in res["highlights"]] == [m["text"] for m in clean["highlights"]]
    assert res["highlights"] and all(m["status"] == "mismatch" for m in res["highlights"])
    assert res["sources"][0]["reconciled"] == "mismatch"
    _a16_shape(res)


def test_a_checker_error_gives_not_verified_highlights(fresh_db, monkeypatch):
    from engine import verify
    _no_model(monkeypatch)
    monkeypatch.setattr(verify.Facts, "m_score_pct", lambda self, code, **kw: 1 / 0)
    res = ask.ai_ask("GT001", "lowest score")
    assert res["highlights"] and all(m["status"] == "not_verified" for m in res["highlights"])


def test_model_sql_highlights_are_not_verified(fresh_db, monkeypatch):
    """A model answer has a source but no highlights (CONTRACT A16 (d)); any highlight tied to a model source is not_verified."""
    model(monkeypatch, RIGHT_SQL)
    res = ask.ai_ask("GT001", QUESTION)
    assert res["sources"][0]["tier"] == "model" and res["highlights"] == []
    rows = res["table"]
    marked = ask.with_provenance("GT001", QUESTION, {
        "answer": res["answer"], "table": rows, "sql": res["sql"], "source": "sql",
        "highlights": [{"text": res["answer"], "source_id": "S1", "cells": [{"row": "x", "col": "total_sales", "verified": "none"}],
                        "status": "ok"}]})
    assert [m["status"] for m in marked["highlights"]] == ["not_verified"]
    _a16_shape(marked)


@pytest.mark.parametrize("statuses, status", [
    (["ok", "ok"], "ok"), (["ok", "mismatch"], "mismatch"), (["error"], "not_verified"), (["ok", "error"], "not_verified"),
    ([], "not_verified")])
def test_highlight_status_takes_the_weakest_cell(statuses, status):
    assert ask.highlight_status(statuses) == status
