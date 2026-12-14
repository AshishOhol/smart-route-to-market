"""Signal rules (engine/signal_rules.py): hand-built cases for every rule and its settings, plus the hand-checked figures of
docs/poc_assessment.md recomputed from the committed CSV files (in-memory DuckDB, 1-9 Dec 2026 unless a test says 1-10 Dec).

No model, no demo clock, no data/srtm.duckdb, no open demo check-in. The one test that reads CONFIG_THRESHOLD uses the
throw-away CSV-built test_db. The per-role market-day keys (MIN_VISITS_MARKET_DAY_DSR / _TSE) are tested with hand-built
settings dicts only: this file never asserts that they exist in the table.
"""
from datetime import date

import duckdb
import pytest

from engine import signal_rules as sr
from tests.test_audit_figures import D, DATA, TYPES

TYPES = {**TYPES,
         "invoice_line": {"invoice_date": "DATE", "line_value": "DOUBLE", "distributor_code": "VARCHAR",
                          "dsr_code": "VARCHAR", "source": "VARCHAR"},
         "hierarchy_master": {"persona_code": "VARCHAR", "role": "VARCHAR", "cluster_code": "VARCHAR"},
         "targets": {"target_month": "DATE", "persona_code": "VARCHAR", "target_value": "DOUBLE"}}
PERIOD = ("2026-12-01", "2026-12-09")
BASE = {"NO_MARKET_DAY_STREAK": 5, "MIN_VISITS_MARKET_DAY": 10, "ABSENT_DAYS_ALERT": 2, "ADHERENCE_MIN": 0.7,
        "RUNRATE_GAP": 0.1, "OUTSIDE_APP_RATE": 0.05, "INVALID_PCT_ALERT": 0.05, "INVALID_VISITS_ESCALATE": 2}


def S(**over) -> dict:
    """A hand-built settings dict: the working values with some overridden."""
    return {**BASE, **over}


def codes(signals: list) -> list:
    """The subject codes of a list of signals."""
    return [s["subject_code"] for s in signals]


@pytest.fixture(scope="module")
def con():
    """In-memory DuckDB with one typed view per CSV."""
    c = duckdb.connect()
    for name, types in TYPES.items():
        spec = ", ".join(f"'{k}': '{v}'" for k, v in types.items())
        c.execute(f"CREATE VIEW {name} AS SELECT * FROM read_csv('{(DATA / (name + '.csv')).as_posix()}', header = true, "
                  f"types = {{{spec}}})")
    yield c
    c.close()


# ---------------------------------------------------------------- settings
class _Cfg:
    """A fake config_value over a dict; a missing key raises KeyError like the real one."""
    def __init__(self, values):
        self.values = values

    def __call__(self, name, default=None):
        if name not in self.values:
            raise KeyError(name)
        return self.values[name]


def test_load_settings_reads_every_value_from_config_threshold(monkeypatch):
    monkeypatch.setattr(sr, "config_value", _Cfg({k: str(v) for k, v in BASE.items()}))
    got = sr.load_settings()
    assert got == {k: float(v) for k, v in BASE.items()}                 # the _DSR / _TSE keys are absent here: not required


def test_load_settings_picks_up_the_per_role_keys_when_they_exist(monkeypatch):
    values = {k: str(v) for k, v in BASE.items()} | {"MIN_VISITS_MARKET_DAY_DSR": "12", "MIN_VISITS_MARKET_DAY_TSE": "8"}
    monkeypatch.setattr(sr, "config_value", _Cfg(values))
    got = sr.load_settings()
    assert (got["MIN_VISITS_MARKET_DAY_DSR"], got["MIN_VISITS_MARKET_DAY_TSE"]) == (12.0, 8.0)


def test_load_settings_fails_loudly_when_a_required_setting_is_missing(monkeypatch):
    values = {k: str(v) for k, v in BASE.items() if k != "RUNRATE_GAP"}
    monkeypatch.setattr(sr, "config_value", _Cfg(values))
    with pytest.raises(KeyError):
        sr.load_settings()


def test_the_eight_settings_exist_in_the_temp_config_threshold(test_db):
    """Reads CONFIG_THRESHOLD on the CSV-built temp DB (never data/srtm.duckdb). Does not ask for the _DSR / _TSE keys."""
    got = sr.load_settings()
    assert {k: got[k] for k in BASE} == {k: float(v) for k, v in BASE.items()}


def test_market_day_min_uses_the_role_key_when_present_else_the_plain_key():
    assert sr.market_day_min(S(), "DSR") == 10 and sr.market_day_min(S(), "TSE") == 10          # fallback
    both = S(MIN_VISITS_MARKET_DAY_DSR=12, MIN_VISITS_MARKET_DAY_TSE=8)
    assert (sr.market_day_min(both, "DSR"), sr.market_day_min(both, "TSE")) == (12, 8)
    only_tse = S(MIN_VISITS_MARKET_DAY_TSE=8)
    assert (sr.market_day_min(only_tse, "DSR"), sr.market_day_min(only_tse, "TSE")) == (10, 8)


# ---------------------------------------------------------------- 1. no-market-day streak
def days(person, role, counts, status="Present", start=1):
    """Hand-built person-day rows: one row per genuine-visit count, consecutive December days."""
    return [{"persona_code": person, "role": role, "date": date(2026, 12, start + i), "status": status,
             "genuine_visits": n} for i, n in enumerate(counts)]


def test_streak_fires_on_a_trailing_run_at_the_setting_and_not_below_it():
    rows = days("TX", "TSE", [12, 3, 4, 2, 5, 1])
    hit = sr.no_market_day_streak(rows, S())
    assert codes(hit) == ["TX"] and hit[0]["numbers"]["streak_days"] == 5 and hit[0]["breach_ratio"] == 1.0
    assert hit[0]["severity"] == "breach" and hit[0]["period_start"] == date(2026, 12, 2)
    assert sr.no_market_day_streak(rows[:-1], S()) == []                    # a run of 4 is under 5


def test_streak_is_broken_by_a_market_day_and_changes_with_the_setting():
    rows = days("TX", "TSE", [1, 1, 1, 1, 1, 10, 1, 1])
    assert sr.no_market_day_streak(rows, S()) == []                         # trailing run is 2
    assert codes(sr.no_market_day_streak(rows, S(NO_MARKET_DAY_STREAK=2))) == ["TX"]
    assert sr.no_market_day_streak(days("TX", "TSE", [1] * 5), S(NO_MARKET_DAY_STREAK=6)) == []


def test_streak_skips_absent_and_leave_days_without_breaking_or_counting_them():
    rows = days("TX", "TSE", [1, 1, 0, 1, 0, 1, 1])
    rows[2]["status"], rows[4]["status"] = "Leave", "Absent"
    hit = sr.no_market_day_streak(rows, S())
    assert hit[0]["numbers"]["streak_days"] == 5                            # five Present low days, two skipped days


def test_streak_uses_the_role_key_or_the_fallback():
    tse = days("TX", "TSE", [8] * 5)
    assert codes(sr.no_market_day_streak(tse, S())) == ["TX"]                               # fallback 10: 8 is low
    assert sr.no_market_day_streak(tse, S(MIN_VISITS_MARKET_DAY_TSE=8)) == []               # TSE key 8: 8 is a market day
    assert codes(sr.no_market_day_streak(tse, S(MIN_VISITS_MARKET_DAY_DSR=2))) == ["TX"]    # the DSR key does not touch a TSE
    dsr = days("DX", "DSR", [8] * 5)
    assert sr.no_market_day_streak(dsr, S(MIN_VISITS_MARKET_DAY_DSR=8)) == []


def person_days(con) -> list:
    """Attendance joined to genuine visits, DSR and TSE, up to 9 Dec (completed days)."""
    return [{"persona_code": a, "role": r, "date": d, "status": s, "genuine_visits": g} for a, r, d, s, g in con.execute("""
        SELECT a.persona_code, a.role, a.att_date, a.status,
               (SELECT COUNT(*) FROM visit v WHERE v.persona_code = a.persona_code AND v.visit_date = a.att_date AND v.is_genuine)
        FROM attendance a WHERE a.att_date <= DATE '2026-12-09' AND a.role IN ('DSR', 'TSE')""").fetchall()]


def test_ts004_streak_from_the_data(con):
    hit = sr.no_market_day_streak(person_days(con), S())
    assert codes(hit) == ["TS004"]                                          # nobody else, DSR or TSE
    n = hit[0]["numbers"]
    assert n["streak_days"] == 13 and hit[0]["period_start"] == date(2026, 11, 23) and hit[0]["period_end"] == date(2026, 12, 9)
    assert hit[0]["breach_ratio"] == 2.6


def test_ts004_has_0_market_days_of_7_in_december(con):
    dec = [r for r in person_days(con) if r["persona_code"] == "TS004" and r["date"] >= date(2026, 12, 1)]
    assert len(dec) == 7 and all(r["status"] == "Present" and r["genuine_visits"] < 10 for r in dec)


# ---------------------------------------------------------------- 2. absent days
def test_absent_days_fire_at_the_setting_and_count_the_longest_run():
    rows = days("DX", "DSR", [0, 0, 0, 0, 0], status="Absent")
    rows[1]["status"] = "Present"
    hit = sr.absent_days(rows, S())
    assert hit[0]["numbers"] == {"absent_days": 4, "longest_run": 3} and hit[0]["breach_ratio"] == 2.0
    assert sr.absent_days(rows, S(ABSENT_DAYS_ALERT=5)) == []
    assert codes(sr.absent_days(rows, S(ABSENT_DAYS_ALERT=4))) == ["DX"]


def test_leave_is_not_absence():
    rows = days("DX", "DSR", [0, 0, 0], status="Leave")
    assert sr.absent_days(rows, S()) == []
    assert sr.absent_days(days("DX", "DSR", [0]), S(ABSENT_DAYS_ALERT=0)) == []             # no absent day: never fires


def test_ds006_absent_7_to_9_dec_and_ds004_two_days(con):
    rows = [r for r in person_days(con) if r["date"] >= date(2026, 12, 1)]
    hit = {s["subject_code"]: s for s in sr.absent_days(rows, S())}
    assert set(hit) == {"DS006", "DS004"}
    assert hit["DS006"]["numbers"] == {"absent_days": 3, "longest_run": 3}
    assert hit["DS006"]["breach_ratio"] == 1.5
    assert hit["DS004"]["numbers"]["absent_days"] == 2                       # DS002 and DS008 have 1: under the setting


# ---------------------------------------------------------------- 3. adherence floor
def test_adherence_fires_under_the_floor_only_and_follows_the_setting():
    rows = [{"persona_code": "A", "planned": 10, "visited": 6}, {"persona_code": "B", "planned": 10, "visited": 7},
            {"persona_code": "C", "planned": 0, "visited": 0}]
    hit = sr.adherence_floor(rows, S(), PERIOD)
    assert codes(hit) == ["A"] and hit[0]["numbers"]["adherence"] == 0.6                    # 0.7 exactly is not under the floor
    assert hit[0]["breach_ratio"] == round(0.7 / 0.6, 3)
    assert codes(sr.adherence_floor(rows, S(ADHERENCE_MIN=0.75), PERIOD)) == ["A", "B"]
    assert sr.adherence_floor(rows, S(ADHERENCE_MIN=0.5), PERIOD) == []
    assert sr.adherence_floor([{"persona_code": "A", "planned": 5, "visited": 0}], S(), PERIOD)[0]["breach_ratio"] == None  # noqa: E711


def tse_plan_rows(con) -> list:
    """Per TSE: lines planned (not Removed) and Visited, 1-9 Dec."""
    return [{"persona_code": p, "role": "TSE", "planned": n, "visited": v} for p, n, v in con.execute(f"""
        SELECT persona_code, COUNT(*) FILTER (WHERE visit_status <> 'Removed'), COUNT(*) FILTER (WHERE visit_status = 'Visited')
        FROM journey_plan WHERE role = 'TSE' AND plan_date {D} GROUP BY 1""").fetchall()]


def dsr_plan_rows(con) -> list:
    """Per DSR: lines planned (not Removed) and genuine visits, on Present days, 1-9 Dec."""
    planned = dict(con.execute(f"""SELECT p.persona_code, COUNT(*) FROM journey_plan p JOIN attendance a
        ON a.persona_code = p.persona_code AND a.att_date = p.plan_date
        WHERE p.role = 'DSR' AND p.visit_status <> 'Removed' AND a.status = 'Present' AND p.plan_date {D} GROUP BY 1""").fetchall())
    genuine = dict(con.execute(f"""SELECT v.persona_code, COUNT(*) FROM visit v JOIN attendance a
        ON a.persona_code = v.persona_code AND a.att_date = v.visit_date
        WHERE v.role = 'DSR' AND v.is_genuine AND a.status = 'Present' AND v.visit_date {D} GROUP BY 1""").fetchall())
    return [{"persona_code": p, "role": "DSR", "planned": n, "visited": genuine[p]} for p, n in planned.items()]


def test_ts004_adherence_15_of_84_fires_and_the_other_tses_do_not(con):
    rows = tse_plan_rows(con)
    hit = sr.adherence_floor(rows, S(), PERIOD)
    assert codes(hit) == ["TS004"] and (hit[0]["numbers"]["visited"], hit[0]["numbers"]["planned"]) == (15, 84)
    assert hit[0]["numbers"]["adherence"] == 0.1786                          # 17.9 %
    others = {r["persona_code"]: round(r["visited"] / r["planned"], 3) for r in rows if r["persona_code"] != "TS004"}
    assert others == {"TS001": 0.833, "TS002": 0.845, "TS003": 0.929}


def test_pooled_tse_adherence_234_of_336_is_just_under_the_floor_and_dsr_is_not(con):
    tse = sr.adherence_floor(tse_plan_rows(con), S(), PERIOD, group_key="role")
    assert len(tse) == 1 and (tse[0]["numbers"]["visited"], tse[0]["numbers"]["planned"]) == (234, 336)
    assert tse[0]["numbers"]["adherence"] == 0.6964                          # 0.4 points under 0.70
    assert sr.adherence_floor(tse_plan_rows(con), S(ADHERENCE_MIN=0.69), PERIOD, group_key="role") == []
    assert sr.adherence_floor(dsr_plan_rows(con), S(), PERIOD, group_key="role") == []      # DSR 1,029 / 1,258 = 81.8 %
    dsr = sr.adherence_floor(dsr_plan_rows(con), S(ADHERENCE_MIN=0.9), PERIOD, group_key="role")
    assert (dsr[0]["numbers"]["visited"], dsr[0]["numbers"]["planned"]) == (1029, 1258)


def test_ds008_is_the_one_dsr_under_the_floor(con):
    hit = sr.adherence_floor(dsr_plan_rows(con), S(), PERIOD)
    assert codes(hit) == ["DS008"] and (hit[0]["numbers"]["visited"], hit[0]["numbers"]["planned"]) == (95, 166)
    assert 166 - 95 == 71                                                    # the golden shortfall of tests/test_verify.py


# ---------------------------------------------------------------- 4. run-rate gap
def test_run_rate_gap_fires_above_the_setting_and_follows_it():
    rows = [{"persona_code": "A", "target_value": 1000.0, "invoiced": 300.0},        # 300 / 5 x 20 = 1200: ahead
            {"persona_code": "B", "target_value": 1000.0, "invoiced": 220.0},        # 880: gap 12 %
            {"persona_code": "C", "target_value": 1000.0, "invoiced": 225.0}]        # 900: gap exactly 10 %, not above
    hit = sr.run_rate_gap(rows, S(), PERIOD, 5, 20)
    assert codes(hit) == ["B"] and hit[0]["numbers"]["run_rate"] == 880.0 and hit[0]["numbers"]["gap"] == 0.12
    assert hit[0]["breach_ratio"] == 1.2
    assert codes(sr.run_rate_gap(rows, S(RUNRATE_GAP=0.05), PERIOD, 5, 20)) == ["B", "C"]
    assert sr.run_rate_gap(rows, S(RUNRATE_GAP=0.2), PERIOD, 5, 20) == []
    assert sr.run_rate_gap(rows, S(), PERIOD, 0, 20) == []                           # no completed day: no run rate


def december_dsr_rows(con) -> list:
    """Per DSR: December target, invoiced 1-9 Dec and cluster, from the CSV files (DSR-level rows only)."""
    return [{"persona_code": p, "cluster_code": c, "target_value": t, "invoiced": i} for p, c, t, i in con.execute(f"""
        SELECT h.persona_code, h.cluster_code, t.target_value,
               COALESCE((SELECT SUM(line_value) FROM invoice_line i WHERE i.dsr_code = h.persona_code AND i.invoice_date {D}), 0)
        FROM hierarchy_master h JOIN targets t ON t.persona_code = h.persona_code AND t.target_month = DATE '2026-12-01'
        WHERE h.role = 'DSR'""").fetchall()]


def test_december_run_rate_cl001_89_percent_fires_cl002_and_the_company_do_not(con):
    rows = december_dsr_rows(con)
    assert len(rows) == 8
    by_cluster = sr.run_rate_gap(rows, S(), PERIOD, 7, 22, group_key="cluster_code")
    assert codes(by_cluster) == ["CL001"]
    n = by_cluster[0]["numbers"]
    assert n["target"] == 6_747_700.0 and round(n["run_rate"]) == 6_019_299 and n["gap"] == 0.1079      # 89.2 % of target
    assert sr.run_rate_gap(rows, S(RUNRATE_GAP=0.11), PERIOD, 7, 22, group_key="cluster_code") == []
    company = sr.run_rate_gap([{**r, "all": "company"} for r in rows], S(RUNRATE_GAP=0.03), PERIOD, 7, 22, group_key="all")
    assert company[0]["numbers"]["target"] == 12_048_600.0 and company[0]["numbers"]["gap"] == 0.0363   # 96.4 %, under the setting
    assert sr.run_rate_gap([{**r, "all": "company"} for r in rows], S(), PERIOD, 7, 22, group_key="all") == []


def test_december_run_rate_by_dsr_ds006_ds002_ds004(con):
    hit = sr.run_rate_gap(december_dsr_rows(con), S(), PERIOD, 7, 22)
    assert codes(hit) == ["DS002", "DS004", "DS006"]
    assert hit[2]["numbers"]["gap"] == 0.3554                                # DS006: 124,592 invoiced against 607,500


# ---------------------------------------------------------------- 5. outside-app billing rate
def test_outside_app_rate_fires_above_the_setting_and_follows_it():
    lines = [{"distributor_code": "X", "source": "App order", "line_value": 940.0},
             {"distributor_code": "X", "source": "Outside app", "line_value": 60.0},         # 6 %
             {"distributor_code": "Y", "source": "App order", "line_value": 950.0},
             {"distributor_code": "Y", "source": "Outside app", "line_value": 50.0}]        # exactly 5 %: not above
    hit = sr.outside_app_rate(lines, S(), PERIOD)
    assert codes(hit) == ["X"] and hit[0]["numbers"]["share"] == 0.06 and hit[0]["breach_ratio"] == 1.2
    assert codes(sr.outside_app_rate(lines, S(OUTSIDE_APP_RATE=0.04), PERIOD)) == ["X", "Y"]
    assert sr.outside_app_rate(lines, S(OUTSIDE_APP_RATE=0.1), PERIOD) == []


def invoice_rows(con, last_day: str) -> list:
    """Invoice lines from 1 Dec to last_day, with distributor, source and value."""
    return [{"distributor_code": d, "source": s, "line_value": v} for d, s, v in con.execute(
        f"SELECT distributor_code, source, line_value FROM invoice_line "
        f"WHERE invoice_date BETWEEN DATE '2026-12-01' AND DATE '{last_day}'").fetchall()]


def test_db002_outside_app_12_8_percent_1_to_10_dec(con):
    hit = sr.outside_app_rate(invoice_rows(con, "2026-12-10"), S(), ("2026-12-01", "2026-12-10"))
    assert codes(hit) == ["DB002"]                                           # DB001, DB003, DB004 are under 5 %
    n = hit[0]["numbers"]
    assert (n["outside_value"], n["total_value"], n["share"]) == (138_958.84, 1_087_059.24, 0.1278)


def test_db002_outside_app_10_4_percent_1_to_9_dec(con):
    hit = sr.outside_app_rate(invoice_rows(con, "2026-12-09"), S(), PERIOD)
    assert codes(hit) == ["DB002"]
    n = hit[0]["numbers"]
    assert (n["outside_value"], n["total_value"], n["share"]) == (99_651.32, 960_384.00, 0.1038)


# ---------------------------------------------------------------- 6. invalid visits
def test_invalid_share_fires_at_the_setting_and_follows_it():
    visits = ([{"persona_code": "A", "visit_date": date(2026, 12, 1), "is_genuine": g} for g in [False] + [True] * 19]    # 5 %
              + [{"persona_code": "B", "visit_date": date(2026, 12, 1), "is_genuine": g} for g in [False] + [True] * 20])  # 4.8 %
    hit = [s for s in sr.invalid_visits(visits, S(), PERIOD) if s["signal_code"] == "INVALID_SHARE"]
    assert codes(hit) == ["A"] and hit[0]["numbers"] == {"invalid": 1, "visits": 20, "share": 0.05}
    both = [s for s in sr.invalid_visits(visits, S(INVALID_PCT_ALERT=0.04), PERIOD) if s["signal_code"] == "INVALID_SHARE"]
    assert codes(both) == ["A", "B"]
    assert [s for s in sr.invalid_visits(visits, S(INVALID_PCT_ALERT=0.2), PERIOD) if s["signal_code"] == "INVALID_SHARE"] == []


def test_invalid_day_count_fires_at_the_setting_and_follows_it():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    visits = [{"persona_code": "A", "visit_date": d1, "is_genuine": False}, {"persona_code": "A", "visit_date": d1, "is_genuine": False},
              {"persona_code": "A", "visit_date": d2, "is_genuine": False}] + \
             [{"persona_code": "A", "visit_date": d2, "is_genuine": True}] * 200
    day = lambda st: [s for s in sr.invalid_visits(visits, st, PERIOD) if s["signal_code"] == "INVALID_DAY"]   # noqa: E731
    hit = day(S())
    assert [(s["subject_code"], s["period_start"], s["numbers"]["invalid_visits"]) for s in hit] == [("A", d1, 2)]
    assert [s["period_start"] for s in day(S(INVALID_VISITS_ESCALATE=1))] == [d1, d2]
    assert day(S(INVALID_VISITS_ESCALATE=3)) == []


def dsr_visit_rows(con) -> list:
    """DSR visits 1-9 Dec: person, date, genuine flag."""
    return [{"persona_code": p, "visit_date": d, "is_genuine": g} for p, d, g in con.execute(
        f"SELECT persona_code, visit_date, is_genuine FROM visit WHERE role = 'DSR' AND visit_date {D}").fetchall()]


def test_ds008_38_of_133_and_ds004_8_of_112_fire_ds005_does_not(con):
    hit = {s["subject_code"]: s for s in sr.invalid_visits(dsr_visit_rows(con), S(), PERIOD) if s["signal_code"] == "INVALID_SHARE"}
    assert set(hit) == {"DS008", "DS004"}
    assert (hit["DS008"]["numbers"]["invalid"], hit["DS008"]["numbers"]["visits"]) == (38, 133)
    assert hit["DS008"]["numbers"]["share"] == 0.2857
    assert (hit["DS004"]["numbers"]["invalid"], hit["DS004"]["numbers"]["visits"]) == (8, 112)       # DS005 is 5 of 153 = 3.3 %


def test_invalid_day_signals_agree_with_an_independent_count(con):
    got = {(s["subject_code"], s["period_start"]) for s in sr.invalid_visits(dsr_visit_rows(con), S(), PERIOD)
           if s["signal_code"] == "INVALID_DAY"}
    expected = set(con.execute(f"""SELECT persona_code, visit_date FROM visit WHERE role = 'DSR' AND visit_date {D}
                                   GROUP BY 1, 2 HAVING COUNT(*) FILTER (WHERE NOT is_genuine) >= 2""").fetchall())
    assert got == expected and ("DS008" in {p for p, _d in got})


# ---------------------------------------------------------------- shape of every signal
def test_every_signal_has_the_same_keys_and_a_single_breach_severity(con):
    every = (sr.no_market_day_streak(person_days(con), S()) + sr.absent_days(person_days(con), S())
             + sr.adherence_floor(tse_plan_rows(con), S(), PERIOD) + sr.run_rate_gap(december_dsr_rows(con), S(), PERIOD, 7, 22)
             + sr.outside_app_rate(invoice_rows(con, "2026-12-09"), S(), PERIOD)
             + sr.invalid_visits(dsr_visit_rows(con), S(), PERIOD))
    assert every
    keys = {"signal_code", "subject_type", "subject_code", "period_start", "period_end", "numbers", "setting", "breach_ratio",
            "severity"}
    assert all(set(s) == keys and s["severity"] == "breach" and s["breach_ratio"] >= 1.0 for s in every)
    assert all(set(s["setting"]) == {"name", "value"} and s["setting"]["name"] in BASE for s in every)


# ---------------------------------------------------------------- group_by_person
def sig(code, subject, stype="person", start=date(2026, 12, 1), ratio=1.0):
    """A hand-built signal dict with the keys the grouping reads."""
    return {"signal_code": code, "subject_type": stype, "subject_code": subject, "period_start": start,
            "period_end": start, "numbers": {}, "setting": {"name": "X", "value": 1}, "breach_ratio": ratio, "severity": "breach"}


def test_headline_order_is_the_agreed_rule_with_invalid_day_last():
    assert sr.HEADLINE_ORDER == ["NO_MARKET_DAY_STREAK", "ABSENT_DAYS", "RUNRATE_GAP", "OUTSIDE_APP_RATE", "ADHERENCE_FLOOR",
                                 "INVALID_SHARE", "INVALID_DAY"]


def test_no_signals_gives_empty_lists():
    assert sr.group_by_person([]) == {"people": [], "other": []}


def test_one_signal_is_the_headline_and_nothing_is_also_flagged():
    only = sig("ABSENT_DAYS", "P1")
    got = sr.group_by_person([only])["people"][0]
    assert got["headline"] is only and got["also_flagged"] == [] and got["all"] == [only] and got["count"] == 1


def test_a_person_with_every_code_gets_the_full_order_whatever_the_input_order():
    import itertools
    sigs = [sig(c, "P1") for c in sr.HEADLINE_ORDER]
    for perm in itertools.islice(itertools.permutations(sigs), 0, 5040, 97):
        got = sr.group_by_person(list(perm))["people"][0]
        assert got["headline"]["signal_code"] == "NO_MARKET_DAY_STREAK"
        assert [s["signal_code"] for s in got["all"]] == sr.HEADLINE_ORDER
        assert [s["signal_code"] for s in got["also_flagged"]] == sr.HEADLINE_ORDER[1:]


def test_same_code_signals_are_all_kept_sorted_by_period_start():
    a, b = sig("INVALID_DAY", "P1", start=date(2026, 12, 3)), sig("INVALID_DAY", "P1", start=date(2026, 12, 2))
    got = sr.group_by_person([a, b])["people"][0]
    assert got["all"] == [b, a] and got["headline"] is b


def test_a_person_with_only_invalid_day_is_not_orphaned():
    got = sr.group_by_person([sig("INVALID_DAY", "P1")])
    assert [p["person"] for p in got["people"]] == ["P1"] and got["other"] == []


def test_non_person_signals_stay_in_other_even_with_a_person_like_code():
    cluster = sig("RUNRATE_GAP", "P1", stype="cluster_code")
    dist = sig("OUTSIDE_APP_RATE", "P1", stype="distributor_code")
    pooled = sig("ADHERENCE_FLOOR", "TSE", stype="role")
    got = sr.group_by_person([cluster, dist, sig("ABSENT_DAYS", "P1"), pooled])
    assert got["other"] == [cluster, dist, pooled]
    assert [p["person"] for p in got["people"]] == ["P1"] and got["people"][0]["all"][0]["signal_code"] == "ABSENT_DAYS"


def test_people_are_ordered_by_headline_ratio_then_person_code():
    got = sr.group_by_person([sig("ABSENT_DAYS", "B", ratio=1.5), sig("ABSENT_DAYS", "A", ratio=1.5),
                              sig("ABSENT_DAYS", "C", ratio=3.0), sig("ADHERENCE_FLOOR", "D", ratio=None)])
    assert [p["person"] for p in got["people"]] == ["D", "C", "A", "B"]          # None (0 under a floor) counts as the largest


def test_every_signal_is_reachable_once_and_nothing_is_changed():
    sigs = [sig("ABSENT_DAYS", "P1"), sig("RUNRATE_GAP", "P1"), sig("RUNRATE_GAP", "C1", stype="cluster_code"),
            sig("INVALID_SHARE", "P2")]
    before = [dict(s) for s in sigs]
    got = sr.group_by_person(sigs)
    reached = [s for p in got["people"] for s in p["all"]] + got["other"]
    assert sorted(map(id, reached)) == sorted(map(id, sigs))
    assert sigs == before


def test_unknown_signal_code_and_missing_subject_raise_value_error():
    with pytest.raises(ValueError, match="unknown signal_code 'NEW_RULE'"):
        sr.group_by_person([sig("NEW_RULE", "P1")])
    with pytest.raises(ValueError, match="subject_code"):
        sr.group_by_person([sig("ABSENT_DAYS", "")])
    with pytest.raises(ValueError, match="subject_code"):
        sr.group_by_person([{**sig("ABSENT_DAYS", "P1"), "subject_code": None}])


def every_signal(con) -> list:
    """All six rules on the 1-9 Dec data, as the executive screen would collect them."""
    st, dec = S(), [r for r in person_days(con) if r["date"] >= date(2026, 12, 1)]
    return (sr.no_market_day_streak(person_days(con), st) + sr.absent_days(dec, st)
            + sr.adherence_floor(tse_plan_rows(con), st, PERIOD) + sr.adherence_floor(tse_plan_rows(con), st, PERIOD, "role")
            + sr.adherence_floor(dsr_plan_rows(con), st, PERIOD)
            + sr.run_rate_gap(december_dsr_rows(con), st, PERIOD, 7, 22)
            + sr.run_rate_gap(december_dsr_rows(con), st, PERIOD, 7, 22, "cluster_code")
            + sr.outside_app_rate(invoice_rows(con, "2026-12-09"), st, PERIOD) + sr.invalid_visits(dsr_visit_rows(con), st, PERIOD))


def test_data_ds004_headline_is_absent_days_then_run_rate_then_invalid_share(con):
    p = {x["person"]: x for x in sr.group_by_person(every_signal(con))["people"]}["DS004"]
    assert p["headline"]["signal_code"] == "ABSENT_DAYS" and p["headline"]["numbers"]["absent_days"] == 2
    codes_ = [s["signal_code"] for s in p["all"]]
    assert codes_[:3] == ["ABSENT_DAYS", "RUNRATE_GAP", "INVALID_SHARE"]
    share = p["all"][2]["numbers"]
    assert (share["invalid"], share["visits"]) == (8, 112)


def test_data_ds008_headline_is_adherence_then_invalid_share(con):
    p = {x["person"]: x for x in sr.group_by_person(every_signal(con))["people"]}["DS008"]
    assert p["headline"]["signal_code"] == "ADHERENCE_FLOOR"
    assert (p["headline"]["numbers"]["visited"], p["headline"]["numbers"]["planned"]) == (95, 166)
    assert p["also_flagged"][0]["signal_code"] == "INVALID_SHARE"
    assert (p["also_flagged"][0]["numbers"]["invalid"], p["also_flagged"][0]["numbers"]["visits"]) == (38, 133)


def test_data_ts004_headline_is_the_streak_then_adherence(con):
    p = {x["person"]: x for x in sr.group_by_person(every_signal(con))["people"]}["TS004"]
    assert p["headline"]["signal_code"] == "NO_MARKET_DAY_STREAK" and p["headline"]["numbers"]["streak_days"] == 13
    assert [s["signal_code"] for s in p["also_flagged"]] == ["ADHERENCE_FLOOR"]
    assert (p["also_flagged"][0]["numbers"]["visited"], p["also_flagged"][0]["numbers"]["planned"]) == (15, 84)


def test_data_db002_cl001_and_pooled_tse_stay_separate_alerts(con):
    got = sr.group_by_person(every_signal(con))
    people = {x["person"] for x in got["people"]}
    other = {(s["signal_code"], s["subject_type"], s["subject_code"]) for s in got["other"]}
    assert {"DB002", "CL001", "TSE"}.isdisjoint(people)
    assert ("OUTSIDE_APP_RATE", "distributor_code", "DB002") in other
    assert ("RUNRATE_GAP", "cluster_code", "CL001") in other
    assert ("ADHERENCE_FLOOR", "role", "TSE") in other


def test_data_every_signal_is_reached_exactly_once(con):
    sigs = every_signal(con)
    got = sr.group_by_person(sigs)
    reached = [s for p in got["people"] for s in p["all"]] + got["other"]
    assert len(reached) == len(sigs) and sorted(map(id, reached)) == sorted(map(id, sigs))
