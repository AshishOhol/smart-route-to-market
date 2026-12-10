"""Read-only data-quality checks on data/srtm.duckdb (opened read_only; nothing is written)."""
from datetime import date
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")
REAL = Path(__file__).resolve().parents[1] / "data" / "srtm.duckdb"
WIN_START, WIN_END = date(2026, 9, 1), date(2026, 12, 10)

COUNTS = {"HIERARCHY_MASTER": 23, "USER_ACCOUNT": 23, "DISTRIBUTOR_MASTER": 4, "BEAT_MASTER": 40, "OUTLET_MASTER": 1000,
          "OUTLET_UNIVERSE": 1400, "SKU_MASTER": 30, "CALENDAR": 122}
NOT_EMPTY = ["PLAN_HEADER", "JOURNEY_PLAN", "VISIT_LOG", "ORDER_LINE", "INVOICE_LINE", "TARGETS", "ATTENDANCE_LOG",
             "LEAVE_LOG", "DISTRIBUTOR_CLAIM", "CARRY_DROPPED", "MOVE_DAY_SUGGESTION", "CONFIG_THRESHOLD"]
KEYS = {"HIERARCHY_MASTER": ["persona_code", "persona_name", "role"], "USER_ACCOUNT": ["persona_code", "login_name", "password_hash", "role"],
        "OUTLET_MASTER": ["outlet_code", "beat_code", "dsr_code", "latitude", "longitude"], "BEAT_MASTER": ["beat_code", "dsr_code", "tse_code"],
        "SKU_MASTER": ["sku_code", "ptr"], "PLAN_HEADER": ["plan_header_id", "plan_date", "persona_code", "plan_status"],
        "JOURNEY_PLAN": ["plan_id", "plan_header_id", "plan_date", "persona_code", "outlet_code", "visit_status"],
        "VISIT_LOG": ["visit_id", "visit_date", "persona_code", "outlet_code"],
        "ORDER_LINE": ["order_line_id", "order_id", "order_date", "outlet_code", "dsr_code", "sku_code", "qty"],
        "INVOICE_LINE": ["invoice_line_id", "invoice_id", "invoice_date", "outlet_code", "dsr_code", "sku_code"],
        "ATTENDANCE_LOG": ["attendance_id", "persona_code", "att_date", "status"], "TARGETS": ["target_month", "persona_code", "target_value"],
        "CONFIG_THRESHOLD": ["param_name", "value"]}
UNIQUE = {"HIERARCHY_MASTER": "persona_code", "USER_ACCOUNT": "persona_code", "OUTLET_MASTER": "outlet_code", "BEAT_MASTER": "beat_code",
          "SKU_MASTER": "sku_code", "PLAN_HEADER": "plan_header_id", "JOURNEY_PLAN": "plan_id", "VISIT_LOG": "visit_id",
          "ORDER_LINE": "order_line_id", "INVOICE_LINE": "invoice_line_id", "ATTENDANCE_LOG": "attendance_id",
          "CONFIG_THRESHOLD": "param_name", "CALENDAR": "cal_date"}
# (child table, child column, parent table, parent column)
LINKS = [("HIERARCHY_MASTER", "reports_to", "HIERARCHY_MASTER", "persona_code"),
         ("USER_ACCOUNT", "persona_code", "HIERARCHY_MASTER", "persona_code"),
         ("BEAT_MASTER", "dsr_code", "HIERARCHY_MASTER", "persona_code"), ("BEAT_MASTER", "tse_code", "HIERARCHY_MASTER", "persona_code"),
         ("BEAT_MASTER", "distributor_code", "DISTRIBUTOR_MASTER", "distributor_code"),
         ("OUTLET_MASTER", "beat_code", "BEAT_MASTER", "beat_code"), ("OUTLET_MASTER", "dsr_code", "HIERARCHY_MASTER", "persona_code"),
         ("OUTLET_MASTER", "distributor_code", "DISTRIBUTOR_MASTER", "distributor_code"),
         ("OUTLET_UNIVERSE", "matched_outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("OUTLET_UNIVERSE", "nearest_beat_code", "BEAT_MASTER", "beat_code"),
         ("PLAN_HEADER", "persona_code", "HIERARCHY_MASTER", "persona_code"), ("PLAN_HEADER", "beat_code", "BEAT_MASTER", "beat_code"),
         ("PLAN_HEADER", "approved_by", "HIERARCHY_MASTER", "persona_code"), ("PLAN_HEADER", "plan_date", "CALENDAR", "cal_date"),
         ("JOURNEY_PLAN", "plan_header_id", "PLAN_HEADER", "plan_header_id"), ("JOURNEY_PLAN", "outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("JOURNEY_PLAN", "persona_code", "HIERARCHY_MASTER", "persona_code"), ("JOURNEY_PLAN", "visit_id", "VISIT_LOG", "visit_id"),
         ("VISIT_LOG", "persona_code", "HIERARCHY_MASTER", "persona_code"), ("VISIT_LOG", "outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("VISIT_LOG", "plan_id", "JOURNEY_PLAN", "plan_id"), ("VISIT_LOG", "visit_date", "CALENDAR", "cal_date"),
         ("ORDER_LINE", "visit_id", "VISIT_LOG", "visit_id"), ("ORDER_LINE", "outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("ORDER_LINE", "dsr_code", "HIERARCHY_MASTER", "persona_code"), ("ORDER_LINE", "sku_code", "SKU_MASTER", "sku_code"),
         ("ORDER_LINE", "distributor_code", "DISTRIBUTOR_MASTER", "distributor_code"),
         ("INVOICE_LINE", "outlet_code", "OUTLET_MASTER", "outlet_code"), ("INVOICE_LINE", "dsr_code", "HIERARCHY_MASTER", "persona_code"),
         ("INVOICE_LINE", "sku_code", "SKU_MASTER", "sku_code"), ("INVOICE_LINE", "distributor_code", "DISTRIBUTOR_MASTER", "distributor_code"),
         ("ATTENDANCE_LOG", "persona_code", "HIERARCHY_MASTER", "persona_code"), ("LEAVE_LOG", "persona_code", "HIERARCHY_MASTER", "persona_code"),
         ("LEAVE_LOG", "approved_by", "HIERARCHY_MASTER", "persona_code"), ("TARGETS", "persona_code", "HIERARCHY_MASTER", "persona_code"),
         ("DISTRIBUTOR_CLAIM", "dsr_code", "HIERARCHY_MASTER", "persona_code"),
         ("DISTRIBUTOR_CLAIM", "distributor_code", "DISTRIBUTOR_MASTER", "distributor_code"),
         ("CARRY_DROPPED", "dsr_code", "HIERARCHY_MASTER", "persona_code"), ("CARRY_DROPPED", "outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("MOVE_DAY_SUGGESTION", "outlet_code", "OUTLET_MASTER", "outlet_code"),
         ("MOVE_DAY_SUGGESTION", "dsr_code", "HIERARCHY_MASTER", "persona_code")]
# (table, column, low, high): inclusive ranges; None = open
RANGES = [("VISIT_LOG", "duration_min", 0, 600), ("VISIT_LOG", "distance_m", 0, 100000), ("VISIT_LOG", "gps_lat", 12.5, 13.5),
          ("VISIT_LOG", "gps_lon", 77.0, 78.0), ("OUTLET_MASTER", "latitude", 12.5, 13.5), ("OUTLET_MASTER", "longitude", 77.0, 78.0),
          ("ORDER_LINE", "qty", 1, None), ("ORDER_LINE", "ptr", 0.01, None), ("ORDER_LINE", "line_value", 0, None),
          ("INVOICE_LINE", "invoiced_qty", 0, None), ("INVOICE_LINE", "line_value", 0, None), ("TARGETS", "target_value", 0, None),
          ("ATTENDANCE_LOG", "hours_worked", 0, 24), ("BEAT_MASTER", "planned_outlet_count", 1, None),
          ("BEAT_MASTER", "weekday_iso", 1, 5), ("PLAN_HEADER", "total_outlets", 0, 60), ("JOURNEY_PLAN", "plan_seq", 1, 60)]
DATES = [("VISIT_LOG", "visit_date"), ("PLAN_HEADER", "plan_date"), ("JOURNEY_PLAN", "plan_date"), ("ORDER_LINE", "order_date"),
         ("INVOICE_LINE", "invoice_date"), ("ATTENDANCE_LOG", "att_date"), ("CARRY_DROPPED", "close_date"), ("CALENDAR", "cal_date")]


@pytest.fixture(scope="module")
def con():
    if not REAL.exists():
        pytest.skip("data/srtm.duckdb not built")
    c = duckdb.connect(str(REAL), read_only=True)
    yield c
    c.close()


def one(con, sql):
    return con.execute(sql).fetchone()[0]


@pytest.mark.parametrize("table,n", COUNTS.items())
def test_fixed_row_counts(con, table, n):
    assert one(con, f"SELECT COUNT(*) FROM CORE.{table}") == n


@pytest.mark.parametrize("table", NOT_EMPTY)
def test_tables_not_empty(con, table):
    assert one(con, f"SELECT COUNT(*) FROM CORE.{table}") > 0


def test_org_shape(con):
    got = dict(con.execute("SELECT role, COUNT(*) FROM CORE.HIERARCHY_MASTER GROUP BY role").fetchall())
    assert got == {"GT": 1, "CH": 2, "RSM": 4, "ASM": 4, "TSE": 4, "DSR": 8}


@pytest.mark.parametrize("table,cols", KEYS.items())
def test_no_nulls_in_key_columns(con, table, cols):
    for c in cols:
        assert one(con, f"SELECT COUNT(*) FROM CORE.{table} WHERE {c} IS NULL") == 0, f"{table}.{c} has NULLs"


@pytest.mark.parametrize("table,col", UNIQUE.items())
def test_keys_are_unique(con, table, col):
    assert one(con, f"SELECT COUNT(*) - COUNT(DISTINCT {col}) FROM CORE.{table}") == 0


@pytest.mark.parametrize("child,ccol,parent,pcol", LINKS)
def test_foreign_keys_exist_in_parent(con, child, ccol, parent, pcol):
    bad = one(con, f"SELECT COUNT(*) FROM CORE.{child} c WHERE c.{ccol} IS NOT NULL AND NOT EXISTS "
                   f"(SELECT 1 FROM CORE.{parent} p WHERE p.{pcol} = c.{ccol})")
    assert bad == 0, f"{bad} {child}.{ccol} values missing from {parent}.{pcol}"


@pytest.mark.parametrize("table,col,low,high", RANGES)
def test_values_in_range(con, table, col, low, high):
    cond = []
    if low is not None:
        cond.append(f"{col} < {low}")
    if high is not None:
        cond.append(f"{col} > {high}")
    assert one(con, f"SELECT COUNT(*) FROM CORE.{table} WHERE {' OR '.join(cond)}") == 0


def test_calendar_covers_the_window(con):
    """The calendar runs to month end (31 Dec) by design: it must cover the data window, not stop at it."""
    lo, hi = con.execute("SELECT MIN(cal_date), MAX(cal_date) FROM CORE.CALENDAR").fetchone()
    assert lo <= WIN_START and hi >= WIN_END


@pytest.mark.parametrize("table,col", [d for d in DATES if d[0] != "CALENDAR"])
def test_dates_inside_data_window(con, table, col):
    lo, hi = con.execute(f"SELECT MIN(CAST({col} AS DATE)), MAX(CAST({col} AS DATE)) FROM CORE.{table}").fetchone()
    assert WIN_START <= lo and hi <= WIN_END, f"{table}.{col} spans {lo} .. {hi}"


def test_percentages_and_scores_in_range(con):
    assert one(con, "SELECT COUNT(*) FROM APP.V_KPI_SUMMARY WHERE score_pct < 0 OR score_pct > 1 OR adherence_pct < 0 OR adherence_pct > 1.5 "
                    "OR completion_done_pct < 0 OR completion_done_pct > 1.5") == 0
    assert one(con, "SELECT COUNT(*) FROM APP.V_KPI_QUALITY WHERE invalid_pct < 0 OR invalid_pct > 1") == 0
    assert one(con, "SELECT COUNT(*) FROM APP.V_KPI_DAILY WHERE completion_pct < 0 OR completion_pct > 1.5") == 0


def test_view_scope_has_every_person_for_gt(con):
    assert one(con, "SELECT COUNT(*) FROM APP.V_SCOPE WHERE viewer_code = 'GT001'") == 23


def test_only_the_open_demo_visit_has_no_result(con):
    """is_genuine is NULL only for a visit still open at the demo clock (no check-out, no outcome)."""
    rows = con.execute("SELECT visit_id, visit_date, check_out, outcome FROM CORE.VISIT_LOG WHERE is_genuine IS NULL").fetchall()
    assert len(rows) <= 1
    for _id, day, check_out, outcome in rows:
        assert str(day)[:10] == WIN_END.isoformat() and check_out is None and outcome is None


def test_geofence_threshold_is_configured(con):
    assert one(con, "SELECT COUNT(*) FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'GEOFENCE_M'") == 1


def test_visit_flags_consistent(con):
    assert one(con, "SELECT COUNT(*) FROM CORE.VISIT_LOG WHERE is_genuine AND (mock_location OR distance_m > "
                    "(SELECT CAST(value AS DOUBLE) FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'GEOFENCE_M'))") == 0
    assert one(con, "SELECT COUNT(*) FROM CORE.VISIT_LOG WHERE is_genuine = FALSE AND invalid_reason IS NULL") == 0
    assert one(con, "SELECT COUNT(*) FROM CORE.VISIT_LOG WHERE check_out < check_in") == 0
