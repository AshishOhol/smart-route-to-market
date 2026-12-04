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
