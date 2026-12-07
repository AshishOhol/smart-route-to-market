"""Executive summary for a leader (CONTRACT 3.10): numbers from the scoped views -> LLM bullets -> number guard -> cache."""
import json
import re

from ai import guard, llm
from core import db
from engine import clock
from engine._util import fetch, fetch_one, insert_once, next_id
from engine.errors import AIError, NotAllowed, NotFound

LEADER_ROLES = ("GT", "CH", "RSM", "ASM")
SYSTEM = ("You write a short executive summary for a sales leader. Use ONLY the numbers in the JSON, copied exactly. "
          "Never calculate, round, estimate or invent a number. Refer to people by their code (for example DS008).")


def _pct(part, whole):
    return round(100 * part / whole) if whole else None


def _month_start(day: str) -> str:
    return day[:8] + "01"


def _dsr_numbers(viewer: str, start: str, end: str) -> dict:
    """Per DSR, month to date: target days, absent days, invalid visits, mock GPS, sales achievement."""
    days = fetch(
        "SELECT d.persona_code AS code, s.persona_name AS name, "
        "SUM(CASE WHEN d.is_working_day AND d.planned > 0 THEN 1 ELSE 0 END) AS working_days, "
        "SUM(CASE WHEN d.target_met THEN 1 ELSE 0 END) AS target_met_days, "
        "SUM(CASE WHEN d.is_working_day THEN 0 ELSE 1 END) AS not_working_days "
        "FROM APP.V_DSR_DAY d JOIN APP.V_SCOPE s ON s.persona_code = d.persona_code "
        "WHERE s.viewer_code = ? AND d.plan_date >= CAST(? AS DATE) AND d.plan_date <= CAST(? AS DATE) "
        "GROUP BY d.persona_code, s.persona_name ORDER BY d.persona_code", [viewer, start, end])
    quality = {r["code"]: r for r in fetch(
        "SELECT q.persona_code AS code, SUM(q.visits) AS visits, SUM(q.invalid) AS invalid, "
        "SUM(q.invalid_mock) AS mock_gps_visits FROM APP.V_VISIT_QUALITY q "
        "JOIN APP.V_SCOPE s ON s.persona_code = q.persona_code "
        "WHERE s.viewer_code = ? AND q.role = 'DSR' AND q.visit_date >= CAST(? AS DATE) AND q.visit_date <= CAST(? AS DATE) "
        "GROUP BY q.persona_code", [viewer, start, end])}
    sales = {r["code"]: r for r in fetch(
        "SELECT m.persona_code AS code, m.achievement_pct FROM APP.V_SALES_MTD m "
        "JOIN APP.V_SCOPE s ON s.persona_code = m.persona_code "
        "WHERE s.viewer_code = ? AND m.month_start = CAST(? AS DATE)", [viewer, start])}
    out = {}
    for r in days:
        q = quality.get(r["code"], {})
        ach = sales.get(r["code"], {}).get("achievement_pct")
        out[r["code"]] = {
            "name": r["name"], "working_days": int(r["working_days"]), "not_working_days": int(r["not_working_days"]),
            "target_met_days": int(r["target_met_days"]),
            "target_days_pct": _pct(r["target_met_days"], r["working_days"]),
            "visits": int(q.get("visits") or 0), "invalid_visits": int(q.get("invalid") or 0),
            "invalid_pct": _pct(q.get("invalid") or 0, q.get("visits") or 0),
            "mock_gps_visits": int(q.get("mock_gps_visits") or 0),
            "sales_achievement_pct": None if ach is None else round(100 * float(ach))}
    return out


def _tse_numbers(viewer: str, start: str, end: str) -> dict:
    rows = fetch(
        "SELECT t.persona_code AS code, s.persona_name AS name, "
        "SUM(CASE WHEN t.is_working_day THEN 1 ELSE 0 END) AS working_days, "
        "SUM(CASE WHEN t.market_day THEN 1 ELSE 0 END) AS market_days "
        "FROM APP.V_TSE_DAY t JOIN APP.V_SCOPE s ON s.persona_code = t.persona_code "
        "WHERE s.viewer_code = ? AND t.plan_date >= CAST(? AS DATE) AND t.plan_date <= CAST(? AS DATE) "
        "GROUP BY t.persona_code, s.persona_name ORDER BY t.persona_code", [viewer, start, end])
    return {r["code"]: {"name": r["name"], "working_days": int(r["working_days"]), "market_days": int(r["market_days"]),
                        "market_day_pct": _pct(r["market_days"], r["working_days"])} for r in rows}


def _open_items(viewer: str) -> dict:
    plans = fetch_one("SELECT COUNT(*) AS n FROM CORE.PLAN_HEADER p JOIN APP.V_SCOPE s ON s.persona_code = p.persona_code "
                      "WHERE s.viewer_code = ? AND p.plan_status = 'Pending'", [viewer])["n"]
    esc = fetch_one("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG e JOIN APP.V_SCOPE s ON s.persona_code = e.subject_persona "
                    "WHERE s.viewer_code = ? AND e.status = 'Open'", [viewer])["n"]
    return {"plans_pending": int(plans), "open_escalations": int(esc)}


def compute_numbers(viewer_code: str) -> dict:
    """All numbers the summary may quote, scoped to the viewer (month to date on the demo clock)."""
    today = clock.today()
    start = _month_start(today)
    dsrs = _dsr_numbers(viewer_code, start, today)
    team = {"dsr_working_days": sum(d["working_days"] for d in dsrs.values()),
            "dsr_target_met_days": sum(d["target_met_days"] for d in dsrs.values()),
            "visits": sum(d["visits"] for d in dsrs.values()),
            "invalid_visits": sum(d["invalid_visits"] for d in dsrs.values()),
            "mock_gps_visits": sum(d["mock_gps_visits"] for d in dsrs.values())}
    team["dsr_target_days_pct"] = _pct(team["dsr_target_met_days"], team["dsr_working_days"])
    team["invalid_pct"] = _pct(team["invalid_visits"], team["visits"])
    team.update(_open_items(viewer_code))
    target = round(100 * float(db.query("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = "
                                        "'DSR_MIN_COMPLETION_PCT'").iloc[0]["value"]))
    return {"period": f"{start} to {today}", "dsr_target_pct": target, "team": team, "dsrs": dsrs,
            "tses": _tse_numbers(viewer_code, start, today)}


def _prompt(numbers: dict, rejected=None) -> str:
    text = ("Write 3 to 5 bullet points for this leader: what happened, why it happened, what to do next. "
            "Mention the people that stand out (low target days, high invalid visits, mock GPS, low sales). "
            "Each bullet is one sentence, starts with '- ', and uses only numbers from the JSON.\n\n"
            f"JSON:\n{json.dumps(numbers, indent=1)}")
    if rejected:
        text += f"\n\nYour last answer used numbers that are not in the JSON: {rejected}. Rewrite without them."
    return text


MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def _bullets(text: str) -> list:
    """Bullet lines of an LLM answer: fences removed; intro lines ignored; '1.', '-', '*' prefixes stripped."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
    marked = [ln for ln in lines if MARKER.match(ln)]
    keep = marked or [ln for ln in lines if not ln.strip().endswith(":")]    # no markers: plain lines, minus intros
    cleaned = [MARKER.sub("", ln).strip() for ln in keep]
    return [ln for ln in cleaned if len(ln) > 3][:5]


def _generate(numbers: dict) -> list:
    """Ask the LLM twice at most; return bullets that pass the number guard, else raise AIError(.numbers)."""
    rejected = None
    for _ in range(2):
        bullets = _bullets(llm.complete(_prompt(numbers, rejected), SYSTEM))
        bad = guard.unknown_numbers(" ".join(bullets), numbers)
        if 3 <= len(bullets) <= 5 and not bad:
            return bullets
        rejected = bad or "(wrong number of bullets, need 3 to 5)"
    err = AIError("The AI text used numbers that are not in the data, so it was not shown. The numbers are below.")
    err.numbers = numbers
    raise err


def _cached(viewer: str, day: str):
    row = fetch_one("SELECT bullets, numbers, generated_at FROM APP.AI_SUMMARY WHERE persona_code = ? "
                    "AND summary_date = CAST(? AS DATE)", [viewer, day])
    if row is None:
        return None
    return {"bullets": json.loads(row["bullets"]), "numbers": json.loads(row["numbers"]),
            "generated_at": row["generated_at"], "cached": True}


def ai_summary(viewer_code: str, refresh: bool = False) -> dict:
    """3-5 bullets for a leader; cached per (viewer, demo day). Leaders only; AIError carries .numbers on failure."""
    me = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if me["role"] not in LEADER_ROLES:
        raise NotAllowed("The executive summary is for leaders only")
    day = clock.today()
    if not refresh:
        hit = _cached(viewer_code, day)
        if hit:
            return hit
    numbers = compute_numbers(viewer_code)
    try:
        bullets = _generate(numbers)
    except AIError as err:
        if not hasattr(err, "numbers"):
            err.numbers = numbers          # LLM down: the page still shows the numbers table
        raise
    stamp = clock.now()
    db.execute("DELETE FROM APP.AI_SUMMARY WHERE persona_code = ? AND summary_date = CAST(? AS DATE)", [viewer_code, day])
    insert_once("APP.AI_SUMMARY", {
        "summary_id": next_id("SM", "APP.AI_SUMMARY", "summary_id"), "persona_code": viewer_code, "summary_date": day,
        "bullets": json.dumps(bullets), "numbers": json.dumps(numbers), "provider": llm.provider_name(),
        "generated_at": stamp}, ["persona_code", "summary_date"])
    return {"bullets": bullets, "numbers": numbers, "generated_at": stamp, "cached": False}
