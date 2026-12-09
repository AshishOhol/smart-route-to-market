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
    monkeypatch.setattr(llm, "QUOTA_WAIT_S", 0)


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
        raise llm.ProviderError("gemini: HTTP 500", status=500)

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
        raise llm.ProviderError("gemini: HTTP 500", status=500)

    monkeypatch.setitem(llm.CALLERS, "gemini", boom)
    with caplog.at_level(logging.DEBUG), pytest.raises(AIError) as err:
        llm.complete("a prompt that must not be logged")
    assert "SECRET-ONE" not in caplog.text and "SECRET-ONE" not in str(err.value)
    assert "must not be logged" not in caplog.text


def _with_gemini(monkeypatch, fn):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "KEY"}, groq={}, ollama={}, DB_MODE="duckdb")
    monkeypatch.setitem(llm.CALLERS, "gemini", fn)
    sleeps = []
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    return sleeps


def test_429_waits_the_retry_time_then_retries_once(monkeypatch):
    calls = []

    def fn(prompt, system):
        calls.append(1)
        if len(calls) == 1:
            raise llm.ProviderError("gemini: HTTP 429", status=429, retry_after=12.5)
        return "fine"

    sleeps = _with_gemini(monkeypatch, fn)
    assert llm.complete("q") == "fine" and sleeps == [12.5] and len(calls) == 2


def test_429_without_retry_time_waits_20s_and_then_gives_the_quota_message(monkeypatch):
    calls = []

    def fn(prompt, system):
        calls.append(1)
        raise llm.ProviderError("gemini: HTTP 429", status=429)

    sleeps = _with_gemini(monkeypatch, fn)
    monkeypatch.setattr(llm, "QUOTA_WAIT_S", 20.0)
    with pytest.raises(AIError) as err:
        llm.complete("q")
    assert str(err.value) == "AI quota reached, try again in a minute."
    assert sleeps == [20.0] and len(calls) == 2


@pytest.mark.parametrize("status", [400, 404])
def test_400_and_404_are_not_retried(monkeypatch, status):
    calls = []

    def fn(prompt, system):
        calls.append(1)
        raise llm.ProviderError(f"gemini: HTTP {status}", status=status)

    sleeps = _with_gemini(monkeypatch, fn)
    with pytest.raises(AIError, match=str(status)):
        llm.complete("q")
    assert len(calls) == 1 and sleeps == []


def test_retry_after_parsing():
    class R:
        def __init__(self, headers, text):
            self.headers, self.text = headers, text

    assert llm._retry_after(R({"Retry-After": "7"}, "")) == 7
    assert llm._retry_after(R({}, "Please retry in 20.5s.")) == 20.5
    assert llm._retry_after(R({}, '{"retryDelay": "31s"}')) == 31
    assert llm._retry_after(R({}, "nothing")) is None


def test_gemini_request_has_minimal_thinking_and_header_key(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "KEY", "model": "gemini-3.5-flash-lite"})
    seen = {}

    def fake_post(provider, url, headers, body):
        seen.update(url=url, headers=headers, body=body)
        return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    monkeypatch.setattr(llm, "_post", fake_post)
    assert llm._gemini("hi", "sys") == "ok"
    assert seen["url"].endswith("/models/gemini-3.5-flash-lite:generateContent") and "KEY" not in seen["url"]
    assert seen["headers"] == {"x-goog-api-key": "KEY"}
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}
    _secrets(monkeypatch, LLM_MODE="gemini", gemini={"api_key": "KEY", "thinking_level": ""})
    llm._gemini("hi", None)
    assert "generationConfig" not in seen["body"]            # no thinking level and no temperature: nothing to send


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
ACTIONS = "- Coach the lowest scoring DSRs first.\n- Clear the plans that wait for approval today."


def good_llm(prompt, system=None):
    """Two clean action lines (no digit, no code, no name)."""
    return ACTIONS


def test_summary_gt001_numbers_and_cache(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(1) or good_llm(p, s))
    res = summary.ai_summary("GT001")
    assert res["cached"] is False and res["fallback"] is False and len(res["bullets"]) == 5 + 2   # facts + 2 action lines
    assert res["numbers"]["team"]["score_pct"] == 81.5
    dsrs = res["numbers"]["dsrs"]
    assert dsrs["DS006"]["score_pct"] == 50.0 and dsrs["DS008"]["score_pct"] == 16.7 and dsrs["DS008"]["invalid_pct"] == 28
    assert any("DS008" in b and "16.7%" in b for b in res["bullets"])
    assert res["bullets"][0].startswith("Team score 81.5% of days at target, above the 66% target")
    assert res["bullets"][-2:] == ACTIONS.replace("- ", "").splitlines()
    again = summary.ai_summary("GT001")
    assert again["cached"] is True and again["bullets"] == res["bullets"] and len(calls) == 1
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 1
    summary.ai_summary("GT001", refresh=True)
    assert len(calls) == 2 and fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 1   # latest wins


def test_summary_is_scoped(fresh_db):
    n = summary.compute_numbers("AS003")
    assert sorted(n["dsrs"]) == ["DS005", "DS006"] and sorted(n["tses"]) == ["TS003"] and sorted(n["reports"]) == ["TS003"]
    assert summary.compute_numbers("GT001")["team"]["visits"] > n["team"]["visits"]
    assert n["team"]["score_pct"] == 67.9


def test_summary_rejects_a_digit_in_the_action_lines_twice_then_labelled_fallback(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "- Reach 77 visits today.\n- b 1\n- c 2")
    res = summary.ai_summary("GT001")
    assert len(calls) == 2 and "it contains a digit" in calls[1]     # one retry, told what was wrong
    assert res["fallback"] is True and res["notice"] == summary.FALLBACK_NOTICE
    assert res["numbers"]["dsrs"]["DS008"]["invalid_pct"] == 28      # the page shows the numbers table
    assert len(res["bullets"]) <= 5 and fetch_one("SELECT provider FROM APP.AI_SUMMARY")["provider"] == "template"


def test_summary_leaders_only(fresh_db):
    for who in ("DS005", "TS003"):
        with pytest.raises(NotAllowed):
            summary.ai_summary(who)
        with pytest.raises(NotAllowed):
            summary.ai_summary_cached(who)


# ------------------------------------------------------------------ rag
@pytest.mark.parametrize("question,file", [
    ("What is the geo-fence rule?", "geofence.md"),
    ("When does a plan escalate to the ASM?", "escalation-rules.md"),
    ("How many outlets can a re-plan have?", "replan-and-approval.md"),
    ("What counts as a market day for a TSE?", "tse-market-day.md|glossary.md"),     # A9: the glossary defines it too
    ("What happens when a shop is closed twice?", "move-day.md"),
    ("What is the daily target for a DSR?", "dsr-daily-target.md"),
])
def test_keyword_search_finds_the_file(monkeypatch, question, file):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    hits = rag.search(question)         # A9: only chunks that match (no zero-score filler), so 1 to 3 hits
    assert 1 <= len(hits) <= 3 and hits[0]["method"] == "keywords" and hits[0]["confident"]
    assert hits[0]["file"].removeprefix("docs/policies/") in file.split("|")


def test_policy_files_have_no_company_name():
    for path in rag.POLICY_DIR.glob("*.md"):
        assert "ola" not in path.read_text().lower().split() and path.stat().st_size > 100
    assert {p.name for p in rag.POLICY_DIR.glob("*.md")} == {      # A9: glossary.md and roles.md added
        "dsr-daily-target.md", "escalation-rules.md", "geofence.md", "glossary.md", "move-day.md",
        "replan-and-approval.md", "roles.md", "tse-market-day.md"} | {         # A12: the app guide, 12 files
        p.name for p in rag.POLICY_DIR.glob("guide-*.md")}
    assert len(list(rag.POLICY_DIR.glob("guide-*.md"))) == 12


def test_rag_answer_cites_file_and_falls_back_without_llm(monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)

    def down(prompt, system=None):
        raise AIError("down")

    monkeypatch.setattr(llm, "complete", down)
    res = rag.answer("What is the geo-fence rule?")             # A9: one clear passage, shown as it is (see test_a9.py)
    assert res["source"] == "rag:docs/policies/geofence.md" and "100 m" in res["answer"] and not res["llm_used"]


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


def test_answer_is_a_template_and_one_llm_call(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or fake_ask_llm(p))
    res = ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")
    assert len(calls) == 1 and "Write ONE read-only SELECT" in calls[0]          # SQL only; router needed no LLM
    assert res["answer"] == "DS005: not visited 13."        # A10b: names the person


def test_answer_templates():
    assert ask.answer_from_rows([]) == "No data was found for that question."
    rows = [{"persona_code": "DS006", "target_days": 2}, {"persona_code": "DS008", "target_days": 1}]
    assert ask.answer_from_rows(rows) == "Highest 2 by target days: DS006 2; DS008 1."        # A10b: truthful order label
    many = [{"persona_code": f"DS00{i}", "n": i} for i in range(1, 9)]
    assert ask.answer_from_rows(many) == "Lowest 3 by n: DS001 1; DS002 2; DS003 3. 8 rows in all."


def test_ask_repeat_question_is_served_from_chat_log(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or fake_ask_llm(p))
    first = ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")
    again = ask.ai_ask("AS003", "  how many outlets did DS005 not visit on 3 dec?  ")
    assert len(calls) == 1 and again == first                                      # no LLM call, same table and SQL
    ask.ai_ask("AS001", "How many outlets did DS005 not visit on 3 Dec?")          # another user is not served from it
    assert len(calls) == 2
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.CHAT_LOG WHERE status = 'OK'")["n"] == 3   # every call is logged
    clock.advance_day()
    ask.ai_ask("AS003", "How many outlets did DS005 not visit on 3 Dec?")          # a new demo day asks again
    assert len(calls) == 3


def test_cached_rule_answer_and_errors_are_handled(fresh_db, monkeypatch):
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "Within 100 m [docs/policies/geofence.md]")
    first = ask.ai_ask("GT001", "What is the geo-fence rule?")
    assert ask.ai_ask("GT001", "What is the geo-fence rule?") == first and len(calls) == 0     # A9: fast path, no LLM
    calls.clear()
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "DROP TABLE x")
    for _ in range(2):                                                              # failures are not cached
        with pytest.raises(AIError):
            ask.ai_ask("GT001", "How many visits were made on 3 Dec?")
    assert len(calls) == 4


def test_unwrap_sql_roundtrip():
    for body in ("SELECT persona_code FROM V_DSR_DAY",
                 "WITH t AS (SELECT persona_code FROM V_DSR_DAY) SELECT t.persona_code, n.persona_name FROM t "
                 "JOIN V_SCOPE n ON n.persona_code = t.persona_code"):
        clean = ask.validate_sql(body)
        shown = ask.shown_sql(ask.scope_sql(clean, "AS003")[0], "AS003")
        assert ask.unwrap_sql(shown) == clean
    assert ask.unwrap_sql("SELECT * FROM CORE.VISIT_LOG") is None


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
