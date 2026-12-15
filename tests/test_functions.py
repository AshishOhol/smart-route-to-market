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
