"""A7: SQL validator hardening, external-access lock, LLM timeout / Ollama options, summary parser."""
import pytest

from ai import ask, llm, summary
from core import db
from engine.errors import AIError


# ------------------------------------------------------------------ 1. SQL validator
BYPASSES = [
    "SELECT * FROM V_SCOPE JOIN 'data/user_account.csv' ON TRUE",              # the reported bypass, exactly
    "SELECT * FROM 'data/user_account.csv'",
    "SELECT * FROM V_SCOPE s JOIN 'data/user_account.csv' u ON TRUE",
    "SELECT * FROM V_SCOPE CROSS JOIN 'data/user_account.csv'",
    "SELECT * FROM V_SCOPE LEFT JOIN \"data/user_account.csv\" ON TRUE",
    "SELECT * FROM V_SCOPE, 'data/user_account.csv'",
    "SELECT * FROM V_SCOPE s, 'data/user_account.csv' u",
    "SELECT * FROM (SELECT * FROM 'data/user_account.csv') t",
    "SELECT * FROM V_SCOPE WHERE persona_code IN (SELECT persona_code FROM 'data/user_account.csv')",
    "SELECT (SELECT COUNT(*) FROM 'x.csv') FROM V_SCOPE",
    "WITH a AS (SELECT * FROM 'data/user_account.csv') SELECT * FROM a",
    "SELECT * FROM V_SCOPE JOIN read_csv('data/user_account.csv') ON TRUE",
    "SELECT * FROM V_SCOPE JOIN read_parquet('x.parquet') ON TRUE",
    "SELECT * FROM V_SCOPE JOIN parquet_scan('x.parquet') ON TRUE",
    "SELECT * FROM V_SCOPE JOIN glob('*') ON TRUE",
    "SELECT * FROM V_SCOPE JOIN range(3) ON TRUE",
    "SELECT * FROM range(3)",
    "SELECT * FROM generate_series(1, 3)",
    "SELECT * FROM V_SCOPE JOIN main.user_account ON TRUE",
    "SELECT * FROM V_SCOPE JOIN user_account ON TRUE",
    "SELECT * FROM V_SCOPE JOIN V_SCOPE() ON TRUE",
    "SELECT * FROM $$data/user_account.csv$$",
    "SELECT * FROM E'data/user_account.csv'",
    "SELECT * FROM V_SCOPE JOIN 'data/user_account.csv",                       # unterminated quote
    "SELECT * FROM V_SCOPE; COPY V_SCOPE TO 'out.csv'",
    "COPY (SELECT * FROM V_SCOPE) TO 'out.csv'",
    "ATTACH 'x.duckdb' AS x",
    "PRAGMA database_list",
    "SELECT * FROM V_SCOPE; SELECT 1",
    "SELECT read_text('data/user_account.csv')",
    "SELECT getenv('PATH') FROM V_SCOPE",
]


@pytest.mark.parametrize("sql", BYPASSES)
def test_validator_rejects_file_access_and_non_view_sources(sql):
    with pytest.raises(ask.SqlRejected):
        ask.validate_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM V_SCOPE",
    "SELECT s.persona_name, d.planned FROM V_DSR_DAY d JOIN V_SCOPE s ON s.persona_code = d.persona_code",
    "WITH a AS (SELECT persona_code FROM V_DSR_DAY) SELECT * FROM a",
    "WITH a AS (SELECT persona_code, SUM(planned) p FROM V_DSR_DAY GROUP BY persona_code), "
    "b AS (SELECT persona_code FROM V_SCOPE) SELECT * FROM a JOIN b ON a.persona_code = b.persona_code",
    "SELECT * FROM (SELECT persona_code FROM V_DSR_DAY) t",
    "SELECT * FROM V_DSR_DAY WHERE persona_code IN (SELECT persona_code FROM V_SCOPE WHERE role = 'DSR')",
    "SELECT EXTRACT(month FROM plan_date) FROM V_DSR_DAY",
    "SELECT SUBSTRING(persona_code FROM 1 FOR 2) FROM V_DSR_DAY",
    "SELECT TRIM(BOTH ' ' FROM persona_code) FROM V_DSR_DAY",
    "SELECT * FROM V_DSR_DAY WHERE first_check_in IS DISTINCT FROM NULL",
    "SELECT * FROM V_DSR_DAY WHERE plan_date >= DATE '2026-12-01' ORDER BY planned DESC, persona_code",
    "SELECT persona_code, planned FROM V_DSR_DAY UNION SELECT persona_code, planned FROM V_TSE_DAY",
    "SELECT * FROM V_SCOPE WHERE persona_name = 'from ''x.csv'' join'",         # words inside a string are not code
])
def test_validator_still_accepts_normal_queries(sql):
    assert ask.validate_sql(sql).upper().endswith("LIMIT 200")


def test_every_legal_shape_is_scoped_after_validation():
    clean = ask.validate_sql("SELECT * FROM V_SCOPE JOIN V_DSR_DAY USING (persona_code)")
    scoped, params = ask.scope_sql(clean, "GT001")
    assert params == ["GT001", "GT001"] and scoped.startswith("WITH V_DSR_DAY AS")


def test_exact_bypass_is_refused_end_to_end_and_never_reaches_the_database(fresh_db, monkeypatch):
    seen, real = [], db.query
    monkeypatch.setattr(db, "query", lambda sql, params=None: (seen.append(sql), real(sql, params))[1])
    monkeypatch.setattr(ask.llm, "complete",
                        lambda prompt, system=None: "SELECT * FROM V_SCOPE JOIN 'data/user_account.csv' ON TRUE")
    with pytest.raises(AIError, match="safe query"):
        ask.generate_sql("show everything", "GT001")
    assert not [q for q in seen if "user_account.csv" in q]


# ------------------------------------------------------------------ external access lock
def test_ai_query_runs_with_external_access_disabled(fresh_db):
    rows = ask._run(*ask.scope_sql(ask.validate_sql("SELECT COUNT(*) AS n FROM V_SCOPE"), "GT001"))
    assert rows[0]["n"] > 0
    assert db.query("SELECT current_setting('enable_external_access') AS v").iloc[0]["v"] in (False, 0)
    with pytest.raises(Exception, match="(?i)disabled|permission|cannot access"):
        db.query("SELECT * FROM read_csv('data/user_account.csv')")           # even unvalidated SQL cannot read files
    assert db.query("SELECT COUNT(*) AS n FROM CORE.HIERARCHY_MASTER").iloc[0]["n"] == 23   # normal reads still work


def test_lock_is_idempotent_and_skipped_outside_duckdb(fresh_db, monkeypatch):
    ask._lock_external_access()
    ask._lock_external_access()
    monkeypatch.setattr(db, "get_mode", lambda: "snowflake")
    called = []
    monkeypatch.setattr(db, "execute", lambda *a, **k: called.append(a))
    ask._lock_external_access()
    assert called == []


# ------------------------------------------------------------------ 2 + 3. llm timeout and Ollama options
def _secrets(monkeypatch, **values):
    monkeypatch.setattr(db, "get_secret", lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(db, "_secret", lambda name, default=None: values.get(name, default))


class _Resp:
    ok, status_code, text, headers = True, 200, "", {}

    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def _capture(monkeypatch, data):
    seen = {}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, json=json, timeout=timeout)
        return _Resp(data)
    monkeypatch.setattr(llm.requests, "post", post)
    return seen


def test_timeout_defaults_and_overrides(monkeypatch):
    _secrets(monkeypatch, ollama={"host": "http://h"}, groq={"api_key": "k"}, gemini={"api_key": "k", "timeout": 15})
    assert llm._timeout("ollama") == 300 and llm._timeout("groq") == 60 and llm._timeout("gemini") == 15
    _secrets(monkeypatch, ollama={"host": "http://h", "timeout": "600"})
    assert llm._timeout("ollama") == 600


def test_timeout_is_sent_with_the_request(monkeypatch):
    _secrets(monkeypatch, groq={"api_key": "k", "timeout": 42})
    seen = _capture(monkeypatch, {"choices": [{"message": {"content": "hi"}}]})
    assert llm._groq("p", None) == "hi" and seen["timeout"] == 42


def test_bad_timeout_is_a_clear_error(monkeypatch):
    _secrets(monkeypatch, groq={"api_key": "k", "timeout": "soon"})
    with pytest.raises(llm.ProviderError, match=r"\[groq\] timeout must be a number"):
        llm._groq("p", None)


def test_ollama_default_options(monkeypatch):
    _secrets(monkeypatch, ollama={"host": "http://localhost:11434/"})
    seen = _capture(monkeypatch, {"message": {"content": "ok"}})
    assert llm._ollama("p", "sys") == "ok"
    assert seen["url"] == "http://localhost:11434/api/chat" and seen["timeout"] == 300
    assert seen["json"]["options"] == {"temperature": 0, "seed": 42, "num_ctx": 8192}
    assert "keep_alive" not in seen["json"] and "num_predict" not in seen["json"]["options"]


def test_ollama_options_from_secrets(monkeypatch):
    _secrets(monkeypatch, ollama={"host": "http://h", "model": "qwen2.5:7b", "num_ctx": 4096, "num_predict": "256",
                                  "keep_alive": "30m", "timeout": 120})
    seen = _capture(monkeypatch, {"message": {"content": "ok"}})
    llm._ollama("p", None)
    assert seen["json"]["options"] == {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 256}
    assert seen["json"]["keep_alive"] == "30m" and seen["json"]["model"] == "qwen2.5:7b" and seen["timeout"] == 120


def test_no_provider_message_lists_all_providers(monkeypatch):
    _secrets(monkeypatch, LLM_MODE="groq", DB_MODE="duckdb")
    with pytest.raises(AIError) as err:
        llm.complete("hi")
    for word in ("groq", "gemini", "ollama", "cortex"):
        assert word in str(err.value)


# ------------------------------------------------------------------ 4. summary parser
EXPECTED = ["One 5 of them.", "Two 6 of them.", "Three 7 of them."]


@pytest.mark.parametrize("text", [
    "Here is the summary:\n- One 5 of them.\n- Two 6 of them.\n- Three 7 of them.",
    "1. One 5 of them.\n2. Two 6 of them.\n3. Three 7 of them.",
    "```\n* One 5 of them.\n* Two 6 of them.\n* Three 7 of them.\n```",
    "Here is the executive summary for GT001:\n\n1) One 5 of them.\n2) Two 6 of them.\n3) Three 7 of them.\n\nLet me know!",
    "\u2022 One 5 of them.\n\u2022 Two 6 of them.\n\u2022 Three 7 of them.",
])
def test_bullets_ignore_intro_fences_and_prefixes(text):
    assert summary._bullets(text) == EXPECTED


def test_bullets_plain_lines_without_markers_skip_intro_lines():
    assert summary._bullets("Summary follows:\nOne was good.\nTwo was bad.") == ["One was good.", "Two was bad."]


def test_numbered_list_of_action_lines_is_read(monkeypatch):
    """A10: the model writes action lines only (no numbers); a numbered list in fences is still read."""
    reply = ("Here is the summary:\n```\n1. Coach the weakest DSRs.\n2. Clear the pending plans.\n"
             "3. Review the mock GPS use.\n```")
    monkeypatch.setattr(summary.llm, "complete", lambda prompt, system=None: reply)
    assert summary._generate_actions(["a fact"]) == ["Coach the weakest DSRs.", "Clear the pending plans.",
                                                     "Review the mock GPS use."]
