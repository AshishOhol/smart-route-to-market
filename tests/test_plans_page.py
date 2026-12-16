"""pages/2_Plans.py: the DSRs are listed and visible by default; a button opens one person's outlets under their name.
Every test works on a private copy of the database."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth
from engine import team

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


def plans_page(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "pages" / "2_Plans.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    return app.run()


def dsrs(viewer: str) -> list:
    return [r for r in team.team_table(viewer) if r["role"] == "DSR"]


def person_buttons(app: AppTest) -> dict:
    """{code: label} of the Show / Hide outlets buttons."""
    return {b.key.removeprefix("plan_show_"): b.label for b in app.button if b.key.startswith("plan_show_")}


def overview_tables(app: AppTest) -> list:
    """Outlet tables of the overview (a pending plan above also draws one, with the same columns)."""
    pending = len([e for e in app.expander])
    return list(app.dataframe)[pending:]


@pytest.mark.parametrize("login_name", ["gt001", "rs003", "as003", "ts003"])
def test_every_dsr_in_the_team_is_listed_without_any_click(login_name):
    app = plans_page(login_name)
    assert not app.exception and not app.error
    rows = dsrs(login_name.upper())
    assert person_buttons(app) == {r["persona_code"]: "Show outlets" for r in rows}
    text = " ".join(m.value for m in app.markdown)
    for row in rows:
        assert f"**{row['persona_name']}** ({row['persona_code']})" in text
    assert not overview_tables(app) and not [s for s in app.selectbox if s.label == "Show outlets of"]


def test_selecting_a_person_opens_their_outlets_under_their_name():
    app = plans_page("rs003")
    first, second = [r["persona_code"] for r in dsrs("RS003")][:2]
    app.button(key=f"plan_show_{first}").click().run()
    assert not app.exception and not app.error
    assert person_buttons(app)[first] == "Hide outlets" and person_buttons(app)[second] == "Show outlets"
    name = next(r["persona_name"] for r in dsrs("RS003") if r["persona_code"] == first)
    assert f"**Today's outlets of {name}**" in [m.value for m in app.markdown]
    assert len(overview_tables(app)) == 1 and "Outlet" in overview_tables(app)[0].value.columns


def test_only_one_person_is_open_and_a_second_press_closes_it():
    app = plans_page("rs003")
    first, second = [r["persona_code"] for r in dsrs("RS003")][:2]
    app.button(key=f"plan_show_{first}").click().run()
    app.button(key=f"plan_show_{second}").click().run()
    assert [label for label in person_buttons(app).values()].count("Hide outlets") == 1
    assert person_buttons(app)[second] == "Hide outlets"
    app.button(key=f"plan_show_{second}").click().run()
    assert set(person_buttons(app).values()) == {"Show outlets"} and not overview_tables(app)
