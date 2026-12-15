"""ai/functions.py: sales_performance (CONTRACT 3.14 A) on the private CSV-built database. No model, no Ollama."""
import pytest

from ai import functions
from engine._util import fetch
from engine import clock, kpi
from engine.errors import BadInput, NotAllowed, NotFound

KEYS = {"function", "title", "window", "facts", "rows", "unavailable"}
FACT_KEYS = {"invoiced_value", "ordered_value", "target_value", "achievement_pct", "bills", "billed_outlets"}
ROW_KEYS = {"persona_code", "persona_name", "role", "invoiced_value", "ordered_value", "target_value", "achievement_pct", "bills"}
MONEY = ("invoiced_value", "ordered_value", "target_value")


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def own_row(code):
    """The person's own kpi.sales_by_person row (their team's totals for a manager)."""
    return next(r for r in kpi.sales_by_person(code, "all") if r["persona_code"] == code)


def codes(result):
    return {r["persona_code"] for r in result["rows"]}


@pytest.mark.parametrize("code", ["DS006", "TS004", "AS004", "GT001", "CH002"])
def test_figures_equal_kpi_sales_by_person(code):
    result = functions.sales_performance(code)
    assert set(result) == KEYS and result["function"] == "sales_performance"
    src = own_row(code)
    f = result["facts"]
    assert set(f) == FACT_KEYS
    assert f["invoiced_value"] == round(src["invoiced_value"]) and f["ordered_value"] == round(src["ordered_value"])
    assert f["target_value"] == round(src["target_value"]) and f["bills"] == src["bills"]
    assert f["billed_outlets"] == src["billed_outlets"]
    assert f["achievement_pct"] == pytest.approx(src["achievement_pct"], abs=1e-4)
    by_code = {r["persona_code"]: r for r in kpi.sales_by_person(code, "all")}
    for r in result["rows"]:
        assert set(r) == ROW_KEYS
        assert r["invoiced_value"] == round(by_code[r["persona_code"]]["invoiced_value"])
        assert r["bills"] == by_code[r["persona_code"]]["bills"]
    assert result["window"] and "Dec" in result["window"] and "day open" in result["window"]
    assert any("this month only" in u for u in result["unavailable"])


def test_rows_are_the_people_directly_below():
    assert codes(functions.sales_performance("GT001")) == {"CH001", "CH002"}
    assert all(c.startswith("DS") for c in codes(functions.sales_performance("TS004")))
    assert all(c.startswith("TS") for c in codes(functions.sales_performance("AS004")))
    assert all(r["role"] == "RSM" for r in functions.sales_performance("CH002")["rows"])


def test_a_ch_never_sees_the_other_cluster():
    mine = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002'")}
    other = fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE persona_code NOT IN "
                     "(SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002') AND role IN ('DSR','TSE','CH')")
    assert other
    assert codes(functions.sales_performance("CH002")) <= mine
    for o in other:
        with pytest.raises(NotAllowed):
            functions.sales_performance("CH002", o["persona_code"])


def test_a_dsr_sees_only_themselves():
    result = functions.sales_performance("DS006")
    assert codes(result) == {"DS006"}
    with pytest.raises(NotAllowed):
        functions.sales_performance("DS006", "DS005")
    with pytest.raises(NotAllowed):
        functions.sales_performance("DS006", "TS004")


def test_entity_inside_scope_is_allowed():
    result = functions.sales_performance("GT001", "TS004")
    assert result["facts"]["invoiced_value"] == round(own_row("TS004")["invoiced_value"])
    assert codes(result) and all(c.startswith("DS") for c in codes(result))


def test_not_found():
    with pytest.raises(NotFound):
        functions.sales_performance("GT001", "XX999")
    with pytest.raises(NotFound):
        functions.sales_performance("XX999")


@pytest.mark.parametrize("bad", ["2026-11-30", "2026-12-11", "10/12/2026", "tomorrow"])
def test_bad_input_for_a_non_demo_as_of(bad):
    with pytest.raises(BadInput):
        functions.sales_performance("GT001", as_of=bad)


def test_demo_date_as_of_is_accepted():
    assert functions.sales_performance("GT001", as_of=clock.today()) == functions.sales_performance("GT001")


@pytest.mark.parametrize("code", ["DS006", "TS004", "AS004", "GT001", "CH002"])
def test_numbers_are_fractions_or_whole_rupees(code):
    result = functions.sales_performance(code)
    for part in [result["facts"]] + result["rows"]:
        for k in MONEY + ("bills", "billed_outlets"):
            if k in part and part[k] is not None:
                assert isinstance(part[k], int) and not isinstance(part[k], bool), (k, part[k])
        share = part["achievement_pct"]
        assert share is None or (isinstance(share, float) and 0 <= share < 10), share   # a fraction, never 57.1


# ---------------------------------------------------------------- cluster_performance
CP_FACTS = {"reports", "invoiced_value", "target_value", "achievement_pct", "score_pct"}
CP_ROWS = {"persona_code", "persona_name", "role", "invoiced_value", "target_value", "achievement_pct", "score_pct"}


@pytest.mark.parametrize("code,below", [("GT001", {"CH001", "CH002"}), ("CH002", {"RS003", "RS004"}), ("RS001", None), ("TS004", {"DS007", "DS008"})])
def test_cluster_figures_equal_kpi(code, below):
    result = functions.cluster_performance(code)
    assert set(result) == KEYS and result["function"] == "cluster_performance"
    assert set(result["facts"]) == CP_FACTS
    cards = {r["persona_code"]: r for r in kpi.kpi_by_report(code)}
    sales = {r["persona_code"]: r for r in kpi.sales_by_person(code, "reports")}
    assert codes(result) == set(cards) and result["facts"]["reports"] == len(cards)
    if below:
        assert codes(result) == below
    src = own_row(code)
    assert result["facts"]["invoiced_value"] == round(src["invoiced_value"])
    assert result["facts"]["target_value"] == round(src["target_value"])
    assert result["facts"]["score_pct"] == pytest.approx(kpi.kpi_summary(code)["score_pct"], abs=1e-4)
    for r in result["rows"]:
        assert set(r) == CP_ROWS
        assert r["score_pct"] == pytest.approx(cards[r["persona_code"]]["score_pct"], abs=1e-4)
        assert r["invoiced_value"] == round(sales[r["persona_code"]]["invoiced_value"])
        assert r["achievement_pct"] == pytest.approx(sales[r["persona_code"]]["achievement_pct"], abs=1e-4)
    assert result["unavailable"] == [] and "day open" in result["window"] and "score to" in result["window"]


def test_cluster_nobody_below_for_a_dsr():
    result = functions.cluster_performance("DS006")
    assert result["rows"] == [] and result["facts"]["reports"] == 0
    assert result["unavailable"] == ["You have no one under you to compare."]
    assert result["facts"]["invoiced_value"] == round(own_row("DS006")["invoiced_value"])


def test_cluster_ch_never_sees_the_other_cluster():
    assert codes(functions.cluster_performance("CH002")) == {"RS003", "RS004"}
    with pytest.raises(NotAllowed):
        functions.cluster_performance("CH002", "CH001")
    with pytest.raises(NotAllowed):
        functions.cluster_performance("CH002", "RS001")


def test_cluster_entity_below_the_viewer():
    result = functions.cluster_performance("GT001", "CH002")
    assert codes(result) == {"RS003", "RS004"} and result["facts"]["invoiced_value"] == round(own_row("CH002")["invoiced_value"])


def test_cluster_errors():
    with pytest.raises(NotFound):
        functions.cluster_performance("GT001", "XX999")
    with pytest.raises(NotAllowed):
        functions.cluster_performance("DS006", "DS005")
    with pytest.raises(BadInput):
        functions.cluster_performance("GT001", as_of="2026-12-11")
    assert functions.cluster_performance("GT001", as_of=clock.today()) == functions.cluster_performance("GT001")


# ---------------------------------------------------------------- attendance_summary
AT_FACTS = {"absent_days", "leave_days", "late_days", "dsrs_absent_today", "dsrs_on_leave_today", "dsrs_working_today"}
AT_ROWS = {"persona_code", "persona_name", "role", "absent_days", "leave_days", "late_days"}


@pytest.mark.parametrize("code", ["DS006", "TS004", "AS004", "GT001", "CH002"])
def test_attendance_figures_equal_kpi(code):
    result = functions.attendance_summary(code)
    assert set(result) == KEYS and result["function"] == "attendance_summary" and set(result["facts"]) == AT_FACTS
    src = kpi.attendance_counts(code)
    assert codes(result) == {r["persona_code"] for r in src}
    assert all(set(r) == AT_ROWS for r in result["rows"])
    for k in ("absent_days", "leave_days", "late_days"):
        assert result["facts"][k] == sum(r[k] for r in src) == sum(r[k] for r in result["rows"])
    today = kpi.today_progress(code)
    assert (result["facts"]["dsrs_absent_today"], result["facts"]["dsrs_on_leave_today"], result["facts"]["dsrs_working_today"]) == \
        (today["dsrs_absent"], today["dsrs_on_leave"], today["dsrs_working"])
    assert all(isinstance(v, int) for v in result["facts"].values())
    assert "day open" in result["window"]
    assert len(result["unavailable"]) == 1 and "no future leave data" in result["unavailable"][0]


def test_attendance_ds006_has_three_absent_days():
    result = functions.attendance_summary("DS006")
    assert codes(result) == {"DS006"} and result["facts"]["absent_days"] == 3
    assert result["facts"]["dsrs_working_today"] == 1


def test_attendance_dsr_sees_only_themselves():
    with pytest.raises(NotAllowed):
        functions.attendance_summary("DS006", "DS005")
    with pytest.raises(NotAllowed):
        functions.attendance_summary("DS006", "TS003")


def test_attendance_ch_never_sees_the_other_cluster():
    mine = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002'")}
    assert codes(functions.attendance_summary("CH002")) <= mine
    with pytest.raises(NotAllowed):
        functions.attendance_summary("CH002", "CH001")
    with pytest.raises(NotAllowed):
        functions.attendance_summary("CH002", "DS001")


def test_attendance_entity_below_the_viewer():
    result = functions.attendance_summary("GT001", "TS004")
    assert codes(result) == {r["persona_code"] for r in kpi.attendance_counts("TS004")}
    assert result["facts"]["absent_days"] == sum(r["absent_days"] for r in kpi.attendance_counts("TS004"))


def test_attendance_errors():
    with pytest.raises(NotFound):
        functions.attendance_summary("GT001", "XX999")
    with pytest.raises(NotFound):
        functions.attendance_summary("XX999")
    with pytest.raises(BadInput):
        functions.attendance_summary("GT001", as_of="2026-12-11")
    assert functions.attendance_summary("GT001", as_of=clock.today()) == functions.attendance_summary("GT001")


# ---------------------------------------------------------------- outlet_coverage
OC_FACTS = {"outlets_owned", "outlets_reached", "outlets_not_reached", "coverage"}
OC_ROWS = {"persona_code", "persona_name", "outlets_owned", "outlets_reached", "coverage"}


def engine_figures(viewer, tse=None):
    """(owned, reached) from executive.outlet_rows and outlets_reached, for the viewer's scope or one TSE."""
    from engine import executive as ex
    per = ex.period_for()
    outs = [o for o in ex.outlet_rows(viewer) if tse is None or o["tse_code"] == tse]
    return len(outs), ex.outlets_reached(viewer, outs, per["start"], per["as_of"].isoformat())


@pytest.mark.parametrize("code,expect_rows", [("GT001", {"TS001", "TS002", "TS003", "TS004"}), ("CH002", None), ("TS004", {"TS004"})])
def test_outlet_figures_equal_executive(code, expect_rows):
    result = functions.outlet_coverage(code)
    assert set(result) == KEYS and result["function"] == "outlet_coverage" and set(result["facts"]) == OC_FACTS
    owned, reached = engine_figures(code)
    f = result["facts"]
    assert (f["outlets_owned"], f["outlets_reached"]) == (owned, reached) and f["outlets_not_reached"] == owned - reached
    assert f["coverage"] == round(reached / owned, 4)
    if expect_rows:
        assert codes(result) == expect_rows
    assert sum(r["outlets_owned"] for r in result["rows"]) == owned and sum(r["outlets_reached"] for r in result["rows"]) == reached
    for r in result["rows"]:
        assert set(r) == OC_ROWS and r["persona_name"]
        o, g = engine_figures(code, r["persona_code"])
        assert (r["outlets_owned"], r["outlets_reached"]) == (o, g) and r["coverage"] == round(g / o, 4)
    assert "day open" in result["window"] and "genuine" in result["window"]
    assert result["unavailable"] == ["I can show coverage per TSE, not per beat."]


def test_outlet_ts004_owns_250_and_gt001_is_the_sum_of_its_tses():
    assert functions.outlet_coverage("TS004")["facts"]["outlets_owned"] == 250
    gt = functions.outlet_coverage("GT001")
    assert gt["facts"]["outlets_owned"] == sum(functions.outlet_coverage("GT001", t)["facts"]["outlets_owned"] for t in ("TS001", "TS002", "TS003", "TS004"))
    assert gt["facts"]["outlets_owned"] == 1000


def test_outlet_ch_never_sees_the_other_cluster():
    mine = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002'")}
    assert codes(functions.outlet_coverage("CH002")) <= mine
    assert functions.outlet_coverage("CH002")["facts"]["outlets_owned"] < functions.outlet_coverage("GT001")["facts"]["outlets_owned"]
    with pytest.raises(NotAllowed):
        functions.outlet_coverage("CH002", "TS001")


def test_outlet_dsr_gets_the_empty_answer_and_nothing_outside():
    result = functions.outlet_coverage("DS006")
    assert result["rows"] == [] and result["facts"] == {"outlets_owned": 0, "outlets_reached": 0, "outlets_not_reached": 0, "coverage": None}
    assert result["unavailable"][0] == "There is no TSE with outlets in this team."
    with pytest.raises(NotAllowed):
        functions.outlet_coverage("DS006", "TS003")


def test_outlet_entity_below_the_viewer_and_errors():
    result = functions.outlet_coverage("GT001", "AS004")
    assert codes(result) == {"TS004"} and result["facts"]["outlets_owned"] == 250
    assert codes(functions.outlet_coverage("RS003")) <= {"TS003", "TS004"} and functions.outlet_coverage("AS004")["facts"]["outlets_owned"] == 250
    with pytest.raises(NotFound):
        functions.outlet_coverage("GT001", "XX999")
    with pytest.raises(BadInput):
        functions.outlet_coverage("GT001", as_of="2026-12-11")
    assert functions.outlet_coverage("GT001", as_of=clock.today()) == functions.outlet_coverage("GT001")


# ---------------------------------------------------------------- recommended_actions
RA_KEYS = ["rank", "action_id", "title", "owner_code", "owner_name", "due_date", "kpi", "status"]


@pytest.mark.parametrize("code", ["GT001", "CH002"])
def test_recommended_actions_equal_top_actions(code):
    from engine import actions
    result = functions.recommended_actions(code)
    assert set(result) == KEYS and result["function"] == "recommended_actions" and result["unavailable"] == []
    top = actions.top_actions(code)
    assert top and result["facts"] == {"count": len(top)}
    assert result["rows"] == [{k: a[k] for k in RA_KEYS} for a in top]
    assert all(list(r) == RA_KEYS for r in result["rows"])
    assert [r["rank"] for r in result["rows"]] == list(range(1, len(top) + 1))
    assert "day open" in result["window"]


def test_recommended_actions_owners_are_in_the_viewers_scope():
    mine = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002'")}
    assert {r["owner_code"] for r in functions.recommended_actions("CH002")["rows"]} <= mine


@pytest.mark.parametrize("code", ["RS003", "AS004", "TS004", "DS006"])
def test_recommended_actions_not_for_lower_roles(code, monkeypatch):
    from engine import actions
    monkeypatch.setattr(actions, "top_actions", lambda *a, **k: pytest.fail("top_actions must not be called"))
    result = functions.recommended_actions(code)
    assert result["rows"] == [] and result["facts"] == {"count": 0}
    assert result["unavailable"] == ["Recommended actions are shown to the Head of GT and Cluster Heads."]


def test_recommended_actions_errors():
    with pytest.raises(NotFound):
        functions.recommended_actions("XX999")
    with pytest.raises(NotFound):
        functions.recommended_actions("XX999", "XX999")
    with pytest.raises(BadInput):
        functions.recommended_actions("GT001", "CH002")
    with pytest.raises(BadInput):
        functions.recommended_actions("DS006", "DS005")
    with pytest.raises(BadInput):
        functions.recommended_actions("GT001", as_of="2026-12-11")
    assert functions.recommended_actions("GT001", "GT001", as_of=clock.today()) == functions.recommended_actions("GT001")


def test_recommended_actions_early_month_passes_an_empty_list_through(monkeypatch):
    from engine import actions
    monkeypatch.setattr(actions, "top_actions", lambda *a, **k: [])
    result = functions.recommended_actions("GT001")
    assert result["rows"] == [] and result["facts"] == {"count": 0} and result["unavailable"] == []


def test_recommended_actions_done_actions_do_not_appear():
    from engine import actions
    first = functions.recommended_actions("GT001")["rows"]
    actions.mark_action_done("GT001", first[0]["action_id"])
    after = functions.recommended_actions("GT001")
    assert first[0]["action_id"] not in {r["action_id"] for r in after["rows"]}
    assert after["rows"] == [{k: a[k] for k in RA_KEYS} for a in actions.top_actions("GT001")]
    assert after["facts"]["count"] == len(after["rows"])


# ---------------------------------------------------------------- billing_conversion
BC_FACTS = {"ordered_value", "invoiced_value", "conversion", "billed_outlets", "target_billed_outlets", "outside_app_share"}
BC_ROWS = {"persona_code", "persona_name", "role", "ordered_value", "invoiced_value", "conversion"}


def outside_share(scope_person):
    """Outside-app share of the invoice value in a person's scope, from executive.invoice_source_rows."""
    from engine import executive as ex
    per = ex.period_for()
    lines = ex.invoice_source_rows(scope_person, per["start"], per["as_of"].isoformat())
    total = sum(r["line_value"] for r in lines)
    return round(sum(r["line_value"] for r in lines if r["source"] == "Outside app") / total, 4) if total else None


@pytest.mark.parametrize("code", ["DS006", "TS004", "AS004", "GT001", "CH002"])
def test_billing_figures_equal_kpi_and_executive(code):
    result = functions.billing_conversion(code)
    assert set(result) == KEYS and result["function"] == "billing_conversion" and set(result["facts"]) == BC_FACTS
    src, f = own_row(code), result["facts"]
    assert f["ordered_value"] == round(src["ordered_value"]) and f["invoiced_value"] == round(src["invoiced_value"])
    assert f["billed_outlets"] == src["billed_outlets"] and f["target_billed_outlets"] is None
    assert f["conversion"] == round(src["invoiced_value"] / src["ordered_value"], 4)
    assert f["outside_app_share"] == outside_share(code)
    by_code = {r["persona_code"]: r for r in kpi.sales_by_person(code, "all")}
    assert result["rows"]
    for r in result["rows"]:
        s = by_code[r["persona_code"]]
        assert set(r) == BC_ROWS and r["ordered_value"] == round(s["ordered_value"]) and r["invoiced_value"] == round(s["invoiced_value"])
        assert r["conversion"] == round(s["invoiced_value"] / s["ordered_value"], 4)
    assert "day open" in result["window"] and "invoiced so far this month" in result["window"]
    assert "ESTIMATE" not in result["title"] + result["window"]
    assert result["unavailable"][0] == "I can show the totals, not how long ordered value has waited for an invoice."


def test_billing_conversion_is_invoiced_over_ordered_and_null_without_orders():
    f = functions.billing_conversion("GT001")["facts"]
    assert f["conversion"] == round(f["invoiced_value"] / f["ordered_value"], 4)
    assert functions._conversion(100, 0) is None and functions._conversion(100, None) is None


def test_billing_outside_share_is_a_fraction_of_the_entitys_own_team():
    gt, ts = functions.billing_conversion("GT001")["facts"], functions.billing_conversion("GT001", "TS004")["facts"]
    assert 0 <= gt["outside_app_share"] < 1 and ts["outside_app_share"] == outside_share("TS004")


def test_billing_scope_ch_and_dsr():
    mine = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH002'")}
    assert codes(functions.billing_conversion("CH002")) <= mine
    with pytest.raises(NotAllowed):
        functions.billing_conversion("CH002", "CH001")
    assert codes(functions.billing_conversion("DS006")) == {"DS006"}
    with pytest.raises(NotAllowed):
        functions.billing_conversion("DS006", "DS005")


def test_billing_errors():
    with pytest.raises(NotFound):
        functions.billing_conversion("GT001", "XX999")
    with pytest.raises(NotFound):
        functions.billing_conversion("XX999")
    with pytest.raises(BadInput):
        functions.billing_conversion("GT001", as_of="2026-12-11")
    assert functions.billing_conversion("GT001", as_of=clock.today()) == functions.billing_conversion("GT001")
