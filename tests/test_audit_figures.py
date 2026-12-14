"""Validation of the figures hand-checked in docs/poc_assessment.md, recomputed independently from the committed CSV files.

How to read this file
- Every source line named below is an AUDIT line whose value was reproduced from the CSV files on 14 Dec 2026. It is not
  an audit-tagged VERIFIED value (the audit tags only a few items VERIFIED; its figure tables carry read-only query results).
- Active tests open a fresh in-memory DuckDB over data/*.csv with explicit column types. They do not use the new engine
  functions, the views, data/srtm.duckdb, the demo clock, the open demo check-in or any model. Every period query is
  limited to 1-9 Dec 2026 (the 10 Dec rows in visit.csv are never read). The only query without a period is the
  "264 all time" count, which is all time by definition.
- Test 'optional tie-out' reads the EXISTING views V_DSR_DAY and V_TSE_DAY on the CSV-built test_db (rows up to 9 Dec only).
- Tests for the functions of docs/executive_signatures.md (impact_figures, cards, top_actions, assigned_tasks) are skipped
  until the function exists; none can fail only because a function is missing. Once a function exists its test runs and
  must match the sheet's shape.
- If the generator is re-run or the CSV files change, the pinned numbers change on purpose: these tests are tripwires.
"""
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
D = "BETWEEN DATE '2026-12-01' AND DATE '2026-12-09'"          # the only period used: 1-9 Dec 2026 (7 working days)

TYPES = {
    "visit": {"visit_id": "VARCHAR", "visit_date": "DATE", "persona_code": "VARCHAR", "role": "VARCHAR", "plan_id": "VARCHAR",
              "distance_m": "DOUBLE", "duration_min": "DOUBLE", "mock_location": "BOOLEAN", "outcome": "VARCHAR",
              "is_genuine": "BOOLEAN"},
    "attendance": {"persona_code": "VARCHAR", "role": "VARCHAR", "att_date": "DATE", "status": "VARCHAR"},
    "journey_plan": {"plan_id": "VARCHAR", "plan_date": "DATE", "persona_code": "VARCHAR", "role": "VARCHAR",
                     "visit_status": "VARCHAR", "visit_id": "VARCHAR"},
    "outlet_master": {"outlet_code": "VARCHAR", "tse_code": "VARCHAR", "outlet_class": "VARCHAR", "monthly_potential": "DOUBLE"},
    "invoice_line": {"invoice_date": "DATE", "line_value": "DOUBLE"},
    "calendar": {"cal_date": "DATE", "month_start": "DATE", "is_working_day": "BOOLEAN"},
    "hierarchy_master": {"persona_code": "VARCHAR", "reports_to": "VARCHAR", "phone": "VARCHAR"},
    "config_threshold": {"param_name": "VARCHAR", "value": "VARCHAR"},
}
MIN_MARKET_DAY = 10          # the one market-day rule (working assumption, docs/working_assumptions.md section 1)


@pytest.fixture(scope="module")
def con():
    """In-memory DuckDB with one view per CSV, typed explicitly."""
    c = duckdb.connect()
    for name, types in TYPES.items():
        path = (DATA / f"{name}.csv").as_posix()
        spec = ", ".join(f"'{k}': '{v}'" for k, v in types.items())
        c.execute(f"CREATE VIEW {name} AS SELECT * FROM read_csv('{path}', header = true, types = {{{spec}}})")
    yield c
    c.close()


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def market_days(con) -> dict:
    """{TSE or DSR code: market days 1-9 Dec}: Present and at least 10 genuine visits (rows of people with an attendance row)."""
    rows = con.execute(f"""
        SELECT a.persona_code, SUM(CASE WHEN g >= {MIN_MARKET_DAY} THEN 1 ELSE 0 END)
        FROM (SELECT a.persona_code, a.att_date,
                     (SELECT COUNT(*) FROM visit v WHERE v.persona_code = a.persona_code AND v.visit_date = a.att_date
                         AND v.is_genuine) AS g
              FROM attendance a WHERE a.status = 'Present' AND a.att_date {D}) a
        GROUP BY a.persona_code""").fetchall()
    return {code: int(n) for code, n in rows}


# ---------------------------------------------------------------- TS004 and the TSEs (audit lines 228, 332, 335, 370)
def test_ts004_has_0_market_days_of_7_in_1_to_9_dec(con):
    working = one(con, f"SELECT COUNT(*) FROM calendar WHERE is_working_day AND cal_date {D}")
    present = one(con, f"SELECT COUNT(*) FROM attendance WHERE persona_code = 'TS004' AND status = 'Present' AND att_date {D}")
    assert working == 7 and present == 7
    assert market_days(con)["TS004"] == 0


def test_ts004_is_present_every_day_never_absent_or_on_leave(con):
    rows = con.execute(f"SELECT status, COUNT(*) FROM attendance WHERE persona_code = 'TS004' AND att_date {D} GROUP BY 1").fetchall()
    assert rows == [("Present", 7)]


def test_the_other_tses_do_have_market_days(con):
    days = market_days(con)
    assert {k: days[k] for k in ("TS001", "TS002", "TS003", "TS004")} == {"TS001": 6, "TS002": 5, "TS003": 6, "TS004": 0}


def test_present_not_market_days_are_10_and_7_of_them_are_ts004(con):
    rows = con.execute(f"""
        SELECT a.persona_code, COUNT(*) FROM
          (SELECT a.persona_code, a.att_date,
                  (SELECT COUNT(*) FROM visit v WHERE v.persona_code = a.persona_code AND v.visit_date = a.att_date
                      AND v.is_genuine) AS g
           FROM attendance a WHERE a.status = 'Present' AND a.att_date {D}) a
        WHERE g < {MIN_MARKET_DAY} GROUP BY 1 ORDER BY 1""").fetchall()
    got = dict(rows)
    assert sum(got.values()) == 10 and got["TS004"] == 7              # audit lines 240, 253, 334


# ---------------------------------------------------------------- outlets with no TSE in market (audit lines 242, 243, 255, 335, 370)
def test_250_outlets_have_no_tse_in_market_and_all_are_ts004s(con):
    zero = [code for code, n in market_days(con).items() if code.startswith("TS") and n == 0]
    assert zero == ["TS004"]
    n = one(con, "SELECT COUNT(*) FROM outlet_master WHERE tse_code = 'TS004'")
    others = con.execute("SELECT tse_code, COUNT(*) FROM outlet_master WHERE tse_code <> 'TS004' GROUP BY 1").fetchall()
    assert n == 250 and all(c == 250 for _t, c in others)            # every TSE has 250 outlets, so 250 = TS004's patch


def test_monthly_potential_of_those_outlets_is_2_742_740(con):
    total = one(con, "SELECT SUM(monthly_potential) FROM outlet_master WHERE tse_code = 'TS004'")
    assert round(total) == 2_742_740


# ---------------------------------------------------------------- December run rate (audit lines 257, 335, 370)
def test_december_run_rate_from_7_completed_days_to_22_working_days(con):
    """Audit line 257 gives 3,694,556 / 7 x 22 = '11.61 M'. 3,694,556 is the sum of four patch totals each rounded down; the
    exact invoice sum is 3,694,556.74, so the exact run rate is 11,611,464. docs/executive_signatures.md shows 11,611,462 as a
    stand-in: a rounded illustration, to be swapped for the real function's value when it lands."""
    invoiced = one(con, f"SELECT SUM(line_value) FROM invoice_line WHERE invoice_date {D}")
    assert 3_694_556 <= invoiced < 3_694_557
    done = one(con, f"SELECT COUNT(*) FROM calendar WHERE is_working_day AND cal_date {D}")
    month = one(con, "SELECT COUNT(*) FROM calendar WHERE is_working_day AND month_start = DATE '2026-12-01'")
    assert (done, month) == (7, 22)
    run_rate = invoiced / done * month
    assert abs(run_rate - 11_611_464) <= 5


# ---------------------------------------------------------------- adherence and shortfall (audit lines 230, 241, 256, 335, 370)
def dsr_plan_and_genuine(con, person=None) -> tuple:
    """(planned, genuine) DSR visits on days the DSR was Present, 1-9 Dec; planned excludes Removed lines."""
    who = f"AND p.persona_code = '{person}'" if person else ""
    planned = one(con, f"""SELECT COUNT(*) FROM journey_plan p JOIN attendance a
        ON a.persona_code = p.persona_code AND a.att_date = p.plan_date
        WHERE p.role = 'DSR' AND p.visit_status <> 'Removed' AND a.status = 'Present' AND p.plan_date {D} {who}""")
    who = who.replace("p.persona_code", "v.persona_code")
    genuine = one(con, f"""SELECT COUNT(*) FROM visit v JOIN attendance a
        ON a.persona_code = v.persona_code AND a.att_date = v.visit_date
        WHERE v.role = 'DSR' AND v.is_genuine AND a.status = 'Present' AND v.visit_date {D} {who}""")
    return planned, genuine


def test_dsr_adherence_is_1029_of_1258(con):
    planned, genuine = dsr_plan_and_genuine(con)
    assert (genuine, planned) == (1029, 1258)
    assert round(genuine / planned, 3) == 0.818


def test_tse_adherence_is_234_of_336(con):
    planned = one(con, f"SELECT COUNT(*) FROM journey_plan WHERE role = 'TSE' AND visit_status <> 'Removed' AND plan_date {D}")
    visited = one(con, f"SELECT COUNT(*) FROM journey_plan WHERE role = 'TSE' AND visit_status = 'Visited' AND plan_date {D}")
    assert (visited, planned) == (234, 336)
    assert round(visited / planned, 3) == 0.696


def test_ds008_shortfall_is_71_of_166(con):
    planned, genuine = dsr_plan_and_genuine(con, "DS008")
    assert (planned, planned - genuine) == (166, 71)                    # same golden value as tests/test_verify.py, recomputed in SQL


def test_the_total_shortfall_is_331_dsr_229_and_tse_102(con):
    planned, genuine = dsr_plan_and_genuine(con)
    tse_planned = one(con, f"SELECT COUNT(*) FROM journey_plan WHERE role = 'TSE' AND visit_status <> 'Removed' AND plan_date {D}")
    tse_visited = one(con, f"SELECT COUNT(*) FROM journey_plan WHERE role = 'TSE' AND visit_status = 'Visited' AND plan_date {D}")
    assert (planned - genuine, tse_planned - tse_visited) == (229, 102)


# ---------------------------------------------------------------- the two 264 figures (audit lines 256, 317, 354, 370, 384)
def test_264_all_time_are_tse_visits_with_no_plan(con):
    """All time by definition: the only query in this file without the 1-9 Dec filter."""
    assert one(con, "SELECT COUNT(*) FROM visit WHERE plan_id IS NULL") == 264
    row = con.execute("""SELECT SUM(CASE WHEN role = 'TSE' THEN 1 ELSE 0 END), SUM(CASE WHEN is_genuine THEN 1 ELSE 0 END),
                                SUM(CASE WHEN outcome = 'No order' THEN 1 ELSE 0 END) FROM visit WHERE plan_id IS NULL""").fetchone()
    assert row == (264, 264, 264)
    assert con.execute("SELECT persona_code, COUNT(*) FROM visit WHERE plan_id IS NULL GROUP BY 1 ORDER BY 1").fetchall() == [
        ("TS001", 83), ("TS002", 76), ("TS003", 64), ("TS004", 41)]
    assert one(con, "SELECT COUNT(*) FROM visit WHERE role = 'DSR' AND plan_id IS NULL") == 0


def test_264_genuine_tse_visits_1_to_9_dec_are_234_in_plan_plus_30_not(con):
    total, with_plan, genuine, in_plan, not_in_plan = con.execute(f"""
        SELECT COUNT(*), SUM(CASE WHEN plan_id IS NOT NULL THEN 1 ELSE 0 END), SUM(CASE WHEN is_genuine THEN 1 ELSE 0 END),
               SUM(CASE WHEN is_genuine AND plan_id IS NOT NULL THEN 1 ELSE 0 END),
               SUM(CASE WHEN is_genuine AND plan_id IS NULL THEN 1 ELSE 0 END)
        FROM visit WHERE role = 'TSE' AND visit_date {D}""").fetchone()
    assert (total, with_plan) == (265, 235)
    assert (genuine, in_plan, not_in_plan) == (264, 234, 30) and in_plan + not_in_plan == genuine


def test_the_two_264s_are_different_counts(con):
    """They share a value by coincidence: the 1-9 Dec figure overlaps the all-time one only in its 30 not-in-plan visits."""
    all_time = "SELECT visit_id FROM visit WHERE plan_id IS NULL"                                    # the 264 of the audit
    period = f"SELECT visit_id FROM visit WHERE role = 'TSE' AND is_genuine AND visit_date {D}"        # the other 264
    assert one(con, f"SELECT COUNT(*) FROM (({all_time}) INTERSECT ({period}))") == 30                  # shared: the 30 not in plan
    assert one(con, f"SELECT COUNT(*) FROM (({period}) EXCEPT ({all_time}))") == 234                   # only in the period: in plan
    assert one(con, f"SELECT COUNT(*) FROM (({all_time}) EXCEPT ({period}))") == 234                   # only all time: outside 1-9 Dec


# ---------------------------------------------------------------- rules and hierarchy the figures depend on
def test_the_genuine_flag_equals_the_rules_for_1_to_9_dec(con):
    """is_genuine = distance <= GEOFENCE_M, duration >= MIN_VISIT_MIN, no mock GPS, outcome recorded (docs/policies/geofence.md)."""
    cfg = dict(con.execute("SELECT param_name, value FROM config_threshold WHERE param_name IN ('GEOFENCE_M', 'MIN_VISIT_MIN')").fetchall())
    assert (float(cfg["GEOFENCE_M"]), float(cfg["MIN_VISIT_MIN"])) == (100.0, 3.0)
    bad = one(con, f"""SELECT COUNT(*) FROM visit WHERE visit_date {D} AND is_genuine <>
        (distance_m <= 100 AND duration_min >= 3 AND NOT mock_location AND outcome IS NOT NULL)""")
    assert bad == 0


def test_ts004_reports_to_as004(con):
    assert one(con, "SELECT reports_to FROM hierarchy_master WHERE persona_code = 'TS004'") == "AS004"


# ---------------------------------------------------------------- OPTIONAL TIE-OUT: the existing views agree with the CSV recompute
def test_optional_tie_out_existing_views_agree_with_the_csv_figures(test_db):
    """Optional tie-out (not a recompute): V_DSR_DAY and V_TSE_DAY on the CSV-built test_db, rows up to 9 Dec only."""
    from engine._util import fetch_one
    rng = "plan_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-09'"
    dsr = fetch_one(f"SELECT SUM(planned) AS p, SUM(genuine_visits) AS g FROM APP.V_DSR_DAY WHERE is_working_day AND {rng}")
    assert (dsr["p"], dsr["g"]) == (1258, 1029)
    ds8 = fetch_one(f"SELECT SUM(planned) - SUM(genuine_visits) AS m FROM APP.V_DSR_DAY WHERE persona_code = 'DS008' "
                    f"AND is_working_day AND {rng}")
    assert ds8["m"] == 71
    tse = fetch_one(f"SELECT SUM(planned) AS p, SUM(genuine_visits) AS g FROM APP.V_TSE_DAY WHERE {rng}")
    assert (tse["p"], tse["g"]) == (336, 264)
    ts4 = fetch_one(f"SELECT SUM(CASE WHEN market_day THEN 1 ELSE 0 END) AS m, COUNT(*) AS n FROM APP.V_TSE_DAY "
                    f"WHERE persona_code = 'TS004' AND is_working_day AND {rng}")
    assert (ts4["m"], ts4["n"]) == (0, 7)


# ---------------------------------------------------------------- skipped until the function lands (docs/executive_signatures.md)
def need(module: str, function: str):
    """The function, or a skip with a clear reason when the module or the function does not exist yet."""
    mod = pytest.importorskip(module, reason=f"{module} is not written yet (docs/executive_signatures.md)")
    fn = getattr(mod, function, None)
    if fn is None:
        pytest.skip(f"{module}.{function} is not written yet (docs/executive_signatures.md)")
    return fn


AS_OF = "2026-12-10"


def by(rows: list, key: str, name: str) -> dict:
    return next(r for r in rows if r[key] == name)


def test_impact_figures_match_the_audit_once_the_function_exists(test_db):
    rows = need("engine.executive", "impact_figures")("GT001", as_of=AS_OF)
    outlets = by(rows, "key", "outlets_no_tse_in_market")
    assert outlets["value"] == 250 and by(outlets["parts"], "key", "monthly_potential")["value"] == 2_742_740
    visits = by(rows, "key", "outlet_visits_not_made")
    assert visits["value"] == 331
    assert (by(visits["parts"], "key", "dsr_visits_not_made")["value"], by(visits["parts"], "key", "tse_visits_not_made")["value"]) == (229, 102)


def test_card_mjp_adherence_matches_the_audit_once_the_function_exists(test_db):
    card = by(need("engine.executive", "cards")("GT001", as_of=AS_OF), "id", "mjp_adherence")
    parts = {p["key"]: p["value"] for p in card["parts"]}
    assert round(parts["dsr_adherence"], 3) == 0.818 and round(parts["tse_adherence"], 3) == 0.696
    assert (parts["tse_visits_in_plan"], parts["tse_visits_not_in_plan"], parts["tse_genuine_visits"]) == (234, 30, 264)
    assert parts["outlet_visits_not_made"] == 331


def test_card_not_working_share_matches_the_audit_once_the_function_exists(test_db):
    card = by(need("engine.executive", "cards")("GT001", as_of=AS_OF), "id", "not_working_share")
    parts = {p["key"]: p["value"] for p in card["parts"]}
    assert parts["present_not_market_days"] == 10                       # TS004 contributes 7 of them (test above)


def test_card_month_end_forecast_matches_the_audit_once_the_function_exists(test_db):
    """Headline = 3,694,556.74 / 7 x 22 = 11,611,464 (+-5). The sheet's stand-in 11,611,462 is a rounded illustration."""
    card = by(need("engine.executive", "cards")("GT001", as_of=AS_OF), "id", "month_end_forecast")
    assert abs(card["headline_value"] - 11_611_464) <= 5
    assert next(p for p in card["parts"] if p["key"] == "target")["value"] == 12_048_600


def test_top_actions_about_ts004_are_owned_by_as004_once_the_function_exists(fresh_db):
    """Owner = reports_to of TS004 (test_ts004_reports_to_as004). No audited number: structural only."""
    actions = need("engine.actions", "top_actions")("GT001", as_of=AS_OF)
    about = [a for a in actions if "TS004" in " ".join(str(a.get(k, "")) for k in ("title", "problem", "evidence"))]
    assert about and all(a["owner_code"] == "AS004" for a in about)


def test_assigned_tasks_are_the_viewers_own_once_the_function_exists(fresh_db):
    """No audited figure (source UNKNOWN): structural only, every returned task has the sheet's keys and a valid status."""
    rows = need("engine.actions", "assigned_tasks")("CH002", as_of=AS_OF)
    keys = {"task_id", "title", "assigned_to", "assigned_to_name", "due_at", "status", "latest_comment", "is_overdue"}
    assert all(keys <= set(r) and r["status"] in {"Open", "Accepted", "Snoozed", "Escalated", "Done"} for r in rows)
