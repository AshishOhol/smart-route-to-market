"""A2: apply_sql is idempotent; tables seeded; the 6 views give the numbers in CONTRACT.md / the brief."""
import math

import pandas as pd
import pytest

from core import db
from loader import apply_sql

APP_TABLES = ["DAILY_CHECKLIST", "PLAN_APPROVAL_LOG", "TASKS", "NOTIFICATIONS", "MESSAGES",
              "ESCALATION_RULE", "ESCALATION_LOG", "EMAIL_LOG", "AI_SUMMARY", "CHAT_LOG", "ACTION_ITEM", "ACTION_EVENT"]
VIEWS = ["V_SCOPE", "V_DSR_DAY", "V_TSE_DAY", "V_TEAM_CHECKLIST", "V_SALES_MTD", "V_VISIT_QUALITY"]


def counts():
    out = {f"APP.{t}": db.query(f"SELECT COUNT(*) AS n FROM APP.{t}").n[0] for t in APP_TABLES}
    out["CORE.CONFIG_THRESHOLD"] = db.query("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD").n[0]
    return out


def test_split_statements_ignores_comments():
    sql = "-- a comment; with semicolon\nSELECT 1;\n\nSELECT 2; -- tail\n"
    assert apply_sql.split_statements(sql) == ["SELECT 1", "SELECT 2"]


def test_apply_twice_creates_no_duplicates(test_db):
    first = counts()
    apply_sql.apply_all()
    assert counts() == first
    assert first["APP.ESCALATION_RULE"] == 6
    keys = db.query("SELECT param_name, COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD GROUP BY param_name HAVING COUNT(*) > 1")
    assert len(keys) == 0


def test_seeds(test_db):
    rules = db.query("SELECT * FROM APP.ESCALATION_RULE ORDER BY rule_code").set_index("rule_code")
    assert list(rules.index) == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert rules.after_hours["R2"] == 24 and rules.after_hours["R3"] == 48
    assert rules.channel["R4"] == "Notification" and rules.escalate_to["R5"] == "TSE_THEN_ASM"
    cfg = db.query("SELECT param_name, value FROM CORE.CONFIG_THRESHOLD").set_index("param_name").value
    assert cfg["DSR_MIN_COMPLETION_PCT"] == "0.66" and cfg["INVALID_VISITS_ESCALATE"] == "2"
    assert cfg["DEMO_NOW"] == "2026-12-10 12:00"
    assert cfg["EMAIL_ROUTE_TO"] == "member1@example.com,member2@example.com"  # placeholder untouched


def test_all_six_views_run(test_db):
    for v in VIEWS:
        db.query(f"SELECT * FROM APP.{v} LIMIT 1")


def test_v_scope_as003_has_four_rows_including_self(test_db):
    df = db.query("SELECT persona_code, is_self FROM APP.V_SCOPE WHERE viewer_code = ?", ["AS003"])
    assert sorted(df.persona_code) == ["AS003", "DS005", "DS006", "TS003"]
    assert df[df.persona_code == "AS003"].is_self.iloc[0]


def test_v_scope_sizes(test_db):
    sizes = db.query("SELECT viewer_code, COUNT(*) AS n FROM APP.V_SCOPE GROUP BY viewer_code").set_index("viewer_code").n
    assert sizes["GT001"] == 23 and sizes["CH001"] == 11 and sizes["CH002"] == 11
    assert sizes["RS003"] == 5 and sizes["TS003"] == 3 and sizes["DS005"] == 1
    assert sizes.sum() == 101


def test_dsr_target_is_ceil_of_66_percent(test_db):
    rows = db.query("SELECT DISTINCT planned, target FROM APP.V_DSR_DAY WHERE planned > 0")
    for planned, target in zip(rows.planned, rows.target):
        assert target == math.ceil(round(0.66 * planned, 9)), (planned, target)
    t = dict(zip(rows.planned, rows.target))
    assert t[25] == 17 and t[30] == 20 and t[29] == 20


def test_ds005_10_dec_matches_contract_example(test_db):
    r = db.query("SELECT * FROM APP.V_DSR_DAY WHERE persona_code = 'DS005' AND plan_date = DATE '2026-12-10'").iloc[0]
    assert (r.plan_header_id, r.plan_status, r.planned, r.genuine_visits, r.target) == ("PH000800", "Pending", 29, 7, 20)
    assert round(r.completion_pct, 2) == 0.24 and not r.target_met


@pytest.mark.parametrize("dsr", ["DS006", "DS008"])
def test_planted_dsrs_are_below_66_on_most_december_working_days(test_db, dsr):
    d = db.query("SELECT target_met FROM APP.V_DSR_DAY WHERE persona_code = ? AND plan_date >= DATE '2026-12-01' "
                 "AND is_working_day", [dsr])
    met = int(d.target_met.sum())
    assert len(d) >= 5 and met < len(d) / 2, (dsr, met, len(d))


def test_absent_days_are_excluded_from_the_percentage(test_db):
    r = db.query("SELECT day_status, is_working_day, completion_pct, target_met FROM APP.V_DSR_DAY "
                 "WHERE persona_code = 'DS006' AND plan_date = DATE '2026-12-08'").iloc[0]
    assert r.day_status == "Absent" and not r.is_working_day
    assert pd.isna(r.completion_pct) and pd.isna(r.target_met)


def test_tse_day_rows_and_market_day(test_db):
    assert db.query("SELECT COUNT(*) AS n FROM APP.V_TSE_DAY").n[0] == 272  # includes 9 leave days with no plan header
    dec = db.query("SELECT market_day FROM APP.V_TSE_DAY WHERE persona_code = 'TS004' AND plan_date >= DATE '2026-12-01'")
    assert len(dec) > 0 and not dec.market_day.any()  # planted story: TS004 zero market days in Dec
    ts2 = db.query("SELECT is_working_day, market_day FROM APP.V_TSE_DAY WHERE persona_code = 'TS002' AND plan_date = DATE '2026-12-04'").iloc[0]
    assert not ts2.is_working_day and not ts2.market_day  # on leave although visits exist


def test_visit_quality_ds008_invalid_and_mock(test_db):
    dec = db.query("SELECT SUM(invalid) AS inv, SUM(visits) AS v FROM APP.V_VISIT_QUALITY "
                   "WHERE persona_code = 'DS008' AND visit_date >= DATE '2026-12-01'").iloc[0]
    assert 0.2 < dec.inv / dec.v < 0.35  # Dec: 41 of 144 invalid (brief: ~25%)
    mock = db.query("SELECT SUM(invalid_mock) AS m FROM APP.V_VISIT_QUALITY WHERE persona_code = 'DS008'").m[0]
    assert mock == 3


def test_sales_mtd_one_row_per_dsr_per_month(test_db):
    assert db.query("SELECT COUNT(*) AS n FROM APP.V_SALES_MTD").n[0] == 32
    r = db.query("SELECT achievement_pct FROM APP.V_SALES_MTD WHERE persona_code='DS002' AND month_start = DATE '2026-11-01'").iloc[0]
    assert 0.5 < r.achievement_pct < 1.0


def test_team_checklist_view_aggregates(test_db):
    db.execute("INSERT INTO APP.DAILY_CHECKLIST (checklist_id, checklist_date, persona_code, item_type, ref_id, status) "
               "VALUES ('CKT1', DATE '2026-12-10', 'DS005', 'Visit', 'JPX1', 'Done'), "
               "('CKT2', DATE '2026-12-10', 'DS005', 'Visit', 'JPX2', 'Open')")
    r = db.query("SELECT * FROM APP.V_TEAM_CHECKLIST WHERE persona_code = 'DS005'").iloc[0]
    assert (r["items_total"], r["items_done"], r["items_open"], r["completion_pct"]) == (2, 1, 1, 0.5)
    db.execute("DELETE FROM APP.DAILY_CHECKLIST WHERE checklist_id IN ('CKT1', 'CKT2')")
