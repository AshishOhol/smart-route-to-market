"""Shared fixture: a throw-away DuckDB (CSVs + APP tables + views) so tests never touch data/srtm.duckdb."""
import pytest

from core import db
from loader import apply_sql, build_duckdb


@pytest.fixture(scope="session")
def test_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("duck") / "test.duckdb"
    build_duckdb.build(db_path=path)
    real = db.duckdb_path
    db.duckdb_path = lambda: path
    db.close()
    apply_sql.apply_all()
    yield path
    db.close()
    db.duckdb_path = real


@pytest.fixture
def fresh_db(test_db, tmp_path):
    """Function-scoped private copy of the test DB, so engine tests can write freely (clock, visits, jobs)."""
    import shutil
    db.close()                                   # flush the template file before copying
    copy = tmp_path / "fresh.duckdb"
    shutil.copy(test_db, copy)
    original = db.duckdb_path
    db.duckdb_path = lambda: copy
    db.close()
    yield copy
    db.close()
    db.duckdb_path = original


@pytest.fixture(autouse=True)
def no_real_email(monkeypatch):
    """Tests never send real mail, whatever is in the developer's secrets.toml (SMTP counts as not configured)."""
    from engine import emailer
    monkeypatch.setattr(emailer, "_smtp_config", lambda: None)
