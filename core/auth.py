"""Login, session and role-based page access."""
import streamlit as st

from engine import accounts
from engine.errors import NotAllowed

LEADERS = ("GT", "CH", "RSM", "ASM")
EVERYONE = LEADERS + ("TSE", "DSR")

# Page key -> (file, title, roles that may open it). Order is the menu order.
PAGES = {
    "my_day": ("pages/1_My_Day.py", "My Day", EVERYONE),
    "dashboard": ("pages/8_Dashboard.py", "Dashboard", ("GT", "DSR", "TSE")),  # other roles are being added one by one
    "plans": ("pages/2_Plans.py", "Plans", LEADERS + ("TSE",)),
    "tasks": ("pages/3_Tasks.py", "Tasks", EVERYONE),
    "team": ("pages/4_Team.py", "Team", LEADERS + ("TSE",)),
    "messages": ("pages/5_Messages.py", "Messages", EVERYONE),
    "ai": ("pages/6_AI.py", "AI", ("GT", "CH", "RSM")),
    "admin": ("pages/7_Admin.py", "Admin", ("GT",)),
}
PLAN_ACTION_ROLES = ("TSE", "ASM")
# engine home_page -> page key.
LANDING = {"My Day": "my_day", "Team": "team"}


def menu_for(role: str) -> list[str]:
    """Return the page keys a role may see."""
    return [key for key, (_, _, roles) in PAGES.items() if role in roles]


def people_below(persona_code: str) -> list[dict]:
    """Everyone strictly below the persona."""
    return [p for p in accounts.scope(persona_code) if not p["is_self"]]


def check_login(login_name: str, password: str) -> dict | None:
    """Return the session user if the password matches, else None."""
    try:
        account = accounts.check_login(login_name, password)
    except NotAllowed:
        return None
    return {
        "persona_code": account["persona_code"],
        "name": account["persona_name"],
        "role": account["role"],
        "scope": [p["persona_code"] for p in accounts.scope(account["persona_code"])],
        "landing": LANDING[account["home_page"]],
    }


def current_user() -> dict | None:
    """Return the logged-in user, or None."""
    return st.session_state.get("user")


def login_form() -> None:
    """Show the login form and store the user on success."""
    st.title("Smart RTM")
    with st.form("login"):
        login_name = st.text_input("Login")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")
    if not submitted:
        return
    user = check_login(login_name, password)
    if user is None:
        st.error("Wrong login or password.")
        return
    st.session_state["user"] = user
    st.rerun()


def require_login(roles: tuple | None = None) -> dict:
    """Stop the page unless a user with an allowed role is logged in; return the user."""
    user = current_user()
    if user is None:
        st.warning("Please log in.")
        st.stop()
    if roles is not None and user["role"] not in roles:
        st.error("This page is not available for your role.")
        st.stop()
    # pages 6-7 read the logged-in persona from this key
    st.session_state["persona_code"] = user["persona_code"]
    return user


def logout() -> None:
    """Clear the session and return to the login form."""
    st.session_state.clear()
    st.rerun()
