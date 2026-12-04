"""Login, scope and chat contacts (CONTRACT 3.1). No Streamlit imports."""
import bcrypt

from engine._util import fetch, fetch_one
from engine.errors import NotAllowed, NotFound

ROLE_ORDER = "CASE h.role WHEN 'GT' THEN 0 WHEN 'CH' THEN 1 WHEN 'RSM' THEN 2 WHEN 'ASM' THEN 3 WHEN 'TSE' THEN 4 ELSE 5 END"


def check_login(login_name: str, password: str) -> dict:
    """bcrypt check against USER_ACCOUNT; the same NotAllowed message for a wrong login or password."""
    bad = NotAllowed("Wrong login or password")
    acct = fetch_one("SELECT persona_code, password_hash FROM CORE.USER_ACCOUNT WHERE login_name = ?",
                     [(login_name or "").strip().lower()])
    if acct is None or not password:
        raise bad
    try:
        ok = bcrypt.checkpw(password.encode(), acct["password_hash"].encode())
    except ValueError as err:
        raise bad from err
    if not ok:
        raise bad
    p = fetch_one("SELECT persona_code, persona_name, role, reports_to, asm_code, tse_code, area, email "
                  "FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [acct["persona_code"]])
    p["home_page"] = "My Day" if p["role"] in ("DSR", "TSE") else "Team"
    return p


def scope(viewer_code: str) -> list:
    """V_SCOPE rows for the viewer, self first. Unknown code -> NotFound."""
    rows = fetch(f"SELECT s.persona_code, s.persona_name, s.role, s.reports_to, s.is_self "
                 f"FROM APP.V_SCOPE s JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = s.persona_code "
                 f"WHERE s.viewer_code = ? ORDER BY CASE WHEN s.is_self THEN 0 ELSE 1 END, {ROLE_ORDER}, "
                 f"s.persona_code", [viewer_code])
    if not rows:
        raise NotFound(f"Unknown person {viewer_code}")
    return rows


def chat_contacts(viewer_code: str) -> list:
    """Manager, direct reports and everyone below in the viewer's own scope (no peers)."""
    me = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    out = []
    if me["reports_to"]:
        boss = fetch_one("SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?",
                         [me["reports_to"]])
        out.append({**boss, "relation": "manager"})
    for r in scope(viewer_code):
        if r["is_self"]:
            continue
        rel = "direct_report" if r["reports_to"] == viewer_code else "team_member"
        out.append({"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
                    "relation": rel})
    return out
