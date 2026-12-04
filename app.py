"""Smart RTM web app: login and role-based menu."""
from pathlib import Path

import streamlit as st

from core import api, auth, ui

ROOT = Path(__file__).resolve().parent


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
    problem = api.database_problem()
    if problem:
        st.error(problem)
        return
    user = auth.current_user()
    if user is None:
        st.navigation([st.Page(auth.login_form, title="Log in")], position="hidden").run()
        return
    page = st.navigation(build_menu(user))
    ui.header(user)
    page.run()


main()
