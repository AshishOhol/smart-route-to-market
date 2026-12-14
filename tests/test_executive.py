"""engine/executive.py, commit point 1: settings with fallbacks, feeders, impact_figures (block A), method_and_assumptions (E).

Real cases from the committed CSV files through the throw-away CSV-built test_db (never data/srtm.duckdb, never a model,
never the open demo check-in). as_of '2026-12-10' means 1-9 Dec 2026: 7 of 22 working days (docs/poc_assessment.md).
"""
import pytest

from core import db
from engine import executive as ex
from engine import signal_rules
from engine.errors import BadInput, NotAllowed, NotFound

AS_OF = "2026-12-10"
FIGURE_KEYS = {"key", "value", "unit", "kind", "label", "method", "caption"}


def by(rows, key):
    return next(r for r in rows if r["key"] == key)


# ---------------------------------------------------------------- viewer, period, errors
def test_period_as_of_10_dec_is_1_to_9_dec_7_of_22_working_days(test_db):
    p = ex.period_for(AS_OF)
    assert (p["start"], p["end"], p["completed"], p["month_days"]) == ("2026-12-01", "2026-12-09", 7, 22)


def test_period_skips_a_weekend_to_the_last_completed_working_day(test_db):
    p = ex.period_for("2026-12-14")                       # Monday: the last completed working day is Friday 11 Dec
    assert (p["end"], p["completed"]) == ("2026-12-11", 9)


@pytest.mark.parametrize("bad", ["2026-13-45", "yesterday", "2026-12-01"])
def test_a_bad_as_of_or_a_month_with_no_completed_day_is_bad_input(test_db, bad):
    with pytest.raises(BadInput):
        ex.impact_figures("GT001", as_of=bad)


def test_unknown_viewer_is_not_found_and_other_roles_are_not_allowed(test_db):
    with pytest.raises(NotFound):
        ex.impact_figures("XX999", as_of=AS_OF)
    for code in ("RS004", "AS004", "TS004", "DS008"):
        with pytest.raises(NotAllowed):
            ex.impact_figures(code, as_of=AS_OF)
        with pytest.raises(NotAllowed):
            ex.method_and_assumptions(code)
    with pytest.raises(NotFound):
        ex.method_and_assumptions("XX999")


# ---------------------------------------------------------------- feeders
def test_person_day_rows_are_84_field_person_days_with_no_roll_up_row(test_db):
    rows = ex.person_day_rows("GT001", "2026-12-01", "2026-12-09")
    assert len(rows) == 84 and {r["role"] for r in rows} == {"DSR", "TSE"} and len({r["persona_code"] for r in rows}) == 12
    ts4 = [r for r in rows if r["persona_code"] == "TS004"]
    assert len(ts4) == 7 and all(r["status"] == "Present" and r["genuine_visits"] < 10 for r in ts4)


def test_person_day_rows_of_a_ch_hold_only_their_cluster(test_db):
    people = {p["persona_code"] for p in ex.scope_people("CH001")}
    rows = ex.person_day_rows("CH001", "2026-12-01", "2026-12-09")
    assert len(rows) == 42 and {r["persona_code"] for r in rows} <= people
    assert not {r["persona_code"] for r in rows} & {"TS003", "TS004", "DS005", "DS008"}


def test_plan_rows_reproduce_the_audit_adherence_counts(test_db):
    rows = ex.plan_rows("GT001", "2026-12-01", "2026-12-09")
    dsr = [r for r in rows if r["role"] == "DSR"]
    tse = [r for r in rows if r["role"] == "TSE"]
    assert (sum(r["visited"] for r in dsr), sum(r["planned"] for r in dsr)) == (1029, 1258)
    assert (sum(r["visited"] for r in tse), sum(r["planned"] for r in tse)) == (234, 336)
    assert (sum(r["genuine"] for r in tse), sum(r["genuine_no_plan"] for r in tse)) == (264, 30)
    ts4 = next(r for r in tse if r["persona_code"] == "TS004")
    assert (ts4["visited"], ts4["planned"]) == (15, 84)
    ds8 = next(r for r in dsr if r["persona_code"] == "DS008")
    assert (ds8["visited"], ds8["planned"]) == (95, 166)


def test_dsr_sales_rows_total_the_audit_invoiced_and_target(test_db):
    rows = ex.dsr_sales_rows("GT001", "2026-12-01", "2026-12-09")
    assert len(rows) == 8 and abs(sum(r["invoiced"] for r in rows) - 3_694_556.74) < 1
    assert round(sum(r["target_value"] for r in rows)) == 12_048_600
    ch1 = ex.dsr_sales_rows("CH001", "2026-12-01", "2026-12-09")
    assert {r["cluster_code"] for r in ch1} == {"CL001"} and len(ch1) == 4


def test_invoice_source_rows_show_db002_outside_app_for_1_to_9_dec(test_db):
    rows = ex.invoice_source_rows("GT001", "2026-12-01", "2026-12-09")
    db2 = {r["source"]: r["line_value"] for r in rows if r["distributor_code"] == "DB002"}
    assert round(db2["Outside app"], 2) == 99_651.32 and round(sum(db2.values()), 2) == 960_384.00


def test_outlet_rows_and_the_no_tse_patch(test_db):
    assert len(ex.outlet_rows("GT001")) == 1000 and len(ex.outlet_rows("CH001")) == 500
    ctx = ex.context("GT001", AS_OF)
    patch = ctx["patch"]
    assert patch["tses"] == ["TS004"] and patch["count"] == 250 and round(patch["potential"]) == 2_742_740
    assert (patch["a_count"], round(patch["a_potential"])) == (40, 1_066_401)


# ---------------------------------------------------------------- A. impact figures
def test_impact_figures_are_six_rows_in_the_order_of_the_sheet(test_db):
    rows = ex.impact_figures("GT001", AS_OF)
    assert [r["key"] for r in rows] == ["field_cost_no_market_work", "field_cost_forecast", "market_days_lost",
                                        "outlet_visits_not_made", "outlets_no_tse_in_market", "secondary_sales_at_risk"]
    for r in rows:
        assert FIGURE_KEYS | {"parts", "period_start", "period_end"} == set(r)
        assert (r["period_start"], r["period_end"]) == ("2026-12-01", "2026-12-09")
        assert all(FIGURE_KEYS == set(p) for p in r["parts"])


def test_impact_figure_values_match_the_audit(test_db):
    rows = ex.impact_figures("GT001", AS_OF)
    assert by(rows, "field_cost_no_market_work")["value"] == 25_000
    assert by(rows, "field_cost_forecast")["value"] == 78_571
    lost = by(rows, "market_days_lost")
    assert lost["value"] == 19 and {p["key"]: p["value"] for p in lost["parts"]} == {
        "absent_or_leave_days": 9, "present_not_market_days": 10}
    visits = by(rows, "outlet_visits_not_made")
    assert visits["value"] == 331 and {p["key"]: p["value"] for p in visits["parts"]} == {
        "dsr_visits_not_made": 229, "tse_visits_not_made": 102}
    outlets = by(rows, "outlets_no_tse_in_market")
    assert outlets["value"] == 250 and by(outlets["parts"], "monthly_potential")["value"] == 2_742_740
    assert by(rows, "secondary_sales_at_risk")["value"] == 164_564


def test_field_cost_part_names_the_people_behind_the_ten_days(test_db):
    part = by(by(ex.impact_figures("GT001", AS_OF), "field_cost_no_market_work")["parts"], "present_not_market_days")
    assert part["caption"] == "TS004 7, TS001 1, TS002 1, TS003 1"


def test_facts_carry_no_label_and_estimates_carry_label_and_method(test_db):
    rows = ex.impact_figures("GT001", AS_OF)
    kinds = {r["key"]: r["kind"] for r in rows}
    assert kinds == {"field_cost_no_market_work": "ESTIMATE", "field_cost_forecast": "ESTIMATE", "market_days_lost": "FACT",
                     "outlet_visits_not_made": "FACT", "outlets_no_tse_in_market": "FACT", "secondary_sales_at_risk": "ESTIMATE"}
    for r in rows:
        for fig in [r] + r["parts"]:
            if fig["kind"] == "ESTIMATE":
                assert fig["label"] == "ESTIMATE" and "DEMO" in fig["method"]
            else:
                assert fig["label"] is None and fig["method"] is None
    assert "risk, not a loss" in by(rows, "secondary_sales_at_risk")["caption"]


def test_a_ch_sees_only_their_cluster_and_the_two_clusters_add_up_to_the_company(test_db):
    gt, c1, c2 = (ex.impact_figures(v, AS_OF) for v in ("GT001", "CH001", "CH002"))
    assert by(c1, "outlets_no_tse_in_market")["value"] == 0 and by(c2, "outlets_no_tse_in_market")["value"] == 250
    for key in ("market_days_lost", "outlet_visits_not_made", "field_cost_no_market_work"):
        assert by(c1, key)["value"] + by(c2, key)["value"] == by(gt, key)["value"]


def test_the_function_is_pure_same_call_same_list(test_db):
    assert ex.impact_figures("GT001", AS_OF) == ex.impact_figures("GT001", AS_OF)


# ---------------------------------------------------------------- settings: fallbacks and table values
def test_every_fallback_is_used_when_the_table_has_no_row(test_db):
    for name, raw in ex.FALLBACKS.items():
        assert ex.setting(name) == (float(raw), "fallback")


def test_the_four_demo_values_are_the_agreed_ones(test_db):
    assert {n: ex.value_of(n) for n in ex.DEMO_NAMES} == {
        "FIELD_COST_PER_PERSON_DAY": 2500.0, "SALES_REALISATION_RATE": 0.6, "SALES_LOSS_WITHOUT_TSE": 0.1,
        "INTERVENTION_RECOVERY_PCT": 0.5}


@pytest.mark.parametrize("name", sorted(ex.FALLBACKS))
def test_a_table_row_replaces_each_fallback(fresh_db, name):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES (?, ?)", [name, "7"])
    assert ex.setting(name) == (7.0, "table")


def test_a_table_value_changes_the_figures_with_no_code_change(fresh_db):
    for name, value in (("FIELD_COST_PER_PERSON_DAY", "1000"), ("SALES_LOSS_WITHOUT_TSE", "0.5")):
        db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES (?, ?)", [name, value])
    rows = ex.impact_figures("GT001", AS_OF)
    assert by(rows, "field_cost_no_market_work")["value"] == 10_000
    assert by(rows, "secondary_sales_at_risk")["value"] == rupees_of(2_742_740 * 0.6 * 0.5)


def rupees_of(x):
    return int(round(x))


def test_an_unknown_setting_without_a_fallback_is_a_key_error(test_db):
    with pytest.raises(KeyError):
        ex.setting("NO_SUCH_SETTING")


# ---------------------------------------------------------------- E. method and assumptions
def test_method_lists_the_eleven_settings_in_order_with_demo_flags(test_db):
    out = ex.method_and_assumptions("GT001")
    assert set(out) == {"text", "settings"} and [s["name"] for s in out["settings"]] == ex.SETTING_ORDER
    assert all(set(s) == {"name", "value", "is_demo", "note"} for s in out["settings"])        # no new field
    assert {s["name"] for s in out["settings"] if s["is_demo"]} == set(ex.DEMO_NAMES)
    for s in out["settings"]:
        assert ("DEMO VALUE, replace when the manager confirms" in s["note"]) == s["is_demo"]


def test_method_notes_say_table_or_fallback(test_db):
    notes = {s["name"]: s["note"] for s in ex.method_and_assumptions("GT001")["settings"]}
    assert "from the table" in notes["ADHERENCE_MIN"]
    assert "fallback in code" in notes["FIELD_COST_PER_PERSON_DAY"] and "fallback in code" in notes["TOP_ACTIONS_N"]
    assert "fallback" in notes["MIN_VISITS_MARKET_DAY_DSR"] and "MIN_VISITS_MARKET_DAY" in notes["MIN_VISITS_MARKET_DAY_TSE"]


def test_method_note_switches_to_the_table_when_a_row_exists(fresh_db):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('FIELD_COST_PER_PERSON_DAY', '3000')")
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('MIN_VISITS_MARKET_DAY_TSE', '8')")
    out = {s["name"]: s for s in ex.method_and_assumptions("CH001")["settings"]}
    assert out["FIELD_COST_PER_PERSON_DAY"]["value"] == 3000 and out["FIELD_COST_PER_PERSON_DAY"]["note"].endswith("from the table")
    assert out["MIN_VISITS_MARKET_DAY_TSE"]["value"] == 8 and out["MIN_VISITS_MARKET_DAY_TSE"]["note"].endswith("from the table")
    assert "10 or more genuine visits for a DSR and 8 or more for a TSE" in ex.method_and_assumptions("CH001")["text"]


def test_method_text_states_the_rules_in_words(test_db):
    text = ex.method_and_assumptions("CH002")["text"]
    for phrase in ("market day", "10 or more genuine visits", "Field people are DSRs and TSEs", "completed working days",
                   "this month only", "ESTIMATE", "demo values"):
        assert phrase in text
    assert signal_rules.market_day_min(signal_rules.load_settings(), "DSR") == 10
