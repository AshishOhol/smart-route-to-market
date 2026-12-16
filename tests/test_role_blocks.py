"""core/role_blocks.py and core/mock_kpis.py: the KPI strip of the RSM, ASM, TSE and DSR dashboards (CONTRACT 3.13,
docs/kpi_signatures.md). The screens read engine/role_kpis.py (USE_STAND_IN_KPI is False); the tests of the stand-in switch use
the `stand_in` fixture, which turns it on for one test."""
import json
import re
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, exec_blocks, mock_kpis, role_blocks
from engine import accounts, action_store, actions, clock, role_kpis, tasks
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "kpi_signatures.md").read_text(encoding="utf-8")
PERSONAS = {"rs003": "RSM", "as003": "ASM", "ts003": "TSE", "ds005": "DSR"}      # the demo logins of the four roles
MARKERS = {"DSR": ('dsr_kpis("DS008")', "DSR_DS008"), "TSE": ('tse_kpis("TS004")', "TSE_TS004"),
           "ASM": ('asm_kpis("AS004")', "ASM_AS004"), "CH": ('ch_kpi_strip("CH002")', "CH_CH002")}
NOT_COMPUTABLE = ("strike rate", "lines per bill", "at least once", "claim", "beat adherence")
SCRIPT = """
import streamlit as st
from core import role_blocks
role_blocks.draw(st.session_state["viewer"], st.session_state["role"])
"""


@pytest.fixture(autouse=True)
def fresh_cache():
    role_blocks.strip_data.clear()


@pytest.fixture
def stand_in(monkeypatch):
    """The stand-in switch on, for the tests of the stand-in data."""
    monkeypatch.setattr(role_blocks, "USE_STAND_IN_KPI", True)


def sheet(marker: str) -> dict:
    """The JSON example under '# stand-in, not computed: <marker>' in the document."""
    start = DOC.index("\n", DOC.index(f"# stand-in, not computed: {marker}")) + 1
    return json.loads(DOC[start:DOC.index("\n```", start)])


def screen_for(code: str, role: str) -> AppTest:
    """The strip block as the person with this code (and role) sees it."""
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    at.session_state["viewer"], at.session_state["role"] = code.upper(), role
    return at.run()


def screen(login_name: str) -> AppTest:
    return screen_for(login_name, PERSONAS[login_name])


def html_of(at) -> str:
    """Everything drawn with st.html, style blocks left out."""
    return unescape(re.sub(r"<style>.*?</style>", "", "".join(h.proto.body for h in at.get("html")), flags=re.S))


def parse_cards(body: str) -> list:
    """Each KPI card of the html as a dict of its visible parts."""
    found = []
    for part in body.split('<div class="rb-card kpi" ')[1:]:
        value = re.search(r'kpi-value([^"]*)">(.*?)</div>', part)
        caption = re.search(r'kpi-sub([^"]*)">(.*?)</div>', part)
        change = re.search(r'rb-change">(.*?)</span>', part)
        unit = re.search(r'rb-unit">(.*?)</span>', part)
        found.append({"key": re.search(r'data-key="([^"]*)"', part).group(1),
                      "label": re.search(r'rb-title">(.*?)</div>', part).group(1),
                      "figure": re.sub(r"<[^>]+>", "", re.sub(r'<span class="rb-unit">.*?</span>', "", value.group(2))), "unit": unit.group(1) if unit else "",
                      "value_tone": value.group(1).strip(), "caption": caption.group(2),
                      "caption_tone": caption.group(1).strip(), "change": change.group(1) if change else None,
                      "badge": re.search(r'x-badge x-(?:fact|est)">(\w+)<', part).group(1) if "x-badge" in part else None,
                      "dot": (re.search(r'kpi-dot(?: kpi-dot-(\w))?', part).group(1) or "")})
    return found


def anonymous(text: str) -> str:
    """The text without person codes: the example's people are swapped for the viewer's own team."""
    return re.sub(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", "X", text)


def expected_figure(entry: dict) -> str:
    """The value as the screen should write it, worked out here from the example."""
    value = entry["value"]
    if entry["unit"] == "share":
        return f"{value * 100:.1f}%"
    return f"₹{value:,}" if entry["unit"] == "INR" else str(value)


# ---- the stand-in data ---------------------------------------------------------------------------------------------
def test_the_switch_is_off_and_reads_the_real_functions():
    assert role_blocks.USE_STAND_IN_KPI is False and role_blocks.kpi_source() is role_kpis


def test_the_switch_on_reads_the_stand_in(stand_in):
    assert role_blocks.USE_STAND_IN_KPI is True and role_blocks.kpi_source() is mock_kpis


@pytest.mark.parametrize("role", MARKERS)
def test_the_stand_in_json_is_the_documents_example_unchanged(role):
    marker, name = MARKERS[role]
    assert json.loads(getattr(mock_kpis, name)) == sheet(marker) == mock_kpis.example(role)


def test_the_rsm_example_is_the_asm_example_for_rs004():
    asm, rsm = mock_kpis.example("ASM"), mock_kpis.example("RSM")
    assert (rsm["role"], rsm["persona_code"], rsm["persona_name"]) == ("RSM", "RS004", "Mohan Das")
    assert {k: v for k, v in rsm.items() if k not in ("role", "persona_code", "persona_name")} == \
           {k: v for k, v in asm.items() if k not in ("role", "persona_code", "persona_name")}


@pytest.mark.parametrize("code,role", [("DS008", "DSR"), ("TS004", "TSE"), ("AS004", "ASM"), ("RS004", "RSM"), ("CH002", "CH")])
def test_the_people_of_the_example_get_it_exactly(test_db, code, role):
    assert mock_kpis.role_kpis(code) == mock_kpis.example(role)


def test_the_errors_of_the_contract(test_db):
    with pytest.raises(NotAllowed):
        mock_kpis.role_kpis("DS005", "DS006")                  # a DSR asks about a colleague
    with pytest.raises(NotAllowed):
        mock_kpis.role_kpis("AS003", "TS004")                  # an ASM asks about another team's TSE
    with pytest.raises(NotFound):
        mock_kpis.role_kpis("DS005", "DS999")
    with pytest.raises(NotFound):
        mock_kpis.role_kpis("DS999")
    with pytest.raises(BadInput):
        mock_kpis.dsr_kpis("TS003", "TS003")                   # wrong role for the function
    with pytest.raises(BadInput):
        mock_kpis.role_kpis("GT001")                           # the Head of GT uses the cards
    with pytest.raises(BadInput):
        mock_kpis.role_kpis("DS005", as_of="2026-12-09")       # the views take no date yet
    assert mock_kpis.role_kpis("AS003", "TS003")["role"] == "TSE"      # a manager may ask about someone below


# ---- the strip on the screen ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_stand_in_each_role_shows_its_six_kpis_with_the_right_values(test_db, stand_in, login_name, role):
    at = screen(login_name)
    assert not at.exception and not at.error
    shown, wanted = parse_cards(html_of(at)), mock_kpis.example(role)["kpis"]
    kpis = [c for c in shown if c["key"] in {k["key"] for k in wanted}]
    assert [c["key"] for c in kpis] == [k["key"] for k in wanted] and len(kpis) == 6
    for card, entry in zip(kpis, wanted):
        assert card["label"] == entry["label"] and anonymous(card["caption"]) == anonymous(entry["caption"])
        assert card["figure"] == expected_figure(entry) and card["badge"] == entry["kind"]
        one = {"days": "day", "people": "person", "visits": "visit", "outlets": "outlet"}
        unit = "" if entry["unit"] in ("share", "INR") else one[entry["unit"]] if entry["value"] == 1 else entry["unit"]
        assert card["unit"] == unit                                    # "1 day", "1 person", "4 visits"


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_stand_in_the_period_line_says_the_day_and_the_completed_days(test_db, stand_in, login_name, role):
    assert "As of 10 Dec. Completed working days 1 Dec to 9 Dec. Stand-in figures, not computed from live data." in html_of(screen(login_name))


def strip_lines(body: str) -> list:
    """The as_of and period line under each strip."""
    return re.findall(r'<div class="rb-line">(.*?)</div>', body)


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_the_stand_in_line_is_on_every_strip_while_the_switch_is_on(test_db, stand_in, login_name, role):
    lines = strip_lines(html_of(screen(login_name)))
    assert len(lines) == 1 and lines[0].endswith(role_blocks.STAND_IN_NOTE)
    assert role_blocks.STAND_IN_NOTE == "Stand-in figures, not computed from live data."


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_the_stand_in_line_is_absent_with_the_real_data_but_the_period_line_stays(test_db, login_name, role):
    body = html_of(screen(login_name))
    lines = strip_lines(body)
    assert lines == ["As of 10 Dec. Completed working days 1 Dec to 9 Dec."]
    assert "Stand-in" not in body and "not computed" not in body and role_blocks.STAND_IN_NOTE not in body


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_stand_in_a_null_change_shows_nothing_and_a_change_shows_in_points(test_db, stand_in, login_name, role):
    wanted = [k["change_pts"] for k in mock_kpis.example(role)["kpis"]]
    cards = parse_cards(html_of(screen(login_name)))[:6]
    assert [c["change"] for c in cards] == [change_text(w) for w in wanted]
    assert sum(w is not None for w in wanted) == 1                  # one KPI has a change; the others show no change line


ENTRY = {"key": "k", "label": "A KPI", "value": 0.5, "unit": "share", "kind": "FACT", "change_pts": None, "status": None,
         "caption": "a caption"}


@pytest.mark.parametrize("status,colour,dot", [("green", "#1F7A4D", "g"), ("amber", "#8A6500", "a"), ("red", "#C0392B", "r")])
def test_a_status_colours_the_value_and_the_caption(status, colour, dot):
    card = parse_cards(role_blocks.card_html({**ENTRY, "status": status}))[0]
    assert card["value_tone"] == card["caption_tone"] == f"x-st-{status}" and card["dot"] == dot
    assert f".x-st-{status}{{color:{colour}}}" in exec_blocks.CSS          # the colour of the executive cards


def test_the_status_colours_are_the_executive_ones_and_beat_the_grey_caption():
    for status, colour in (("green", "#1F7A4D"), ("amber", "#8A6500"), ("red", "#C0392B")):
        assert f".rb-card .x-st-{status}{{color:{colour}}}" in role_blocks.CSS          # one class more than .kpi-sub
        assert f".x-st-{status}{{color:{colour}}}" in exec_blocks.CSS


@pytest.mark.parametrize("entry", [{**ENTRY, "status": None}, {k: v for k, v in ENTRY.items() if k != "status"},
                                   {**ENTRY, "status": "purple"}, {**ENTRY, "status": "Green"}, {**ENTRY, "status": ["red"]}],
                         ids=["null", "missing", "unknown", "wrong-case", "not-text"])
def test_no_or_unknown_status_stays_neutral(entry):
    html = role_blocks.card_html(entry)
    card = parse_cards(html)[0]
    assert card["value_tone"] == card["caption_tone"] == "" and card["dot"] == "" and "x-st-" not in html


@pytest.mark.parametrize("status", ["green", "amber", "red", None])
def test_a_status_never_colours_the_background_or_the_border(status):
    coloured, plain = (role_blocks.card_html({**ENTRY, "status": s}) for s in (status, None))
    assert "style=" not in coloured
    assert re.sub(r' x-st-\w+| kpi-dot-\w| aria-label="status \w+"', "", coloured) == plain          # only the text and the dot change
    assert not re.search(r"\.x-st-[a-z]+\{[^}]*(background|border)", exec_blocks.CSS)


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_stand_in_the_screen_colours_each_kpi_by_its_status(test_db, stand_in, login_name, role):
    wanted = [k["status"] for k in mock_kpis.example(role)["kpis"]]
    cards = parse_cards(html_of(screen(login_name)))[:6]
    assert [c["value_tone"].replace("x-st-", "") for c in cards] == [s or "" for s in wanted]
    assert [c["caption_tone"] for c in cards] == [c["value_tone"] for c in cards]


# ---- the strip on the screen, real data (engine.role_kpis, the demo clock 10 Dec 12:00) --------------------------------
SIX = {"DSR": 6, "TSE": 6, "ASM": 6, "RSM": 6}
CHANGE_KEYS = {"month_score", "team_score", "not_working_share"}          # the KPIs that may carry change_pts (CONTRACT 3.13)


def change_text(change) -> str:
    """The change as the screen writes it: nothing for null, 'flat' for 0.0, otherwise points with a sign."""
    return None if change is None else "flat" if change == 0 else f"{change:+.1f} pts"


def shown_figure(entry: dict) -> str:
    """The value as the screen writes it: null as 'No data', a share with one decimal, rupees whole."""
    if entry["value"] is None:
        return "No data"
    return {"share": f"{entry['value']:.1%}", "INR": f"₹{entry['value']:,.0f}"}.get(entry["unit"], f"{entry['value']:,.0f}")


def cards_by_key(at) -> dict:
    return {c["key"]: c for c in parse_cards(html_of(at))}


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_each_screen_shows_every_kpi_exactly_as_the_engine_returned_it(test_db, login_name, role):
    at = screen(login_name)
    assert not at.exception and not at.error and set(c.value for c in at.caption) <= {role_blocks.NO_TASKS}      # no refusal line
    wanted, shown = role_kpis.role_kpis(login_name.upper())["kpis"], cards_by_key(at)
    assert len(wanted) == SIX[role] and [k for k in shown if k in {w["key"] for w in wanted}] == [w["key"] for w in wanted]
    for entry in wanted:
        card = shown[entry["key"]]
        assert card["label"] == entry["label"] and card["caption"] == entry["caption"]          # the caption carries its window
        assert card["figure"] == shown_figure(entry) and card["badge"] == entry["kind"]
        assert card["value_tone"] == card["caption_tone"] == (f"x-st-{entry['status']}" if entry["status"] else "")
        assert card["change"] == change_text(entry["change_pts"])
        assert entry["change_pts"] is None or entry["key"] in CHANGE_KEYS


def test_ds006_on_the_screen(test_db):
    at = screen_for("DS006", "DSR")
    k = cards_by_key(at)
    assert (k["visits_today"]["figure"], k["visits_today"]["unit"], k["visits_today"]["value_tone"]) == ("7", "visits", "x-st-amber")
    assert "of 30 planned, target 20" in k["visits_today"]["caption"] and "today, day open" in k["visits_today"]["caption"]
    assert (k["month_score"]["figure"], k["month_score"]["value_tone"], k["month_score"]["change"]) == ("50.0%", "x-st-red", "flat")
    assert "to 9 Dec" in k["month_score"]["caption"]
    assert (k["absent_days"]["figure"], k["absent_days"]["unit"], k["absent_days"]["value_tone"]) == ("3", "days", "x-st-red")
    assert (k["month_end_billing"]["figure"], k["month_end_billing"]["value_tone"], k["month_end_billing"]["badge"]) == \
           ("₹391,576", "x-st-amber", "ESTIMATE")
    assert [c["badge"] for c in k.values()].count("ESTIMATE") == 1 and k["visits_today"]["badge"] == "FACT"
    assert not at.exception and not at.error


def test_ts004_on_the_screen(test_db):
    assert role_kpis.tse_kpis("TS004")["kpis"][2]["value"] == 0.1786
    k = cards_by_key(screen_for("TS004", "TSE"))
    assert (k["plan_adherence"]["figure"], k["plan_adherence"]["value_tone"]) == ("17.9%", "x-st-red")          # 0.1786, one decimal
    assert (k["team_score"]["figure"], k["team_score"]["value_tone"], k["team_score"]["change"]) == ("58.3%", "x-st-red", "-1.7 pts")
    assert (k["team_month_end_billing"]["figure"], k["team_month_end_billing"]["value_tone"],
            k["team_month_end_billing"]["badge"]) == ("₹3,418,588", "x-st-green", "ESTIMATE")
    assert k["plan_adherence"]["change"] is None and k["market_days"]["change"] is None


def test_the_asm_and_rsm_strips_of_the_one_tse_team_equal_each_other(test_db):
    asm, rsm = parse_cards(html_of(screen_for("AS004", "ASM"))), parse_cards(html_of(screen_for("RS004", "RSM")))
    assert asm == rsm and len(asm) == 8                                  # six KPIs, the lowest and the highest


def test_lowest_and_highest_dsr_of_the_ts004_team_come_from_the_real_answer(test_db):
    for code, role in (("AS004", "ASM"), ("RS004", "RSM")):
        at = screen_for(code, role)
        k = cards_by_key(at)
        assert "Lowest and highest DSR" in html_of(at)
        assert "DS008" in k["lowest"]["label"] and (k["lowest"]["figure"], k["lowest"]["value_tone"]) == ("16.7%", "x-st-red")
        assert "DS007" in k["highest"]["label"] and (k["highest"]["figure"], k["highest"]["value_tone"]) == ("100.0%", "x-st-green")
        real = role_kpis.role_kpis(code)
        assert k["lowest"]["caption"] == real["lowest"]["caption"] and k["highest"]["caption"] == real["highest"]["caption"]


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_lowest_and_highest_are_the_engines_for_asm_and_rsm_and_absent_for_tse_and_dsr(test_db, login_name, role):
    k, real = cards_by_key(screen(login_name)), role_kpis.role_kpis(login_name.upper())
    if role in ("ASM", "RSM"):
        assert real["lowest"]["persona_code"] in k["lowest"]["label"] and real["highest"]["persona_code"] in k["highest"]["label"]
        assert k["lowest"]["figure"] == f"{real['lowest']['value']:.1%}" and k["highest"]["figure"] == f"{real['highest']['value']:.1%}"
    else:
        assert "lowest" not in k and "highest" not in k


@pytest.mark.parametrize("change,text", [(0.0, "flat"), (-0.0, "flat"), (2.4, "+2.4 pts"), (-1.7, "-1.7 pts"), (0.1, "+0.1 pts"), (None, None)])
def test_a_zero_change_reads_flat_and_null_reads_nothing(change, text):
    card = parse_cards(role_blocks.card_html({**ENTRY, "change_pts": change}))[0]
    assert card["change"] == text
    assert "+0.0" not in role_blocks.card_html({**ENTRY, "change_pts": change})


def test_a_flat_score_reads_flat_on_the_real_screens(test_db):
    ds006, ds005 = cards_by_key(screen_for("DS006", "DSR")), cards_by_key(screen_for("DS005", "DSR"))
    assert ds006["month_score"]["change"] == "flat" and ds005["month_score"]["change"] == "+2.4 pts"
    assert "+0.0" not in html_of(screen_for("DS006", "DSR"))


@pytest.fixture
def first_day(fresh_db):
    clock.set_now("2026-12-01 12:00:00")            # the first working day: no completed working day yet
    return fresh_db


@pytest.fixture
def absent_day(fresh_db):
    clock.set_now("2026-12-08 12:00:00")            # DS006 is absent 7 to 9 Dec
    return fresh_db


def test_a_kpi_that_cannot_be_computed_shows_no_number_and_its_reason_in_neutral(first_day):
    at = screen_for("DS006", "DSR")
    assert not at.exception and not at.error
    k = cards_by_key(at)
    for key in ("month_score", "month_completion", "month_end_billing"):
        card = k[key]
        assert card["figure"] == "No data" and card["unit"] == "" and card["change"] is None
        assert card["value_tone"] == card["caption_tone"] == "" and card["dot"] == ""            # neutral
        assert "no completed working day" in card["caption"] or "no planned visits" in card["caption"]
        assert not re.search(r"\d", card["figure"])
    assert k["month_end_billing"]["badge"] == "ESTIMATE"                                          # the badge stays
    assert "No completed working day yet this month." in html_of(at) and k["visits_today"]["figure"] != "No data"


def test_an_absent_dsr_has_no_visits_number_and_a_grey_reason(absent_day):
    card = cards_by_key(screen_for("DS006", "DSR"))["visits_today"]
    assert (card["figure"], card["value_tone"], card["dot"]) == ("No data", "", "") and "no plan today" in card["caption"]


@pytest.mark.parametrize("error", [NotFound, NotAllowed, BadInput])
def test_a_refusal_of_the_engine_is_a_short_grey_line_not_a_crash(test_db, monkeypatch, error):
    def refuse(viewer_code, persona_code=None, as_of=None):
        raise error(f"{error.__name__}: refused")
    monkeypatch.setattr(role_kpis, "role_kpis", refuse)
    at = screen("as003")
    assert not at.exception and not at.error and [c.value for c in at.caption] == [f"{error.__name__}: refused"]
    assert "rb-grid" not in html_of(at) and "<div class=\"rb-card" not in html_of(at)          # no strip, no number


def test_the_real_refusals_too(test_db):
    for code, role, name in (("DS999", "DSR", "NotFound"), ("GT001", "RSM", "BadInput")):          # unknown person; the Head of GT has cards
        at = screen_for(code, role)
        assert not at.exception and not at.error and at.caption[0].value not in ("", role_blocks.NO_TASKS) and "rb-card" not in html_of(at)


def test_the_strip_is_cached_for_five_minutes_and_a_new_demo_time_reads_again(test_db, monkeypatch):
    calls = []
    real = role_kpis.role_kpis
    monkeypatch.setattr(role_kpis, "role_kpis", lambda *a, **kw: calls.append(a) or real(*a, **kw))
    assert role_blocks.CACHE_SECONDS == 300
    first = role_blocks.strip_data("TS003", "2026-12-10 12:00:00")
    assert role_blocks.strip_data("TS003", "2026-12-10 12:00:00") == first and len(calls) == 1
    role_blocks.strip_data("TS003", "2026-12-10 12:05:00")
    assert len(calls) == 2


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_a_person_sees_only_their_own_scope_on_the_real_screen(test_db, login_name, role):
    own = {r["persona_code"] for r in accounts.scope(login_name.upper())}
    body = html_of(screen(login_name))
    assert set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", body)) <= own
    assert role_kpis.role_kpis(login_name.upper())["persona_code"] == login_name.upper()
    others = [c for c in ("DS005", "DS006", "DS007", "DS008") if c not in own]
    assert not [c for c in others if c in body]
    if role == "DSR":
        with pytest.raises(NotAllowed):                                  # the engine itself refuses a DSR the colleague's strip
            role_kpis.role_kpis("DS005", "DS006")


# ---- lowest and highest DSR, my tasks ------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_stand_in_lowest_and_highest_dsr_for_asm_and_rsm_only(test_db, stand_in, login_name, role):
    at = screen(login_name)
    cards = parse_cards(html_of(at))
    people = [c for c in cards if c["key"] in ("lowest", "highest")]
    if role in ("ASM", "RSM"):
        assert "Lowest and highest DSR" in html_of(at) and [c["key"] for c in people] == ["lowest", "highest"]
        assert [c["figure"] for c in people] == ["57.1%", "71.4%"]
        assert people[0]["value_tone"] == "x-st-red" and people[1]["value_tone"] == "x-st-green"
    else:
        assert not people and "Lowest and highest" not in html_of(at)


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_a_persona_sees_only_their_own_scope(test_db, login_name, role):
    scope = {r["persona_code"] for r in accounts.scope(login_name.upper())}
    names = {r["persona_name"] for r in accounts.scope(login_name.upper())}
    body = html_of(screen(login_name))
    assert set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", body)) <= scope
    outside = {r["persona_name"] for r in accounts.scope("GT001")} - names
    assert not [name for name in outside if name in body]


def test_the_tse_and_the_dsr_see_my_tasks_and_the_others_do_not(test_db):
    for login_name, role in PERSONAS.items():
        at = screen(login_name)
        assert ("My tasks" in [s.value for s in at.subheader]) is (role in ("TSE", "DSR")), login_name
    for login_name in ("ts003", "ds005"):
        assert role_blocks.NO_TASKS in [c.value for c in screen(login_name).caption]      # the test database has no task
    assert role_blocks.TASK_ROLES == ("TSE", "DSR")


def test_my_tasks_lists_three_open_tasks_with_due_dates_and_an_accept_button_each(fresh_db):
    tasks.create_task("AS003", "TS003", "Fourth", "2026-12-12 17:00:00")
    tasks.create_task("AS003", "TS003", "Second", "2026-12-10 17:00:00")
    done = tasks.create_task("AS003", "TS003", "Already done", "2026-12-09 10:00:00")
    tasks.update_task(done["task_id"], "TS003", "done")
    tasks.create_task("AS003", "TS003", "First", "2026-12-09 17:00:00")
    tasks.create_task("AS003", "TS003", "Third", "2026-12-11 17:00:00")
    tasks.create_task("TS003", "DS005", "For the DSR", "2026-12-11 09:00:00")
    at = screen("ts003")
    body = html_of(at)
    titles = re.findall(r'<div class="x-task"><b>(.*?)</b>', body)
    assert titles == ["First", "Second", "Third"] and "Already done" not in body and "Fourth" not in body
    assert "due 9 Dec 17:00 · Open" in body and "overdue" in body                    # due 9 Dec is before 10 Dec 12:00
    assert role_blocks.NO_TASKS not in [c.value for c in at.caption]
    assert [b.label for b in at.button if b.key.startswith("rb_accept_")] == ["Accept"] * 3      # one Accept per task, nothing else to click
    dsr = screen("ds005")                                                 # the DSR gets the same block, with their own task only
    assert re.findall(r'<div class="x-task"><b>(.*?)</b>', html_of(dsr)) == ["For the DSR"]
    assert [b.label for b in dsr.button if b.key.startswith("rb_accept_")] == ["Accept"]


# ---- Accept and Comment on the TSE's tasks (engine.actions, on a temporary database) ---------------------------------
def accept_ids(at) -> list:
    """The task ids that still have an Accept button."""
    return [b.key[len("rb_accept_"):] for b in at.button if b.key.startswith("rb_accept_")]


def make_task(title="Meet the DSR", due="2026-12-11 17:00:00", to="TS003", by="AS003") -> str:
    return tasks.create_task(by, to, title, due)["task_id"]


def comment_on(at, task_id: str, text: str):
    at.text_input(key=f"rb_text_{task_id}").set_value(text)
    return at.button(key=f"rb_save_{task_id}").click().run()


def test_accept_marks_the_task_accepted_and_replaces_the_button(fresh_db):
    task_id = make_task()
    at = screen("ts003")
    assert accept_ids(at) == [task_id] and "Accepted" not in [c.value for c in at.caption]
    at = at.button(key=f"rb_accept_{task_id}").click().run()
    assert not at.exception and not at.error
    assert accept_ids(at) == [] and "Accepted" in [c.value for c in at.caption]            # the old status is gone at once
    assert action_store.accepted_task_ids([task_id]) == {task_id}
    assert accept_ids(screen("ts003")) == []                                                # and it stays accepted on a new draw


def test_accepting_twice_changes_nothing(fresh_db):
    task_id = make_task()
    first = actions.accept_task(task_id, "TS003")
    second = actions.accept_task(task_id, "TS003")
    assert first == second and len(action_store.events("Task", task_id, "Accepted")) == 1
    at = screen("ts003")
    assert accept_ids(at) == [] and [c.value for c in at.caption].count("Accepted") == 1
    assert len(action_store.events("Task", task_id, "Accepted")) == 1


def test_a_comment_appears_under_the_task(fresh_db):
    task_id = make_task()
    at = comment_on(screen("ts003"), task_id, "Meeting set for Friday")
    assert not at.exception and not at.error
    assert "Meeting set for Friday" in html_of(at) and action_store.latest_comments([task_id])[task_id]["text"] == "Meeting set for Friday"
    assert accept_ids(at) == [task_id]                                                      # a comment does not accept


def test_a_done_task_is_not_listed_and_has_no_accept_button(fresh_db):
    done = make_task("Finished")
    tasks.update_task(done, "TS003", "done")
    open_one = make_task("Still open")
    at = screen("ts003")
    assert accept_ids(at) == [open_one] and "Finished" not in html_of(at)
    script = AppTest.from_string("""
import streamlit as st
from core import role_blocks
role_blocks.draw_task("TS003", {"task_id": "TK1", "title": "Closed", "due_at": "2026-12-09 10:00:00", "status": "Done"}, False)
""", default_timeout=60).run()
    assert not script.exception and not [b for b in script.button if b.key == "rb_accept_TK1"]   # Accept is hidden on a Done task
    assert script.button(key="rb_save_TK1")                                                      # Comment is still there


def draw_one(status: str, accepted: bool) -> AppTest:
    """draw_task for a task of this stored status."""
    return AppTest.from_string(f"""
import streamlit as st
from core import role_blocks
role_blocks.draw_task("TS003", {{"task_id": "TK1", "title": "T", "due_at": "2026-12-11 10:00:00", "status": "{status}"}}, {accepted})
""", default_timeout=60).run()


@pytest.mark.parametrize("status", ["Snoozed", "Escalated", "Done"])
def test_a_snoozed_escalated_or_done_task_is_never_shown_as_accepted(status):
    at = draw_one(status, True)                                     # accepted earlier, but the stored status wins
    assert not at.exception and "Accepted" not in [c.value for c in at.caption]
    assert not [b for b in at.button if b.key == "rb_accept_TK1"]


def test_an_open_accepted_task_shows_accepted_and_an_open_one_shows_accept():
    assert "Accepted" in [c.value for c in draw_one("Open", True).caption]
    open_one = draw_one("Open", False)
    assert "Accepted" not in [c.value for c in open_one.caption] and [b.label for b in open_one.button if b.key == "rb_accept_TK1"] == ["Accept"]


def test_a_task_accepted_and_then_snoozed_or_escalated_loses_the_accepted_label(fresh_db):
    snoozed, escalated = make_task("To snooze"), make_task("To escalate")
    actions.accept_task(snoozed, "TS003")
    actions.accept_task(escalated, "TS003")
    assert [c.value for c in screen("ts003").caption].count("Accepted") == 2
    tasks.update_task(snoozed, "TS003", "snooze", hours=2)
    at = screen("ts003")
    assert [c.value for c in at.caption].count("Accepted") == 1 and "Snoozed" in html_of(at)
    tasks.escalate_task(escalated, "TS003")
    at = screen("ts003")
    assert "Accepted" not in [c.value for c in at.caption] and "Escalated" in html_of(at) and accept_ids(at) == []


def test_both_writes_clear_the_caches_this_block_reads(fresh_db, monkeypatch):
    cleared = []
    monkeypatch.setattr(role_blocks.strip_data, "clear", lambda: cleared.append("strip"))
    for name in ("real_figures_cards", "real_actions", "real_people"):      # a task write makes none of these stale
        monkeypatch.setattr(getattr(exec_blocks, name), "clear", lambda name=name: cleared.append(name))
    task_id = make_task()
    at = screen("ts003").button(key=f"rb_accept_{task_id}").click().run()
    assert not at.exception and cleared == ["strip"]
    at = comment_on(at, task_id, "On it")
    assert not at.exception and cleared == ["strip"] * 2
    cleared.clear()
    comment_on(screen("ts003"), task_id, "   ")                          # a refused write clears nothing
    assert cleared == []


@pytest.mark.parametrize("error", [InvalidState, NotAllowed, BadInput, NotFound])
def test_each_error_of_accept_task_shows_st_error_and_the_page_survives(fresh_db, monkeypatch, error):
    def refuse(task_id, actor_code):
        raise error(f"{error.__name__} message")
    monkeypatch.setattr(actions, "accept_task", refuse)
    task_id = make_task()
    at = screen("ts003").button(key=f"rb_accept_{task_id}").click().run()
    assert not at.exception and [e.value for e in at.error] == [f"{error.__name__} message"]
    assert accept_ids(at) == [task_id]                                       # nothing changed on screen


@pytest.mark.parametrize("error", [InvalidState, NotAllowed, BadInput, NotFound])
def test_each_error_of_comment_task_shows_st_error_and_the_page_survives(fresh_db, monkeypatch, error):
    def refuse(task_id, actor_code, body):
        raise error(f"{error.__name__} message")
    monkeypatch.setattr(actions, "comment_task", refuse)
    task_id = make_task()
    at = comment_on(screen("ts003"), task_id, "Hello")
    assert not at.exception and [e.value for e in at.error] == [f"{error.__name__} message"]


def test_the_real_refusals_show_a_message_too(fresh_db):
    task_id = make_task()
    at = comment_on(screen("ts003"), task_id, "   ")                         # an empty comment: BadInput
    assert not at.exception and len(at.error) == 1 and at.error[0].value
    stale = screen("ts003")                                                  # accept after the task was closed elsewhere: InvalidState
    tasks.update_task(task_id, "TS003", "done")
    stale = stale.button(key=f"rb_accept_{task_id}").click().run()
    assert not stale.exception and [e.value for e in stale.error] == ["Task is already done"]
    assert not action_store.accepted_task_ids([task_id])
    assert not stale.run().error                                             # a message about a task that left the list shows once


def test_a_tse_sees_and_changes_only_their_own_tasks(fresh_db):
    mine, theirs, below = make_task("Mine"), make_task("Theirs", to="TS004", by="AS004"), make_task("Given to a DSR", to="DS005", by="TS003")
    at = screen("ts003")
    assert re.findall(r'<div class="x-task"><b>(.*?)</b>', html_of(at)) == ["Mine"] and accept_ids(at) == [mine]
    assert not [k for k in (f"rb_accept_{theirs}", f"rb_accept_{below}") if any(b.key == k for b in at.button)]
    with pytest.raises(NotAllowed):                                          # and the engine refuses the rest
        actions.accept_task(theirs, "TS003")
    assert not action_store.accepted_task_ids([theirs])


def test_a_dsr_can_accept_and_comment_on_their_own_task_only(fresh_db):
    mine = make_task("Call two outlets", to="DS005", by="TS003")
    other = make_task("For a colleague", to="DS006", by="TS003")
    at = screen("ds005")
    assert accept_ids(at) == [mine]
    at = at.button(key=f"rb_accept_{mine}").click().run()
    assert not at.exception and not at.error and accept_ids(at) == [] and "Accepted" in [c.value for c in at.caption]
    at = comment_on(at, mine, "Done by noon")
    assert "Done by noon" in html_of(at) and action_store.accepted_task_ids([mine, other]) == {mine}
    with pytest.raises(NotAllowed):
        actions.accept_task(other, "DS005")


def test_the_dsr_dashboard_has_one_task_list_only(fresh_db):
    make_task("Call two outlets", to="DS005", by="TS003")
    page = dashboard("ds005")
    assert not page.exception and not page.error
    assert "My open tasks" not in [m.value for m in page.markdown]                   # the old plain list is gone
    assert [s.value for s in page.subheader].count("My tasks") == 1
    assert "Call two outlets" in "".join(h.proto.body for h in page.get("html")) and not [t for t in page.text if "Call two outlets" in t.value]
    assert [m.value for m in page.markdown].count("**Outlets still to visit**") == 1       # the outlets list stays


def test_no_source_tables_and_no_kpi_that_cannot_be_computed(test_db):
    for login_name in PERSONAS:
        at = screen(login_name)
        body = html_of(at).lower()
        assert not at.dataframe and not at.table and "<table" not in body and "source:" not in body
        assert not [word for word in NOT_COMPUTABLE if word in body], login_name
    keys = {k["key"] for role in ("DSR", "TSE", "ASM", "RSM") for k in mock_kpis.example(role)["kpis"]}
    assert not [key for key in keys if re.search(r"strike|lines|coverage|claim|beat", key)]


# ---- on the dashboard page -----------------------------------------------------------------------------------------
def dashboard(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


@pytest.mark.parametrize("login_name,order", [
    ("rs003", ["banner", "strip", "lowest", "Today so far", "This month"]),
    ("as003", ["banner", "strip", "lowest", "Today so far", "This month"]),
    ("ts003", ["strip", "My tasks", "Today so far", "This month"]),
    ("ds005", ["strip", "My tasks", "Today so far", "This month"])])
def test_the_page_order_for_the_four_roles(test_db, login_name, order):
    app = dashboard(login_name)
    assert not app.exception and not app.error
    marks = []
    for element in flat(app.main):
        body = getattr(getattr(element, "proto", None), "body", "") if element.type == "html" else ""
        if 'class="hero"' in body:
            marks.append("banner")
        elif 'class="rb-grid"' in body:
            marks.append("strip")
        elif 'class="rb-sub"' in body:
            marks.append("lowest")
        elif element.type == "subheader":
            marks.append(element.value)
    assert marks == order
    assert not [e for e in flat(app.main) if getattr(e, "label", "") == "Method and assumptions"]      # GT and CH only


def flat(node) -> list:
    """Every element of a page, top to bottom."""
    found = []
    for child in getattr(node, "children", {}).values():
        found += [child] + flat(child)
    return found
