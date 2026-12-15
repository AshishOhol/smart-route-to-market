"""Function answers for the assistant: the plain facts answer and the six-part why-answer (CONTRACT 3.14 B, C, D).

Phase 1: sales_performance and attendance_summary have the six parts, for every role (full chain for GT and CH, reduced chain
for the others). The other functions answer with their plain facts. Text is made by templates; no model is called.
Every part is checked by ai/guard.py against the facts it may print (each figure also in its displayed form); a part that
fails is set to null (a why entry is dropped).
"""
import logging

from ai import functions, guard
from engine import executive as ex
from engine import kpi
from engine._util import config_value, fetch_one

log = logging.getLogger("ai.why_parts")

PHASE1 = ("sales_performance", "attendance_summary")
LEADERS = ("GT", "CH")
REDUCED_TEAM = ("This is a reduced chain: it uses your team's KPI figures only; recommended actions and the executive cards are "
                "for the Head of GT and Cluster Heads.")
REDUCED_OWN = ("This is a reduced chain: it uses your own KPI figures only; recommended actions and the executive cards are "
               "for the Head of GT and Cluster Heads.")
CANNOT = "The data shows what happened but not why: "
PARTS = ("what_happened", "why", "business_impact", "recommended_action", "owner", "evidence")


# ---------------------------------------------------------------- guard and formatting
def forms(*items) -> list:
    """Every number in the facts, and each share also as the percentage that is shown (whole and one decimal)."""
    out = []
    for number in guard.numbers_in(list(items)):
        out.append(number)
        if abs(number) <= 3:
            out += [round(number * 100, 1), round(number * 100)]
    return out


def clean(text, allowed: list, label: str):
    """The text when every number in it is allowed, else None (logged)."""
    if text is None:
        return None
    bad = guard.unknown_numbers(text, allowed)
    if bad:
        log.warning("why part '%s' dropped: numbers %s are not in the facts", label, bad)
        return None
    return text


def days(count: int, word: str) -> str:
    """'1 leave day', '3 leave days'."""
    return f"{count} {word} day" + ("" if count == 1 else "s")


def rs(value) -> str:
    """Whole rupees with thousands separators."""
    return f"Rs {ex.n(value)}"


def is_leader(viewer: str) -> bool:
    """True for the Head of GT and Cluster Heads (full chain, actions and cards)."""
    return fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])["role"] in LEADERS


def role_of(viewer: str) -> str:
    return fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])["role"]


def ev(figure: str, value, source: str, window: str) -> dict:
    """One evidence item."""
    return {"figure": figure, "value": value, "source": source, "window": window}


def cannot(checked: str) -> dict:
    """The CONTRACT D entry: the exact first sentence, then what was checked."""
    return {"link": "checked", "tag": "observed", "text": CANNOT + checked}


# ---------------------------------------------------------------- shared pieces
def action_parts(viewer: str):
    """(recommended_action, owner, evidence rows) for a GT or CH viewer from recommended_actions (rank 1), else (None, None, [])."""
    res = functions.recommended_actions(viewer)
    if not res["rows"]:
        return None, None, []
    top = res["rows"][0]
    return top["title"], f"{top['owner_name']} ({top['owner_code']})", [ev("rank_1_action", top["action_id"], "function:recommended_actions", res["window"])]


def finish(name: str, res: dict, viewer: str, parts: dict, allowed: list) -> dict:
    """Guard every part, join them into `answer` and build the ai_ask result."""
    parts["what_happened"] = clean(parts["what_happened"], allowed, "what_happened")
    parts["why"] = [e for e in parts["why"] if clean(e["text"], allowed, "why") is not None] or [cannot(
        "I checked the linked figures for these people and none explains it.")]
    impact = parts["business_impact"]
    if impact and clean(impact["text"], allowed, "business_impact") is None:
        parts["business_impact"] = None
    if parts["recommended_action"] is not None:
        own = guard.numbers_in_text(parts["recommended_action"])          # the engine's own action title: its numbers are its own
        if clean(parts["recommended_action"], allowed + own, "recommended_action") is None:
            parts["recommended_action"] = parts["owner"] = None
    lines = []
    if parts["what_happened"]:
        lines.append("What happened: " + parts["what_happened"])
    lines.append("Why:\n" + "\n".join("- " + e["text"] for e in parts["why"]))
    if parts["business_impact"]:
        text = parts["business_impact"]["text"]
        lines.append("Business impact: " + ("ESTIMATE: " + text if parts["business_impact"]["label"] == "ESTIMATE" else text))
    if parts["recommended_action"]:
        lines.append("Recommended action: " + parts["recommended_action"])
    if parts["owner"]:
        lines.append("Owner: " + parts["owner"])
    if parts["evidence"]:
        lines.append("Evidence: " + "; ".join(f"{e['figure']} {e['value']} ({e['window']})" for e in parts["evidence"]))
    return {"answer": "\n".join(lines), "table": res["rows"], "sql": None, "source": f"function:{name}", "tier": "rule",
            "parts": {k: parts[k] for k in PARTS}}


def counted_gap(f: dict):
    """The business impact of a target not yet reached: the rupees still to invoice (counted, no label); None when met."""
    gap = f["target_value"] - f["invoiced_value"] if f["target_value"] and f["invoiced_value"] is not None else None
    if gap is None or gap <= 0:
        return None, None
    return gap, {"text": f"{rs(gap)} of the target of {rs(f['target_value'])} is still to be invoiced; {rs(f['invoiced_value'])} "
                         "is invoiced so far this month.", "label": None}


def estimate_impact(viewer: str):
    """The card 5 month-end estimate as the business impact (label ESTIMATE) with its facts, or (None, {}) when it has none."""
    card = ex.card_facts(viewer).get("month_end_forecast") or {}
    run, target = card.get("run_rate"), card.get("target")
    if run is None or not target or not card.get("completed"):
        return None, {}
    per = ex.period_for()
    gap = card.get("gap")
    tail = "above the target" if run > target else f"about {rs(gap)} short of it"
    text = (f"At the pace of the {card['completed']} completed working days (to {ex.dm(per['end'])}) the month-end estimate is "
            f"{rs(run)} against a target of {rs(target)}, {tail}.")
    return {"text": text, "label": "ESTIMATE"}, card


# ---------------------------------------------------------------- sales
def sales_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about sales."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader, role = is_leader(viewer), role_of(viewer)
    att, summ, per = functions.attendance_summary(viewer), kpi.kpi_summary(viewer), ex.period_for()
    quality = next((r for r in kpi.kpi_quality(viewer, viewer)), None) or {}
    alert, floor = float(config_value("INVALID_PCT_ALERT", "0.05")), float(config_value("DSR_MIN_COMPLETION_PCT", "0.66"))
    gap, counted = counted_gap(f)
    estimate, card = estimate_impact(viewer) if leader else (None, {})
    a = att["facts"]
    comp, through = summ.get("completion_done_pct"), summ.get("score_through")
    low_comp = comp is not None and comp < floor
    high_invalid = quality.get("invalid_pct") is not None and quality["invalid_pct"] >= alert
    ach = f["achievement_pct"]
    allowed = forms(f, rows, a, {"gap": gap, "done": per["completed"], "days": per["month_days"], "comp": comp, "floor": floor,
                                  "alert": alert, "planned": summ.get("planned_done"), "genuine": summ.get("genuine_done"),
                                  "invalid": quality.get("invalid"), "visits": quality.get("visits"),
                                  "invalid_pct": quality.get("invalid_pct")}, card)
    first = "" if leader else (REDUCED_OWN if role == "DSR" else REDUCED_TEAM) + " "
    what = (first + f"Invoiced so far this month is {rs(f['invoiced_value'])} against a target of {rs(f['target_value'])} "
            f"({ex.pct(ach)} of target), from {f['bills']} bills in {f['billed_outlets']} outlets ({window}).")
    why, evid = [], [ev(k, f[k], "function:sales_performance", window) for k in
                     ("invoiced_value", "target_value", "achievement_pct", "bills", "billed_outlets")]
    if a["absent_days"] > 0 or low_comp or high_invalid:
        why.append({"link": "outcome", "tag": "observed", "text": f"{ex.pct(ach)} of the month's target is invoiced so far this month, "
                    f"with {per['completed']} of {per['month_days']} working days completed (to {ex.dm(per['end'])})."})
        if low_comp:
            why.append({"link": "driver", "tag": "observed", "text": f"Planned visits done: {summ['genuine_done']} of "
                        f"{summ['planned_done']} ({ex.pct(comp)}) on completed days to {ex.dm(through)}; the minimum is {ex.pct(floor)}."})
            evid.append(ev("completion_done_pct", comp, "kpi.kpi_summary", f"completed days to {ex.dm(through)}"))
        if a["absent_days"] > 0:
            why.append({"link": "issue", "tag": "observed", "text": f"{days(a['absent_days'], 'absent')} and {days(a['leave_days'], 'leave')} "
                        f"were recorded this month ({att['window']})."})
            evid += [ev(k, a[k], "function:attendance_summary", att["window"]) for k in ("absent_days", "leave_days")]
            if gap:
                why.append({"link": "issue", "tag": "plausible", "text": "Absent days may be part of the gap: a day without a DSR "
                            "in the field has no visits to bill from. This is an inference, not a counted figure."})
        if high_invalid:
            why.append({"link": "issue", "tag": "observed", "text": f"{quality['invalid']} of {quality['visits']} visits were invalid "
                        f"({ex.pct(quality['invalid_pct'])}), above the alert level of {ex.pct(alert)}."})
            evid.append(ev("invalid_pct", round(quality["invalid_pct"], 4), "kpi.kpi_quality", window))
        weakest = sorted((r for r in rows if r["achievement_pct"] is not None), key=lambda r: (r["achievement_pct"], r["persona_code"]))
        if len(rows) >= 2 and weakest:
            why.append({"link": "entities", "tag": "observed", "text": "Furthest from target: " + ", ".join(
                f"{r['persona_name']} ({r['persona_code']}) {ex.pct(r['achievement_pct'])}" for r in weakest[:3]) + "."})
    else:
        why.append(cannot("I checked absences, invalid visits and plan completion for these people and none explains it."))
    impact = (estimate or counted) if leader else counted
    if impact and impact["label"] == "ESTIMATE":
        evid += [ev(k, card[k], "executive.card_facts(month_end_forecast)", f"completed days to {ex.dm(per['end'])}") for k in ("run_rate", "target")]
    action, owner, extra = action_parts(viewer) if leader else (None, None, [])
    parts = {"what_happened": what, "why": why, "business_impact": impact, "recommended_action": action, "owner": owner,
             "evidence": evid + extra}
    return finish("sales_performance", res, viewer, parts, allowed)


# ---------------------------------------------------------------- attendance
def attendance_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about attendance: the data has no reason for an absence, so the answer is the D case."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader, role = is_leader(viewer), role_of(viewer)
    first = "" if leader else (REDUCED_OWN if role == "DSR" else REDUCED_TEAM) + " "
    top = sorted((r for r in rows if r["absent_days"] > 0), key=lambda r: (-r["absent_days"], r["persona_code"]))[:3]
    what = first + (f"This month there were {days(f['absent_days'], 'absent')}, {days(f['leave_days'], 'leave')} and "
                    f"{f['late_days']} late start" + ("" if f["late_days"] == 1 else "s") + f" ({window}).")
    if role != "DSR":
        what += (f" Today {f['dsrs_working_today']} DSRs are working, {f['dsrs_absent_today']} absent and "
                 f"{f['dsrs_on_leave_today']} on leave.")
    who = (" Most absent days: " + ", ".join(f"{r['persona_name']} ({r['persona_code']}) {r['absent_days']}" for r in top) + ".") if top else ""
    why = [cannot("absences and leave are recorded without a reason. I checked who was absent, who started late and who took leave "
                  "for these people and none of it explains it." + who)]
    evid = [ev(k, f[k], "function:attendance_summary", window) for k in f]
    action, owner, extra = action_parts(viewer) if leader else (None, None, [])
    parts = {"what_happened": what, "why": why, "business_impact": None, "recommended_action": action, "owner": owner,
             "evidence": evid + extra}
    return finish("attendance_summary", res, viewer, parts, forms(f, rows))


# ---------------------------------------------------------------- entry point
def answer(viewer: str, question: str, name: str) -> dict:
    """The ai_ask result for a matched function: six parts for a phase-1 why-question, else the plain facts answer."""
    res = functions.run(name, viewer)
    if functions.is_why(question) and name in PHASE1:
        return sales_why(viewer, res) if name == "sales_performance" else attendance_why(viewer, res)
    return {"answer": functions.plain_answer(res), "table": res["rows"], "sql": None, "source": f"function:{name}", "tier": "rule"}
