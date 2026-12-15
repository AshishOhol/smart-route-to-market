"""engine/role_kpis.py (CONTRACT 3.13): the five KPI strips on a private CSV-built database (never data/srtm.duckdb).

Real values for DS006 (CL002, absent 3 days), TS004 (no market day), AS004 and RS004 (the same team), RS001 (CL001) and CH002.
Demo clock 2026-12-10 12:00 unless a test moves it.
"""
import json
from pathlib import Path

import pytest

from core import db
from engine import clock
from engine import executive as ex
from engine import kpi
from engine import role_kpis as rk
from engine.errors import BadInput, NotAllowed, NotFound

ENTRY_KEYS = ["key", "label", "value", "unit", "kind", "change_pts", "status", "caption"]
ENVELOPE = ["role", "persona_code", "persona_name", "as_of", "period_start", "period_end", "kpis", "lowest", "highest"]
KEYS = {
    "DSR": ["visits_today", "month_score", "month_completion", "invalid_visits", "absent_days", "month_end_billing"],
    "TSE": ["market_days", "own_visits_today", "plan_adherence", "team_on_target_today", "team_score", "team_month_end_billing"],
    "ASM": ["team_on_target_today", "team_score", "team_completion", "team_invalid_visits", "team_absent_today", "team_month_end_billing"],
    "CH": ["not_working_share", "mjp_adherence", "month_end_attainment", "no_tse_outlets", "team_score", "team_on_target_today"],
}
KEYS["RSM"] = KEYS["ASM"]
CARDS = json.loads((Path(__file__).resolve().parent.parent / "docs" / "samples" / "cards_CH002.json").read_text(encoding="utf-8"))


@pytest.fixture
def d(test_db):
    """The shared read-only test database at the demo clock 2026-12-10 12:00."""
    assert clock.now() == "2026-12-10 12:00:00"
    return test_db


def by_key(res: dict) -> dict:
    return {k["key"]: k for k in res["kpis"]}


def scalar(sql: str, params=None):
    return db.query(sql, params).iloc[0, 0]


# ---------------------------------------------------------------- shape
@pytest.mark.parametrize("viewer, who, role", [("DS006", "DS006", "DSR"), ("TS004", "TS004", "TSE"), ("AS004", "AS004", "ASM"),
                                               ("RS004", "RS004", "RSM"), ("CH002", "CH002", "CH"), ("GT001", "CH002", "CH")])
def test_every_strip_has_the_envelope_and_the_kpis_of_its_role_in_order(d, viewer, who, role):
    res = rk.role_kpis(viewer, who)
    assert list(res) == ENVELOPE and res["role"] == role
    assert (res["as_of"], res["period_start"], res["period_end"]) == ("2026-12-10", "2026-12-01", "2026-12-09")
    assert [k["key"] for k in res["kpis"]] == KEYS[role]
    for k in res["kpis"]:
        assert list(k) == ENTRY_KEYS and k["caption"]
        assert k["status"] in ("green", "amber", "red", None) and k["kind"] in ("FACT", "ESTIMATE")
        if k["value"] is None:
            assert k["status"] is None
        if k["kind"] == "ESTIMATE":
            assert k["caption"].startswith("ESTIMATE: ")


def test_the_default_target_is_the_viewer_and_the_five_functions_equal_role_kpis(d):
    assert rk.dsr_kpis("DS006") == rk.role_kpis("DS006") == rk.dsr_kpis("DS006", "DS006", "2026-12-10")
    assert rk.tse_kpis("TS004") == rk.role_kpis("TS004")
    assert rk.asm_kpis("AS004") == rk.role_kpis("AS004") and rk.rsm_kpis("RS004") == rk.role_kpis("RS004")
    assert rk.ch_kpi_strip("CH002") == rk.role_kpis("CH002")


# ---------------------------------------------------------------- real values
def test_ds006_values_against_the_raw_data(d):
    k = by_key(rk.dsr_kpis("DS006"))
    assert (k["visits_today"]["value"], k["visits_today"]["status"]) == (7, "amber")           # target 20 of 30 planned, day open
    assert "of 30 planned, target 20" in k["visits_today"]["caption"] and "day open" in k["visits_today"]["caption"]
    assert (k["month_score"]["value"], k["month_score"]["status"]) == (0.5, "red")             # 2 of 4 completed days
    assert k["month_completion"]["value"] == round(80 / 108, 4) and k["month_completion"]["status"] == "green"
    assert (k["invalid_visits"]["value"], k["invalid_visits"]["status"]) == (round(2 / 89, 4), "green")
    assert (k["absent_days"]["value"], k["absent_days"]["status"]) == (3, "red")               # 3 absent days, alert at 2
    invoiced = float(scalar("SELECT SUM(line_value) FROM CORE.INVOICE_LINE WHERE dsr_code = 'DS006' "
                            "AND invoice_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-09'"))
    target = float(scalar("SELECT target_value FROM CORE.TARGETS WHERE persona_code = 'DS006' AND target_month = DATE '2026-12-01'"))
    assert k["month_end_billing"]["value"] == ex.rupees(invoiced / 7 * 22) == 391576
    assert k["month_end_billing"]["status"] == ("green" if ex.rupees(invoiced / 7 * 22) > ex.rupees(target) else "amber") == "amber"
    assert k["month_score"]["change_pts"] == 0.0 and k["month_end_billing"]["kind"] == "ESTIMATE"


def test_ts004_values_and_the_team_billing_is_its_two_dsrs_only(d):
    k = by_key(rk.tse_kpis("TS004"))
    assert (k["market_days"]["value"], k["market_days"]["status"]) == (0, "red") and "of 8 working days" in k["market_days"]["caption"]
    assert (k["own_visits_today"]["value"], k["own_visits_today"]["status"]) == (2, "amber")   # of 10, day open
    assert (k["plan_adherence"]["value"], k["plan_adherence"]["status"]) == (round(15 / 84, 4), "red")
    assert (k["team_on_target_today"]["value"], k["team_on_target_today"]["status"]) == (0.0, "amber")
    s = kpi.kpi_summary("TS004")
    assert k["team_score"]["value"] == round(s["score_pct"], 4) and k["team_score"]["change_pts"] == round(s["score_trend_pts"], 1)
    inv = float(scalar("SELECT SUM(line_value) FROM CORE.INVOICE_LINE WHERE dsr_code IN ('DS007', 'DS008') "
                       "AND invoice_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-09'"))
    tgt = float(scalar("SELECT SUM(target_value) FROM CORE.TARGETS WHERE persona_code IN ('DS007', 'DS008') "
                       "AND target_month = DATE '2026-12-01'"))
    assert k["team_month_end_billing"]["value"] == ex.rupees(inv / 7 * 22)
    assert k["team_month_end_billing"]["status"] == ("green" if ex.rupees(inv / 7 * 22) > ex.rupees(tgt) else "amber")


def test_asm_and_rsm_strips_are_the_same_team_and_equal_in_the_demo_data(d):
    a, r = rk.asm_kpis("AS004"), rk.rsm_kpis("RS004")
    assert a["kpis"] == r["kpis"] and a["lowest"] == r["lowest"] and a["highest"] == r["highest"]
    k = by_key(a)
    t = kpi.today_progress("AS004")
    assert (t["dsrs_on_target"], t["dsrs_working"]) == (0, 2) and k["team_on_target_today"]["value"] == 0.0
    s = kpi.kpi_summary("AS004")                                        # the person's own row, never TSE rows added up
    assert k["team_score"]["value"] == round(s["score_pct"], 4) and k["team_completion"]["value"] == round(s["completion_done_pct"], 4)
    assert k["team_invalid_visits"]["value"] == round(kpi.kpi_quality("AS004", "AS004")[0]["invalid_pct"], 4)
    assert (k["team_absent_today"]["value"], k["team_absent_today"]["status"]) == (0, None)
    assert (a["lowest"]["persona_code"], a["highest"]["persona_code"]) == ("DS008", "DS007")
    assert (a["lowest"]["value"], a["lowest"]["status"], a["highest"]["status"]) == (0.1667, "red", "green")


def test_rs001_strip_matches_its_own_rows_and_lowest_highest_are_its_dsrs(d):
    res = rk.rsm_kpis("RS001")
    k = by_key(res)
    s, t = kpi.kpi_summary("RS001"), kpi.today_progress("RS001")
    assert k["team_score"]["value"] == round(s["score_pct"], 4)
    assert k["team_completion"]["value"] == round(s["completion_done_pct"], 4)
    assert k["team_on_target_today"]["value"] == round(t["dsrs_on_target"] / t["dsrs_working"], 4)
    in_team = {r["persona_code"]: r for r in kpi.kpi_people("RS001", "DSR")}
    lo, hi = res["lowest"], res["highest"]
    assert lo["persona_code"] in in_team and hi["persona_code"] in in_team and lo["value"] <= hi["value"]
    assert lo["value"] == round(min(r["score_pct"] for r in in_team.values() if r["score_pct"] is not None), 4)
    assert hi["value"] == round(max(r["score_pct"] for r in in_team.values() if r["score_pct"] is not None), 4)


def test_ch002_strip_equals_the_card_sample(d):
    k = by_key(rk.ch_kpi_strip("CH002"))
    card = {c["id"]: c for c in CARDS}
    for key, cid in (("not_working_share", "not_working_share"), ("mjp_adherence", "mjp_adherence"),
                     ("no_tse_outlets", "no_tse_outlets")):
        assert (k[key]["value"], k[key]["change_pts"], k[key]["status"]) == (card[cid]["headline_value"], card[cid]["change_pts"],
                                                                         card[cid]["status"])
    att = next(p for p in card["month_end_forecast"]["parts"] if p["key"] == "attainment")
    assert (k["month_end_attainment"]["value"], k["month_end_attainment"]["status"]) == (att["value"], card["month_end_forecast"]["status"])
    assert k["month_end_attainment"]["kind"] == "ESTIMATE" and k["not_working_share"]["change_pts"] == 10.1
    assert rk.ch_kpi_strip("GT001", "CH002") == rk.ch_kpi_strip("CH002")


def test_month_end_pace_is_the_formula_of_card_5(d):
    rows = ex.dsr_sales_rows("CH002", "2026-12-01", "2026-12-09")
    invoiced, target, run = ex.month_end_pace(rows, 7, 22)
    card, facts = ex.card_forecast("CH002", ex.context("CH002"), {p["persona_code"]: p for p in ex.scope_people("CH002")})
    assert (ex.rupees(invoiced), target, run) == (facts["invoiced"], facts["target"], facts["run_rate"]) == (1779325, target, 5592165)
    assert card["headline_value"] == run
    assert ex.month_end_pace(rows, 0, 22)[2] is None


# ---------------------------------------------------------------- the rules that are not in settings (our choice) and the clock
@pytest.fixture
def closed(fresh_db):
    clock.set_now("2026-12-10 19:30:00")
    return fresh_db


def test_after_the_close_a_missed_today_target_is_red_not_amber(closed):
    assert by_key(rk.dsr_kpis("DS006"))["visits_today"]["status"] == "red"
    assert "day closed" in by_key(rk.dsr_kpis("DS006"))["visits_today"]["caption"]
    assert by_key(rk.tse_kpis("TS004"))["own_visits_today"]["status"] == "red"
    assert by_key(rk.tse_kpis("TS004"))["team_on_target_today"]["status"] == "red"
    assert by_key(rk.asm_kpis("AS004"))["team_on_target_today"]["status"] == "red"
    assert by_key(rk.ch_kpi_strip("CH002"))["team_on_target_today"]["status"] == "red"


def test_billing_is_never_red_for_any_person_and_values_are_none_only_with_a_null_status(d):
    for code in ("DS001", "DS006", "DS008", "TS003", "TS004", "AS002", "RS001", "RS004", "CH001", "CH002"):
        for k in rk.role_kpis("GT001", code)["kpis"]:
            if "billing" in k["key"]:
                assert k["status"] in ("green", "amber")
            if k["value"] is None:
                assert k["status"] is None and k["caption"]


@pytest.fixture
def first_day(fresh_db):
    clock.set_now("2026-12-01 12:00:00")            # the first working day: no completed working day yet
    return fresh_db


def test_with_no_completed_day_the_kpis_that_need_one_are_null_with_a_reason(first_day):
    res = rk.dsr_kpis("DS006")
    k = by_key(res)
    assert res["period_end"] is None
    for key in ("month_score", "month_completion", "month_end_billing"):
        assert k[key]["value"] is None and k[key]["status"] is None and "no" in k[key]["caption"]
    assert "no completed working day yet" in k["month_end_billing"]["caption"]
    assert by_key(rk.ch_kpi_strip("CH002"))["month_end_attainment"]["status"] is None


@pytest.fixture
def absent_day(fresh_db):
    clock.set_now("2026-12-08 12:00:00")            # DS006 is absent 7 to 9 Dec
    return fresh_db


def test_an_absent_dsr_has_no_visits_today_and_the_window_follows_the_data(absent_day):
    k = by_key(rk.dsr_kpis("DS006"))
    assert k["visits_today"]["value"] is None and k["visits_today"]["status"] is None and "no plan today" in k["visits_today"]["caption"]
    cap = k["month_score"]["caption"]
    assert "to 7 Dec" in cap and "9 Dec" not in cap                      # the window is the data's last completed day
    assert "to 7 Dec" in k["month_completion"]["caption"] and "1 Dec to 7 Dec" in rk.tse_kpis("TS003")["kpis"][2]["caption"]


def test_min_market_day_pct_is_read_with_a_fallback(fresh_db):
    assert by_key(rk.tse_kpis("TS004"))["market_days"]["status"] == "red"
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'MIN_MARKET_DAY_PCT'")
    assert by_key(rk.tse_kpis("TS004"))["market_days"]["status"] == "red" and rk.num("MIN_MARKET_DAY_PCT", "0.66") == 0.66
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('MIN_MARKET_DAY_PCT', '0')")
    assert by_key(rk.tse_kpis("TS004"))["market_days"]["status"] == "green"


# ---------------------------------------------------------------- lowest and highest
def dsr_row(code, score):
    return {"persona_code": code, "persona_name": code, "role": "DSR", "reports_to": "TS1", "score_pct": score,
            "score_days_met": 1, "score_days": 2, "score_through": "2026-12-09", "score_on_target": (score or 0) >= 0.66}


def pick(monkeypatch, rows):
    monkeypatch.setattr(rk.kpi, "kpi_people", lambda viewer, role=None: rows)
    return rk.lowest_highest({"persona_code": "AS004"})


def test_lowest_is_first_and_highest_last_by_score_then_code(monkeypatch):
    lo, hi = pick(monkeypatch, [dsr_row("DS3", 0.5), dsr_row("DS1", 0.5), dsr_row("DS2", 0.9), dsr_row("DS4", 0.9)])
    assert (lo["persona_code"], hi["persona_code"]) == ("DS1", "DS4")      # ties: lower code first, so highest is the last of the top tie


def test_one_scored_dsr_is_both_and_none_scored_is_null(monkeypatch):
    lo, hi = pick(monkeypatch, [dsr_row("DS1", 0.4), dsr_row("DS2", None)])
    assert lo == hi and lo["persona_code"] == "DS1"
    assert pick(monkeypatch, [dsr_row("DS2", None)]) == (None, None) and pick(monkeypatch, []) == (None, None)


def test_lowest_and_highest_are_only_filled_for_asm_and_rsm(d):
    for res in (rk.dsr_kpis("DS006"), rk.tse_kpis("TS004"), rk.ch_kpi_strip("CH002")):
        assert res["lowest"] is None and res["highest"] is None
    assert list(rk.asm_kpis("AS004")["lowest"]) == ["persona_code", "persona_name", "role", "reports_to", "value", "unit", "status", "caption"]


# ---------------------------------------------------------------- scope, errors, sources
def test_errors(d):
    with pytest.raises(NotFound):
        rk.role_kpis("NOBODY")
    with pytest.raises(NotFound):
        rk.role_kpis("CH002", "XX999")
    with pytest.raises(NotAllowed):
        rk.role_kpis("CH001", "DS006")                                   # another cluster
    with pytest.raises(NotAllowed):
        rk.role_kpis("AS004", "CH002")                                   # above the viewer
    with pytest.raises(NotAllowed):
        rk.role_kpis("CH001", "CH002")
    with pytest.raises(BadInput):
        rk.dsr_kpis("TS004")                                             # a TSE is not a DSR
    with pytest.raises(BadInput):
        rk.role_kpis("GT001")                                            # GT uses the cards
    for bad in ("2026-12-09", "2026-12-11", "10 Dec", "tomorrow"):
        with pytest.raises(BadInput):
            rk.role_kpis("DS006", as_of=bad)
    assert rk.role_kpis("DS006", as_of="2026-12-10")["as_of"] == "2026-12-10"


def test_a_leader_sees_a_person_below_and_a_dsr_only_itself(d):
    assert rk.role_kpis("GT001", "DS006")["persona_code"] == "DS006" and rk.role_kpis("CH002", "AS004")["role"] == "ASM"
    with pytest.raises(NotAllowed):
        rk.role_kpis("DS006", "DS007")


def test_the_strips_below_ch_never_call_context_viewer_row_or_build_cards(d, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a GT/CH-only function was called")
    for name in ("viewer_row", "context", "build_cards", "cards"):
        monkeypatch.setattr(ex, name, boom)
    for viewer, who in (("DS006", "DS006"), ("TS004", "TS004"), ("AS004", "AS004"), ("RS004", "RS004")):
        assert rk.role_kpis(viewer, who)["kpis"]
    with pytest.raises(AssertionError):
        rk.ch_kpi_strip("CH002")                                         # only the CH strip uses the cards


def test_the_ch_strip_needs_a_ch_or_gt_viewer(d):
    with pytest.raises(NotAllowed):
        rk.ch_kpi_strip("AS004", "CH002")
    with pytest.raises(BadInput):
        rk.ch_kpi_strip("GT001", "AS004")
