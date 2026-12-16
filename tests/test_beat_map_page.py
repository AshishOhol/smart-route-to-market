"""The beat map page: own beat for a DSR, all beats below for a manager, plain errors, names only."""
import re
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from core import auth
from engine import beat_map
from engine.errors import NotAllowed

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Demo@123"


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database, and an empty page cache."""
    st.cache_data.clear()


def page(login_name: str) -> AppTest:
    """Open the beat map page for a user."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    app.run()
    return app.switch_page("pages/9_Beat_map.py").run()


def test_tab_is_registered_for_everyone():
    for role in auth.EVERYONE:
        assert "beat_map" in auth.menu_for(role)


def test_dsr_sees_only_their_own_beat():
    app = page("ds001")
    assert not app.exception and not app.error
    data = beat_map.beat_map("DS001")
    assert len(data["beats"]) == 1 and not app.selectbox
    assert set(app.dataframe[1].value["Outlet"]) == {o["outlet_name"] for o in data["beats"][0]["outlets"]}
    assert "Owner" not in app.dataframe[0].value.columns


def test_title_date_and_totals_line():
    app = page("ds001")
    counts = beat_map.beat_map("DS001")["counts"]
    assert app.title[0].value == "Beat map"
    assert any("Demo date 2026-12-10" in c.value for c in app.caption)
    line = (f"Visited {counts['visited']} · Missed {counts['missed']} · "
            f"Pending {counts['pending']} · Invalid {counts['invalid']}")
    assert any(line in m.value for m in app.markdown)


def test_manager_beat_list_and_filter():
    app = page("gt001")
    assert not app.exception and not app.error
    data = beat_map.beat_map("GT001")
    table = app.dataframe[0].value
    assert list(table.columns) == ["Beat", "Owner", "Role", "Visited", "Missed", "Pending", "Invalid", "Outlets"]
    assert len(table) == len(data["beats"]) > 1
    assert list(table["Outlets"]) == [b["counts"]["outlets"] for b in data["beats"]]
    assert app.selectbox[0].value == "All beats"
    assert len(app.dataframe[1].value) == data["counts"]["outlets"]
    app.selectbox[0].select_index(1).run()
    assert not app.exception
    assert len(app.dataframe[1].value) == len(data["beats"][0]["outlets"])


def test_one_page_load_makes_one_call(monkeypatch):
    calls = []
    real = beat_map.beat_map
    monkeypatch.setattr(beat_map, "beat_map", lambda *a, **k: calls.append(a) or real(*a, **k))
    app = page("gt001")
    app.selectbox[0].select_index(1).run()
    assert len(calls) == 1


def test_pydeck_is_used_when_installed():
    app = page("ds001")
    assert not app.exception and len(app.get("deck_gl_json_chart")) == 1


@pytest.mark.parametrize("login_name", ["gt001", "as003", "ts003", "ds005"])
def test_names_only_no_codes(login_name):
    app = page(login_name)
    text = " ".join(str(f.value.to_dict()) for f in app.dataframe) + " ".join(e.value for e in app.caption)
    assert not re.search(r"\b(?:GT|CH|RS|AS|TS|DS|BT|OL)\d{3,6}\b", text)


def test_not_allowed_is_a_plain_message(monkeypatch):
    def deny(*_a, **_k):
        raise NotAllowed("That person is not in your team.")

    monkeypatch.setattr(beat_map, "beat_map", deny)
    app = page("ds001")
    assert not app.exception
    assert [e.value for e in app.error] == ["That person is not in your team."]
