"""Small shared helpers for engine/: DB reads, id generation, insert-once, geo maths."""
import math
from collections import Counter
from datetime import date, datetime

import pandas as pd

from core import db

TS_FMT = "%Y-%m-%d %H:%M:%S"


def to_py(value):
    """Convert pandas/numpy values to plain Python (NaN/NaT -> None, timestamps -> strings)."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        # DuckDB hands DATE columns back as midnight timestamps: show those as 'YYYY-MM-DD'
        midnight = (value.hour, value.minute, value.second) == (0, 0, 0)
        return value.strftime("%Y-%m-%d" if midnight else TS_FMT)
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "item"):          # numpy scalar
        return value.item()
    return value


def fetch(sql: str, params=None) -> list:
    """Run a SELECT and return list[dict] with plain Python values."""
    df = db.query(sql, params)
    return [{k: to_py(v) for k, v in row.items()} for row in df.to_dict("records")]


def fetch_one(sql: str, params=None):
    """First row of a SELECT as dict, or None."""
    rows = fetch(sql, params)
    return rows[0] if rows else None


def config_value(name: str, default=None) -> str:
    """Read one CONFIG_THRESHOLD value (as text). Thresholds are never hard-coded."""
    row = fetch_one("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?", [name])
    if row is None:
        if default is None:
            raise KeyError(f"CONFIG_THRESHOLD has no '{name}'")
        return default
    return row["value"]


def config_float(name: str) -> float:
    """CONFIG_THRESHOLD value as float."""
    return float(config_value(name))


def parse_ts(text) -> datetime:
    """'YYYY-MM-DD HH:MM[:SS]' (or datetime) -> datetime."""
    if isinstance(text, datetime):
        return text
    text = str(text)
    return datetime.strptime(text, TS_FMT if len(text) > 16 else "%Y-%m-%d %H:%M")


def parse_date(text) -> date:
    """'YYYY-MM-DD' (extra time part ignored) -> date."""
    return datetime.strptime(str(text)[:10], "%Y-%m-%d").date()


def next_id(prefix: str, table: str, column: str, width: int = 6) -> str:
    """prefix + (highest existing number + 1), zero-padded. Single-process demo, not concurrent-safe."""
    cut = len(prefix) + 1
    row = fetch_one(f"SELECT MAX(CAST(SUBSTR({column}, {cut}) AS INTEGER)) AS n "
                    f"FROM {table} WHERE {column} LIKE ?", [prefix + "%"])
    n = row["n"] if row and row["n"] is not None else 0
    return f"{prefix}{n + 1:0{width}d}"


def insert_once(table: str, row: dict, key_cols: list) -> bool:
    """INSERT ... WHERE NOT EXISTS on key_cols (Snowflake does not enforce keys).

    Returns True if inserted, False if a row with the same key already existed (counted as a duplicate).
    """
    cols = list(row)
    marks = ", ".join("?" for _ in cols)
    cond = " AND ".join(f"t.{k} IS NOT DISTINCT FROM ?" for k in key_cols)
    key_values = [row[k] for k in key_cols]
    if fetch_one(f"SELECT COUNT(*) AS n FROM {table} t WHERE {cond}", key_values)["n"]:
        bump("duplicates_skipped")
        return False
    db.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {marks} "
               f"WHERE NOT EXISTS (SELECT 1 FROM {table} t WHERE {cond})", [row[c] for c in cols] + key_values)
    return True


# ---------------------------------------------------------------- job tally
TALLY = Counter()


def bump(key: str, n: int = 1) -> None:
    """Count something that happened (jobs.run_job reads and resets the tally)."""
    TALLY[key] += n


def reset_tally() -> None:
    """Start a fresh tally."""
    TALLY.clear()


# ---------------------------------------------------------------- geo
EARTH_R = 6_371_000.0


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def destination(lat, lon, dist_m, bearing_rad):
    """Point dist_m metres from (lat, lon) along a bearing (great-circle)."""
    d = dist_m / EARTH_R
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(bearing_rad))
    l2 = l1 + math.atan2(math.sin(bearing_rad) * math.sin(d) * math.cos(p1),
                         math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)
