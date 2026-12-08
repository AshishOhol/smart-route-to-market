"""A7c: per-entity number check, template fallback, no retry on timeout, temperature, divide-by-zero."""
import json

import pytest
import requests

from ai import ask, guard, llm, summary
from core import db
from engine._util import fetch as fetch_all, fetch_one
from engine.errors import AIError

NUMBERS = {
    "period": "2026-12-01 to 2026-12-10", "dsr_target_pct": 66,
    "team": {"visits": 120, "invalid_visits": 9, "score_pct": 81.5},
    "dsrs": {"DS006": {"name": "A", "score_pct": 50.0, "invalid_visits": 2, "working_days": 5, "rate": 17.4},
             "DS008": {"name": "B", "score_pct": 16.7, "invalid_pct": 28, "mock_gps_visits": 3, "working_days": 8}},
    "tses": {"TS003": {"name": "C", "market_days": 4}},
}


def pairs(*bullets):
    return guard.unknown_pairs(list(bullets), NUMBERS)


# ------------------------------------------------------------------ 1. per-entity number check
def test_right_person_passes():
    assert pairs("DS006 met the 66% target on only 50.0% of its 5 working days.") == []


def test_wrong_person_names_the_pair():
    assert pairs("DS006 had 28% invalid visits.") == ["28 is not DS006's"]          # 28 is DS008's


def test_team_number_passes_with_and_without_a_code():
    assert pairs("The team made 120 visits and 81.5% of days were on target.") == []
    assert pairs("DS006 is below the team's 81.5%.") == []


def test_two_codes_may_use_either_persons_numbers_but_nothing_else():
    assert pairs("DS006 (50%) and DS008 (16.7%) need coaching.") == []
    assert pairs("DS006 and DS008 both had 99 visits.") == ["99 is not DS006's or DS008's"]


def test_bullet_with_no_code_may_only_use_team_numbers():
    assert pairs("Target days were 50% for one rep.") == ["50 is not a team number"]    # 50 is DS006's
    assert pairs("The target is 66%.") == []


def test_invented_id_and_leader_code_are_rejected():
    assert "DS099 is not in the data" in pairs("DS099 met the target on 50% of days.")
    assert pairs("AS003 should review.") == ["AS003 is not in the data"]                # leaders are not input keys
    assert pairs("TS003 had 4 market days.") == []                                      # TSEs are


def test_only_the_bad_bullet_is_reported_and_duplicates_collapse():
    assert pairs("DS006 had 50%.", "DS006 had 28%.", "DS006 again 28%.") == ["28 is not DS006's"]


def test_decimal_input_is_not_matched_by_rounding():
    assert pairs("DS006 had a rate of 17.4.") == []
    assert pairs("DS006 had a rate of about 17.") == ["17 is not DS006's"]
    assert guard.unknown_numbers("17", [17.4]) == [17]
    assert guard.unknown_numbers("17", [17]) == [] and guard.unknown_numbers("17.4", [17.44]) == []


def test_retry_prompt_carries_the_problem_with_the_action_line(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "complete", lambda p, s=None: calls.append(p) or "- Ask for 17 visits today.")
    res = summary.ai_summary("GT001")
    assert len(calls) == 2 and "it contains a digit" in calls[1] and "Your last answer was rejected" in calls[1]
    assert res["fallback"] is True                                           # two bad answers: the labelled template
    assert "Never write a digit" in summary.SYSTEM and "why it happened" not in calls[0]


# ------------------------------------------------------------------ 2. fallback
def _down(monkeypatch):
    calls = []

    def fail(prompt, system=None):
        calls.append(1)
        raise AIError("AI quota reached, try again in a minute.")
    monkeypatch.setattr(llm, "complete", fail)
    return calls


def _good(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda p, s=None: "- Coach the lowest scoring DSRs first.\n"
                                                           "- Clear the plans that wait for approval today.")


def test_fallback_when_the_ai_is_down_is_labelled_cached_and_passes_the_guard(fresh_db, monkeypatch):
    calls = _down(monkeypatch)
    res = summary.ai_summary("GT001")
    assert res["fallback"] is True and res["cached"] is False and res["notice"] == summary.FALLBACK_NOTICE
    assert res["notice"] == "Auto-generated from data, AI summary unavailable."
    assert 3 <= len(res["bullets"]) <= 5 and res["numbers"]["team"]["visits"] > 0
    assert guard.unknown_pairs(res["bullets"], res["numbers"]) == []
    assert "Lowest DSR: DS008 (Basava Raj) at 16.7%, 1 of 6 days at target." in res["bullets"]      # was 14% (legacy)
    assert fetch_one("SELECT provider FROM APP.AI_SUMMARY")["provider"] == "template"
    again = summary.ai_summary("GT001")                                   # cached: the dead AI is not asked again
    assert again["fallback"] is True and again["cached"] is True and again["bullets"] == res["bullets"]
    assert len(calls) == 1                                                # only the first call asked the AI


@pytest.mark.parametrize("who", ["GT001", "CH001", "CH002", "RS003", "AS003"])
def test_fallback_is_deterministic_and_clean_for_every_leader(fresh_db, who):
    numbers = summary.compute_numbers(who)
    bullets = summary.fallback_bullets(numbers)
    assert bullets == summary.fallback_bullets(numbers) and len(bullets) >= 3
    assert guard.unknown_pairs(bullets, numbers) == []


def test_refresh_retries_the_ai_and_replaces_a_fallback(fresh_db, monkeypatch):
    _down(monkeypatch)
    assert summary.ai_summary("GT001")["fallback"] is True
    _good(monkeypatch)
    res = summary.ai_summary("GT001", refresh=True)
    assert res["fallback"] is False and res["notice"] is None
    assert fetch_one("SELECT provider FROM APP.AI_SUMMARY")["provider"] != "template"
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.AI_SUMMARY")["n"] == 1


def test_a_real_summary_is_never_overwritten_by_a_fallback(fresh_db, monkeypatch):
    _good(monkeypatch)
    real = summary.ai_summary("GT001")
    assert real["fallback"] is False
    _down(monkeypatch)
    res = summary.ai_summary("GT001", refresh=True)
    assert res["bullets"] == real["bullets"] and res["fallback"] is False and res["notice"] == summary.REFRESH_FAILED_NOTICE
    assert json.loads(fetch_one("SELECT bullets FROM APP.AI_SUMMARY")["bullets"]) == real["bullets"]
    assert fetch_one("SELECT provider FROM APP.AI_SUMMARY")["provider"] != "template"
    assert summary.ai_summary("GT001")["notice"] is None                 # the saved row itself is unchanged


# ------------------------------------------------------------------ 3. timeout and temperature
def _secrets(monkeypatch, **values):
    monkeypatch.setattr(db, "get_secret", lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(db, "_secret", lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(llm, "RETRY_PAUSE_S", 0)


class _Resp:
    ok, headers = True, {}

    def __init__(self, data, ok=True, status=200):
        self._data, self.ok, self.status_code, self.text = data, ok, status, "err"

    def json(self):
        return self._data


def _router(monkeypatch, behaviour):
    """requests.post stub: behaviour[host_word] is an exception class/instance to raise, or a _Resp to return."""
    seen = []

    def post(url, headers=None, json=None, timeout=None):
        key = "ollama" if "11434" in url else "groq"
        seen.append((key, json))
        out = behaviour[key]
        if isinstance(out, type) and issubclass(out, Exception):
            raise out()
        return out
    monkeypatch.setattr(llm.requests, "post", post)
    return seen


@pytest.mark.parametrize("error", [requests.Timeout, requests.ConnectionError, requests.ConnectTimeout])
def test_timeout_and_connection_errors_are_not_retried_and_the_next_provider_answers(monkeypatch, error):
    _secrets(monkeypatch, LLM_MODE="ollama", DB_MODE="duckdb", ollama={"host": "http://localhost:11434"},
             groq={"api_key": "k"})
    seen = _router(monkeypatch, {"ollama": error, "groq": _Resp({"choices": [{"message": {"content": "hi"}}]})})
    assert llm.complete("p") == "hi"
    assert [k for k, _ in seen] == ["ollama", "groq"]          # ollama once, no retry
    assert llm.LAST_PROVIDER["name"] == "groq"


def test_timeout_alone_is_one_call_and_a_clear_error(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="ollama", DB_MODE="duckdb", ollama={"host": "http://localhost:11434"})
    seen = _router(monkeypatch, {"ollama": requests.Timeout})
    with pytest.raises(AIError, match="ollama: Timeout"):
        llm.complete("p")
    assert len(seen) == 1


def test_a_server_error_is_still_retried_once(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="ollama", DB_MODE="duckdb", ollama={"host": "http://localhost:11434"})
    seen = _router(monkeypatch, {"ollama": _Resp({}, ok=False, status=500)})
    with pytest.raises(AIError):
        llm.complete("p")
    assert len(seen) == 2


def test_temperature_zero_in_groq_and_ollama_bodies(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="groq", DB_MODE="duckdb", ollama={"host": "http://localhost:11434"},
             groq={"api_key": "k"})
    seen = _router(monkeypatch, {"ollama": _Resp({"message": {"content": "o"}}),
                                 "groq": _Resp({"choices": [{"message": {"content": "g"}}]})})
    llm._groq("p", None)
    llm._ollama("p", None)
    bodies = dict(seen)
    assert bodies["groq"]["temperature"] == 0
    assert bodies["ollama"]["options"]["temperature"] == 0 and bodies["ollama"]["options"]["seed"] == 42


def test_temperature_and_seed_come_from_secrets(monkeypatch):
    _secrets(monkeypatch, ollama={"host": "http://localhost:11434", "temperature": "0.3", "seed": 0},
             groq={"api_key": "k", "temperature": 0.5})
    seen = _router(monkeypatch, {"ollama": _Resp({"message": {"content": "o"}}),
                                 "groq": _Resp({"choices": [{"message": {"content": "g"}}]})})
    llm._groq("p", None)
    llm._ollama("p", None)
    bodies = dict(seen)
    assert bodies["groq"]["temperature"] == 0.5
    assert bodies["ollama"]["options"]["temperature"] == 0.3 and bodies["ollama"]["options"]["seed"] == 0


@pytest.mark.parametrize("value", ["hot", 3, -1])
def test_bad_temperature_is_a_clear_error(monkeypatch, value):
    _secrets(monkeypatch, groq={"api_key": "k", "temperature": value})
    with pytest.raises(llm.ProviderError, match=r"\[groq\] temperature"):
        llm._groq("p", None)


def test_gemini_body_has_no_temperature_at_all(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "_post", lambda provider, url, headers, body: seen.update(body=body) or
                        {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    _secrets(monkeypatch, gemini={"api_key": "KEY", "model": "gemini-3.5-flash-lite"})
    llm._gemini("hi", "sys")
    assert seen["body"] == {"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
                            "generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}},
                            "systemInstruction": {"parts": [{"text": "sys"}]}}
    assert "temperature" not in json.dumps(seen["body"])
    _secrets(monkeypatch, gemini={"api_key": "KEY", "temperature": 0.5})      # a configured value is ignored
    llm._gemini("hi", None)
    assert "temperature" not in json.dumps(seen["body"])


# ------------------------------------------------------------------ 4. divide by zero
def _scoped(sql):
    return ask.scope_sql(ask.validate_sql(sql), "GT001")


def test_sql_prompt_tells_the_model_to_use_nullif():
    prompt = ask._sql_prompt("how many?", "GT001")
    assert "NULLIF" in prompt and "divide" in prompt.lower()


@pytest.mark.parametrize("sql", [
    "SELECT persona_code, planned % 0 AS r FROM V_DSR_DAY",                  # DuckDB raises an error
    "SELECT persona_code, planned * 1.0 / 0 AS r FROM V_DSR_DAY",            # DuckDB returns inf
    "SELECT persona_code, -planned * 1.0 / 0 AS r FROM V_DSR_DAY WHERE planned > 0",      # -inf
])
def test_division_by_zero_gives_a_clear_message_not_the_generic_failure(fresh_db, sql):
    with pytest.raises(AIError) as err:
        ask._run(*_scoped(sql))
    assert err.value.message == ask.DIV_ZERO_MESSAGE and "could not run" not in err.value.message


def test_nullif_division_runs(fresh_db):
    rows = ask._run(*_scoped("SELECT persona_code, planned * 1.0 / NULLIF(planned - planned, 0) AS r "
                             "FROM V_DSR_DAY ORDER BY persona_code LIMIT 3"))
    assert len(rows) == 3 and all(r["r"] is None for r in rows)


def test_other_sql_failures_keep_the_generic_message(fresh_db):
    with pytest.raises(AIError, match="could not run"):
        ask._run(*_scoped("SELECT no_such_column FROM V_DSR_DAY"))


def test_ai_ask_reports_division_by_zero_and_logs_it(fresh_db, monkeypatch):
    monkeypatch.setattr(ask.llm, "complete", lambda p, s=None: "SELECT persona_code, planned % 0 AS r FROM V_DSR_DAY")
    with pytest.raises(AIError) as err:
        ask.ai_ask("GT001", "How many outlets were planned per DSR?")
    assert err.value.message == ask.DIV_ZERO_MESSAGE
    rows = fetch_all("SELECT status, error, sql_text FROM APP.CHAT_LOG ORDER BY chat_id")
    assert [r["status"] for r in rows] == ["Error", "Error"]                  # the first try and the retry, each logged
    assert all("Division by zero" in r["error"] and "planned % 0" in r["sql_text"] for r in rows)
