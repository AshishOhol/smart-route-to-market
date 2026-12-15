"""core/role_blocks.py and core/mock_kpis.py: the KPI strip of the RSM, ASM, TSE and DSR dashboards on stand-in data
(CONTRACT 3.13, docs/kpi_signatures.md). Nothing here reads a real KPI function: engine/role_kpis.py does not exist yet."""
import json
import re
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, exec_blocks, mock_kpis, role_blocks
from engine import accounts, action_store, actions, tasks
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


def sheet(marker: str) -> dict:
    """The JSON example under '# stand-in, not computed: <marker>' in the document."""
    start = DOC.index("\n", DOC.index(f"# stand-in, not computed: {marker}")) + 1
    return json.loads(DOC[start:DOC.index("\n```", start)])


def screen(login_name: str) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    at.session_state["viewer"], at.session_state["role"] = login_name.upper(), PERSONAS[login_name]
    return at.run()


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
def test_the_switch_is_on_and_reads_the_stand_in():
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
def test_each_role_shows_its_six_kpis_with_the_right_values(test_db, login_name, role):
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
def test_the_period_line_says_the_day_and_the_completed_days(test_db, login_name, role):
    assert "As of 10 Dec. Completed working days 1 Dec to 9 Dec. Stand-in figures, not computed from live data." in html_of(screen(login_name))


def strip_lines(body: str) -> list:
    """The as_of and period line under each strip."""
    return re.findall(r'<div class="rb-line">(.*?)</div>', body)


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_the_stand_in_line_is_on_every_strip_while_the_switch_is_on(test_db, login_name, role):
    lines = strip_lines(html_of(screen(login_name)))
    assert len(lines) == 1 and lines[0].endswith(role_blocks.STAND_IN_NOTE)
    assert role_blocks.STAND_IN_NOTE == "Stand-in figures, not computed from live data."


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_the_stand_in_line_is_absent_when_the_switch_is_off(test_db, monkeypatch, login_name, role):
    monkeypatch.setattr(role_blocks, "USE_STAND_IN_KPI", False)
    monkeypatch.setattr(role_blocks, "kpi_source", lambda: mock_kpis)      # engine.role_kpis does not exist yet; same data, switch off
    body = html_of(screen(login_name))
    lines = strip_lines(body)
    assert len(lines) == 1 and lines[0].startswith("As of 10 Dec.") and "Stand-in" not in body and "not computed" not in body


@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_a_null_change_shows_nothing_and_a_change_shows_in_points(test_db, login_name, role):
    wanted = [k["change_pts"] for k in mock_kpis.example(role)["kpis"]]
    cards = parse_cards(html_of(screen(login_name)))[:6]
    assert [c["change"] for c in cards] == [None if w is None else f"{w:+.1f} pts" for w in wanted]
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
def test_the_screen_colours_each_kpi_by_its_status(test_db, login_name, role):
    wanted = [k["status"] for k in mock_kpis.example(role)["kpis"]]
    cards = parse_cards(html_of(screen(login_name)))[:6]
    assert [c["value_tone"].replace("x-st-", "") for c in cards] == [s or "" for s in wanted]
    assert [c["caption_tone"] for c in cards] == [c["value_tone"] for c in cards]


# ---- lowest and highest DSR, my tasks ------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,role", PERSONAS.items())
def test_lowest_and_highest_dsr_for_asm_and_rsm_only(test_db, login_name, role):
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


def test_both_writes_clear_the_caches_this_block_reads(fresh_db, monkeypatch):
    cleared = []
    monkeypatch.setattr(role_blocks.strip_data, "clear", lambda: cleared.append("strip"))
    monkeypatch.setattr(role_blocks.exec_blocks.real_data, "clear", lambda: cleared.append("exec"))
    task_id = make_task()
    at = screen("ts003").button(key=f"rb_accept_{task_id}").click().run()
    assert cleared == ["strip", "exec"]
    comment_on(at, task_id, "On it")
    assert cleared == ["strip", "exec"] * 2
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
