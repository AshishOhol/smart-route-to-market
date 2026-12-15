"""Database access: DuckDB (default) or Snowflake behind one interface (A2).

    query(sql, params)  -> pandas DataFrame (column names lower-case on both back ends)
    execute(sql, params) -> None
    write_df(df, table, mode="append") -> None

Parameters use the qmark style (`?`) on both back ends. Tables are always written
with an explicit schema prefix (APP. / CORE.). Engine-specific SQL, if ever needed,
belongs in this file only. DB_MODE comes from st.secrets, then the DB_MODE env var.
"""
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DUCKDB_PATH = "data/srtm.duckdb"

_lock = threading.RLock()
_state = {"conn": None, "key": None, "tx": False}


class DbError(Exception):
    """Raised for configuration or connection problems (message is user-safe)."""


# ---------------------------------------------------------------- settings
def _secret(name: str, default=None):
    """Read a top-level key from st.secrets, falling back to the env var of the same name."""
    try:
        import streamlit as st
        value = st.secrets[name]
        return value if isinstance(value, str) else dict(value)
    except (FileNotFoundError, KeyError, AttributeError):
        pass
    except Exception as err:  # StreamlitSecretNotFoundError / TOML parse errors
        if type(err).__name__ != "StreamlitSecretNotFoundError":
            raise DbError(f"Cannot read secrets: {type(err).__name__}") from err
    return os.environ.get(name, default)


def get_secret(name: str, default=None):
    """Public read of a top-level secret (str or dict), falling back to the env var."""
    return _secret(name, default)


def get_mode() -> str:
    """Return 'duckdb' or 'snowflake'."""
    mode = str(_secret("DB_MODE", "duckdb")).strip().lower()
    if mode not in ("duckdb", "snowflake"):
        raise DbError(f"DB_MODE must be duckdb or snowflake, got '{mode}'")
    return mode


def duckdb_path() -> Path:
    """Path of the DuckDB file ([duckdb] path in secrets, else data/srtm.duckdb)."""
    section = _secret("duckdb", {}) or {}
    raw = section.get("path") if isinstance(section, dict) else None
    path = Path(raw or DEFAULT_DUCKDB_PATH)
    return path if path.is_absolute() else ROOT / path


# ---------------------------------------------------------------- connections
def _connect_duckdb():
    import duckdb
    path = duckdb_path()
    if not path.exists():
        raise DbError(f"DuckDB file not found: {path}. Run: python -m loader.build_duckdb")
    return duckdb.connect(str(path))


def _snowflake_auth(cfg: dict) -> dict:
    """Pick the auth fields that are filled: password, private key, or token."""
    if cfg.get("password"):
        return {"password": cfg["password"]}
    if cfg.get("private_key_path"):
        from cryptography.hazmat.primitives import serialization  # lazy: Snowflake only
        passphrase = cfg.get("private_key_passphrase") or None
        with open(cfg["private_key_path"], "rb") as f:
            key = serialization.load_pem_private_key(
                f.read(), password=passphrase.encode() if passphrase else None)
        der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        return {"private_key": der}
    if cfg.get("token"):
        return {"authenticator": "PROGRAMMATIC_ACCESS_TOKEN", "token": cfg["token"]}
    raise DbError("Snowflake: fill one of password, private_key_path or token in [snowflake]")


def _connect_snowflake():
    try:
        import snowflake.connector  # lazy: the app runs without this package
    except ImportError as err:
        raise DbError("snowflake-connector-python is not installed "
                      "(pip install -r requirements-snowflake.txt)") from err
    cfg = _secret("snowflake", {}) or {}
    missing = [k for k in ("account", "user", "warehouse", "database") if not cfg.get(k)]
    if missing:
        raise DbError(f"Snowflake not configured: missing {', '.join(missing)} in [snowflake]")
    args = {k: cfg[k] for k in ("account", "user", "role", "warehouse", "database") if cfg.get(k)}
    args["schema"] = cfg.get("schema_app") or "APP"
    args.update(_snowflake_auth(cfg))
    return snowflake.connector.connect(paramstyle="qmark", **args)


def get_connection():
    """Return the shared connection for the current DB_MODE (opened on first use)."""
    mode = get_mode()
    key = (mode, str(duckdb_path()) if mode == "duckdb" else "snowflake")
    with _lock:
        if _state["conn"] is None or _state["key"] != key:
            close()
            _state["conn"] = _connect_duckdb() if mode == "duckdb" else _connect_snowflake()
            _state["key"] = key
        return _state["conn"]


def test_snowflake() -> dict:
    """Open a separate Snowflake connection (whatever DB_MODE is) and return {account, warehouse}. Raises DbError."""
    conn = _connect_snowflake()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT CURRENT_ACCOUNT(), CURRENT_WAREHOUSE()")
            account, warehouse = cur.fetchone()
        finally:
            cur.close()
    except DbError:
        raise
    except Exception as err:  # connector errors differ by version; never echo credentials
        raise DbError(f"Snowflake connection failed ({type(err).__name__})") from None
    finally:
        conn.close()
    return {"account": account, "warehouse": warehouse}


def close() -> None:
    """Close the shared connection (tests and rebuilds)."""
    with _lock:
        if _state["conn"] is not None:
            _state["conn"].close()
        _state["conn"], _state["key"], _state["tx"] = None, None, False


# ---------------------------------------------------------------- public API
def query(sql: str, params=None) -> pd.DataFrame:
    """Run a SELECT and return a DataFrame with lower-case column names."""
    with _lock:
        conn = get_connection()
        if get_mode() == "duckdb":
            df = conn.execute(sql, list(params or [])).df()
        else:
            cur = conn.cursor()
            try:
                cur.execute(sql, list(params or []))
                df = pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])
            finally:
                cur.close()
    df.columns = [str(c).lower() for c in df.columns]
    return df


def execute(sql: str, params=None) -> None:
    """Run one INSERT / UPDATE / DELETE / DDL statement."""
    with _lock:
        conn = get_connection()
        if get_mode() == "duckdb":
            conn.execute(sql, list(params or []))
        else:
            cur = conn.cursor()
            try:
                cur.execute(sql, list(params or []))
            finally:
                cur.close()


@contextmanager
def transaction():
    """BEGIN ... COMMIT on the shared connection; any error rolls everything back and is re-raised.

    Every query / execute / write_df inside the block uses the same connection, so it joins the transaction (the lock is
    held, so no other thread interleaves). Nested use joins the outer transaction. Plain BEGIN / COMMIT / ROLLBACK run on
    DuckDB and on Snowflake (no DDL inside: Snowflake commits at DDL).
    """
    with _lock:
        if _state["tx"]:
            yield
            return
        execute("BEGIN")
        _state["tx"] = True
        try:
            yield
            execute("COMMIT")
        except BaseException as err:
            try:
                execute("ROLLBACK")
            except Exception as rollback_err:
                raise DbError("Rollback failed after an error; the data may be incomplete") from err
            raise
        finally:
            _state["tx"] = False


def write_df(df: pd.DataFrame, table: str, mode: str = "append") -> None:
    """Write a DataFrame to `SCHEMA.TABLE`. mode: 'append' (default) or 'replace'."""
    if mode not in ("append", "replace"):
        raise DbError("write_df mode must be 'append' or 'replace'")
    if "." not in table:
        raise DbError("write_df needs a schema-qualified table name, e.g. APP.TASKS")
    with _lock:
        conn = get_connection()
        if get_mode() == "duckdb":
            _write_duckdb(conn, df, table, mode)
        else:
            _write_snowflake(conn, df, table, mode)


def _write_duckdb(conn, df, table, mode):
    """Bulk insert through a registered DataFrame, matching columns by name."""
    cols = ", ".join(df.columns)
    conn.register("_write_df", df)
    try:
        if mode == "replace":
            conn.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT {cols} FROM _write_df")
        else:
            conn.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM _write_df")
    finally:
        conn.unregister("_write_df")


def _write_snowflake(conn, df, table, mode):
    """Bulk write with write_pandas (column names upper-cased, as Snowflake stores them)."""
    from snowflake.connector.pandas_tools import write_pandas  # lazy
    schema, name = table.split(".", 1)
    out = df.copy()
    out.columns = [c.upper() for c in out.columns]
    write_pandas(conn, out, name.upper(), schema=schema.upper(),
                 auto_create_table=(mode == "replace"), overwrite=(mode == "replace"))
