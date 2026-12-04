"""Build data/srtm.duckdb: load the 20 generated CSVs into schema CORE (A0).

Run:  python -m loader.build_duckdb
Rebuilds the whole file from scratch (APP tables/views are re-created by loader.apply_sql).
"""
import csv
import os
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "srtm.duckdb"

# CSV file stem -> CORE table name (PROJECT_BRIEF section 6).
TABLES = {
    "calendar": "CALENDAR", "hierarchy_master": "HIERARCHY_MASTER",
    "distributor_master": "DISTRIBUTOR_MASTER", "beat_master": "BEAT_MASTER",
    "outlet_master": "OUTLET_MASTER", "sku_master": "SKU_MASTER",
    "outlet_universe": "OUTLET_UNIVERSE", "user_account": "USER_ACCOUNT",
    "config_threshold": "CONFIG_THRESHOLD", "leave": "LEAVE_LOG",
    "attendance": "ATTENDANCE_LOG", "visit": "VISIT_LOG",
    "claim": "DISTRIBUTOR_CLAIM", "plan_header": "PLAN_HEADER",
    "journey_plan": "JOURNEY_PLAN", "order_line": "ORDER_LINE",
    "invoice_line": "INVOICE_LINE", "targets": "TARGETS",
    "carry_dropped": "CARRY_DROPPED", "move_day_suggestion": "MOVE_DAY_SUGGESTION",
}

# Columns that must stay text even if every value looks numeric.
FORCE_VARCHAR = {"HIERARCHY_MASTER": ["phone"]}


class BuildError(Exception):
    """Raised when a CSV and its table disagree."""


def count_csv_rows(path: Path) -> int:
    """Count data rows with the csv module (independent of DuckDB)."""
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)  # header
        return sum(1 for row in reader if row)


def _read_sql(csv_path: Path, table: str) -> str:
    """SQL that reads one CSV with detected types and blanks as NULL."""
    types = FORCE_VARCHAR.get(table)
    extra = ", types={" + ", ".join(f"'{c}': 'VARCHAR'" for c in types) + "}" if types else ""
    return (f"SELECT * FROM read_csv('{csv_path.as_posix()}', header=true, "
            f"sample_size=-1, nullstr=''{extra})")


def build(db_path: Path = DB_PATH, data_dir: Path = DATA_DIR) -> dict:
    """Load all CSVs into CORE; return {table: row_count}; raise BuildError on any mismatch."""
    tmp = db_path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    counts = {}
    try:
        con.execute("CREATE SCHEMA CORE")
        con.execute("CREATE SCHEMA APP")
        for stem, table in TABLES.items():
            path = data_dir / f"{stem}.csv"
            if not path.exists():
                raise BuildError(f"Missing CSV: {path}")
            con.execute(f"CREATE TABLE CORE.{table} AS {_read_sql(path, table)}")
            loaded = con.execute(f"SELECT COUNT(*) FROM CORE.{table}").fetchone()[0]
            expected = count_csv_rows(path)
            if loaded != expected:
                raise BuildError(f"{table}: loaded {loaded} rows, CSV has {expected}")
            counts[table] = loaded
    except Exception:
        con.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()
    os.replace(tmp, db_path)
    return counts


if __name__ == "__main__":
    try:
        result = build()
    except BuildError as err:
        print(f"BUILD FAILED: {err}")
        sys.exit(1)
    for name, n in result.items():
        print(f"{name:22s}{n:>8,}")
    print(f"OK: {len(result)} tables -> {DB_PATH}")
