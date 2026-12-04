"""A3 clock: demo time lives in CONFIG_THRESHOLD.DEMO_NOW; advance_day goes to 07:00 of the next working day."""
from engine import clock


def test_clock_starts_at_as_of(fresh_db):
    assert clock.now() == "2026-12-10 12:00:00"
    assert clock.today() == "2026-12-10"


def test_advance_day_moves_to_0700_next_working_day(fresh_db):
    assert clock.advance_day() == {"previous": "2026-12-10 12:00:00", "now": "2026-12-11 07:00:00"}
    assert clock.now() == "2026-12-11 07:00:00"


def test_advance_day_skips_weekend(fresh_db):
    clock.set_now("2026-12-11 19:00")                 # Friday 11 Dec
    assert clock.advance_day()["now"] == "2026-12-14 07:00:00"   # Monday


def test_advance_to_never_goes_backwards(fresh_db):
    assert clock.advance_to(7, 30) == "2026-12-10 12:00:00"
    assert clock.advance_to(19, 0) == "2026-12-10 19:00:00"
