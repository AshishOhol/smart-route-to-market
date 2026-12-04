"""A4: llm chain, number guard, summary, RAG, ask router. All offline: the LLM is a stub function."""
import json
import logging
import re

import pytest

from ai import ask, guard, llm, rag, summary
from core import db
from engine import clock
from engine._util import fetch, fetch_one
from engine.errors import AIError, BadInput, NotAllowed


# ------------------------------------------------------------------ llm
def _secrets(monkeypatch, **values):
    monkeypatch.setattr(db, "get_secret", lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(db, "_secret", lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(llm, "RETRY_PAUSE_S", 0)


def test_chain_order_and_skips_unconfigured(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "k1"}, groq={"api_key": ""},
             ollama={"host": ""}, DB_MODE="duckdb")
    assert llm.chain() == ["gemini"]
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "k1"}, groq={"api_key": "k2"},
             ollama={"host": "http://localhost:11434"}, DB_MODE="duckdb")
    assert llm.chain() == ["gemini", "groq", "ollama"]          # cortex only with DB_MODE=snowflake


def test_cortex_only_in_snowflake_mode(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="cortex", DB_MODE="snowflake")
    assert llm.chain() == ["cortex"]


def test_retry_once_then_next_provider(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "SECRET-ONE"}, groq={"api_key": "SECRET-TWO"},
             DB_MODE="duckdb")
    calls = []

    def gemini(prompt, system):
        calls.append("gemini")
        raise llm.ProviderError("gemini: HTTP 429")

    def groq(prompt, system):
        calls.append("groq")
        return " hello "

    monkeypatch.setitem(llm.CALLERS, "gemini", gemini)
    monkeypatch.setitem(llm.CALLERS, "groq", groq)
    assert llm.complete("hi") == "hello"
    assert calls == ["gemini", "gemini", "groq"]               # retried once, then the next provider
    assert llm.provider_name() == "groq"


def test_all_providers_fail_and_keys_not_logged(monkeypatch, caplog):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "SECRET-ONE"}, DB_MODE="duckdb", groq={})

    def boom(prompt, system):
        raise llm.ProviderError("gemini: HTTP 500")

    monkeypatch.setitem(llm.CALLERS, "gemini", boom)
    with caplog.at_level(logging.DEBUG), pytest.raises(AIError) as err:
        llm.complete("a prompt that must not be logged")
    assert "SECRET-ONE" not in caplog.text and "SECRET-ONE" not in str(err.value)
    assert "must not be logged" not in caplog.text


def test_no_provider_configured(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": ""}, groq={}, ollama={}, DB_MODE="duckdb")
    with pytest.raises(AIError, match="No AI provider"):
        llm.complete("hi")


# ------------------------------------------------------------------ guard
def test_guard_accepts_codes_dates_and_known_numbers():
    data = {"DS006": {"target_days_pct": 40, "working_days": 5}}
    assert guard.unknown_numbers("DS006 met the target on 40% of 5 days since 2026-12-01 (3 Dec).", data) == []


def test_guard_rejects_invented_numbers():
    data = {"DS006": {"target_days_pct": 40}}
    assert guard.unknown_numbers("DS006 hit the target on 29% of days, 12 visits.", data) == [29, 12]


# ------------------------------------------------------------------ summary
def numbers_from(prompt: str) -> dict:
    return json.loads(prompt.split("JSON:\n", 1)[1].split("\n\nYour last answer")[0])


def good_llm(prompt, system=None):
    n = numbers_from(prompt)
    dsr = max(n["dsrs"].items(), key=lambda kv: kv[1]["invalid_pct"] or 0)
    low = ("DS006", n["dsrs"]["DS006"])
    return (f"- {dsr[0]} had {dsr[1]['invalid_pct']}% invalid visits, with {dsr[1]['mock_gps_visits']} on mock GPS.\n"
            f"- {low[0]} met the {n['dsr_target_pct']}% target on only {low[1]['target_days_pct']}% of working days.\n"
            f"- The team met the target on {n['team']['dsr_target_days_pct']}% of days; coach the lowest DSRs first.")


def test_summary_gt001_numbers_and_cache(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(1) or good_llm(p, s))
    res = summary.ai_summary("GT001")
    assert res["cached"] is False and 3 <= len(res["bullets"]) <= 5
    dsrs = res["numbers"]["dsrs"]
    assert dsrs["DS006"]["target_days_pct"] == 40 and dsrs["DS008"]["invalid_pct"] == 28
    assert any("DS008" in b and "28%" in b for b in res["bullets"])
    assert any("DS006" in b and "40%" in b for b in res["bullets"])
    again = summary.ai_summary("GT001")
    assert again["cached"] is True and again["bullets"] == res["bullets"] and len(calls) == 1
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 1
    summary.ai_summary("GT001", refresh=True)
    assert len(calls) == 2 and fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 1   # latest wins


def test_summary_is_scoped(fresh_db):
    n = summary.compute_numbers("AS003")
    assert sorted(n["dsrs"]) == ["DS005", "DS006"] and sorted(n["tses"]) == ["TS003"]
    assert summary.compute_numbers("GT001")["team"]["dsr_working_days"] > n["team"]["dsr_working_days"]


def test_summary_rejects_invented_number_twice(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete",
                        lambda p, s=None: calls.append(p) or "- DS008 had 77% invalid visits.\n- b 1\n- c 2")
    with pytest.raises(AIError) as err:
        summary.ai_summary("GT001")
    assert len(calls) == 2 and "77" in calls[1]                  # one retry, told which number was wrong
    assert err.value.numbers["dsrs"]["DS008"]["invalid_pct"] == 28   # the page shows the numbers table
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 0


def test_summary_leaders_only(fresh_db):
    for who in ("DS005", "TS003"):
        with pytest.raises(NotAllowed):
            summary.ai_summary(who)


# ------------------------------------------------------------------ rag
@pytest.mark.parametrize("question,file", [
    ("What is the geo-fence rule?", "geofence.md"),
    ("When does a plan escalate to the ASM?", "escalation-rules.md"),
    ("How many outlets can a re-plan have?", "replan-and-approval.md"),
    ("What counts as a market day for a TSE?", "tse-market-day.md"),
    ("What happens when a shop is closed twice?", "move-day.md"),
    ("What is the daily target for a DSR?", "dsr-daily-target.md"),
])
def test_keyword_search_finds_the_file(monkeypatch, question, file):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    hits = rag.search(question)
    assert len(hits) == 3 and hits[0]["file"] == f"docs/policies/{file}" and hits[0]["method"] == "keywords"


def test_policy_files_have_no_company_name():
    for path in rag.POLICY_DIR.glob("*.md"):
        assert "ola" not in path.read_text().lower().split() and path.stat().st_size > 100
    assert len(list(rag.POLICY_DIR.glob("*.md"))) == 6


def test_rag_answer_cites_file_and_falls_back_without_llm(monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def down(prompt, system=None):
        raise AIError("down")

    monkeypatch.setattr(llm, "complete", down)
    res = rag.answer("What is the geo-fence rule?")
    assert res["source"] == "rag:docs/policies/geofence.md" and "100 m" in res["answer"]
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "A visit must be within 100 m [docs/policies/geofence.md]")
    assert rag.answer("What is the geo-fence rule?")["answer"].startswith("A visit must be within 100 m")
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "It is 250 m.")           # invented number -> chunk text
    assert "100 m" in rag.answer("What is the geo-fence rule?")["answer"]


# ------------------------------------------------------------------ sql validation
@pytest.mark.parametrize("sql,why", [
    ("DROP TABLE core.visit_log", "only a single SELECT"),
    ("SELECT * FROM APP.V_DSR_DAY", "schema prefix"),
    ("SELECT * FROM CORE.VISIT_LOG", "schema prefix"),
    ("SELECT * FROM visit_log", "not one of the allowed views"),
    ("SELECT * FROM V_DSR_DAY; DELETE FROM x", "multiple statements"),
    ("SELECT * FROM V_DSR_DAY -- hi", "comments"),
    ("SELECT * FROM V_DSR_DAY, V_TSE_DAY", "JOIN"),
    ("SELECT * FROM read_csv('x.csv')", "read_csv"),
    ("WITH V_DSR_DAY AS (SELECT 1) SELECT * FROM V_DSR_DAY", "CTE"),
    ("SELECT * FROM V_DSR_DAY WHERE 1=1 UNION SELECT * FROM information_schema.tables", "information_schema"),
    ("", "empty"),
])
def test_validator_rejects(sql, why):
    with pytest.raises(ask.SqlRejected, match=why):
        ask.validate_sql(sql)


def test_validator_limit_rules():
    assert ask.validate_sql("SELECT persona_code FROM V_DSR_DAY;").endswith("LIMIT 200")
    assert ask.validate_sql("SELECT persona_code FROM V_DSR_DAY LIMIT 5").endswith("LIMIT 5")
    assert ask.validate_sql("SELECT persona_code FROM V_DSR_DAY LIMIT 9999").endswith("LIMIT 200")
    ok = ask.validate_sql("SELECT EXTRACT(MONTH FROM plan_date) AS m FROM V_DSR_DAY")
    assert "EXTRACT(MONTH FROM plan_date)" in ok


def test_scope_sql_limits_rows_whatever_the_llm_writes(fresh_db):
    clean = ask.validate_sql("SELECT DISTINCT d.persona_code FROM V_DSR_DAY d")     # no viewer filter written
    sql, params = ask.scope_sql(clean, "AS003")
    assert sorted(r["persona_code"] for r in fetch(sql, params)) == ["DS005", "DS006"]
    clean = ask.validate_sql("WITH t AS (SELECT persona_code FROM V_DSR_DAY) "
                             "SELECT DISTINCT n.persona_name FROM t JOIN V_SCOPE n ON n.persona_code = t.persona_code")
    sql, params = ask.scope_sql(clean, "TS001")
    assert len(fetch(sql, params)) == 2                                              # TS001's own DSRs only


# ------------------------------------------------------------------ ask
def fake_ask_llm(prompt, system=None):
    if prompt.startswith("Answer the question in one or two"):
        rows = json.loads(prompt.split("Rows (JSON): ", 1)[1])
        return "DS005 did not visit " + str(rows[0]["not_visited"]) + " planned outlets."
    if "Write ONE read-only SELECT" in prompt:
        return ("```sql\nSELECT persona_code, planned - visited AS not_visited FROM V_DSR_DAY "
                "WHERE persona_code = 'DS005' AND plan_date = DATE '2026-12-03'\n```")
    raise AssertionError("unexpected prompt")


def test_ask_data_question_logs_and_scopes(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", fake_ask_llm)
    res = ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")
    assert res["source"] == "sql" and res["table"][0]["persona_code"] == "DS005"
    assert "viewer_code = 'AS003'" in res["sql"] and res["sql"].endswith("LIMIT 200")
    assert str(res["table"][0]["not_visited"]) in res["answer"]
    log = fetch_one("SELECT persona_code, source, row_count, status, sql_text FROM APP.CHAT_LOG")
    assert (log["persona_code"], log["source"], log["row_count"], log["status"]) == ("AS003", "sql", 1, "OK")
    assert log["sql_text"] == res["sql"]


def test_ask_cannot_see_outside_scope(fresh_db, monkeypatch):
    monkeypatch.setattr(llm, "complete", fake_ask_llm)
    res = ask.ai_ask("AS001", "How many outlets did DS005 not visit on 3 Dec?")       # DS005 is under AS003
    assert res["table"] == [] and "no data" in res["answer"].lower()


def test_ask_answer_with_invented_number_is_replaced(fresh_db, monkeypatch):
    def liar(prompt, system=None):
        return "DS005 missed 99 outlets." if prompt.startswith("Answer the question") else fake_ask_llm(prompt)

    monkeypatch.setattr(llm, "complete", liar)
    res = ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")
    assert "99" not in res["answer"] and "1 row(s) found" in res["answer"]


def test_ask_rule_question_goes_to_rag(fresh_db, monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "Within 100 m of the outlet [docs/policies/geofence.md]")
    res = ask.ai_ask("GT001", "What is the geo-fence rule?")
    assert res["source"] == "rag:docs/policies/geofence.md" and res["table"] == [] and res["sql"] is None
    assert fetch_one("SELECT source, status FROM APP.CHAT_LOG") == {"source": "rag:docs/policies/geofence.md", "status": "OK"}


def test_ask_unsafe_sql_is_refused_twice_and_logged(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "DROP TABLE CORE.VISIT_LOG")
    with pytest.raises(AIError, match="safe query"):
        ask.ai_ask("GT001", "How many visits were made on 3 Dec?")
    assert len(calls) == 2 and "rejected" in calls[1]
    assert fetch_one("SELECT status FROM APP.CHAT_LOG")["status"] == "Error"
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.VISIT_LOG")["n"] > 0


def test_ask_bad_input_and_router():
    with pytest.raises(BadInput):
        ask.ai_ask("GT001", "  ")
    assert ask.classify("What is the geo-fence rule?") == "rule"
    assert ask.classify("Which DSR had the most invalid visits in December?") == "data"
    assert ask.classify("How many outlets did DS005 not visit on 3 Dec?") == "data"
    assert ask.classify("What is the sales achievement percentage of each DSR for December?") == "data"
    assert ask.classify("When does a plan that is not approved escalate to the ASM?") == "rule"


def test_snowflake_test_without_credentials_is_a_clear_message(monkeypatch):
    with pytest.raises(db.DbError):
        db.test_snowflake()
