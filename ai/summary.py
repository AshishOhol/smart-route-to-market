"""Executive summary for a leader (CONTRACT 3.10, A10).

Code writes every fact bullet (names, numbers, metrics) from engine/kpi.py and the scoped views, so the summary shows
the same numbers as the dashboard. The model writes only short action lines: no digits, no codes, no names. The number
guard still checks the fact bullets, a labelled template (facts only) is the fallback, and the result is cached.
"""
import json
import logging
import re
from itertools import groupby

from ai import guard, llm
from core import db
from engine import clock, kpi, verify
from engine._util import fetch, fetch_one, insert_once, next_id
from engine.errors import AIError, NotAllowed, NotFound

log = logging.getLogger("ai.summary")
LEADER_ROLES = ("GT", "CH", "RSM", "ASM")
SYSTEM = ("You write short action lines for a sales leader. Each line is one short sentence telling the leader what "
          "to do next, in plain words. Never write a digit or a number. Never write a person code, a person name or a "
          "place name. Do not give reasons or causes: the data has none.")
FALLBACK_NOTICE = "Auto-generated from data, AI summary unavailable."
REFRESH_FAILED_NOTICE = "The AI could not refresh the summary, so the saved one is shown."
TEMPLATE = "template"        # AI_SUMMARY.provider of a fallback summary (facts only)
MAX_ACTIONS = 3
ALLOWED_CAPS = {"GPS", "DSR", "DSRs", "TSE", "TSEs", "ASM", "ASMs", "RSM", "RSMs", "GT", "KPI", "SKU"}


def _pct(part, whole):
    return round(100 * part / whole) if whole else None


def _p(fraction):
    """A fraction as percent with one decimal (0.8154 -> 81.5); None stays None."""
    return None if fraction is None else round(100 * float(fraction), 1)


def _month_start(day: str) -> str:
    return day[:8] + "01"


# ---------------------------------------------------------------- numbers
def _score_fields(row: dict) -> dict:
    """The score numbers of one person as the dashboard shows them (engine/kpi.py), percent with one decimal."""
    pts = row.get("score_trend_pts")
    out = {"name": row["persona_name"], "score_pct": _p(row["score_pct"]), "score_trend": row.get("score_trend"),
           "score_trend_pts": None if pts is None else round(float(pts), 1),
           "score_trend_abs": None if pts is None else round(abs(float(pts)), 1),
           "completion_done_pct": _p(row.get("completion_done_pct"))}
    if row.get("score_days") is not None:
        out["score_days_met"], out["score_days"] = int(row["score_days_met"]), int(row["score_days"])
    return out


def _quality(viewer: str, start: str, end: str) -> dict:
    """Per DSR, month to date: visits, invalid visits, mock GPS visits."""
    rows = fetch(
        "SELECT q.persona_code AS code, SUM(q.visits) AS visits, SUM(q.invalid) AS invalid, "
        "SUM(q.invalid_mock) AS mock FROM APP.V_VISIT_QUALITY q JOIN APP.V_SCOPE s ON s.persona_code = q.persona_code "
        "WHERE s.viewer_code = ? AND q.role = 'DSR' AND q.visit_date >= CAST(? AS DATE) AND q.visit_date <= CAST(? AS DATE) "
        "GROUP BY q.persona_code", [viewer, start, end])
    return {r["code"]: {"visits": int(r["visits"] or 0), "invalid_visits": int(r["invalid"] or 0),
                        "invalid_pct": _pct(r["invalid"] or 0, r["visits"] or 0), "mock_gps_visits": int(r["mock"] or 0)}
            for r in rows}


def _sales(viewer: str, start: str) -> dict:
    rows = fetch("SELECT m.persona_code AS code, m.achievement_pct FROM APP.V_SALES_MTD m "
                 "JOIN APP.V_SCOPE s ON s.persona_code = m.persona_code "
                 "WHERE s.viewer_code = ? AND m.month_start = CAST(? AS DATE)", [viewer, start])
    return {r["code"]: None if r["achievement_pct"] is None else round(100 * float(r["achievement_pct"])) for r in rows}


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


def compute_numbers(viewer_code: str) -> dict:
    """All numbers the summary may quote, scoped to the viewer. Scores come from engine/kpi.py (completed days)."""
    today = clock.today()
    start = _month_start(today)
    me = kpi.kpi_summary(viewer_code)
    quality, sales = _quality(viewer_code, start, today), _sales(viewer_code, start)
    dsrs = {}
    for row in kpi.kpi_people(viewer_code, "DSR"):
        dsrs[row["persona_code"]] = {**_score_fields(row), **quality.get(row["persona_code"], {}),
                                     "sales_achievement_pct": sales.get(row["persona_code"])}
    reports = {r["persona_code"]: {**_score_fields(r), "role": r["role"]} for r in kpi.kpi_by_report(viewer_code)}
    pace = kpi.behind_pace(viewer_code)
    for row in pace:
        dsrs.setdefault(row["persona_code"], {"name": row["persona_name"]}).update(
            {"visits_today": int(row["genuine_visits"]), "expected_visits_today": row["expected_genuine"]})
    visits = sum(d.get("visits", 0) for d in dsrs.values())
    invalid = sum(d.get("invalid_visits", 0) for d in dsrs.values())
    team = {**{k: v for k, v in _score_fields(me).items() if k != "name"},
            "scored_reports": me.get("score_from"), "dsr_count": me["dsr_count"],
            "dsrs_below_target": sum(1 for d in dsrs.values() if d.get("score_pct") is not None
                                     and d["score_pct"] < round(100 * float(me["score_target_pct"]), 1)),
            "dsrs_scored": sum(1 for d in dsrs.values() if d.get("score_pct") is not None),
            "visits": visits, "invalid_visits": invalid, "invalid_pct": _pct(invalid, visits),
            "mock_gps_visits": sum(d.get("mock_gps_visits", 0) for d in dsrs.values()),
            "dsrs_behind_pace": len(pace)}
    open_row = fetch_one("SELECT open_escalations, pending_plans FROM APP.V_KPI_OPEN WHERE persona_code = ?", [viewer_code])
    team.update({"plans_pending": int(open_row["pending_plans"] or 0), "open_escalations": int(open_row["open_escalations"] or 0)})
    return {"period": f"{start} to {today}", "score_through": me["score_through"],
            "score_target_pct": round(100 * float(me["score_target_pct"]), 1), "team": team, "reports": reports,
            "dsrs": dsrs, "tses": _tse_numbers(viewer_code, start, today)}


# ---------------------------------------------------------------- fact bullets (code)
def _who(code: str, entry: dict) -> str:
    return f"{code} ({entry['name']})"


def _score_bullet(numbers: dict) -> str:
    team, target = numbers["team"], f"{numbers['score_target_pct']:g}"
    if team["score_pct"] is None:
        return "No completed working day yet, so there is no score."
    state = "above" if team["score_pct"] >= numbers["score_target_pct"] else "below"
    text = f"Team score {team['score_pct']}% of days at target, {state} the {target}% target"
    if team.get("score_days") is not None:
        text += f" ({team['score_days_met']} of {team['score_days']} completed working days)"
    elif team.get("scored_reports"):
        text += " (average of the scores directly under you)"
    if team.get("score_trend") in ("up", "down"):
        text += f", {team['score_trend']} {team['score_trend_abs']} points since the previous day"
    elif team.get("score_trend") == "flat":
        text += f", about flat ({team['score_trend_abs']} points) since the previous day"
    return text + "."


def _lowest(group: dict):
    """(code, entry) with the lowest score in the group, ties by code; None when nobody has a score."""
    scored = sorted((c for c, e in group.items() if e.get("score_pct") is not None), key=lambda c: (group[c]["score_pct"], c))
    return (scored[0], group[scored[0]]) if scored else None


def _lowest_bullets(numbers: dict) -> list:
    out, reports, dsrs = [], numbers["reports"], numbers["dsrs"]
    low_report, low_dsr = _lowest(reports), _lowest(dsrs)
    if low_report and low_report[0] not in dsrs:
        code, e = low_report
        out.append(f"Lowest score directly under you: {_who(code, e)} at {e['score_pct']}%.")
    if low_dsr:
        code, e = low_dsr
        days = f", {e['score_days_met']} of {e['score_days']} days at target" if e.get("score_days") else ""
        out.append(f"Lowest DSR: {_who(code, e)} at {e['score_pct']}%{days}.")
    return out


def _quality_bullet(numbers: dict):
    team, dsrs = numbers["team"], numbers["dsrs"]
    if not team["visits"]:
        return None
    text = (f"{team['invalid_visits']} of {team['visits']} visits were invalid ({team['invalid_pct']}%), "
            f"{team['mock_gps_visits']} of them on mock GPS")
    worst = sorted((c for c, d in dsrs.items() if d.get("invalid_visits")),
                   key=lambda c: (-(dsrs[c]["invalid_pct"] or 0), -dsrs[c]["invalid_visits"], c))
    if worst:
        d = dsrs[worst[0]]
        text += f"; most at {_who(worst[0], d)}: {d['invalid_visits']} of {d['visits']} ({d['invalid_pct']}%)"
    return text + "."


def _c(group: str, row, metric: str, shown, frag, col=None, **ctx) -> dict:
    """One figure used in a fact bullet: where it sits (source group, row, column), how to re-compute it, and its text."""
    return {"group": group, "row": row, "col": col or metric, "metric": metric, "shown": shown, "frag": str(frag), "ctx": ctx}


def _score_cells(numbers: dict, viewer) -> list:
    team = numbers["team"]
    if team["score_pct"] is None:
        return []
    cells = [_c("team", viewer, "score_pct", team["score_pct"], f"{team['score_pct']}%")]
    if team.get("score_days") is not None:
        frag = f"{team['score_days_met']} of {team['score_days']}"
        cells += [_c("team", viewer, "score_days_met", team["score_days_met"], frag),
                  _c("team", viewer, "score_days", team["score_days"], frag)]
    if team.get("score_trend") in ("up", "down", "flat"):
        cells.append(_c("team", viewer, "score_trend_pts", team["score_trend_pts"], team["score_trend_abs"]))
    return cells


def _lowest_cells(numbers: dict) -> list:
    """Cells of the 'lowest score' bullets, in the same order and under the same conditions as _lowest_bullets."""
    out, reports, dsrs = [], numbers["reports"], numbers["dsrs"]
    low_report, low_dsr = _lowest(reports), _lowest(dsrs)
    if low_report and low_report[0] not in dsrs:
        code, e = low_report
        out.append([_c("reports", code, "score_pct", e["score_pct"], f"{e['score_pct']}%")])
    if low_dsr:
        code, e = low_dsr
        cells = [_c("dsr_score", code, "score_pct", e["score_pct"], f"{e['score_pct']}%")]
        if e.get("score_days"):
            frag = f"{e['score_days_met']} of {e['score_days']}"
            cells += [_c("dsr_score", code, "score_days_met", e["score_days_met"], frag),
                      _c("dsr_score", code, "score_days", e["score_days"], frag)]
        out.append(cells)
    return out


def _quality_cells(numbers: dict, viewer) -> list:
    team, dsrs = numbers["team"], numbers["dsrs"]
    cells = [_c("quality_team", viewer, "invalid_visits", team["invalid_visits"], team["invalid_visits"]),
             _c("quality_team", viewer, "visits", team["visits"], team["visits"]),
             _c("quality_team", viewer, "invalid_pct", team["invalid_pct"], f"{team['invalid_pct']}%"),
             _c("quality_team", viewer, "mock_gps_visits", team["mock_gps_visits"], team["mock_gps_visits"])]
    worst = sorted((c for c, d in dsrs.items() if d.get("invalid_visits")),
                   key=lambda c: (-(dsrs[c]["invalid_pct"] or 0), -dsrs[c]["invalid_visits"], c))
    if worst:
        d = dsrs[worst[0]]
        cells += [_c("quality_dsr", worst[0], "invalid_visits", d["invalid_visits"], f"{d['invalid_visits']} of {d['visits']}"),
                  _c("quality_dsr", worst[0], "visits", d["visits"], f"{d['invalid_visits']} of {d['visits']}"),
                  _c("quality_dsr", worst[0], "invalid_pct", d["invalid_pct"], f"{d['invalid_pct']}%")]
    return cells


def fact_items(numbers: dict, viewer=None) -> list:
    """3 to 5 (bullet text, [cells]) pairs: the fact bullets with the figures each one uses. `viewer` is the row of team figures."""
    team, items = numbers["team"], [(_score_bullet(numbers), _score_cells(numbers, viewer))]
    lowest = _lowest_bullets(numbers)
    items += list(zip(lowest, _lowest_cells(numbers)))
    quality = _quality_bullet(numbers)
    if quality:
        items.append((quality, _quality_cells(numbers, viewer)))
    items.append((f"Open items: plans pending approval {team['plans_pending']}, open escalations {team['open_escalations']}.",
                  [_c("open", viewer, "pending_plans", team["plans_pending"], team["plans_pending"]),
                   _c("open", viewer, "open_escalations", team["open_escalations"], team["open_escalations"])]))
    behind = sorted(c for c, d in numbers["dsrs"].items() if "visits_today" in d)
    if behind and len(items) < 5:
        d = numbers["dsrs"][behind[0]]
        more = f" ({team['dsrs_behind_pace']} DSRs in all)" if len(behind) > 1 else ""
        cells = [_c("pace", behind[0], "genuine_today", d["visits_today"], d["visits_today"]),
                 _c("pace", behind[0], "expected_genuine", d["expected_visits_today"], d["expected_visits_today"])]
        if more:
            cells.append(_c("pace_team", viewer, "dsrs_behind_pace", team["dsrs_behind_pace"], f"{team['dsrs_behind_pace']} DSRs"))
        items.append((f"{_who(behind[0], d)} is behind the usual pace today: {d['visits_today']} visits against about "
                      f"{d['expected_visits_today']} expected{more}.", cells))
    return items[:5]


def fact_bullets(numbers: dict) -> list:
    """3 to 5 deterministic bullets from the numbers; every number is the named person's own or a team number."""
    return [text for text, _cells in fact_items(numbers)]


fallback_bullets = fact_bullets      # the labelled template summary is the fact bullets alone


# ---------------------------------------------------------------- provenance: sources and pointers (CONTRACT 3.10 A16)
GROUPS = {   # group -> (view the figure comes from, one plain sentence)
    "team": ("V_KPI_SUMMARY", "Your team's score: days at target on completed working days, an average of the scores directly under you; the trend is the change since the previous completed day."),
    "reports": ("V_KPI_BY_REPORT", "Score of the person directly under you with the lowest score (same definition as the team score)."),
    "dsr_score": ("V_KPI_SUMMARY", "Score of the DSR with the lowest score: completed working days with genuine visits of at least the daily target share of the plan."),
    "quality_team": ("V_KPI_QUALITY", "Visits this month by the DSRs in your team, how many were invalid (outside 100 m, under 3 minutes or mock GPS) and how many used mock GPS."),
    "quality_dsr": ("V_KPI_QUALITY", "Visits this month of the DSR with the highest share of invalid visits."),
    "open": ("V_KPI_OPEN", "Plans waiting for approval and escalations still open, for your whole team now."),
    "pace": ("V_DSR_DAY", "Genuine visits so far today against the number expected by now (target share of the day's plan, spread over the working window)."),
    "pace_team": ("V_DSR_DAY", "DSRs in your team who are behind the usual pace now."),
}
SOURCE_ROWS = 6


def _verified_label(result: dict) -> str:
    return "not_verified" if result["status"] == "error" else result["kind"]


def pointer_status(results: list) -> str:
    """A18: 'mismatch' when a figure disagrees with the re-computation, 'not_verified' when the checker failed, else 'ok'."""
    if any(r["status"] == "mismatch" for r in results):
        return "mismatch"
    return "not_verified" if any(r["status"] == "error" for r in results) else "ok"


def _build_source(number: int, group: str, entries: list) -> dict:
    """One source dict from the (cell, result) pairs of a group. Tier certified only when every figure was re-computed."""
    view, logic = GROUPS[group]
    results = [r for _c, r in entries]
    label = verify.reconciled_label(results)
    rows = {}
    for cell, _r in entries:
        rows.setdefault(cell["row"], {"persona_code": cell["row"]})[cell["col"]] = cell["shown"]
    columns = ["persona_code"] + list(dict.fromkeys(c["col"] for c, _r in entries))
    return {"id": f"S{number}", "tier": "certified" if label in (verify.INDEPENDENT, verify.REDERIVED) else "rule",
            "path": "rule", "view": view, "base_tables": verify.view_tables(view), "logic": logic, "sql": None,
            "guide_file": None, "checked": True, "reconciled": label, "columns": columns, "row_key": "persona_code",
            "rows": list(rows.values())[:SOURCE_ROWS]}


def provenance(viewer: str, items: list) -> tuple:
    """(sources, pointers) for the fact bullets. Every figure goes through engine/verify.py.

    A18: every pointer is kept and carries `status`: 'ok' (re-computed and equal), 'mismatch' (the checker disagrees: the
    pointer stays visible with that status and one line is logged) or 'not_verified' (the checker itself failed, logged).
    The bullet text never changes. Never raises: the summary must not depend on the checker working.
    """
    try:
        facts = verify.Facts()
    except Exception as err:                       # the whole checker is down: every pointer says not verified
        log.warning("AI summary for %s: the checker could not start: %s: %s", viewer, type(err).__name__, err)
        facts = None
    numbered, entries, pointers = {}, {}, []
    for bullet, (_text, cells) in enumerate(items):
        for (frag, _grp), group in groupby(cells, key=lambda c: (c["frag"], c["group"])):
            checked = []
            for cell in group:
                res = (verify.check(facts, cell["row"], cell["metric"], cell["shown"], **cell["ctx"]) if facts else
                       {"status": "error", "kind": verify.METRICS[cell["metric"]][0], "expected": None})
                checked.append((cell, res))
                entries.setdefault(cell["group"], []).append((cell, res))
                numbered.setdefault(cell["group"], len(numbered) + 1)
            status = pointer_status([r for _c2, r in checked])
            if status == "mismatch":
                log.warning("AI summary for %s: pointer '%s' on bullet %d kept with status mismatch", viewer, frag, bullet)
            pointers.append({"bullet": bullet, "text": frag, "source_id": f"S{numbered[checked[0][0]['group']]}",
                             "cells": [{"row": c["row"], "col": c["col"], "verified": _verified_label(r)} for c, r in checked],
                             "status": status})
    sources = [_build_source(numbered[g], g, entries[g]) for g in sorted(numbered, key=numbered.get)]
    return sources, pointers


# ---------------------------------------------------------------- action lines (model)
MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def _prompt(facts: list, rejected=None) -> str:
    text = ("These facts are already written. Write 1 to 3 short action lines for the leader: what to do next. "
            "Each line is one sentence and starts with '- '. No digits, no numbers, no person codes, no names, "
            "do not repeat the facts.\n\nFacts:\n" + "\n".join(f"- {f}" for f in facts))
    if rejected:
        text += f"\n\nYour last answer was rejected: {rejected}. Rewrite it without these problems."
    return text


def _line_problem(line: str):
    """Why an action line is not allowed (digit, code, a name or an unknown capitalised word), else None."""
    if guard.CODE.search(line):
        return "it contains a code"
    if re.search(r"\d", line):
        return "it contains a digit"
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", line)
    for word in words[1:]:
        if (word[0].isupper() or word.isupper()) and word not in ALLOWED_CAPS:
            return f"it contains the name or capitalised word {word}"
    return None


def _bullets(text: str) -> list:
    """Bullet lines of an LLM answer: fences removed; intro lines ignored; '1.', '-', '*' prefixes stripped."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
    marked = [ln for ln in lines if MARKER.match(ln)]
    keep = marked or [ln for ln in lines if not ln.strip().endswith(":")]    # no markers: plain lines, minus intros
    cleaned = [MARKER.sub("", ln).strip() for ln in keep]
    return [ln for ln in cleaned if len(ln) > 3][:5]


def _action_lines(text: str):
    """(valid lines, problems) from the model answer: bullet lines only, intro lines ignored, at most MAX_ACTIONS."""
    valid, problems = [], []
    for line in _bullets(text):
        why = _line_problem(line)
        (problems.append(f"'{line[:40]}' {why}") if why else valid.append(line))
    return valid[:MAX_ACTIONS], problems


def _generate_actions(facts: list) -> list:
    """Ask the model twice at most; return its valid action lines, else raise AIError."""
    rejected = None
    for _ in range(2):
        valid, problems = _action_lines(llm.complete(_prompt(facts, rejected), SYSTEM))
        if valid and not problems:
            return valid
        if valid:                       # keep the clean lines, drop the broken ones
            return valid
        rejected = "; ".join(problems) or "no action line"
    raise AIError("The AI text failed the checks, so it was not used.")


# ---------------------------------------------------------------- cache
def _cached(viewer: str, day: str):
    row = fetch_one("SELECT bullets, numbers, provider, generated_at FROM APP.AI_SUMMARY WHERE persona_code = ? "
                    "AND summary_date = CAST(? AS DATE)", [viewer, day])
    if row is None:
        return None
    fallback = row["provider"] == TEMPLATE
    numbers = json.loads(row["numbers"])
    sources, pointers = numbers.pop("_sources", []), numbers.pop("_pointers", [])      # old rows have neither
    for ptr in pointers:                           # A18: saved before the status field (mismatches were then dropped)
        ptr.setdefault("status", "not_verified" if any(c.get("verified") == "not_verified" for c in ptr["cells"]) else "ok")
    return {"bullets": json.loads(row["bullets"]), "numbers": numbers, "sources": sources, "pointers": pointers,
            "generated_at": row["generated_at"], "cached": True, "fallback": fallback,
            "notice": FALLBACK_NOTICE if fallback else None}


def _store(viewer: str, day: str, bullets: list, numbers: dict, provider: str, sources=None, pointers=None) -> dict:
    """Replace the (viewer, day) AI_SUMMARY row (latest wins) and return the ai_summary result.

    sources and pointers (CONTRACT 3.10 A16) are saved inside the numbers JSON under _sources / _pointers (no schema change).
    """
    stamp, fallback = clock.now(), provider == TEMPLATE
    sources, pointers = sources or [], pointers or []
    saved = {**numbers, "_sources": sources, "_pointers": pointers}
    db.execute("DELETE FROM APP.AI_SUMMARY WHERE persona_code = ? AND summary_date = CAST(? AS DATE)", [viewer, day])
    insert_once("APP.AI_SUMMARY", {
        "summary_id": next_id("SM", "APP.AI_SUMMARY", "summary_id"), "persona_code": viewer, "summary_date": day,
        "bullets": json.dumps(bullets), "numbers": json.dumps(saved), "provider": provider,
        "generated_at": stamp}, ["persona_code", "summary_date"])
    return {"bullets": bullets, "numbers": numbers, "sources": sources, "pointers": pointers, "generated_at": stamp,
            "cached": False, "fallback": fallback, "notice": FALLBACK_NOTICE if fallback else None}


def _leader(viewer_code: str) -> None:
    me = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if me["role"] not in LEADER_ROLES:
        raise NotAllowed("The executive summary is for leaders only")


def ai_summary_cached(viewer_code: str):
    """The saved summary for (viewer, demo day) or None. Never calls the LLM, so a page can draw it at once."""
    _leader(viewer_code)
    return _cached(viewer_code, clock.today())


def ai_summary(viewer_code: str, refresh: bool = False) -> dict:
    """Fact bullets (code) + up to 3 action lines (model), cached per (viewer, demo day). Leaders only.

    When the AI fails or its lines fail the checks, a labelled template summary (facts only, fallback=True) is returned
    and cached; a saved real summary is never replaced by it. Refresh retries the AI.
    """
    _leader(viewer_code)
    day = clock.today()
    saved = _cached(viewer_code, day)
    if saved and not refresh:
        return saved
    numbers = compute_numbers(viewer_code)
    items = fact_items(numbers, viewer_code)
    facts = [text for text, _cells in items]
    bad = guard.unknown_pairs(facts, numbers)
    if bad:                                           # our own text failed the guard: a bug, never shown
        raise AIError("The summary numbers did not pass the checks: " + "; ".join(bad))
    try:
        bullets = facts + _generate_actions(facts)
    except AIError as err:
        log.warning("AI summary for %s not used: %s", viewer_code, err)
        if saved and not saved["fallback"]:
            return {**saved, "notice": REFRESH_FAILED_NOTICE}
        sources, pointers = provenance(viewer_code, items)
        return _store(viewer_code, day, facts, numbers, TEMPLATE, sources, pointers)
    sources, pointers = provenance(viewer_code, items)
    return _store(viewer_code, day, bullets, numbers, llm.provider_name(), sources, pointers)
