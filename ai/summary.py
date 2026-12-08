"""Executive summary for a leader (CONTRACT 3.10): numbers from the scoped views -> LLM bullets -> number guard -> cache."""
import json
import logging
import re

from ai import guard, llm
from core import db
from engine import clock
from engine._util import fetch, fetch_one, insert_once, next_id
from engine.errors import AIError, NotAllowed, NotFound

log = logging.getLogger("ai.summary")
LEADER_ROLES = ("GT", "CH", "RSM", "ASM")
SYSTEM = ("You write a short executive summary for a sales leader. Use ONLY the numbers in the JSON, copied exactly. "
          "Never calculate, round, estimate or invent a number. Name only DSRs and TSEs, by their code (for example "
          "DS008); never name managers or any other code. A number about a person must be that person's own number. "
          "Do not give reasons or causes: the data has none.")
FALLBACK_NOTICE = "Auto-generated from data, AI summary unavailable."
REFRESH_FAILED_NOTICE = "The AI could not refresh the summary, so the saved one is shown."
TEMPLATE = "template"        # AI_SUMMARY.provider of a fallback summary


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
    text = ("Write 3 to 5 bullet points for this leader: what happened and what to do next. "
            "Mention the DSRs and TSEs that stand out (low target days, high invalid visits, mock GPS, low sales). "
            "Each bullet is one sentence and starts with '- '. Use only numbers from the JSON. A bullet that names "
            "a DSR or TSE may use only that person's own numbers, the team numbers and the target; a bullet that names "
            "nobody may use only the team numbers and the target.\n\n"
            f"JSON:\n{json.dumps(numbers, indent=1)}")
    if rejected:
        text += f"\n\nYour last answer was rejected: {rejected}. Rewrite it without these problems."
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
    """Ask the LLM twice at most; return bullets that pass the per-entity number check, else raise AIError."""
    rejected = None
    for _ in range(2):
        bullets = _bullets(llm.complete(_prompt(numbers, rejected), SYSTEM))
        bad = guard.unknown_pairs(bullets, numbers)
        if 3 <= len(bullets) <= 5 and not bad:
            return bullets
        rejected = "; ".join(bad) or "wrong number of bullets, need 3 to 5"
    raise AIError("The AI text failed the number checks, so it was not used.")


def fallback_bullets(numbers: dict) -> list:
    """Deterministic bullets from the numbers (no LLM); every number is the right person's or a team number."""
    team, dsrs, out = numbers["team"], numbers["dsrs"], []
    if team["dsr_working_days"]:
        out.append(f"Team: DSRs met the {numbers['dsr_target_pct']}% daily target on {team['dsr_target_met_days']} of "
                   f"{team['dsr_working_days']} working days ({team['dsr_target_days_pct']}%).")
    if team["visits"]:
        out.append(f"Team: {team['invalid_visits']} of {team['visits']} visits were invalid ({team['invalid_pct']}%), "
                   f"{team['mock_gps_visits']} of them on mock GPS.")
    out.append(f"Team: plans pending approval {team['plans_pending']}, open escalations {team['open_escalations']}.")
    worked = sorted((c for c, d in dsrs.items() if d["working_days"] and d["target_days_pct"] is not None),
                    key=lambda c: (dsrs[c]["target_days_pct"], c))
    if worked:
        d = dsrs[worked[0]]
        out.append(f"{worked[0]} had the lowest target rate: {d['target_met_days']} of {d['working_days']} working days "
                   f"({d['target_days_pct']}%).")
    invalid = sorted((c for c, d in dsrs.items() if d["invalid_visits"]),
                     key=lambda c: (-(dsrs[c]["invalid_pct"] or 0), -dsrs[c]["invalid_visits"], c))
    if invalid:
        d = dsrs[invalid[0]]
        out.append(f"{invalid[0]} had the most invalid visits: {d['invalid_visits']} of {d['visits']} "
                   f"({d['invalid_pct']}%), {d['mock_gps_visits']} on mock GPS.")
    return out


def _cached(viewer: str, day: str):
    row = fetch_one("SELECT bullets, numbers, provider, generated_at FROM APP.AI_SUMMARY WHERE persona_code = ? "
                    "AND summary_date = CAST(? AS DATE)", [viewer, day])
    if row is None:
        return None
    fallback = row["provider"] == TEMPLATE
    return {"bullets": json.loads(row["bullets"]), "numbers": json.loads(row["numbers"]),
            "generated_at": row["generated_at"], "cached": True, "fallback": fallback,
            "notice": FALLBACK_NOTICE if fallback else None}


def _store(viewer: str, day: str, bullets: list, numbers: dict, provider: str) -> dict:
    """Replace the (viewer, day) AI_SUMMARY row (latest wins) and return the ai_summary result."""
    stamp, fallback = clock.now(), provider == TEMPLATE
    db.execute("DELETE FROM APP.AI_SUMMARY WHERE persona_code = ? AND summary_date = CAST(? AS DATE)", [viewer, day])
    insert_once("APP.AI_SUMMARY", {
        "summary_id": next_id("SM", "APP.AI_SUMMARY", "summary_id"), "persona_code": viewer, "summary_date": day,
        "bullets": json.dumps(bullets), "numbers": json.dumps(numbers), "provider": provider,
        "generated_at": stamp}, ["persona_code", "summary_date"])
    return {"bullets": bullets, "numbers": numbers, "generated_at": stamp, "cached": False, "fallback": fallback,
            "notice": FALLBACK_NOTICE if fallback else None}


def ai_summary(viewer_code: str, refresh: bool = False) -> dict:
    """3-5 bullets for a leader, cached per (viewer, demo day). Leaders only.

    When the AI fails or its text fails the number checks, a labelled template summary is returned (fallback=True) and
    cached; a saved real summary is never replaced by it. Refresh retries the AI.
    """
    me = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if me["role"] not in LEADER_ROLES:
        raise NotAllowed("The executive summary is for leaders only")
    day = clock.today()
    saved = _cached(viewer_code, day)
    if saved and not refresh:
        return saved
    numbers = compute_numbers(viewer_code)
    try:
        bullets = _generate(numbers)
    except AIError as err:
        log.warning("AI summary for %s not used: %s", viewer_code, err)
        if saved and not saved["fallback"]:
            return {**saved, "notice": REFRESH_FAILED_NOTICE}
        return _store(viewer_code, day, fallback_bullets(numbers), numbers, TEMPLATE)
    return _store(viewer_code, day, bullets, numbers, llm.provider_name())
