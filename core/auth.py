"""Login, session and role-based page access."""
import streamlit as st

from engine import accounts, clock
from engine.errors import NotAllowed

LEADERS = ("GT", "CH", "RSM", "ASM")
EVERYONE = LEADERS + ("TSE", "DSR")

# Page key -> (file, title, roles that may open it). Order is the menu order.
PAGES = {
    "my_day": ("pages/1_My_Day.py", "My Day", EVERYONE),
    "dashboard": ("pages/8_Dashboard.py", "Dashboard", EVERYONE),
    "beat_map": ("pages/9_Beat_map.py", "Beat map", EVERYONE),
    "plans": ("pages/2_Plans.py", "Plans", LEADERS + ("TSE",)),
    "tasks": ("pages/3_Tasks.py", "Tasks", EVERYONE),
    "team": ("pages/4_Team.py", "Team", LEADERS + ("TSE",)),
    "messages": ("pages/5_Messages.py", "Messages", EVERYONE),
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
        "landing": "dashboard" if account["role"] in LEADERS else LANDING[account["home_page"]],
    }


def current_user() -> dict | None:
    """Return the logged-in user, or None."""
    return st.session_state.get("user")


LOGIN_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&family=IBM+Plex+Mono:wght@500;600&display=swap');
.stApp{background:#FFFFFF;color:#0F1B3D;font-family:Inter,"Segoe UI",system-ui,sans-serif}
[data-testid="stHeader"],[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"]{display:none}
.stMainBlockContainer{max-width:none;padding:0}
.st-key-login_shell [data-testid="stHorizontalBlock"]{min-height:100vh;align-items:stretch;gap:0}
.st-key-login_shell [data-testid="stColumn"]:first-child{background:linear-gradient(160deg,#0F2A6B,#0089CC)}
.st-key-login_card{box-sizing:border-box;min-height:100vh;width:100%;max-width:380px;margin:0 auto;padding:2rem 0;
justify-content:center}
.st-key-login_card button[kind="primaryFormSubmit"]{background:#0F2A6B;border-color:#0F2A6B;border-radius:8px;min-height:42px}
.st-key-login_card button[kind="primaryFormSubmit"]:hover{background:#0069A8;border-color:#0069A8}
.lg-brand{box-sizing:border-box;color:#FFFFFF;min-height:100vh;padding:3rem 3.5rem;display:flex;flex-direction:column;gap:1.25rem}
.lg-logo{align-self:flex-start;background:#FFFFFF;color:#0F2A6B;border-radius:10px;padding:8px 12px;
font:700 20px "Space Grotesk",sans-serif}
.lg-name{font:600 18px "Space Grotesk",sans-serif}
.lg-title{font:700 clamp(28px,3.2vw,44px)/1.15 "Space Grotesk",sans-serif;max-width:14em;margin-top:auto}
.lg-line{font-size:16px;line-height:1.55;color:#E3ECFB;max-width:30em;margin-bottom:auto}
.lg-tag{align-self:flex-start;font:500 11px "IBM Plex Mono",monospace;border:1px solid rgba(255,255,255,.45);
border-radius:999px;padding:4px 10px}
.lg-head{font:700 26px "Space Grotesk",sans-serif;color:#0F1B3D}
@media (max-width:799px){
.st-key-login_shell [data-testid="stHorizontalBlock"]{flex-direction:column;min-height:0}
.st-key-login_shell [data-testid="stColumn"]{width:100% !important;min-width:100%;flex:none}
.lg-brand{min-height:0;padding:2rem 1.5rem}
.lg-title,.lg-line{margin:0}
.st-key-login_card{min-height:0;padding:2rem 1.5rem}
}
</style>"""


def _login_brand_html() -> str:
    return ('<div class="lg-brand"><span class="lg-logo">RTM</span><div class="lg-name">Smart RTM</div>'
            '<div class="lg-title">See where the field is working, and why it isn\'t.</div>'
            '<div class="lg-line">Visits, attendance and sales in one place, with the next best action for each team.</div>'
            f'<span class="lg-tag">DEMO DATA · {clock.now_dt():%d %b %Y, %H:%M} IST</span></div>')


def login_form() -> None:
    """Show the login form and store the user on success."""
    st.html(LOGIN_CSS)
    with st.container(key="login_shell"):
        brand, side = st.columns([46, 54], gap=None)
    brand.html(_login_brand_html())
    card = side.container(key="login_card")
    with card:
        st.html('<div class="lg-head">Log in</div>')
        with st.form("login", border=False):
            login_name = st.text_input("Login")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", type="primary", width="stretch")
    if not submitted:
        return
    user = check_login(login_name, password)
    if user is None:
        card.error("Wrong login or password.")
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
