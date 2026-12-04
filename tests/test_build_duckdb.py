"""A0 tests: data/srtm.duckdb matches the CSVs row for row, with proper types."""
import duckdb
import pytest

from loader import build_duckdb as b


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("a0") / "a0.duckdb"  # never rebuild the real data/srtm.duckdb in a test
    b.build(db_path=path)
    c = duckdb.connect(str(path), read_only=True)
    yield c
    c.close()


def test_row_counts_match_csv(con):
    for stem, table in b.TABLES.items():
        n = con.execute(f"SELECT COUNT(*) FROM CORE.{table}").fetchone()[0]
        assert n == b.count_csv_rows(b.DATA_DIR / f"{stem}.csv"), table


def test_known_counts(con):
    q = lambda t: con.execute(f"SELECT COUNT(*) FROM CORE.{t}").fetchone()[0]
    assert q("HIERARCHY_MASTER") == 23 and q("OUTLET_MASTER") == 1000
    assert q("BEAT_MASTER") == 40 and q("VISIT_LOG") == 14071 and q("PLAN_HEADER") == 807


def test_types(con):
    def typ(t, c):
        return con.execute(f"SELECT data_type FROM information_schema.columns "
                           f"WHERE table_schema='CORE' AND table_name='{t}' AND column_name='{c}'").fetchone()[0]
    assert typ("VISIT_LOG", "visit_date") == "DATE"
    assert typ("VISIT_LOG", "check_in") == "TIMESTAMP"
    assert typ("VISIT_LOG", "is_genuine") == "BOOLEAN"
    assert typ("JOURNEY_PLAN", "plan_date") == "DATE"
    assert typ("HIERARCHY_MASTER", "phone") == "VARCHAR"


def test_blank_is_null(con):
    # 20 Leave rows; 19 have no day_start. The 20th is the planted TS002 story (on leave 4 Dec but has visits).
    n = con.execute("SELECT COUNT(*) FROM CORE.ATTENDANCE_LOG WHERE status='Leave' AND day_start IS NULL").fetchone()[0]
    assert n == 19


def test_mismatch_fails_loudly(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "count_csv_rows", lambda p: -1)
    with pytest.raises(b.BuildError):
        b.build(db_path=tmp_path / "x.duckdb")
    assert not (tmp_path / "x.duckdb").exists()
