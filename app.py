"""Smart RTM web app: login and role-based menu."""
import logging
from pathlib import Path

import duckdb
import streamlit as st

from core import auth, db, ui
from engine import accounts, clock
from engine.errors import ContractError

ROOT = Path(__file__).resolve().parent
DB_HELP = ("The database isn't ready or is in use by another program. "
           "Run: python -m loader.build_duckdb, then python -m loader.apply_sql")


def database_problem() -> str | None:
    """A message for the user if the database can't be used, else None."""
    try:
        clock.now_dt()
        accounts.scope("GT001")
    except db.DbError as error:
        return str(error)
    except (duckdb.Error, KeyError, ContractError):
        logging.exception("Database check failed")
        return DB_HELP
    return None


def build_menu(user: dict) -> list:
    """Return the pages for this role, skipping files that don't exist yet."""
    pages = []
    for key in auth.menu_for(user["role"]):
        path, title, _ = auth.PAGES[key]
        if (ROOT / path).exists():
            pages.append(st.Page(path, title=title, default=key == user["landing"]))
    return pages


def main() -> None:
    """Show the login form, or the header and the selected page."""
    st.set_page_config(page_title="Smart RTM", layout="wide")
    problem = database_problem()
    if problem:
        st.error(problem)
        return
    user = auth.current_user()
    if user is None:
        st.navigation([st.Page(auth.login_form, title="Log in")], position="hidden").run()
        return
    pages = build_menu(user)
    page = st.navigation(pages, position="hidden")      # the tab row in ui.header replaces the sidebar menu
    if page.title != auth.PAGES["my_day"][1]:
        st.session_state.pop("confirm_close", None)  # leaving My Day cancels "Close the day?"
    ui.header(user, pages, page)
    page.run()


main()
