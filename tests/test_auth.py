"""B1: login, scope, role menus and page loads (engine-backed)."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, db, ui
from engine import clock, messages, notifications, visits
from ai import llm

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Demo@123"
LEADER_PAGES = ["my_day", "dashboard", "beat_map", "plans", "tasks", "team", "messages"]
MENUS = {
    "gt001": LEADER_PAGES + ["admin"],
    "ch002": LEADER_PAGES,
    "rs003": LEADER_PAGES,
    "as003": LEADER_PAGES,
    "ts003": LEADER_PAGES,
    "ds005": ["my_day", "dashboard", "beat_map", "tasks", "messages"],
}
LANDING_TITLE = {"gt001": "Dashboard", "ch002": "Dashboard", "rs003": "Dashboard",
                 "as003": "Dashboard", "ts003": "My Day", "ds005": "My Day"}


BULLETS = "- The team is active.\n- Some plans need attention.\n- Follow up with the team today."


@pytest.fixture(autouse=True)
def private_db(fresh_db):
    """Each test gets its own copy of the database."""


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Page tests never call a real LLM, whatever keys are in secrets.toml."""
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: BULLETS)
    monkeypatch.setattr(llm, "provider_name", lambda: "stub")


def log_in(login_name: str, password: str = PASSWORD) -> AppTest:
    """Run the app and submit the login form."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    app.text_input[0].input(login_name)
    app.text_input[1].input(password)
    return app.button[0].click().run()


@pytest.mark.parametrize("login_name", MENUS)
def test_login_menu_and_landing(login_name):
    app = log_in(login_name)
    assert not app.exception
    user = app.session_state["user"]
    assert auth.menu_for(user["role"]) == MENUS[login_name]
    assert app.title[0].value == LANDING_TITLE[login_name]


@pytest.mark.parametrize("login_name", ["gt001", "ch001", "rs001", "as001"])
def test_leaders_open_on_the_dashboard(login_name):
    app = log_in(login_name)
    assert not app.exception
    assert app.session_state["user"]["landing"] == "dashboard"
    assert app.title[0].value == "Dashboard"


@pytest.mark.parametrize("login_name", ["ds005", "ts003"])
def test_dsr_and_tse_still_open_on_my_day(login_name):
    app = log_in(login_name)
    assert not app.exception
    assert app.session_state["user"]["landing"] == "my_day"
    assert app.title[0].value == "My Day"


@pytest.mark.parametrize("login_name", MENUS)
def test_every_allowed_page_loads(login_name):
    app = log_in(login_name)
    for key in auth.menu_for(app.session_state["user"]["role"]):
        path, title, _ = auth.PAGES[key]
        assert (ROOT / path).exists(), f"page file missing: {path}"
        app.switch_page(path).run()
        assert not app.exception and not app.error, (login_name, key)
        assert app.title[0].value == title


@pytest.mark.parametrize("login_name,password", [
    ("ds005", "wrong"), ("ds005", ""), ("nobody", PASSWORD)])
def test_bad_login_rejected(login_name, password):
    app = log_in(login_name, password)
    assert app.error[0].value == "Wrong login or password."
    assert "user" not in app.session_state


@pytest.mark.parametrize("page", ["pages/4_Team.py", "pages/2_Plans.py"])
def test_ds005_blocked(page):
    app = AppTest.from_file(str(ROOT / page), default_timeout=60)
    app.session_state["user"] = auth.check_login("ds005", PASSWORD)
    app.run()
    assert app.error[0].value == "This page is not available for your role."
    assert not app.title


def test_page_needs_login():
    app = AppTest.from_file(str(ROOT / "pages/1_My_Day.py"), default_timeout=60).run()
    assert app.warning[0].value == "Please log in."


def test_scope():
    assert sorted(auth.check_login("as003", PASSWORD)["scope"]) == [
        "AS003", "DS005", "DS006", "TS003"]
    assert auth.check_login("ds005", PASSWORD)["scope"] == ["DS005"]
    assert len(auth.check_login("gt001", PASSWORD)["scope"]) == 23


def test_demo_clock_and_bell():
    assert clock.now_dt().isoformat() == "2026-12-10T12:00:00"
    assert notifications.unread_count("DS005") == 0


def test_missing_database_shows_build_commands(monkeypatch, tmp_path):
    db.close()
    monkeypatch.setattr(db, "duckdb_path", lambda: tmp_path / "missing.duckdb")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not app.exception
    assert "python -m loader.build_duckdb" in app.error[0].value


def header_app(login_name: str) -> AppTest:
    """Run only the header for a user (AppTest reruns skip app.py under st.navigation)."""
    def script():
        import streamlit as st
        from core import ui
        ui.header(st.session_state["user"])

    app = AppTest.from_function(script, default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    return app.run()


def click(app: AppTest, label: str):
    """Click the first button with this label (without running)."""
    return next(b for b in app.button if b.label == label).click()


@pytest.mark.parametrize("text,kind,expected", [
    ("  ", "error", "A nudge needs text"),
    ("Please check in", "success", "Nudge sent."),
])
def test_nudge_dialog(text, kind, expected):
    app = header_app("ts003")
    click(app, "Nudge").run()
    app.selectbox[0].set_value("DS005")
    click(app, "Nudge").run()  # the test harness needs the dialog reopened on each run; the box shows once someone is chosen
    app.text_area[0].input(text)
    click(app, "Nudge")
    click(app, "Send").run()
    assert getattr(app, kind)[0].value == expected
    assert notifications.unread_count("DS005") == (kind == "success")
    thread = ui.dm_thread("TS003", "DS005")
    assert len(messages.list_messages(thread, "TS003")) == (kind == "success")


def test_nudge_dialog_has_no_box_until_someone_is_chosen():
    app = header_app("ts003")
    click(app, "Nudge").run()
    assert not app.exception and not app.text_area
    assert any("Choose who to nudge." in c.value for c in app.caption)


def test_dsr_has_no_nudge_button():
    assert "Nudge" not in [b.label for b in header_app("ds005").button]


def test_bell_lists_marks_read_and_acknowledges_nudge():
    nudge = messages.send_nudge("TS003", "DS005", "Please check in")
    app = header_app("ds005")
    assert any("Nudge from Kiran Naik" in m.value for m in app.markdown)
    click(app, "Mark read").run()
    assert not app.exception and notifications.unread_count("DS005") == 0
    sent = messages.list_messages(nudge["thread_id"], "DS005")[0]
    assert sent["acknowledged_at"] == "2026-12-10 12:00:00"


def test_bell_mark_all_read():
    for text in ("one", "two"):
        messages.send_nudge("TS003", "DS005", text)
    app = header_app("ds005")
    click(app, "Mark all read").run()
    assert notifications.unread_count("DS005") == 0
    assert "Mark all read" not in [b.label for b in app.button]


def lane_a_page(login_name: str, file: str) -> AppTest:
    """Run the AI or Admin page for a user."""
    app = AppTest.from_file(str(ROOT / "pages" / file), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, PASSWORD)
    return app.run()


def page_text(app: AppTest) -> str:
    """Markdown values plus st.html bodies: a summary with sources (A16) draws its bullets as HTML, not markdown."""
    return " ".join([m.value for m in app.markdown] + [h.proto.body for h in app.get("html")])


@pytest.mark.parametrize("login_name", ["gt001", "ch002", "rs003"])
def test_ai_page_gets_the_logged_in_persona(login_name):
    app = lane_a_page(login_name, "6_AI.py")
    assert not app.exception and not app.error
    assert app.session_state["persona_code"] == login_name.upper()
    assert "The team is active." not in page_text(app)                         # A10: nothing is written on page load
    app.button(key="page_generate").click().run()
    assert not app.exception and not app.error
    assert "The team is active." in page_text(app)


@pytest.mark.parametrize("login_name,file", [("ds005", "6_AI.py"), ("ts003", "6_AI.py"),
                                             ("as003", "6_AI.py"),
                                             ("ch002", "7_Admin.py")])
def test_ai_and_admin_blocked_for_other_roles(login_name, file):
    app = lane_a_page(login_name, file)
    assert app.error[0].value == "This page is not available for your role."


def test_admin_0730_job_builds_the_checklist():
    app = lane_a_page("gt001", "7_Admin.py")
    assert not app.exception
    assert not visits.my_day("DS005")["built"]
    app.button(key="job_0730").click().run()
    assert not app.exception and app.success[0].value == "Run 07:30 job done"
    assert visits.my_day("DS005")["built"]


# ---------------------------------------------------------------- the shell (design "Direction F"): top bar, tab row, assistant button
def shell_html(app: AppTest) -> str:
    return " ".join(h.proto.body for h in app.get("html"))


@pytest.mark.parametrize("login_name", MENUS)
def test_the_tab_row_lists_the_pages_of_the_role_and_the_sidebar_menu_is_gone(login_name):
    app = log_in(login_name)
    assert not app.exception
    expected = [auth.PAGES[key][1] for key in MENUS[login_name]]
    tabs = [link.proto.label for link in app.get("page_link")][:len(expected)]     # the tab row comes first; a page may add links
    assert tabs == expected
    assert "[data-testid=\"stSidebar\"]" in shell_html(app) and not app.sidebar.children


def test_the_top_bar_names_the_app_the_demo_time_and_the_user():
    html = shell_html(header_app("ts003"))
    assert "Smart Route-to-Market" in html and "General Trade · Sales" in html and "DEMO DATA · 10 Dec 2026, 12:00 IST" in html
    assert "Kiran Naik" in html and "TSE · TS003" in html and "KN" in html


def test_the_assistant_button_is_on_every_role_and_says_so_until_the_panel_exists(monkeypatch):
    from pathlib import Path
    for login_name in ("gt001", "ds005"):
        app = header_app(login_name)
        assert not app.exception and "asst_fab" in shell_html(app) and "Smart RTM Assistant" in shell_html(app)
    if not (ROOT / "ai" / "assistant_panel.py").exists():
        calls = []
        monkeypatch.setattr(ui.st, "caption", lambda text, **kw: calls.append(text))
        ui._assistant_body({"persona_code": "GT001"})
        assert calls == [ui.ASSISTANT_PENDING]


def test_the_assistant_body_is_called_with_the_user_and_the_asst_key_prefix(monkeypatch):
    import sys
    import types
    seen = []
    stub = types.ModuleType("ai.assistant_panel")
    stub.render_assistant_body = lambda user, key_prefix, chat_only: seen.append(
        (user["persona_code"], key_prefix, chat_only))
    stub.reply_to = lambda viewer, question: seen.append(("reply_to", viewer, question))     # the suggested-question chips call this
    monkeypatch.setitem(sys.modules, "ai.assistant_panel", stub)
    ui._assistant_body({"persona_code": "GT001"})                  # no role: no chips are drawn, nothing is asked
    assert seen == [("GT001", "asst", True)]                # the floating button asks for the chat-only panel


def test_the_chips_are_drawn_before_the_chat_and_get_the_panels_reply_to(monkeypatch):
    import sys
    import types
    seen = []
    stub = types.ModuleType("ai.assistant_panel")
    stub.render_assistant_body = lambda user, key_prefix, chat_only: seen.append("chat")
    stub.reply_to = lambda viewer, question: None
    monkeypatch.setitem(sys.modules, "ai.assistant_panel", stub)
    monkeypatch.setattr(ui, "suggestion_chips", lambda user, reply_to: seen.append(("chips", user["role"], reply_to is stub.reply_to)))
    ui._assistant_body({"persona_code": "GT001", "role": "GT"})
    assert seen == [("chips", "GT", True), "chat"]


def test_no_ai_tab_in_the_menu_or_the_tab_row_for_any_role():
    assert "ai" not in auth.PAGES and not [t for _, t, _ in auth.PAGES.values() if t == "AI"]
    for role in auth.EVERYONE:
        assert "ai" not in auth.menu_for(role)
    for login_name in ("gt001", "ch002", "rs003", "as003", "ts003", "ds005"):          # one login of each of the six roles
        app = log_in(login_name)
        assert not app.exception
        links = [(link.proto.label, getattr(link.proto, "page", "")) for link in app.get("page_link")]
        assert not [1 for label, page in links if label == "AI" or "6_AI" in page], login_name


def test_no_lane_b_file_sends_people_to_the_ai_page():
    files = [ROOT / "app.py", *sorted((ROOT / "core").glob("*.py")),
             *[p for p in sorted((ROOT / "pages").glob("*.py")) if p.name not in ("6_AI.py", "7_Admin.py")]]
    assert [f.name for f in files if "6_AI" in f.read_text(encoding="utf-8")] == []
