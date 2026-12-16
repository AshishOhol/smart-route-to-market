"""Function answers for the assistant: the plain facts answer and the six-part answer (CONTRACT 3.14 B, C, D).

All six functions have the six parts, for every role (full chain for GT and CH, reduced chain for the others). The five
data functions give them for why-questions; recommended_actions gives them on its plain patterns (it has no why route). The
plain question of the other functions still answers with its plain facts. Text is made by templates; no model is called.
Every part is checked by ai/guard.py against the facts it may print (each figure also in its displayed form); a part that
fails is set to null (a why entry is dropped).
"""
import logging

from ai import functions, guard
from engine import executive as ex
from engine import kpi
from engine._util import config_value, fetch_one

log = logging.getLogger("ai.why_parts")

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


def plural(count: int, word: str) -> str:
    """'1 direct report', '2 direct reports'."""
    return f"{count} {word}" + ("" if count == 1 else "s")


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
    return top["title"], f"{top['owner_name']} ({top['owner_code']})", [ev("rank_1_action", top["title"], "function:recommended_actions", res["window"])]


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


# ---------------------------------------------------------------- the KPI links shared by the chains (observed figures only)
def kpi_signals(viewer: str, entity=None) -> dict:
    """The KPI figures the observed links read for `entity` (default the viewer): attendance, score card, invalid share, limits."""
    att, summ, per = functions.attendance_summary(viewer, entity), kpi.kpi_summary(viewer, entity), ex.period_for()
    quality = next((r for r in kpi.kpi_quality(viewer, entity or viewer)), None) or {}
    alert, floor = float(config_value("INVALID_PCT_ALERT", "0.05")), float(config_value("DSR_MIN_COMPLETION_PCT", "0.66"))
    comp = summ.get("completion_done_pct")
    sig = {"att": att, "a": att["facts"], "summ": summ, "quality": quality, "per": per, "alert": alert, "floor": floor, "comp": comp,
           "through": summ.get("score_through"), "low_comp": comp is not None and comp < floor,
           "high_invalid": quality.get("invalid_pct") is not None and quality["invalid_pct"] >= alert}
    sig["any"] = sig["a"]["absent_days"] > 0 or sig["low_comp"] or sig["high_invalid"]
    return sig


def kpi_numbers(sig: dict) -> dict:
    """The numbers the links of kpi_links may print (for the guard)."""
    summ, q, per = sig["summ"], sig["quality"], sig["per"]
    return {"done": per["completed"], "days": per["month_days"], "comp": sig["comp"], "floor": sig["floor"], "alert": sig["alert"],
            "planned": summ.get("planned_done"), "genuine": summ.get("genuine_done"), "invalid": q.get("invalid"),
            "visits": q.get("visits"), "invalid_pct": q.get("invalid_pct")}


def kpi_links(sig: dict, window: str, plausible: bool, who=None) -> tuple:
    """(why entries, evidence) for the completion, absence and invalid-share links that apply; `who` prefixes each text."""
    a, summ, quality, why, evid = sig["a"], sig["summ"], sig["quality"], [], []
    lead = f"{who}: " if who else ""
    if sig["low_comp"]:
        why.append({"link": "driver", "tag": "observed", "text": lead + f"Planned visits done: {summ['genuine_done']} of "
                    f"{summ['planned_done']} ({ex.pct(sig['comp'])}) on completed days to {ex.dm(sig['through'])}; the minimum is {ex.pct(sig['floor'])}."})
        evid.append(ev("completion_done_pct", sig["comp"], "kpi.kpi_summary", f"completed days to {ex.dm(sig['through'])}"))
    if a["absent_days"] > 0:
        why.append({"link": "issue", "tag": "observed", "text": lead + f"{days(a['absent_days'], 'absent')} and {days(a['leave_days'], 'leave')} "
                    f"were recorded this month ({sig['att']['window']})."})
        evid += [ev(k, a[k], "function:attendance_summary", sig["att"]["window"]) for k in ("absent_days", "leave_days")]
        if plausible:
            why.append({"link": "issue", "tag": "plausible", "text": lead + "Absent days may be part of the gap: a day without a DSR "
                        "in the field has no visits to bill from. This is an inference, not a counted figure."})
    if sig["high_invalid"]:
        why.append({"link": "issue", "tag": "observed", "text": lead + f"{quality['invalid']} of {quality['visits']} visits were invalid "
                    f"({ex.pct(quality['invalid_pct'])}), above the alert level of {ex.pct(sig['alert'])}."})
        evid.append(ev("invalid_pct", quality["invalid_pct"], "kpi.kpi_quality", window))
    return why, evid


def lead_in(viewer: str) -> str:
    """The reduced-chain sentence and a space for RSM, ASM, TSE and DSR; '' for the Head of GT and Cluster Heads."""
    role = role_of(viewer)
    return "" if role in LEADERS else (REDUCED_OWN if role == "DSR" else REDUCED_TEAM) + " "


# ---------------------------------------------------------------- sales
def sales_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about sales."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader = is_leader(viewer)
    sig = kpi_signals(viewer)
    per, gap_value, counted = sig["per"], *counted_gap(f)
    estimate, card = estimate_impact(viewer) if leader else (None, {})
    ach = f["achievement_pct"]
    allowed = forms(f, rows, sig["a"], {"gap": gap_value, **kpi_numbers(sig)}, card)
    what = (lead_in(viewer) + f"Invoiced so far this month is {rs(f['invoiced_value'])} against a target of {rs(f['target_value'])} "
            f"({ex.pct(ach)} of target), from {f['bills']} bills in {f['billed_outlets']} outlets ({window}).")
    why, evid = [], [ev(k, f[k], "function:sales_performance", window) for k in
                     ("invoiced_value", "target_value", "achievement_pct", "bills", "billed_outlets")]
    if sig["any"]:
        why.append({"link": "outcome", "tag": "observed", "text": f"{ex.pct(ach)} of the month's target is invoiced so far this month, "
                    f"with {per['completed']} of {per['month_days']} working days completed (to {ex.dm(per['end'])})."})
        links, link_evid = kpi_links(sig, window, bool(gap_value))
        why += links
        evid += link_evid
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
    action, owner, extra = action_by_kpi(viewer, "not_working_share") if leader else (None, None, [])     # an attendance action, else none
    parts = {"what_happened": what, "why": why, "business_impact": None, "recommended_action": action, "owner": owner,
             "evidence": evid + extra}
    return finish("attendance_summary", res, viewer, parts, forms(f, rows))


# ---------------------------------------------------------------- recommended_actions (plain patterns)
def impact_text(fig: dict) -> str:
    """One action figure as 'caption: value' (rupees with Rs, other units after the number)."""
    value = rs(fig["value"]) if fig["unit"] == "INR" else f"{ex.n(fig['value'])} {fig['unit']}"
    return f"{fig['caption']}: {value}" if fig.get("caption") else value


def engine_why(row: dict, allowed: list) -> list:
    """The engine's problem and evidence text of the rank-1 action, each kept only if the guard passes it; else the title alone."""
    entries = (("outcome", row["problem"]), ("driver", row["evidence"]))
    kept = [{"link": link, "tag": "observed", "text": text} for link, text in entries if text and clean(text, allowed, "engine why") is not None]
    return kept or [{"link": "outcome", "tag": "observed", "text": f"Action: {row['title']}"}]


def actions_leader(viewer: str, res: dict) -> dict:
    """The six parts for the Head of GT or a Cluster Head asking for the recommended actions (rank 1 explained)."""
    from engine import actions
    f, window = res["facts"], res["window"]
    top = next(iter(actions.top_actions(viewer, limit=1)), None)
    if top is None:
        parts = {"what_happened": f"There are no recommended actions today ({window}).",
                 "why": [cannot("no recommended action was produced for this team today, so there is no problem or evidence to show.")],
                 "business_impact": None, "recommended_action": None, "owner": None,
                 "evidence": [ev("count", f["count"], "function:recommended_actions", window)]}
        return finish("recommended_actions", res, viewer, parts, forms(f))
    fig = top["expected_impact"]
    own = guard.numbers_in_text(" ".join([top["title"], top["action"], fig.get("caption") or ""]))
    chips = [n for chip in top["chips"] for n in guard.numbers_in_text(chip["text"])]
    allowed = forms(f, {"value": fig["value"]}) + own + chips
    first = f"There {'is' if f['count'] == 1 else 'are'} {f['count']} recommended action{'' if f['count'] == 1 else 's'} today; the first is: {top['title']} ({window})."
    impact = {"text": impact_text(fig), "label": "ESTIMATE" if fig["kind"] == "ESTIMATE" else None}
    evid = [ev("count", f["count"], "function:recommended_actions", window), ev("rank_1_action", top["title"], "actions.top_actions", window),
            ev(fig["key"], fig["value"], "actions.top_actions", window)]
    parts = {"what_happened": first, "why": engine_why(top, allowed), "business_impact": impact, "recommended_action": top["action"],
             "owner": f"{top['owner_name']} ({top['owner_code']})", "evidence": evid}
    return finish("recommended_actions", res, viewer, parts, allowed)


def actions_reduced(viewer: str, res: dict) -> dict:
    """The reduced chain for RSM, ASM, TSE and DSR: the actions are for GT and CH, so the team's KPI figures answer instead."""
    sales = functions.sales_performance(viewer)
    f, window = sales["facts"], sales["window"]
    sig, (gap, counted) = kpi_signals(viewer), counted_gap(f)
    what = (lead_in(viewer) + f"Recommended actions are not shown at your level; this is the KPI picture instead. Invoiced so far this month is {rs(f['invoiced_value'])} against a target of "
            f"{rs(f['target_value'])} ({ex.pct(f['achievement_pct'])} of target) ({window}).")
    links, link_evid = kpi_links(sig, window, False)
    why = links or [cannot("I checked absences, invalid visits and plan completion for these people and none explains it.")]
    evid = [ev("count", res["facts"]["count"], "function:recommended_actions", res["window"])]
    evid += [ev(k, f[k], "function:sales_performance", window) for k in ("invoiced_value", "target_value", "achievement_pct")] + link_evid
    parts = {"what_happened": what, "why": why, "business_impact": counted, "recommended_action": None, "owner": None, "evidence": evid}
    return finish("recommended_actions", res, viewer, parts, forms(f, res["facts"], sig["a"], {"gap": gap, **kpi_numbers(sig)}))


def actions_why(viewer: str, res: dict) -> dict:
    """Six parts for recommended_actions: the rank-1 action explained for GT and CH, the reduced chain for everyone else."""
    return actions_leader(viewer, res) if is_leader(viewer) else actions_reduced(viewer, res)


def action_by_kpi(viewer: str, kpi_name: str) -> tuple:
    """(title, 'Name (CODE)', evidence rows) of the first Top action whose kpi is `kpi_name` (leaders only), else (None, None, [])."""
    res = functions.recommended_actions(viewer)
    row = next((r for r in res["rows"] if r["kpi"] == kpi_name), None)
    if row is None:
        return None, None, []
    return row["title"], f"{row['owner_name']} ({row['owner_code']})", [ev(f"rank_{row['rank']}_action", row["title"], "function:recommended_actions", res["window"])]


# ---------------------------------------------------------------- billing_conversion
def billing_what(viewer: str, f: dict, window: str) -> str:
    """The what_happened text: the above-one sentence, the plain conversion line, or 'nothing ordered'."""
    if not f["ordered_value"]:
        return lead_in(viewer) + f"Nothing is ordered so far this month, so billing conversion cannot be worked out ({window})."
    money = f"Invoiced so far this month is {rs(f['invoiced_value'])} against {rs(f['ordered_value'])} ordered"
    if f["conversion"] > 1:
        return lead_in(viewer) + f"{functions.CONVERSION_ABOVE_ONE} {money} ({window})."
    return lead_in(viewer) + f"{money}, a billing conversion of {ex.pct(f['conversion'])} ({window})."


def billing_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about billing conversion (invoiced / ordered, to confirm with the manager); no action, no owner."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader = is_leader(viewer)
    ordered, invoiced = f["ordered_value"], f["invoiced_value"]
    gap = ordered - invoiced if ordered and invoiced is not None and f["conversion"] is not None and f["conversion"] < 1 else None
    low = sorted((r for r in rows if r["conversion"] is not None), key=lambda r: (r["conversion"], r["persona_code"]))
    shown = []
    if len(rows) >= 2 and low:
        shown.append({"link": "entities", "tag": "observed", "text": "Lowest conversion: " + ", ".join(
            f"{r['persona_name']} ({r['persona_code']}) {ex.pct(r['conversion'])}" for r in low[:3]) + "."})
    if leader and f["outside_app_share"]:
        shown.append({"link": "issue", "tag": "observed", "text": f"{ex.pct(f['outside_app_share'])} of the invoice value so far this month "
                      "is billed outside the app (a counted share, not a cause)."})
    outcome = ({"link": "outcome", "tag": "observed", "text": "Invoiced so far this month is above the ordered value."} if f["conversion"] and f["conversion"] > 1
               else {"link": "outcome", "tag": "observed", "text": f"{ex.pct(f['conversion'])} of the ordered value is invoiced so far this month."})
    why = [outcome] + shown if shown and f["conversion"] is not None else [cannot(
        "I checked invoiced against ordered for each person" + (" and the outside-app share" if leader else "") + " and none explains it.")]
    impact = {"text": f"{rs(gap)} of the ordered value is not invoiced so far this month.", "label": None} if gap else None
    keys = ("ordered_value", "invoiced_value", "conversion") + (("outside_app_share",) if leader and f["outside_app_share"] else ())
    parts = {"what_happened": billing_what(viewer, f, window), "why": why, "business_impact": impact, "recommended_action": None,
             "owner": None, "evidence": [ev(k, f[k], "function:billing_conversion", window) for k in keys]}
    return finish("billing_conversion", res, viewer, parts, forms(f, rows, {"gap": gap}))


# ---------------------------------------------------------------- cluster_performance
def sales_line(f: dict) -> str:
    """'Invoiced so far this month is Rs X against a target of Rs Y (Z of target)', leaving out what is missing."""
    text = f"Invoiced so far this month is {rs(f['invoiced_value'])}"
    if f["target_value"]:
        text += f" against a target of {rs(f['target_value'])} ({ex.pct(f['achievement_pct'])} of target)"
    return text


def cluster_what(viewer: str, res: dict) -> str:
    """The what_happened text of a cluster answer: the team's totals and score, or 'no one below' with the entity's own figure."""
    f, window = res["facts"], res["window"]
    if not res["rows"]:
        own = f" {sales_line(f)} ({window})." if f["invoiced_value"] is not None else ""
        return lead_in(viewer) + res["unavailable"][0] + own
    score = f" and a score of {ex.pct(f['score_pct'])}" if f["score_pct"] is not None else ""
    return lead_in(viewer) + f"{sales_line(f)} for your team, across {plural(f['reports'], 'direct report')}{score} ({window})."


def cluster_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about a team or cluster: the weakest reports, and the KPI links of the weakest one."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader, per = is_leader(viewer), ex.period_for()
    weakest = sorted((r for r in rows if r["achievement_pct"] is not None), key=lambda r: (r["achievement_pct"], r["persona_code"]))
    why, links, link_evid, numbers, a = [], [], [], {}, {}
    if weakest:
        top = weakest[0]
        sig = kpi_signals(viewer, top["persona_code"])
        links, link_evid = kpi_links(sig, window, False, f"{top['persona_name']} ({top['persona_code']})")
        numbers, a = kpi_numbers(sig), sig["a"]
    if links:
        why = [{"link": "outcome", "tag": "observed", "text": f"{ex.pct(f['achievement_pct'])} of the target is invoiced so far this month across "
                f"{plural(f['reports'], 'direct report')}."},
               {"link": "entities", "tag": "observed", "text": "Furthest from target: " + ", ".join(
                   f"{r['persona_name']} ({r['persona_code']}) {ex.pct(r['achievement_pct'])}" for r in weakest[:3]) + "."}] + links
    else:
        why = [cannot("I checked planned-visit completion, invalid visits and absences for the people furthest from target and none explains it.")]
    gap, counted = counted_gap(f)
    estimate, card = estimate_impact(viewer) if leader else (None, {})
    impact = (estimate or counted) if leader else counted
    evid = [ev(k, f[k], "function:cluster_performance", window) for k in ("invoiced_value", "target_value", "achievement_pct", "score_pct", "reports")]
    if impact and impact["label"] == "ESTIMATE":
        evid += [ev(k, card[k], "executive.card_facts(month_end_forecast)", f"completed days to {ex.dm(per['end'])}") for k in ("run_rate", "target")]
    action, owner, extra = action_parts(viewer) if leader else (None, None, [])
    parts = {"what_happened": cluster_what(viewer, res), "why": why, "business_impact": impact, "recommended_action": action, "owner": owner,
             "evidence": evid + link_evid + extra}
    return finish("cluster_performance", res, viewer, parts, forms(f, rows, a, {"gap": gap, **numbers}, card))


# ---------------------------------------------------------------- outlet_coverage
def outlet_drivers(viewer: str, low: dict) -> tuple:
    """(why entries, evidence, numbers) for the TSE with the lowest coverage: market days against working days, and absent days."""
    who = f"{low['persona_name']} ({low['persona_code']})"
    summ = kpi.kpi_summary(viewer, low["persona_code"])
    absent = next((r["absent_days"] for r in kpi.attendance_counts(viewer, persona_codes=[low["persona_code"]])), 0)
    market, working, why, evid = summ.get("tse_market_days"), summ.get("tse_working_days"), [], []
    if working and market is not None and market < working:
        why.append({"link": "driver", "tag": "observed", "text": f"{who} had {market} market days of {working} working days this month."})
        why.append({"link": "issue", "tag": "plausible", "text": "A TSE with fewer market days has fewer visits in which to reach outlets; "
                    "this is an inference, not a counted figure."})
        evid += [ev("tse_market_days", market, "kpi.kpi_summary", "this month"), ev("tse_working_days", working, "kpi.kpi_summary", "this month")]
    if absent > 0:
        why.append({"link": "issue", "tag": "observed", "text": f"{who} has {days(absent, 'absent')} this month."})
        evid.append(ev("absent_days", absent, "kpi.attendance_counts", "this month"))
    return why, evid, {"market": market, "working": working, "absent": absent}


def outlet_impact(f: dict, leader: bool, card: dict):
    """ESTIMATE card-3 sales at risk for a leader when outlets have no TSE in market; else the counted outlets not reached; else None."""
    if leader and card.get("outlets"):
        return {"text": f"{card['outlets']} outlets belong to TSEs with no market day this month (a different group from the outlets counted "
                        f"above); their secondary sales at risk is about {rs(card['at_risk'])} a month. This is a risk, not a loss.",
                "label": "ESTIMATE"}
    if f["outlets_not_reached"]:
        return {"text": f"{f['outlets_not_reached']} outlets have had no genuine TSE visit so far this month.", "label": None}
    return None


def outlet_why(viewer: str, res: dict) -> dict:
    """The six parts for a why-question about outlet coverage (reached / owned, to confirm with the manager)."""
    f, rows, window = res["facts"], res["rows"], res["window"]
    leader, lead = is_leader(viewer), lead_in(viewer)
    if not rows:
        parts = {"what_happened": lead + res["unavailable"][0], "why": [cannot("there is no TSE with outlets in this team, so there is no coverage to explain.")],
                 "business_impact": None, "recommended_action": None, "owner": None, "evidence": []}
        return finish("outlet_coverage", res, viewer, parts, forms(f))
    low = sorted((r for r in rows if r["coverage"] is not None), key=lambda r: (r["coverage"], r["persona_code"]))
    drivers, evid, numbers = outlet_drivers(viewer, low[0]) if low else ([], [], {})
    why = [cannot("I checked market days and absences for the TSE with the lowest coverage and none explains it.")]
    if drivers:
        why = [{"link": "outcome", "tag": "observed", "text": f"Coverage is {ex.pct(f['coverage'])}, with {f['outlets_not_reached']} outlets not reached."}]
        if len(rows) >= 2:
            why.append({"link": "entities", "tag": "observed", "text": "Lowest coverage: " + ", ".join(
                f"{r['persona_name']} ({r['persona_code']}) {ex.pct(r['coverage'])} ({r['outlets_reached']} of {r['outlets_owned']})" for r in low[:3]) + "."})
        why += drivers
    card = (ex.card_facts(viewer).get("no_tse_outlets") or {}) if leader else {}
    impact = outlet_impact(f, leader, card)
    if impact and impact["label"] == "ESTIMATE":
        evid += [ev("outlets", card["outlets"], "executive.card_facts(no_tse_outlets)", "this month"),
                 ev("at_risk", card["at_risk"], "executive.card_facts(no_tse_outlets)", "per month")]
    action, owner, extra = action_by_kpi(viewer, "no_tse_outlets") if leader else (None, None, [])
    what = lead + (f"{f['outlets_reached']} of {f['outlets_owned']} outlets have had a genuine TSE visit so far this month "
                   f"(coverage {ex.pct(f['coverage'])}); {f['outlets_not_reached']} have not ({window}).")
    base = [ev(k, f[k], "function:outlet_coverage", window) for k in ("coverage", "outlets_owned", "outlets_reached", "outlets_not_reached")]
    parts = {"what_happened": what, "why": why, "business_impact": impact, "recommended_action": action, "owner": owner,
             "evidence": base + evid + extra}
    return finish("outlet_coverage", res, viewer, parts, forms(f, rows, numbers, card))


# ---------------------------------------------------------------- entry point
WHY_BUILDERS = {"sales_performance": sales_why, "attendance_summary": attendance_why, "billing_conversion": billing_why,
                "cluster_performance": cluster_why, "outlet_coverage": outlet_why}


def answer(viewer: str, question: str, name: str) -> dict:
    """The ai_ask result for a matched function: six parts for a why-question (recommended_actions: on its plain patterns), else plain facts."""
    res = functions.run(name, viewer)
    if name == "recommended_actions":
        return actions_why(viewer, res)
    if functions.is_why(question) and name in WHY_BUILDERS:
        return WHY_BUILDERS[name](viewer, res)
    return {"answer": functions.plain_answer(res), "table": res["rows"], "sql": None, "source": f"function:{name}", "tier": "rule"}
