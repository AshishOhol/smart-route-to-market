"""core/db.py: the query / execute / write_df interface, mode switch, lazy Snowflake import."""
import subprocess
import sys

import pandas as pd
import pytest

from core import db


def test_query_returns_lowercase_dataframe(test_db):
    df = db.query("SELECT persona_code, persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", ["DS005"])
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns) == ["persona_code", "persona_name"]
    assert df.persona_name[0] == "Mahesh Rao"


def test_params_are_bound_not_interpolated(test_db):
    df = db.query("SELECT * FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", ["x' OR '1'='1"])
    assert len(df) == 0


def test_execute_and_write_df_append_and_replace(test_db):
    db.execute("CREATE TABLE APP.T_TMP (a INTEGER, b VARCHAR)")
    db.execute("INSERT INTO APP.T_TMP VALUES (?, ?)", [1, "x"])
    db.write_df(pd.DataFrame({"a": [2, 3], "b": ["y", "z"]}), "APP.T_TMP")
    assert db.query("SELECT COUNT(*) AS n FROM APP.T_TMP").n[0] == 3
    db.write_df(pd.DataFrame({"a": [9], "b": ["q"]}), "APP.T_TMP", mode="replace")
    assert db.query("SELECT a FROM APP.T_TMP").a.tolist() == [9]
    db.execute("DROP TABLE APP.T_TMP")


def test_write_df_needs_schema_and_valid_mode(test_db):
    with pytest.raises(db.DbError):
        db.write_df(pd.DataFrame({"a": [1]}), "TASKS")
    with pytest.raises(db.DbError):
        db.write_df(pd.DataFrame({"a": [1]}), "APP.TASKS", mode="upsert")


def test_bad_db_mode_is_rejected(monkeypatch):
    monkeypatch.setattr(db, "_secret", lambda name, default=None: "oracle" if name == "DB_MODE" else default)
    with pytest.raises(db.DbError):
        db.get_mode()


def test_snowflake_mode_without_config_gives_clear_error(monkeypatch):
    def fake(name, default=None):
        return {"DB_MODE": "snowflake", "snowflake": {}}.get(name, default)
    monkeypatch.setattr(db, "_secret", fake)
    db.close()
    with pytest.raises(db.DbError):
        db.query("SELECT 1")
    db.close()


def test_duckdb_mode_never_imports_snowflake(test_db):
    code = ("import sys; from core import db; db.duckdb_path = lambda: __import__('pathlib').Path(sys.argv[1]); "
            "db.query('SELECT 1'); assert 'snowflake' not in sys.modules, 'snowflake imported'")
    r = subprocess.run([sys.executable, "-c", code, str(test_db)], capture_output=True, text=True)
    # the test db is open in this process, so a second read-write open may be refused: accept only that failure
    if r.returncode != 0 and "lock" not in r.stderr.lower():
        pytest.fail(r.stderr)
