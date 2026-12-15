"""engine/executive.py, commit point 1: settings with fallbacks, feeders, impact_figures (block A), method_and_assumptions (E).

Real cases from the committed CSV files through the throw-away CSV-built test_db (never data/srtm.duckdb, never a model,
never the open demo check-in). as_of '2026-12-10' means 1-9 Dec 2026: 7 of 22 working days (docs/poc_assessment.md).
"""
import re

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


@pytest.mark.parametrize("bad", ["2026-13-45", "yesterday", "26-12-01", "2026/12/01"])
def test_a_bad_as_of_is_bad_input(test_db, bad):
    with pytest.raises(BadInput):
        ex.impact_figures("GT001", as_of=bad)
    with pytest.raises(BadInput):
        ex.cards("GT001", as_of=bad)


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
NUMERIC = sorted(set(ex.FALLBACKS) - set(ex.TEXT_SETTINGS))


def test_every_fallback_is_used_when_the_table_has_no_row(fresh_db):
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name IN (" + ", ".join(f"'{n}'" for n in ex.FALLBACKS) + ")")   # sql/05 seeds some
    for name in NUMERIC:
        assert ex.setting(name) == (float(ex.FALLBACKS[name]), "fallback")
    assert ex.text_value_of("OFFICE_WORK_SINCE") == "2026-11-17"


def test_the_four_demo_values_are_the_agreed_ones(test_db):
    assert {n: ex.value_of(n) for n in ex.DEMO_NAMES} == {
        "FIELD_COST_PER_PERSON_DAY": 2500.0, "SALES_REALISATION_RATE": 0.6, "SALES_LOSS_WITHOUT_TSE": 0.1,
        "INTERVENTION_RECOVERY_PCT": 0.5}


@pytest.mark.parametrize("name", NUMERIC)
def test_a_table_row_replaces_each_fallback(fresh_db, name):
    set_config(**{name: "7"})                                                    # delete-then-insert: sql/05 seeds some of these names
    assert ex.setting(name) == (7.0, "table")


def test_a_table_row_replaces_the_office_work_anchor(fresh_db):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('OFFICE_WORK_SINCE', '2026-11-23')")
    assert ex.text_value_of("OFFICE_WORK_SINCE") == "2026-11-23"
    card = next(c for c in ex.cards("GT001", AS_OF) if c["id"] == "field_cost")
    assert "132 lines since 23 Nov, to 9 Dec" in card["why"]


def test_a_table_value_changes_the_figures_with_no_code_change(fresh_db):
    set_config(FIELD_COST_PER_PERSON_DAY="1000", SALES_LOSS_WITHOUT_TSE="0.5")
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


def test_method_notes_say_table_when_sql_05_has_seeded_the_rows(test_db):
    notes = {s["name"]: s["note"] for s in ex.method_and_assumptions("GT001")["settings"]}
    for name in ("ADHERENCE_MIN", "FIELD_COST_PER_PERSON_DAY", "TOP_ACTIONS_N", "MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE"):
        assert notes[name].endswith("from the table"), name


def test_the_seeded_rows_equal_the_code_fallbacks_and_keep_the_demo_labelling(test_db):
    rows = {s["name"]: s for s in ex.method_and_assumptions("GT001")["settings"]}
    for name in ex.DEMO_NAMES:
        assert rows[name]["is_demo"] and rows[name]["note"].startswith(ex.DEMO_NOTE)
        assert db.query("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?", [name]).value[0] == ex.FALLBACKS[name]
    assert not any(rows[n]["is_demo"] for n in rows if n not in ex.DEMO_NAMES)
    assert db.query("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'TOP_ACTIONS_N'").value[0] == ex.FALLBACKS["TOP_ACTIONS_N"]
    assert rows["MIN_VISITS_MARKET_DAY_DSR"]["value"] == rows["MIN_VISITS_MARKET_DAY_TSE"]["value"] == 10


def test_method_notes_say_fallback_when_the_rows_are_missing(fresh_db):
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name IN ('FIELD_COST_PER_PERSON_DAY', 'TOP_ACTIONS_N', "
               "'MIN_VISITS_MARKET_DAY_DSR', 'MIN_VISITS_MARKET_DAY_TSE')")
    notes = {s["name"]: s["note"] for s in ex.method_and_assumptions("GT001")["settings"]}
    assert "from the table" in notes["ADHERENCE_MIN"]
    assert "fallback in code" in notes["FIELD_COST_PER_PERSON_DAY"] and "fallback in code" in notes["TOP_ACTIONS_N"]
    assert "fallback" in notes["MIN_VISITS_MARKET_DAY_DSR"] and "MIN_VISITS_MARKET_DAY" in notes["MIN_VISITS_MARKET_DAY_TSE"]


def test_method_note_switches_to_the_table_when_a_row_exists(fresh_db):
    set_config(FIELD_COST_PER_PERSON_DAY="3000", MIN_VISITS_MARKET_DAY_TSE="8")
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


# ================================================================ no completed working day in the month (as_of 1 Dec)
NO_DAY = "2026-12-01"


def test_no_completed_day_impact_figures_return_zero_counts_and_no_forecast(test_db):
    rows = ex.impact_figures("GT001", NO_DAY)
    assert [r["key"] for r in rows] == ["field_cost_no_market_work", "field_cost_forecast", "market_days_lost",
                                        "outlet_visits_not_made", "outlets_no_tse_in_market", "secondary_sales_at_risk"]
    assert by(rows, "field_cost_forecast")["value"] is None and by(rows, "field_cost_forecast")["label"] == "ESTIMATE"
    for key in ("field_cost_no_market_work", "market_days_lost", "outlet_visits_not_made", "outlets_no_tse_in_market",
                "secondary_sales_at_risk"):
        assert by(rows, key)["value"] == 0
    assert all(p["value"] == 0 for r in rows for p in r["parts"])
    assert all(r["period_start"] == "2026-12-01" and r["period_end"] is None for r in rows)


def test_no_completed_day_cards_return_without_error_ratios_none_counts_zero(test_db):
    cards = {c["id"]: c for c in ex.cards("GT001", NO_DAY)}
    assert cards["not_working_share"]["headline_value"] is None and cards["mjp_adherence"]["headline_value"] is None
    assert cards["month_end_forecast"]["headline_value"] is None and cards["no_tse_outlets"]["headline_value"] == 0
    assert cards["field_cost"]["headline_value"] == 0
    for c in cards.values():
        assert "No working day has been completed yet" in c["why"] and c["period_end"] is None


def test_no_completed_day_through_the_default_date_and_method_and_assumptions(fresh_db):
    from engine import clock
    clock.set_now("2026-12-01 09:00:00")
    assert ex.impact_figures("CH002")[2]["value"] == 0               # as_of None -> the demo date, which has no completed day
    out = ex.method_and_assumptions("GT001")
    assert [s["name"] for s in out["settings"]] == ex.SETTING_ORDER and "market day" in out["text"]


# ================================================================ B. the five cards
CARD_KEYS = ["id", "headline", "headline_value", "headline_unit", "change_pts", "kind", "label", "method", "parts", "detail",
             "why", "so_what", "now_what", "text_source", "assumptions", "period_start", "period_end", "status"]
CARD_IDS = ["not_working_share", "field_cost", "no_tse_outlets", "mjp_adherence", "month_end_forecast"]


@pytest.fixture(scope="module")
def gt_cards(test_db):
    return {c["id"]: c for c in ex.cards("GT001", AS_OF)}


def vals(rows, key="key"):
    return {r[key]: r["value"] for r in rows}


def test_five_cards_in_order_with_exactly_the_sheets_keys(gt_cards):
    assert list(gt_cards) == CARD_IDS
    for c in gt_cards.values():
        assert list(c) == CARD_KEYS and "detail_key" not in c
        assert c["text_source"] == "template" and (c["period_start"], c["period_end"]) == ("2026-12-01", "2026-12-09")
        assert all(FIGURE_KEYS == set(p) for p in c["parts"])
        assert 1 <= len(c["detail"]) <= 8 and all({"name", "value", "unit", "kind"} == set(d) for d in c["detail"])


def test_card_1_not_working_share(gt_cards):
    c = gt_cards["not_working_share"]
    assert c["headline_value"] == 0.2262 and c["kind"] == "FACT" and c["label"] is None and c["method"] is None
    assert c["change_pts"] == 7.2                                                       # Nov 37 of 240 = 15.4 %
    assert vals(c["parts"]) == {"absent_or_leave_days": 9, "present_not_market_days": 10, "market_days_lost": 19}
    d = vals(c["detail"], "name")
    assert d["Not working, Dec"] == 0.2262 and d["Not working, Nov"] == 0.1542
    assert d["Not working, CL002, Dec"] == 0.3095 and d["Not working, CL001, Dec"] == 0.1429
    assert d["Present, not in market: TS004"] == 7 and d["Absent: DS006"] == 3
    assert c["assumptions"] == ["MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE", "TARGET_NOT_WORKING_PCT",
                                "CLUSTER_NOT_WORKING_MAX", "NOT_WORKING_TREND_PTS"]
    assert "TS004" in c["now_what"] and "DS006" in c["now_what"] and "AS004" in c["now_what"] and "TS003" in c["now_what"]


def test_card_1_the_nov_share_is_recomputed_from_the_csv_rows(test_db):
    rows = ex.person_day_rows("GT001", "2026-11-01", "2026-11-30")
    sig = signal_rules.load_settings()
    c = ex.day_counts(rows, sig)
    assert (c["all_days"], c["absent_total"] + c["pnm_total"]) == (240, 37)


def test_percentages_in_the_texts_come_from_the_unrounded_ratio(gt_cards):
    """0.3095 (4 places) would print 30.9%: the text must print 31.0% (30.95 of the unrounded 13 of 42)."""
    c1 = gt_cards["not_working_share"]
    assert "CL002 is at 31.0% and CL001 at 14.3%" in c1["why"]
    assert vals(c1["detail"], "name")["Not working, CL002, Dec"] == 0.3095
    assert "22.6%" in c1["why"] and "15.4%" in c1["why"]
    assert "(79.2%): DSR 81.8%, TSE 69.6%" in gt_cards["mjp_adherence"]["why"]
    assert "(96.4%)" in gt_cards["month_end_forecast"]["why"] and "(92.2%)" in gt_cards["month_end_forecast"]["why"]


def test_card_2_field_cost(gt_cards):
    c = gt_cards["field_cost"]
    assert (c["headline_value"], c["kind"], c["label"]) == (25_000, "ESTIMATE", "ESTIMATE") and "DEMO" in c["method"]
    assert vals(c["parts"]) == {"present_not_market_days": 10, "field_cost_forecast": 78_571}
    assert [p["kind"] for p in c["parts"]] == ["FACT", "ESTIMATE"]
    d = vals(c["detail"], "name")
    assert d["of which TS004"] == 7 and d["TS004 working days without a market day"] == 13
    lines = [r for r in c["detail"] if "Office / review work" in r["name"]]
    assert len(lines) == 1 and lines[0]["value"] == 146 and "since 17 Nov, to 9 Dec" in lines[0]["name"]
    assert "'Office / review work' on 146 lines since 17 Nov, to 9 Dec." in c["why"]
    assert d["Field cost so far"] == 25_000 and d["Cost per person-day (DEMO value)"] == 2500
    assert {r["name"]: r["kind"] for r in c["detail"]}["Field cost so far"] == "ESTIMATE"


def test_card_2_office_lines_are_146_to_9_dec_and_156_with_the_open_day(test_db):
    """The audit's 156 includes the open day (10 Dec); the card stops at the last completed working day."""
    sql = ("SELECT COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = 'TS004' AND miss_reason = 'Office / review work' "
           "AND plan_date BETWEEN DATE '2026-11-17' AND DATE '{}'")
    assert db.query(sql.format("2026-12-09"))["n"][0] == 146 and db.query(sql.format("2026-12-10"))["n"][0] == 156
    assert ex.office_lines("TS004", "2026-11-17", "2026-12-09") == 146 and ex.office_lines("TS004", "2026-11-17", "2026-12-10") == 156


def test_card_2_leaves_the_office_row_out_when_there_are_no_lines_since_the_anchor(fresh_db):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('OFFICE_WORK_SINCE', '2026-12-11')")
    c = next(x for x in ex.cards("GT001", AS_OF) if x["id"] == "field_cost")
    assert not any("Office / review work" in r["name"] for r in c["detail"]) and "Office" not in c["why"]
    assert "13 working days." in c["why"] and 4 <= len(c["detail"]) <= 8


def test_card_3_no_tse_outlets(gt_cards):
    c = gt_cards["no_tse_outlets"]
    assert (c["headline_value"], c["kind"], c["label"], c["method"]) == (250, "FACT", None, None)
    assert vals(c["parts"]) == {"monthly_potential": 2_742_740, "a_class_outlets": 40, "outlets_reached": 16,
                                "secondary_sales_at_risk": 164_564}
    assert [p["kind"] for p in c["parts"]] == ["FACT", "FACT", "FACT", "ESTIMATE"]
    assert by(c["parts"], "a_class_outlets")["caption"] == "A-class potential 1,066,401 a month"
    d = vals(c["detail"], "name")
    assert d["Invoiced in the patch, 1-9 Dec"] == 1_087_732 and d["Outlets billed in the patch, 1-9 Dec"] == 163
    assert d["TS004 market days, 1-9 Dec"] == "0 of 7" and d["Outlets reached by a TSE visit, 1-10 Dec"] == 16


def test_card_4_mjp_adherence(gt_cards):
    c = gt_cards["mjp_adherence"]
    assert (c["headline_value"], c["kind"]) == (0.7923, "FACT")
    assert vals(c["parts"]) == {"dsr_adherence": 0.818, "tse_adherence": 0.6964, "tse_visits_in_plan": 234,
                                "tse_visits_not_in_plan": 30, "tse_genuine_visits": 264, "outlet_visits_not_made": 331}
    assert [(r["name"], r["value"]) for r in c["detail"]] == [
        ("DSR adherence", 0.818), ("TSE adherence", 0.6964), ("TSE visits in plan", 234), ("TSE visits not in plan", 30),
        ("Genuine TSE visits, 1-9 Dec", 264), ("Visits not made", 331), ("Visits not made: DSR", 229),
        ("Visits not made: TSE", 102)]                                                    # the sheet's rows, no person rows
    assert "TS004" not in " ".join(r["name"] for r in c["detail"])
    assert "1,263 of 1,594" in c["why"] and "TS004 made 15 of 84 (17.9%)" in c["why"]
    assert "Fix TS004's plan: 146 plan lines since 17 Nov, to 9 Dec, are office work." in c["now_what"]
    assert "83.3%, 84.5% and 92.9%" in c["why"] and "234 were in plan and 30 were not in plan" in c["why"]


def test_card_5_month_end_forecast(gt_cards):
    c = gt_cards["month_end_forecast"]
    assert (c["kind"], c["label"]) == ("ESTIMATE", "ESTIMATE") and abs(c["headline_value"] - 11_611_464) <= 5
    p = vals(c["parts"])
    assert [x["key"] for x in c["parts"]] == ["baseline_with_open_day", "target", "attainment", "intervention"]
    assert abs(p["baseline_with_open_day"] - 11_108_051) <= 5 and p["target"] == 12_048_600
    assert p["attainment"] == 0.9637 and abs(p["intervention"] - 12_155_330) <= 5
    assert [x["kind"] for x in c["parts"]] == ["ESTIMATE", "FACT", "ESTIMATE", "ESTIMATE"]
    d = vals(c["detail"], "name")
    assert abs(d["Gap to target"] - 437_136) <= 5 and d["Completed working days"] == 7
    assert "7 completed working days x 22 working days in Dec" in c["method"]


def test_card_5_baseline_with_the_open_day_uses_8_days(test_db):
    from engine import executive
    sales = executive.dsr_sales_rows("GT001", "2026-12-01", "2026-12-10")
    assert abs(sum(r["invoiced"] for r in sales) / 8 * 22 - 11_108_051) <= 5


def test_card_5_intervention_follows_the_recovery_setting_in_the_table(fresh_db):
    set_config(INTERVENTION_RECOVERY_PCT="1")
    c = next(x for x in ex.cards("GT001", AS_OF) if x["id"] == "month_end_forecast")
    assert abs(vals(c["parts"])["intervention"] - (c["headline_value"] + 1_087_732)) <= 5


def test_facts_and_estimates_are_labelled_on_every_card(gt_cards):
    for c in gt_cards.values():
        assert (c["label"] == "ESTIMATE") == (c["kind"] == "ESTIMATE") and (c["method"] is not None) == (c["kind"] == "ESTIMATE")
        for fig in c["parts"]:
            assert (fig["label"] == "ESTIMATE") == (fig["kind"] == "ESTIMATE")
            assert (fig["method"] is not None) == (fig["kind"] == "ESTIMATE")
        assert all(d["kind"] in ("FACT", "ESTIMATE") for d in c["detail"])


# ---------------------------------------------------------------- scope
def test_a_ch_sees_only_their_cluster_on_every_card(test_db):
    c1 = {c["id"]: c for c in ex.cards("CH001", AS_OF)}
    c2 = {c["id"]: c for c in ex.cards("CH002", AS_OF)}
    assert c1["no_tse_outlets"]["headline_value"] == 0 and c2["no_tse_outlets"]["headline_value"] == 250
    for cid, other in (("CH001", "CL002"), ("CH002", "CL001")):
        for c in ex.cards(cid, AS_OF):
            text = " ".join([c["why"], c["so_what"], c["now_what"]] + [d["name"] for d in c["detail"]])
            assert other not in text
    names = [d["name"] for d in c1["not_working_share"]["detail"]]
    assert "Not working, CL001, Dec" in names and not any("CL002" in x for x in names)
    for cid in ("not_working_share", "mjp_adherence"):
        assert c1[cid]["headline_value"] != c2[cid]["headline_value"]
    assert abs(c1["month_end_forecast"]["parts"][1]["value"] + c2["month_end_forecast"]["parts"][1]["value"] - 12_048_600) <= 1
    gt_target = next(p for p in ex.cards("GT001", AS_OF)[4]["parts"] if p["key"] == "target")["value"]
    assert gt_target == 12_048_600
    assert c1["month_end_forecast"]["parts"][1]["value"] == 6_747_700 and c2["month_end_forecast"]["parts"][1]["value"] == 5_300_900


def test_card_errors_match_block_a(test_db):
    with pytest.raises(NotFound):
        ex.cards("XX999", AS_OF)
    for code in ("RS004", "AS004", "TS004", "DS008"):
        with pytest.raises(NotAllowed):
            ex.cards(code, AS_OF)


def test_cards_are_pure_same_call_same_list(test_db):
    assert ex.cards("GT001", AS_OF) == ex.cards("GT001", AS_OF)


# ---------------------------------------------------------------- wording rules
def text_of(c):
    return " ".join([c["why"], c["so_what"], c["now_what"]])


def test_card_3_says_risk_not_a_loss_and_states_the_patch_invoiced_figure(gt_cards):
    t = gt_cards["no_tse_outlets"]["so_what"]
    assert "a risk, not a loss" in t and "1,087,732" in t and "no loss has been measured" in t
    assert "lost" not in t.lower() and "ESTIMATE 164,564" in t


def test_card_4_uses_no_good_or_bad_wording_and_no_all_time_count(gt_cards):
    t = text_of(gt_cards["mjp_adherence"]).lower()
    for word in ("good", "bad", "poor", "worse", "better", "excellent", "wrong", "problem", "concern", "fault", "weak", "strong"):
        assert not re.search(rf"\b{word}\b", t), word
    assert "all time" not in t and "264 all" not in t and "30 were not in plan" in t
    assert all("all time" not in d["name"].lower() for d in gt_cards["mjp_adherence"]["detail"])


def test_card_5_says_could_reach_about_and_never_will(gt_cards):
    c = gt_cards["month_end_forecast"]
    t = text_of(c)
    assert "could reach about" in c["now_what"] and not re.search(r"\bwill\b", t.lower())
    assert "would reach about" in c["why"]


def test_cards_1_and_5_never_refer_to_each_other(gt_cards):
    t1, t5 = text_of(gt_cards["not_working_share"]).lower(), text_of(gt_cards["month_end_forecast"]).lower()
    for word in ("forecast", "billing", "invoiced", "run rate", "month-end", "target of", "baseline"):
        assert word not in t1, word
    for word in ("not working", "absent", "leave", "present", "attendance", "market day", "card 1", "because", "caused", "due to"):
        assert word not in t5, word


@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002"])
def test_every_demo_rupee_figure_in_the_text_carries_the_word_estimate(test_db, viewer):
    for c in ex.cards(viewer, AS_OF):
        text = text_of(c)
        est_values = [c["headline_value"]] + [p["value"] for p in c["parts"] if p["kind"] == "ESTIMATE" and p["unit"] == "INR"]
        for v in est_values:
            if c["kind"] == "FACT" and v is c["headline_value"] or not v or v < 1000:
                continue
            for m in re.finditer(rf"(?<![\d,]){re.escape(f'{v:,.0f}')}(?![\d,])", text):
                assert text[:m.start()].endswith("ESTIMATE "), (c["id"], v)


# ---------------------------------------------------------------- number guard on the template text
@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002"])
def test_template_text_passes_the_number_guard(test_db, viewer):
    from ai.guard import unknown_pairs
    people = ex.scope_people(viewer)
    codes = [p["persona_code"] for p in people] + sorted({p["cluster_code"] for p in people})     # people and clusters
    facts = ex.card_facts(viewer, AS_OF)
    for c in ex.cards(viewer, AS_OF):
        problems = unknown_pairs([c["why"], c["so_what"], c["now_what"]], ex.guard_input(facts[c["id"]], codes))
        assert problems == [], (viewer, c["id"], problems)


def test_the_guard_does_reject_a_number_that_is_not_in_the_facts(test_db):
    from ai.guard import unknown_pairs
    facts = ex.card_facts("GT001", AS_OF)["field_cost"]
    bad = unknown_pairs(["10 person-days were paid but not in the market, 8 of them TS004's."],
                        ex.guard_input(facts, ["TS004"]))
    assert bad and "8" in bad[0]


# ---------------------------------------------------------------- due date (fallback setting)
def test_due_date_is_two_working_days_after_as_of(test_db):
    assert ex.due_date("2026-12-10") == "2026-12-14"                       # Thursday -> Friday 11, Monday 14
    assert ex.due_date("2026-12-11") == "2026-12-15"
    assert ex.due_date("2026-12-31") == "2026-12-31"                       # the calendar ends: the last day it has


def test_a_table_value_changes_the_due_days(fresh_db):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('TOP_ACTIONS_DUE_DAYS', '1')")
    assert ex.due_date("2026-12-10") == "2026-12-11"


# ---------------------------------------------------------------- the committed real sample for the CH screen
def test_the_ch002_sample_is_the_real_output_and_names_no_table_or_view(test_db):
    import json
    from pathlib import Path
    raw = (Path(__file__).resolve().parent.parent / "docs" / "samples" / "cards_CH002.json").read_text(encoding="utf-8")
    assert json.loads(raw) == json.loads(json.dumps(ex.cards("CH002", AS_OF)))          # regenerate the file if the figures change
    assert not re.search(r"(?i)\b(CORE|APP)\.|\bV_[A-Z_]+|HIERARCHY_MASTER|VISIT_LOG|JOURNEY_PLAN|ATTENDANCE_LOG|INVOICE_LINE|"
                         r"OUTLET_MASTER|CONFIG_THRESHOLD|\bSELECT\b", raw)


# ---------------------------------------------------------------- card status (green / amber / red / None), same rule as the text
def card_of(viewer, cid, as_of=AS_OF):
    return next(c for c in ex.cards(viewer, as_of) if c["id"] == cid)


def set_config(**values):
    for name, value in values.items():
        db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?", [name])        # the CSV already holds these rows
        db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES (?, ?)", [name, str(value)])


def statuses(viewer, as_of=AS_OF):
    return [c["status"] for c in ex.cards(viewer, as_of)]


def test_status_is_the_last_key_and_only_green_amber_red_or_none(test_db):
    for viewer in ("GT001", "CH001", "CH002"):
        for c in ex.cards(viewer, AS_OF):
            assert list(c)[-1] == "status" and c["status"] in ("green", "amber", "red", None)


def test_status_of_the_five_cards_for_gt001_and_ch002(test_db):
    assert statuses("GT001") == ["red", None, "amber", "amber", "amber"]
    assert statuses("CH002") == ["red", None, "amber", "amber", "green"]


def test_status_for_ch001_follows_its_own_scope(test_db):
    c = card_of("CH001", "not_working_share")
    assert c["status"] == "green" and "within the 15% target" in c["so_what"] and "cluster limit" not in c["so_what"]
    assert card_of("CH001", "no_tse_outlets")["status"] == "green"            # 0 outlets: the text says no action is needed


def test_card_2_status_is_always_none(test_db):
    assert all(card_of(v, "field_cost")["status"] is None for v in ("GT001", "CH001", "CH002"))


def test_card_1_status_and_text_change_together_when_the_target_moves(fresh_db):
    before = card_of("GT001", "not_working_share")
    assert before["status"] == "red" and "above the 15% target" in before["so_what"]
    set_config(TARGET_NOT_WORKING_PCT=0.30)
    after = card_of("GT001", "not_working_share")
    assert after["status"] == "amber" and "within the 30% target" in after["so_what"]       # CL002 and the rise still breach
    assert "CL002 is above the 20% cluster limit" in after["so_what"] and "5-point limit" in after["so_what"]


def test_card_1_goes_green_when_no_clause_is_breached(fresh_db):
    set_config(TARGET_NOT_WORKING_PCT=0.30, CLUSTER_NOT_WORKING_MAX=0.40, NOT_WORKING_TREND_PTS=20)
    c = card_of("GT001", "not_working_share")
    assert c["status"] == "green" and "within the 30% target." in c["so_what"] and "limit" not in c["so_what"]


def test_card_1_trend_alone_gives_amber_and_the_text_names_the_trend(fresh_db):
    set_config(TARGET_NOT_WORKING_PCT=0.30, CLUSTER_NOT_WORKING_MAX=0.40)
    c = card_of("GT001", "not_working_share")
    assert c["status"] == "amber" and "rise of 7.2 points is above the 5-point limit" in c["so_what"]


def test_card_1_cluster_alone_gives_amber_and_the_text_names_the_cluster(fresh_db):
    set_config(TARGET_NOT_WORKING_PCT=0.30, NOT_WORKING_TREND_PTS=20)
    c = card_of("GT001", "not_working_share")
    assert c["status"] == "amber" and "CL002 is above the 20% cluster limit" in c["so_what"] and "-point limit" not in c["so_what"]


def test_card_1_without_a_previous_month_skips_the_trend_as_the_text_does(test_db):
    c = card_of("GT001", "not_working_share", "2026-09-10")          # data starts on 1 Sep: no August to compare with
    assert c["change_pts"] is None and "point" not in c["so_what"]
    assert c["status"] in ("red", "amber", "green")
    assert (c["status"] == "red") == ("above the 15% target" in c["so_what"])


def test_card_1_compares_the_unrounded_share_not_the_headline(fresh_db):
    share = card_of("GT001", "not_working_share")["headline_value"]            # 0.2262 (4 places) of 19 / 84
    set_config(TARGET_NOT_WORKING_PCT=share)                                    # 19/84 = 0.22619...: unrounded is below 0.2262
    c = card_of("GT001", "not_working_share")
    assert 19 / 84 < share and "within the 22.62% target" in c["so_what"] and c["status"] == "amber"


def test_card_3_status_and_text_agree(test_db, fresh_db):
    c = card_of("CH002", "no_tse_outlets")
    assert c["status"] == "amber" and "Sales at risk" in c["so_what"]
    zero = card_of("CH001", "no_tse_outlets")
    assert zero["status"] == "green" and zero["so_what"] == "No sales are at risk from missing TSE cover."


def test_card_4_status_follows_the_per_role_comparison_not_the_headline(fresh_db):
    c = card_of("GT001", "mjp_adherence")
    assert c["headline_value"] == 0.7923 and c["status"] == "amber"            # headline above 70%, TSE 69.6% under it
    assert "TSE adherence is 69.6%" in c["so_what"] and "DSR adherence" not in c["so_what"]
    set_config(ADHERENCE_MIN=0.5)
    c = card_of("GT001", "mjp_adherence")
    assert c["status"] == "green" and "at or above the 50% minimum" in c["so_what"]


def test_card_4_is_red_when_both_roles_are_under_the_minimum(fresh_db):
    set_config(ADHERENCE_MIN=0.9)
    c = card_of("GT001", "mjp_adherence")
    assert c["status"] == "red" and "DSR adherence is 81.8%" in c["so_what"] and "TSE adherence is 69.6%" in c["so_what"]


def test_card_5_status_and_text_agree(fresh_db):
    c = card_of("GT001", "month_end_forecast")
    assert c["status"] == "amber" and "The gap to target is about" in c["so_what"]
    ch = card_of("CH002", "month_end_forecast")
    assert ch["status"] == "green" and "above the target by about" in ch["so_what"]


def test_no_completed_day_gives_status_none_on_every_card(test_db):
    assert statuses("GT001", NO_DAY) == [None] * 5


# ---------------------------------------------------------------- wording by count, gap label by sign, no "this week"
def test_adherence_says_the_other_tse_for_one_and_the_other_tses_for_several(test_db):
    one = card_of("CH002", "mjp_adherence")["why"]
    assert "the other TSE 92.9%" in one and "other TSEs" not in one                       # CL002 has one other TSE
    many = card_of("GT001", "mjp_adherence")["why"]
    assert "the other TSEs 83.3%, 84.5% and 92.9%" in many


def test_adherence_has_no_other_tse_clause_when_the_lowest_person_is_not_a_tse(test_db):
    ch1 = card_of("CH001", "mjp_adherence", "2026-12-14")["why"]                            # worst is a DSR: no "other TSE" clause
    assert "other TSE" not in ch1
    assert "other TSE" not in card_of("CH001", "mjp_adherence")["why"]


def test_card_5_above_target_labels_the_row_above_target_with_a_positive_value(test_db):
    c = card_of("CH002", "month_end_forecast", "2026-12-10")
    assert c["status"] == "green" and "above the target by about ESTIMATE 291,265" in c["so_what"]
    d = {r["name"]: r["value"] for r in c["detail"]}
    assert d["Above target by"] == 291_265 and "Gap to target" not in d


def test_card_5_above_target_without_lost_days_says_no_step_is_needed(fresh_db):
    db.execute("UPDATE CORE.TARGETS SET target_value = target_value / 2 WHERE role = 'DSR' AND target_month = DATE '2026-12-01'")
    c = card_of("CH001", "month_end_forecast")
    assert c["status"] == "green" and "No TSE patch lost days" in c["now_what"] and c["now_what"].endswith("No step is needed for this card.")
    assert "next step" not in c["now_what"]


def test_card_5_gap_row_keeps_its_name_below_target(test_db):
    d = {r["name"]: r["value"] for r in card_of("GT001", "month_end_forecast")["detail"]}
    assert abs(d["Gap to target"] - 437_136) <= 5 and "Above target by" not in d


def test_card_5_without_lost_days_names_the_next_step_below_target_and_none_above(test_db):
    below = card_of("CH001", "month_end_forecast")["now_what"]
    assert "No patch lost days" not in below and "The next step is to close the gap to target of about ESTIMATE 728,401" in below
    assert "Top 5" not in below and not re.search(r"\b(AS|RS|TS)\d{3}\b", below)           # no owner named


def test_card_5_text_with_lost_days_is_unchanged(test_db):
    assert "If 50% of the billing of the 7 days lost in TS004's patch is recovered" in card_of("CH002", "month_end_forecast")["now_what"]


def test_card_1_follow_up_has_no_this_week(test_db):
    for viewer in ("GT001", "CH001", "CH002"):
        assert "this week" not in card_of(viewer, "not_working_share")["now_what"]
    assert card_of("GT001", "not_working_share")["now_what"].endswith("to follow up.")


# ---------------------------------------------------------------- card 3 with no TSE-less patch: no parts, one detail row
def test_card_3_without_a_patch_has_no_parts_and_one_detail_row(test_db):
    c = card_of("CH001", "no_tse_outlets")
    assert c["headline_value"] == 0 and c["parts"] == [] and c["status"] == "green"
    assert c["detail"] == [{"name": "Outlets with no TSE in market", "value": 0, "unit": "outlets", "kind": "FACT"}]
    assert not any(d["kind"] == "ESTIMATE" for d in c["detail"]) and "ESTIMATE" not in text_of(c)
    assert c["so_what"] == "No sales are at risk from missing TSE cover." and c["now_what"] == "No action is needed for this card."


def test_card_3_with_a_patch_keeps_its_four_parts_and_eight_rows(test_db):
    c = card_of("GT001", "no_tse_outlets")
    assert [p["key"] for p in c["parts"]] == ["monthly_potential", "a_class_outlets", "outlets_reached", "secondary_sales_at_risk"]
    assert len(c["detail"]) == 8 and c["detail"][0]["name"] == "Outlets with no TSE in market" and c["detail"][0]["value"] == 250
