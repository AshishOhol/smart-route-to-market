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
