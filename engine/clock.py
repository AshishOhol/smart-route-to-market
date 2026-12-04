"""Demo clock: 'now' lives in CONFIG_THRESHOLD.DEMO_NOW, never the laptop clock (CONTRACT 3.2)."""
from datetime import datetime, time, timedelta

from core import db
from engine._util import TS_FMT, config_value, fetch_one, parse_date, parse_ts

KEY = "DEMO_NOW"


def now_dt() -> datetime:
    """Demo 'now' as a datetime (IST, naive)."""
    return parse_ts(config_value(KEY))


def now() -> str:
    """Demo 'now' as 'YYYY-MM-DD HH:MM:SS'."""
    return now_dt().strftime(TS_FMT)


def today() -> str:
    """Demo date as 'YYYY-MM-DD'."""
    return now_dt().strftime("%Y-%m-%d")


def set_now(value) -> str:
    """Store a new demo time (string or datetime) and return it as text."""
    text = parse_ts(value).strftime(TS_FMT)
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = ? WHERE param_name = ?", [text, KEY])
    return text


def advance_day() -> dict:
    """Move the clock to 07:00 of the next working day (CALENDAR.is_working_day); runs no job."""
    previous = now_dt()
    row = fetch_one("SELECT MIN(cal_date) AS d FROM CORE.CALENDAR "
                    "WHERE is_working_day = TRUE AND cal_date > ?", [previous.strftime("%Y-%m-%d")])
    if row is None or row["d"] is None:
        raise ValueError("CALENDAR has no later working day")
    nxt = datetime.combine(parse_date(row["d"]), time(7, 0))
    set_now(nxt)
    return {"previous": previous.strftime(TS_FMT), "now": nxt.strftime(TS_FMT)}


def advance_to(hour: int, minute: int = 0) -> str:
    """Move the clock forward to hh:mm of the current day if earlier (never backwards)."""
    cur = now_dt()
    target = datetime.combine(cur.date(), time(hour, minute))
    if target > cur:
        set_now(target)
    return now()
