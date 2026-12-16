"""Top next best actions for the Head of GT and Cluster Heads (docs/executive_signatures.md block C: top_actions).

Pure and read-only: the same data and as_of give the same list (no table is written). Candidates come from the signal rules
(engine/signal_rules.py) over person-level and DSR-level rows read through V_SCOPE, plus one patch action per TSE with no market
day. All texts are fixed templates over numbers of the candidate's own signal. The ranking criteria, their scaling and every
definition marked "working" are team assumptions, not confirmed by the manager (docs/working_assumptions.md).
"""
import hashlib
import threading
import time
from collections import Counter

from engine import executive as ex
from core import db
from engine import action_store as store
from engine import clock, messages, signal_rules, tasks
from engine._util import TS_FMT, config_value, fetch, fetch_one, parse_date, parse_ts
from engine.action_store import accept_task, comment_task, remind_task    # noqa: F401  (re-exported: the screen calls engine.actions)
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

WEIGHTS = {"impact": "TOP_ACTIONS_W_IMPACT", "severity": "TOP_ACTIONS_W_SEVERITY", "urgency": "TOP_ACTIONS_W_URGENCY",
           "recoverability": "TOP_ACTIONS_W_RECOVERABILITY", "affected": "TOP_ACTIONS_W_NUMBER_AFFECTED",
           "feasibility": "TOP_ACTIONS_W_FEASIBILITY", "evidence": "TOP_ACTIONS_W_EVIDENCE"}
MAX_ALSO = 3                                      # signals named in "also flagged"; the rest are counted ("and N more")
PATCH_RULE = "NO_TSE_PATCH"                       # the card-3 patch action: its own rule code, so TS004 can have both
ACCRUING = {"NO_MARKET_DAY_STREAK", PATCH_RULE}   # working: the loss grows with every working day, so urgency is the maximum
PAST_EVENT = {"ABSENT_DAYS", "INVALID_DAY"}       # working: a day that has passed cannot be recovered (recoverability 0)
PLAUSIBLE = {"RUNRATE_GAP", PATCH_RULE}           # working: a projection or an assumption, not counted rows (confidence 0.5)


# ---------------------------------------------------------------- inputs
def visit_rows(viewer_code: str, start: str, end: str) -> list:
    """Visit rows {persona_code, visit_date, is_genuine} in scope for the invalid-visit rules."""
    return ex.fetch("SELECT v.persona_code, v.visit_date, v.is_genuine FROM CORE.VISIT_LOG v "
                    "JOIN APP.V_SCOPE s ON s.persona_code = v.persona_code AND s.viewer_code = ? "
                    "WHERE v.visit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)", [viewer_code, start, end])


def gather_signals(viewer_code: str, ctx: dict) -> list:
    """All signals of the six rules for the period (run-rate at cluster level, outside-app per distributor)."""
    per, sig = ctx["period"], ctx["sig"]
    window = (per["start"], per["q_end"])
    sales = ex.dsr_sales_rows(viewer_code, per["start"], per["q_end"])
    out = signal_rules.no_market_day_streak(ex.person_day_rows(viewer_code, "1900-01-01", per["q_end"]), sig)
    out += signal_rules.absent_days(ctx["person_days"], sig)
    out += signal_rules.adherence_floor(ctx["plans"], sig, window)
    out += signal_rules.run_rate_gap(sales, sig, window, per["completed"], per["month_days"], "cluster_code")
    out += signal_rules.outside_app_rate(ex.invoice_source_rows(viewer_code, *window), sig, window)
    out += [s for s in signal_rules.invalid_visits(visit_rows(viewer_code, *window), sig, window)
            if s["signal_code"] != "INVALID_DAY" or invalid_day_is_recent(s, per["as_of"])]
    return out


def invalid_day_is_recent(sig: dict, as_of) -> bool:
    """INVALID_DAY only: kept when its day (period_end, a date) is at most ESCALATION_HOURS / 24 whole days before as_of."""
    max_days = int(float(config_value("ESCALATION_HOURS")) // 24)
    return (as_of - parse_date(sig["period_end"])).days <= max_days


def environment(viewer_code: str, ctx: dict) -> dict:
    """Everything the templates and the ranking read: scope, settings, hierarchy and counts."""
    people = {p["persona_code"]: p for p in ex.scope_people(viewer_code)}
    hier = {r["persona_code"]: r for r in ex.fetch("SELECT persona_code, persona_name, role, reports_to, cluster_code "
                                                    "FROM CORE.HIERARCHY_MASTER")}
    per = ctx["period"]
    left = [d for d in per["working_dates"] if d >= per["as_of"]]
    return {"viewer": viewer_code, "ctx": ctx, "per": per, "sig": ctx["sig"], "counts": ctx["counts"], "people": people,
            "hier": hier, "cost": ex.value_of("FIELD_COST_PER_PERSON_DAY"), "real": ex.value_of("SALES_REALISATION_RATE"),
            "loss": ex.value_of("SALES_LOSS_WITHOUT_TSE"), "recovery": ex.value_of("INTERVENTION_RECOVERY_PCT"),
            "since": ex.text_value_of("OFFICE_WORK_SINCE"), "days_left": len(left),
            "field_people": sum(1 for p in people.values() if p["role"] in ex.FIELD_ROLES),
            "dsrs": [p for p in people.values() if p["role"] == "DSR"], "outlets_total": len(ex.outlet_rows(viewer_code))}


# ---------------------------------------------------------------- evidence phrases (the chips use only these numbers)
def limit_text(value: float) -> str:
    """0.05 -> '5%'."""
    return ex.pct_whole(value)


def phrase(sig: dict, env: dict) -> str:
    """One short evidence phrase for a signal; every number a chip prints is in it."""
    nums, s = sig["numbers"], env["sig"]
    code = sig["signal_code"]
    if code == "NO_MARKET_DAY_STREAK":
        return f"{nums['streak_days']} working days with no market day"
    if code == "ABSENT_DAYS":
        return (f"{nums['absent_days']} absent days, longest run {nums['longest_run']} "
                f"{'day' if nums['longest_run'] == 1 else 'days'}")
    if code == "ADHERENCE_FLOOR":
        return (f"{nums['visited']} of {nums['planned']} planned visits made "
                f"({ex.pct(nums['visited'] / nums['planned'])} against a {limit_text(s['ADHERENCE_MIN'])} minimum)")
    if code == "RUNRATE_GAP":
        gap = (nums["target"] - nums["run_rate"]) / nums["target"]
        return (f"run rate {ex.n(nums['run_rate'])} against a target of {ex.n(nums['target'])}, {ex.pct(gap)} under "
                f"(limit {limit_text(s['RUNRATE_GAP'])}); {nums['completed_days']} of {nums['month_days']} working days done")
    if code == "OUTSIDE_APP_RATE":
        return (f"{ex.n(nums['outside_value'])} of {ex.n(nums['total_value'])} invoice value outside the app "
                f"({ex.pct(nums['outside_value'] / nums['total_value'])}); limit {limit_text(s['OUTSIDE_APP_RATE'])}")
    if code == "INVALID_SHARE":
        return (f"{nums['invalid']} of {nums['visits']} visits invalid ({ex.pct(nums['invalid'] / nums['visits'])} "
                f"against a {limit_text(s['INVALID_PCT_ALERT'])} limit)")
    return f"{nums['invalid_visits']} invalid visits on {ex.dm(sig['period_start'])} (escalates at {s['INVALID_VISITS_ESCALATE']:g})"


def chips_for(sig: dict, env: dict) -> list:
    """The rule's own chips (text, kind), from the numbers of phrase()."""
    nums, s = sig["numbers"], env["sig"]
    code = sig["signal_code"]
    if code == "NO_MARKET_DAY_STREAK":
        return [(f"{nums['streak_days']} working days with no market day", "FACT")]
    if code == "ABSENT_DAYS":
        out = [(f"{nums['absent_days']} absent days", "FACT")]
        return out + ([(f"{nums['longest_run']} days in a row", "FACT")] if nums["longest_run"] >= 2 else [])
    if code == "ADHERENCE_FLOOR":
        return [(f"{nums['visited']} of {nums['planned']} planned visits made", "FACT"),
                (f"{ex.pct(nums['visited'] / nums['planned'])} against a {limit_text(s['ADHERENCE_MIN'])} minimum", "FACT")]
    if code == "RUNRATE_GAP":
        gap = (nums["target"] - nums["run_rate"]) / nums["target"]
        return [(f"ESTIMATE: run rate {ex.pct(gap)} under target", "ESTIMATE"),
                (f"{nums['completed_days']} of {nums['month_days']} working days done", "FACT")]
    if code == "OUTSIDE_APP_RATE":
        return [(f"{ex.pct(nums['outside_value'] / nums['total_value'])} billed outside the app", "FACT"),
                (f"limit {limit_text(s['OUTSIDE_APP_RATE'])}", "FACT")]
    if code == "INVALID_SHARE":
        return [(f"{nums['invalid']} of {nums['visits']} visits invalid", "FACT"),
                (f"{ex.pct(nums['invalid'] / nums['visits'])} against a {limit_text(s['INVALID_PCT_ALERT'])} limit", "FACT")]
    return [(f"{nums['invalid_visits']} invalid visits in one day", "FACT"),
            (f"escalates at {s['INVALID_VISITS_ESCALATE']:g}", "FACT")]


def pts_chip(pnm_days: int, env: dict) -> tuple:
    """'ESTIMATE: -X.X pts if half recover': change in the not-working share if the recovery share of the days recover."""
    rec = env["recovery"]
    pts = pnm_days * rec / env["counts"]["all_days"] * 100
    word = "half" if rec == 0.5 else ex.pct_whole(rec)
    return f"ESTIMATE: -{pts:.1f} pts if {word} recover", "ESTIMATE"


# ---------------------------------------------------------------- candidates
def candidate(rule, entity, subject, kind, texts, impact_fig, kpi, **extra) -> dict:
    """A candidate action before ranking; `action` still holds the {owner} placeholder."""
    return {"rule_code": rule, "entity_code": entity, "subject": subject, "kind": kind, "kpi": kpi,
            "title": texts[0], "problem": texts[1], "evidence": texts[2], "action": texts[3], "impact": impact_fig,
            "ratio": None, "has_ratio": False, "chips": [], "affected": 1, "affected_total": 1, **extra}


def person_alert(p: dict, env: dict) -> dict:
    """One action for one person, from the headline signal; the other signals go into the evidence as 'also flagged'."""
    h, who = p["headline"], p["person"]
    cand = PERSON_BUILDERS[h["signal_code"]](h, who, env)
    if p["also_flagged"]:
        shown, more = p["also_flagged"][:MAX_ALSO], len(p["also_flagged"]) - MAX_ALSO
        cand["evidence"] += "; also flagged: " + "; ".join(phrase(s, env) for s in shown) + (f"; and {more} more" if more > 0 else "")
    cand.update(ratio=h["breach_ratio"], has_ratio=True, affected_total=max(env["field_people"], 1))
    return cand


def build_streak(h, who, env) -> dict:
    """NO_MARKET_DAY_STREAK of one person."""
    c, per = env["counts"], env["per"]
    rows = [r for r in env["ctx"]["person_days"] if r["persona_code"] == who]
    last = rows[-1] if rows else {"genuine_visits": 0, "date": per["q_end"]}
    m, d, pnm = c["market"].get(who, 0), c["days"].get(who, 0), c["pnm"].get(who, 0)
    lines = ex.office_lines(who, env["since"], per["q_end"])
    parts = [f"{m} of {d} market days", phrase(h, env), f"{pnm} present-not-market days of {c['all_days']} person-days",
             f"{last['genuine_visits']} genuine visits on {ex.dm(last['date'])}"]
    if lines:
        parts.append(f"{lines} plan lines '{ex.OFFICE_REASON}' since {ex.dm(env['since'])}, to {ex.dm(per['q_end'])}")
    texts = (f"Meet {who} about the days without market work",
             f"{who} had {m} market days of {d}" + (" and was present on every day." if not c["absent"].get(who) else "."),
             "; ".join(parts), f"{{owner}} meets {who}, agrees a plan back into the market and reports back.")
    fig = ex.figure("field_cost_no_market_work", ex.rupees(pnm * env["cost"]), "INR", "ESTIMATE", f"Cost of {who}'s days so far",
                    f"{pnm} present-not-market person-days x {ex.n(env['cost'])} (DEMO value)")
    chips = chips_for(h, env) + ([pts_chip(pnm, env)] if c["all_days"] else [])
    return candidate(h["signal_code"], who, who, "person", texts, fig, "not_working_share", rule_chips=chips,
                     impact_value=fig["value"])


def build_absent(h, who, env) -> dict:
    """ABSENT_DAYS of one person."""
    nums = h["numbers"]
    texts = (f"Confirm {who}'s absence and cover the beats",
             f"{who} was absent {nums['absent_days']} days in {env['per']['month_start'].strftime('%b')}.", phrase(h, env),
             f"{{owner}} confirms {who}'s leave record and arranges cover for the missed beats.")
    fig = ex.figure("absent_days", nums["absent_days"], "person-days", caption=f"Absent days of {who} so far")
    return candidate(h["signal_code"], who, who, "person", texts, fig, "not_working_share", rule_chips=chips_for(h, env),
                     impact_value=0)


def build_adherence(h, who, env) -> dict:
    """ADHERENCE_FLOOR of one person."""
    nums = h["numbers"]
    texts = (f"Fix {who}'s plan and visits", f"{who} made {nums['visited']} of {nums['planned']} planned visits.",
             phrase(h, env), f"{{owner}} reviews {who}'s plan and the visit gaps and reports back.")
    fig = ex.figure("outlet_visits_not_made", nums["planned"] - nums["visited"], "visits",
                    caption=f"Planned visits not made by {who}")
    return candidate(h["signal_code"], who, who, "person", texts, fig, "mjp_adherence", rule_chips=chips_for(h, env),
                     impact_value=0)


def build_invalid_share(h, who, env) -> dict:
    """INVALID_SHARE of one person."""
    nums = h["numbers"]
    texts = (f"Coach {who} on the visit rules", f"{nums['invalid']} of {nums['visits']} visits by {who} were invalid.",
             phrase(h, env), f"{{owner}} coaches {who} on the geo-fence and visit time rules.")
    fig = ex.figure("invalid_visits", nums["invalid"], "visits", caption=f"Invalid visits of {who} so far")
    return candidate(h["signal_code"], who, who, "person", texts, fig, "mjp_adherence", rule_chips=chips_for(h, env),
                     impact_value=0)


def build_invalid_day(h, who, env) -> dict:
    """INVALID_DAY of one person."""
    nums = h["numbers"]
    texts = (f"Check {who}'s invalid visits on {ex.dm(h['period_start'])}",
             f"{who} had {nums['invalid_visits']} invalid visits on {ex.dm(h['period_start'])}.", phrase(h, env),
             f"{{owner}} checks the visits with {who} and coaches the visit rules.")
    fig = ex.figure("invalid_visits", nums["invalid_visits"], "visits", caption=f"Invalid visits of {who} on one day")
    return candidate(h["signal_code"], who, who, "person", texts, fig, "mjp_adherence", rule_chips=chips_for(h, env),
                     impact_value=0)


PERSON_BUILDERS = {"NO_MARKET_DAY_STREAK": build_streak, "ABSENT_DAYS": build_absent, "ADHERENCE_FLOOR": build_adherence,
                   "INVALID_SHARE": build_invalid_share, "INVALID_DAY": build_invalid_day}


def cluster_alert(sig: dict, env: dict) -> dict:
    """RUNRATE_GAP of one cluster; the owner is that cluster's Cluster Head."""
    nums, cl = sig["numbers"], sig["subject_code"]
    gap_rupees = ex.rupees(nums["target"] - nums["run_rate"])
    texts = (f"Recover the {cl} month-end gap", f"{cl}'s run rate is under its target.", phrase(sig, env),
             f"{{owner}} agrees a recovery plan for {cl} with the RSMs and reports back.")
    fig = ex.figure("gap_to_target", gap_rupees, "INR", "ESTIMATE", f"Gap to target for {cl} at month end",
                    f"{ex.n(nums['target'])} target - {ex.n(nums['run_rate'])} run rate ({ex.n(nums['invoiced'])} invoiced / "
                    f"{nums['completed_days']} completed working days x {nums['month_days']} working days); a projection")
    dsrs = [p for p in env["dsrs"] if p["cluster_code"] == cl]
    owner = sorted(c for c, r in env["hier"].items() if r["role"] == "CH" and r["cluster_code"] == cl)
    return candidate(sig["signal_code"], cl, None, "cluster", texts, fig, "month_end_forecast", rule_chips=chips_for(sig, env),
                     impact_value=fig["value"], owner0=owner[0] if owner else None, ratio=sig["breach_ratio"], has_ratio=True,
                     affected=len(dsrs), affected_total=max(len(env["dsrs"]), 1))


def distributor_alert(sig: dict, env: dict) -> dict:
    """OUTSIDE_APP_RATE of one distributor; the owner is the ASM above the TSE of its DSRs."""
    nums, db = sig["numbers"], sig["subject_code"]
    texts = (f"Review {db}'s outside-app invoices", f"{ex.pct(nums['outside_value'] / nums['total_value'])} of {db}'s invoice "
             "value is billed outside the app.", phrase(sig, env),
             f"{{owner}} reviews the outside-app invoices with {db} and reports back.")
    fig = ex.figure("outside_app_invoice_value", ex.rupees(nums["outside_value"]), "INR",
                    caption=f"Invoice value of {db} outside the app so far")
    dsrs = [p for p in env["people"].values() if p["role"] == "DSR" and p["distributor_code"] == db]
    asms = Counter(env["hier"][env["hier"][d["persona_code"]]["reports_to"]]["reports_to"] for d in dsrs)
    owner = min(asms, key=lambda a: (-asms[a], a)) if asms else None
    return candidate(sig["signal_code"], db, None, "distributor", texts, fig, "month_end_forecast",
                     rule_chips=chips_for(sig, env), impact_value=0, owner0=owner, ratio=sig["breach_ratio"], has_ratio=True,
                     affected=len(dsrs), affected_total=max(len(env["dsrs"]), 1))


def patch_actions(env: dict) -> list:
    """One action per TSE with 0 market days: cover the A-class outlets of that patch first (the card-3 patch action)."""
    ctx, per, out = env["ctx"], env["per"], []
    for tse in ctx["patch"]["tses"]:
        outlets = [o for o in ctx["patch"]["outlets"] if o["tse_code"] == tse]
        a_class = [o for o in outlets if o["outlet_class"] == "A"]
        if not a_class:
            continue
        a_pot = sum(o["monthly_potential"] for o in a_class)
        reached = ex.outlets_reached(env["viewer"], outlets, per["start"], per["as_of"].isoformat())
        potential = sum(o["monthly_potential"] for o in outlets)
        risk = ex.rupees(a_pot * env["real"] * env["loss"])
        texts = (f"Cover {tse}'s {len(a_class)} A-class outlets first",
                 f"{len(outlets)} outlets have no TSE in market; {len(a_class)} are A-class.",
                 f"{len(outlets)} outlets, potential {ex.n(potential)} a month; A-class {len(a_class)}, potential "
                 f"{ex.n(a_pot)}; {reached} of {len(outlets)} reached",
                 f"{{owner}}, or a neighbouring TSE through the ASM, visits the {len(a_class)} A-class outlets first.")
        fig = ex.figure("secondary_sales_at_risk", risk, "INR", "ESTIMATE", "Sales at risk on the A-class outlets",
                        f"{ex.n(a_pot)} A-class potential x {env['real']:g} x {env['loss']:.2f} (DEMO values), per month")
        chips = [(f"{len(a_class)} A-class outlets", "FACT"), (f"{reached} of {len(outlets)} outlets reached", "FACT"),
                 (f"ESTIMATE: {ex.n(risk)} a month at risk", "ESTIMATE")]
        out.append(candidate(PATCH_RULE, tse, tse, "patch", texts, fig, "no_tse_outlets", rule_chips=chips, impact_value=risk,
                             affected=len(outlets), affected_total=max(env["outlets_total"], 1)))
    return out


def all_candidates(env: dict) -> list:
    """Person alerts, cluster and distributor alerts, and the patch actions (pooled-role signals are not actions)."""
    grouped = signal_rules.group_by_person(gather_signals(env["viewer"], env["ctx"]))
    out = [person_alert(p, env) for p in grouped["people"]]
    for sig in grouped["other"]:
        if sig["subject_type"] == "cluster_code":
            out.append(cluster_alert(sig, env))
        elif sig["subject_type"] == "distributor_code":
            out.append(distributor_alert(sig, env))
    return out + patch_actions(env)


# ---------------------------------------------------------------- owner, ranking, ids
def preliminary_owner(cand: dict, env: dict):
    """reports_to of the affected person (a cluster alert: its CH; a distributor alert: the ASM found earlier)."""
    if cand["kind"] in ("cluster", "distributor"):
        return cand["owner0"]
    return env["hier"][cand["subject"]]["reports_to"]


def scale(values: list) -> list:
    """Each value over the largest value of the day's candidates (0 when the largest is 0): 0 to 1."""
    top = max(values) if values else 0
    return [v / top if top > 0 else 0.0 for v in values]


def score_candidates(cands: list, env: dict) -> None:
    """score = sum of weight x criterion, each criterion scaled 0-1 within the day's candidates (working definitions)."""
    finite = [c["ratio"] for c in cands if c["has_ratio"] and c["ratio"] is not None]
    top_finite = max(finite) if finite else 1.0
    by_subject = {c["subject"]: c for c in cands if c["kind"] == "person" and c["subject"]}
    for c in cands:
        ratio = c["ratio"] if c["has_ratio"] else (by_subject[c["subject"]]["ratio"] if c["subject"] in by_subject else 1.0)
        c["severity_raw"] = top_finite if ratio is None else ratio                      # None (0 under a floor) = the largest
    days_left, month_days = env["days_left"], env["per"]["month_days"]
    raw = {"impact": [c["impact_value"] for c in cands], "severity": [c["severity_raw"] for c in cands],
           "urgency": [1.0 if c["rule_code"] in ACCRUING else 1 / (1 + days_left) for c in cands],
           "recoverability": [0.0 if c["rule_code"] in PAST_EVENT else days_left / month_days for c in cands],
           "affected": [c["affected"] / c["affected_total"] for c in cands],
           "feasibility": [1.0 if preliminary_owner(c, env) in env["people"] else 0.0 for c in cands],
           "evidence": [0.5 if c["rule_code"] in PLAUSIBLE else 1.0 for c in cands]}
    weights = {k: ex.value_of(name) for k, name in WEIGHTS.items()}
    scaled = {k: scale(v) for k, v in raw.items()}
    for i, c in enumerate(cands):
        c["score"] = round(sum(weights[k] * scaled[k][i] for k in WEIGHTS), 6)


def derive_ids(as_of: str, cands: list) -> dict:
    """{(rule, entity): 'AC' + 6 digits} from a stable hash of as_of|rule|entity; a collision moves to the next free number."""
    used, ids = set(), {}
    for c in sorted(cands, key=lambda c: (c["rule_code"], c["entity_code"])):
        key = f"{as_of}|{c['rule_code']}|{c['entity_code']}"
        num = int(hashlib.sha256(key.encode()).hexdigest(), 16) % 999_999 + 1
        while num in used:
            num = num % 999_999 + 1
        used.add(num)
        ids[(c["rule_code"], c["entity_code"])] = f"AC{num:06d}"
    return ids


def order(cands: list, ids: dict, due: str) -> list:
    """Best score first; ties by due date (a candidate may carry its own), then action_id."""
    return sorted(cands, key=lambda c: (-c["score"], c.get("due_date", due), ids[(c["rule_code"], c["entity_code"])]))


def assign_owners(ranked: list, env: dict) -> None:
    """Owner = preliminary owner, moved one up while it is the subject of a higher-ranked action."""
    above = set()
    for c in ranked:
        owner = preliminary_owner(c, env)
        while owner in above and env["hier"][owner]["reports_to"]:
            owner = env["hier"][owner]["reports_to"]
        c["owner"] = owner
        if c["subject"]:
            above.add(c["subject"])


def chips_of(cand: dict, biggest) -> list:
    """At most 3 chips: 'Biggest gap' first when it applies, then the rule's own, FACT or ESTIMATE."""
    first = [("Biggest gap", "FACT")] if cand is biggest else []
    return [{"text": t, "kind": k} for t, k in (first + cand["rule_chips"])[:3]]


def biggest_gap(cands: list):
    """The candidate with the largest breach ratio of the day (None counts as the largest; ties: entity code)."""
    withratio = [c for c in cands if c["has_ratio"]]
    return min(withratio, key=lambda c: (-(float("inf") if c["ratio"] is None else c["ratio"]), c["entity_code"])) if withratio else None


def finish(cand: dict, rank: int, ids: dict, due: str, env: dict) -> dict:
    """The public row, in the key order of the sheet."""
    owner = cand["owner"]
    return {"rank": rank, "action_id": ids[(cand["rule_code"], cand["entity_code"])], "title": cand["title"],
            "problem": cand["problem"], "evidence": cand["evidence"], "action": cand["action"].replace("{owner}", owner),
            "owner_code": owner, "owner_name": env["hier"][owner]["persona_name"], "priority": min(rank, 5), "due_date": due,
            "expected_impact": cand["impact"], "kpi": cand["kpi"], "status": "Open", "task_id": None,
            "chips": [dict(chip) for chip in cand["chips_out"]],
            "assignable": tasks._below(env["viewer"], owner)}


# ---------------------------------------------------------------- candidate cache (a click asks for the same list several times)
CANDIDATE_CACHE_SECONDS = 30              # wall-clock life of one cached list (time.monotonic, never the demo clock)
_CACHE = {}                               # key -> (expires at, built tuple of ranked_candidates)
_CACHE_LOCK = threading.Lock()


def clear_candidate_cache() -> None:
    """Forget every cached candidate list (tests call it between cases; no save function does, since a save cannot change the list)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _cache_key(viewer_code: str, as_of) -> tuple:
    """Which database, which viewer, which day and which demo time a cached list belongs to."""
    mode = db.get_mode()
    return (mode, str(db.duckdb_path()) if mode == "duckdb" else "snowflake", viewer_code, str(as_of), clock.now())


def candidates(viewer_code: str, as_of=None):
    """ranked_candidates for the viewer, reused for CANDIDATE_CACHE_SECONDS while the database, viewer, day and demo time are the same.

    Callers only read the returned rows. The list reads CORE tables only (never the action tables), so a save cannot make it stale;
    a check-in or a settings change can show the old list for up to the cache life.
    """
    key, now = _cache_key(viewer_code, as_of), time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
    built = ranked_candidates(viewer_code, as_of)             # the slow part runs outside the lock
    with _CACHE_LOCK:
        for old in [k for k, (expires, _) in _CACHE.items() if expires <= now]:
            del _CACHE[old]
        _CACHE[key] = (now + CANDIDATE_CACHE_SECONDS, built)
    return built


# ---------------------------------------------------------------- top_actions
def ranked_candidates(viewer_code: str, as_of=None):
    """(ranked candidates, ids, due, env, as_of ISO text) for the viewer, best first and not cut; None before the period is complete."""
    ex.viewer_row(viewer_code)
    ctx = ex.context(viewer_code, as_of)
    if not ctx["period"]["completed"]:
        return None
    env = environment(viewer_code, ctx)
    cands = all_candidates(env)
    score_candidates(cands, env)
    due = ex.due_date(ctx["period"]["as_of"])
    day = ctx["period"]["as_of"].isoformat()
    ids = derive_ids(day, cands)
    ranked = order(cands, ids, due)
    assign_owners(ranked, env)
    big = biggest_gap(cands)
    for c in ranked:
        c["chips_out"] = chips_of(c, big)
    return ranked, ids, due, env, day


def with_saved(row: dict, saved) -> dict:
    """An Assigned saved item keeps its status and task; the row then also carries assigned_to, assigned_to_name, due_at."""
    if saved is None or saved["status"] != "Assigned":
        return row
    name = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [saved["assigned_to"]])
    return {**row, "status": "Assigned", "task_id": saved["task_id"], "assigned_to": saved["assigned_to"],
            "assigned_to_name": name["persona_name"] if name else None, "due_at": store.full_ts(saved["due_at"])}


def top_actions(viewer_code: str, as_of=None, limit=None) -> list:
    """The day's ranked next best actions for the viewer's scope (block C); best first, at most `limit` (TOP_ACTIONS_N).

    Pure read. Saved Done / Dismissed actions (matched on rule + entity) are dropped before the limit, so the next one moves up.
    """
    ex.viewer_row(viewer_code)
    count = int(ex.value_of("TOP_ACTIONS_N")) if limit is None else limit
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise BadInput("limit must be a whole number of 1 or more")
    built = candidates(viewer_code, as_of)
    if built is None:
        return []
    ranked, ids, due, env, _ = built
    saved = store.saved_latest()
    kept = [c for c in ranked if (saved.get((c["rule_code"], c["entity_code"])) or {}).get("status") not in store.ITEM_DONE]
    return [with_saved(finish(c, i, ids, due, env), saved.get((c["rule_code"], c["entity_code"])))
            for i, c in enumerate(kept[:count], start=1)]


# ---------------------------------------------------------------- C. saving: assign, comment, done
def in_scope(viewer_code: str, person: str) -> bool:
    """True if `person` is the viewer or below the viewer in V_SCOPE."""
    return fetch_one("SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ?", [viewer_code, person]) is not None


def saved_item(row: dict) -> dict:
    """The working item of a saved ACTION_ITEM row."""
    return {**row, "action_date": str(row["action_date"])[:10], "saved": row, "text": None, "due_date": None}


def find_action(viewer_code: str, action_id: str) -> dict:
    """The action by id: a saved row (any date) the viewer may read, else today's full candidate list; NotFound otherwise."""
    if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code]) is None:
        raise NotFound(f"Unknown person {viewer_code}")
    row = store.saved_by_id(action_id)
    if row is not None:
        if not (in_scope(viewer_code, row["owner_code"]) or viewer_code in (row["assigned_by"], row["assigned_to"])):
            raise NotAllowed("This action is outside your team")
        return saved_item(row)
    built = candidates(viewer_code)
    for rank, c in enumerate(built[0] if built else [], start=1):
        pair = (c["rule_code"], c["entity_code"])
        if built[1][pair] == action_id:
            earlier = store.saved_latest().get(pair)          # saved on another day: that row decides (and is the one written)
            if earlier is not None:
                return saved_item(earlier)
            pub = finish(c, rank, built[1], built[2], built[3])
            return {"action_id": action_id, "action_date": built[4], "rule_code": c["rule_code"], "entity_code": c["entity_code"],
                    "title": pub["title"], "owner_code": pub["owner_code"], "kpi": pub["kpi"], "status": "Open", "saved": None,
                    "assigned_by": None, "assigned_to": None, "task_id": None, "due_at": None,
                    "text": f"{pub['problem']} {pub['action']}", "due_date": pub["due_date"]}
    raise NotFound(f"Action {action_id} is not in today's list ({clock.today()}) and was never saved; actions belong to one day, "
                   f"so reload the screen")


def require_write(viewer_code: str, item: dict) -> None:
    """The viewer must be the action's owner or above the owner (owner in the viewer's V_SCOPE)."""
    if not in_scope(viewer_code, item["owner_code"]):
        raise NotAllowed("Only the action's owner or someone above the owner can change it")


def ensure_saved(item: dict) -> None:
    """Save an unsaved action as Open (first save); the item then points at the stored row."""
    if item["saved"] is None:
        item["saved"] = store.save_open(item["action_date"], item)


def assign_action(viewer_code: str, action_id: str, assigned_to=None, due_at=None, note=None) -> dict:
    """Assign the action: always a NEW task (engine.tasks.create_task), the item becomes Assigned (block C).

    One transaction (db.transaction): ACTION_ITEM, the task (with its notification and checklist item), the link and the
    Assigned event are all written or none is.
    Errors: NotFound, NotAllowed (not the owner or above; assignee not below you), InvalidState (not Open), BadInput (due_at).
    """
    if due_at is not None:
        try:
            due_at = parse_ts(due_at).strftime(TS_FMT)
        except (ValueError, TypeError) as err:
            raise BadInput("due_at must look like 'YYYY-MM-DD HH:MM:SS'") from err
    item = find_action(viewer_code, action_id)
    require_write(viewer_code, item)
    if item["status"] != "Open":
        extra = f" to {item['assigned_to']} (task {item['task_id']})" if item["status"] == "Assigned" else ""
        raise InvalidState(f"Action {action_id} is already {item['status'].lower()}{extra}")
    sid = item["action_id"]                       # the stored row's id (may differ from action_id when saved on another day)
    assignee = assigned_to or item["owner_code"]
    if not assigned_to and not tasks._below(viewer_code, assignee):
        raise BadInput(f"choose an assignee: the suggested owner {assignee} is not below you")
    if not tasks._below(viewer_code, assignee):
        raise NotAllowed("You can only assign tasks to people below you")
    due_day = item["due_date"] or ex.due_date(parse_date(clock.today()))
    note = note.strip() if note and note.strip() else None
    with db.transaction():                      # the item, the task and the event are saved together or not at all
        ensure_saved(item)
        task = tasks.create_task(viewer_code, assignee, item["title"], due_at or f"{due_day} 17:00:00",
                                 " ".join(t for t in (item["text"], note) if t) or None)
        store.update_item(sid, status="Assigned", assigned_by=viewer_code, assigned_to=assignee, due_at=task["due_at"],
                          task_id=task["task_id"])
        store.add_event("Action", sid, "Assigned", viewer_code, note, task["task_id"])
    name = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [assignee])["persona_name"]
    return {"action_id": action_id, "status": "Assigned", "task_id": task["task_id"], "assigned_to": assignee,
            "assigned_to_name": name, "due_at": task["due_at"]}


def assignable_people(viewer_code: str, action_id: str) -> list:
    """Who the viewer may assign the action to: everyone strictly below the viewer in V_SCOPE (read-only, same scope rule as assign_action).

    Keys: code, name, role, suggested. The suggested owner (the action's owner_code) comes first with suggested True when it is
    strictly below the viewer; otherwise nobody is suggested. Errors: NotFound (viewer or action), NotAllowed (action outside
    the viewer's team: the viewer is not the owner or above).
    """
    item = find_action(viewer_code, action_id)
    require_write(viewer_code, item)
    people = [{"code": p["persona_code"], "name": p["persona_name"], "role": p["role"],
               "suggested": p["persona_code"] == item["owner_code"]} for p in ex.scope_people(viewer_code)
              if p["persona_code"] != viewer_code]
    return sorted(people, key=lambda p: not p["suggested"])


def comment_action(viewer_code: str, action_id: str, body: str) -> dict:
    """Add a comment to an action (saves the action as Open on the first comment); the viewer must be able to see it."""
    text = store.clean_body(body)
    item = find_action(viewer_code, action_id)
    ensure_saved(item)
    event = store.add_event("Action", item["action_id"], "Comment", viewer_code, text)
    return {"action_id": action_id, "event_id": event["event_id"], "by": viewer_code, "at": event["created_at"], "body": text}


def action_comments(viewer_code: str, action_id: str) -> list:
    """The comments on an action, oldest first: {event_id, by, by_name, at, body}; [] for an action never saved."""
    item = find_action(viewer_code, action_id)
    return [store.comment_row(e) for e in store.events("Action", item["action_id"], "Comment")] if item["saved"] else []


def mark_action_done(viewer_code: str, action_id: str) -> dict:
    """Mark the action Done (closes its task if one exists and is not done); it then leaves the Top 5."""
    item = find_action(viewer_code, action_id)
    require_write(viewer_code, item)
    if item["status"] in store.ITEM_DONE:
        raise InvalidState(f"Action {action_id} is already {item['status'].lower()}")
    stamp = clock.now()
    with db.transaction():
        if item["task_id"]:
            task = tasks._task(item["task_id"])
            if task["status"] != "Done":
                by = (task["assigned_to"], task["assigned_by"], task["escalated_to"])
                tasks.update_task(item["task_id"], viewer_code if viewer_code in by else task["assigned_by"], "done")
        ensure_saved(item)
        store.update_item(item["action_id"], status="Done", completed_at=stamp)
        store.add_event("Action", item["action_id"], "Done", viewer_code, None, item["task_id"])
    return {"action_id": action_id, "status": "Done", "task_id": item["task_id"], "done_at": stamp}


# ---------------------------------------------------------------- D. tasks the viewer assigned (read-only version)
TASK_STATUSES = ["Open", "Accepted", "Snoozed", "Escalated", "Done"]
TASK_KEYS = ["task_id", "title", "assigned_to", "assigned_to_name", "due_at", "status", "latest_comment", "is_overdue"]


def display_status(task: dict, accepted: set) -> str:
    """The stored status, except that a stored Open task the assignee has accepted shows as Accepted (Snoozed, Escalated and
    Done always win over Accepted)."""
    return "Accepted" if task["status"] == "Open" and task["task_id"] in accepted else task["status"]


def assigned_tasks(viewer_code: str, status=None, as_of=None) -> list:
    """Tasks the viewer (GT or CH) assigned to someone in their V_SCOPE, ordered by due_at (block D).

    Built on engine.tasks.list_tasks(viewer, "assigned_by_me"). Keys: task_id, title, assigned_to, assigned_to_name, due_at,
    status, latest_comment, is_overdue. `status` filters on the display status (Open | Accepted | Snoozed | Escalated | Done,
    else BadInput). latest_comment is the latest Comment event on the task (or None); a stored Open task with an Accepted event
    shows as "Accepted" (Snoozed, Escalated and Done win). `as_of` is validated (a bad date raises BadInput) and accepted for signature
    compatibility only; it is ignored: is_overdue always equals the value list_tasks computes (the demo clock).
    Errors: NotFound (unknown viewer), NotAllowed (not GT or CH), BadInput (status or as_of).
    """
    ex.viewer_row(viewer_code)
    if status is not None and status not in TASK_STATUSES:
        raise BadInput(f"status must be one of {', '.join(TASK_STATUSES)}")
    if as_of is not None:
        try:
            parse_date(as_of)
        except (ValueError, TypeError) as err:
            raise BadInput("as_of must look like 'YYYY-MM-DD'") from err
    below = {p["persona_code"] for p in ex.scope_people(viewer_code) if p["persona_code"] != viewer_code}
    rows = [t for t in tasks.list_tasks(viewer_code, "assigned_by_me") if t["assigned_to"] in below]
    ids = [t["task_id"] for t in rows]
    comments, accepted = store.latest_comments(ids), store.accepted_task_ids(ids)
    out = [{"task_id": t["task_id"], "title": t["title"], "assigned_to": t["assigned_to"],
            "assigned_to_name": t["assigned_to_name"], "due_at": t["due_at"], "status": display_status(t, accepted),
            "latest_comment": comments.get(t["task_id"]), "is_overdue": t["is_overdue"]} for t in rows]
    return [r for r in out if status is None or r["status"] == status]


# ---------------------------------------------------------------- E. several assignees and their status (additive)
MAX_ASSIGNEES_SETTING = "ACTION_MAX_ASSIGNEES"     # not in CONFIG_THRESHOLD: read with a code fallback, no settings row added
MAX_ASSIGNEES_FALLBACK = "3"                       # working assumption: up to 3 individuals per action


def _assignee_inputs(assignees, group_id) -> list:
    """The checked list of individual codes ([] when a group is used); BadInput for both, neither, too many, duplicates."""
    people = list(assignees) if assignees else []
    if people and group_id:
        raise BadInput("choose up to 3 people or one group, not both")
    if not people and not group_id:
        raise BadInput("choose at least one person or one group")
    if group_id and not isinstance(group_id, str):
        raise BadInput("group_id must be text")
    limit = int(config_value(MAX_ASSIGNEES_SETTING, MAX_ASSIGNEES_FALLBACK))
    if not all(isinstance(p, str) and p.strip() for p in people):
        raise BadInput("assignees must be a list of person codes")
    if len(people) > limit:
        raise BadInput(f"choose at most {limit} people, or use a group")
    if len(set(people)) != len(people):
        raise BadInput("the same person is listed twice")
    return people


def _assignee_codes(viewer_code: str, people: list, group_id) -> list:
    """Who gets a task: the checked individuals (NotFound / NotAllowed) or the members of the group (same scope as assignable_people)."""
    if group_id:
        members = [m["persona_code"] for m in messages.group_by_id(viewer_code, group_id)["members"]]
        if not members:
            raise BadInput("This group has nobody you can assign to")
        return members
    for code in people:
        if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code]) is None:
            raise NotFound(f"Unknown person {code}")
        if not tasks._below(viewer_code, code):
            raise NotAllowed("You can only assign tasks to people below you")
    return people


def assign_action_multi(viewer_code: str, action_id: str, assignees=None, group_id=None, due_at=None, note=None) -> dict:
    """Assign the action to up to 3 people OR one group: one NEW task per person (engine.tasks.create_task), all in one transaction.

    ACTION_ITEM keeps the first assignee (task_id, assigned_to); every task has its own Assigned event (related_ref = task_id),
    which is how action_assignees finds them. Errors: NotFound, NotAllowed, BadInput (both or neither, > 3, duplicate, due_at),
    InvalidState (not Open).
    """
    people = _assignee_inputs(assignees, group_id)
    if due_at is not None:
        try:
            due_at = parse_ts(due_at).strftime(TS_FMT)
        except (ValueError, TypeError) as err:
            raise BadInput("due_at must look like 'YYYY-MM-DD HH:MM:SS'") from err
    item = find_action(viewer_code, action_id)
    require_write(viewer_code, item)
    if item["status"] != "Open":
        raise InvalidState(f"Action {action_id} is already {item['status'].lower()}")
    codes = _assignee_codes(viewer_code, people, group_id)
    sid = item["action_id"]
    due_day = item["due_date"] or ex.due_date(parse_date(clock.today()))
    note = note.strip() if note and note.strip() else None
    created = []
    with db.transaction():
        ensure_saved(item)
        for code in codes:
            task = tasks.create_task(viewer_code, code, item["title"], due_at or f"{due_day} 17:00:00",
                                     " ".join(t for t in (item["text"], note) if t) or None)
            created.append(task)
            store.add_event("Action", sid, "Assigned", viewer_code, note, task["task_id"])
        store.update_item(sid, status="Assigned", assigned_by=viewer_code, assigned_to=created[0]["assigned_to"],
                          due_at=created[0]["due_at"], task_id=created[0]["task_id"])
    names = {r["persona_code"]: r["persona_name"] for r in
             fetch("SELECT persona_code, persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code IN ("
                   + ",".join("?" * len(codes)) + ")", codes)}
    return {"action_id": action_id, "status": "Assigned", "group_id": group_id or None,
            "tasks": [{"task_id": t["task_id"], "assigned_to": t["assigned_to"], "assigned_to_name": names[t["assigned_to"]],
                       "due_at": t["due_at"]} for t in created]}


def action_assignees(viewer_code: str, action_id: str) -> dict:
    """One row per assignee of the action with the task's live display status, plus counts ('2 of 3 done').

    Reads ACTION_EVENT (Assigned) and TASKS on every call, never the candidate cache. Errors: NotFound, NotAllowed
    (same visibility as action_comments).
    """
    item = find_action(viewer_code, action_id)
    ids = [e["related_ref"] for e in store.events("Action", item["action_id"], "Assigned")] if item["saved"] else []
    rows = {t["task_id"]: t for t in fetch(
        "SELECT t.*, h.persona_name FROM APP.TASKS t JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = t.assigned_to "
        "WHERE t.task_id IN (" + ",".join("?" * len(ids)) + ")", ids)} if ids else {}
    accepted, comments = store.accepted_task_ids(ids), store.latest_comments(ids)
    out = [{"task_id": i, "persona_code": rows[i]["assigned_to"], "persona_name": rows[i]["persona_name"],
            "status": display_status(rows[i], accepted), "accepted": i in accepted, "due_at": store.full_ts(rows[i]["due_at"]),
            "last_comment": comments.get(i)} for i in dict.fromkeys(ids) if i in rows]
    counts = {s: sum(1 for r in out if r["status"] == s) for s in TASK_STATUSES}
    done = counts["Done"]
    return {"action_id": action_id, "total": len(out), "done": done,
            "summary": f"{done} of {len(out)} done" if out else "not assigned", "counts": counts, "assignees": out}
