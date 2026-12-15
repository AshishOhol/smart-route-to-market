"""Role KPI strips for DSR, TSE, ASM, RSM and CH (CONTRACT 3.13).

Reads engine/kpi.py (the V_KPI_* views) and the plain feeders of engine/executive.py (plan_rows, dsr_sales_rows,
period_for, month_end_pace). None of those goes through viewer_row or context, so the GT / CH-only rule of 3.12 is untouched:
only ch_kpi_strip calls build_cards, and only for a GT or CH viewer. No sums across two leader levels; no invented values:
a KPI that cannot be computed keeps its key with value None, status None and a caption that says why.
Every caption names its window; dates come from the data (period_for, score_through), never from the text of this file.
"""
from datetime import time

from engine import clock, kpi
from engine import executive as ex
from engine._util import config_value, fetch_one, parse_date
from engine.errors import BadInput, NotAllowed, NotFound


# ---------------------------------------------------------------- small helpers
def num(name: str, fallback: str) -> float:
    """A CONFIG_THRESHOLD number with the code fallback (the setting is still the source when the row exists)."""
    return float(config_value(name, fallback))


def pct(x: float) -> str:
    """0.66 -> '66%'."""
    return f"{round(100 * x)}%"


def day_open() -> bool:
    """True while the demo clock is before KPI_DAY_CLOSE_TIME."""
    hh, mm = str(config_value("KPI_DAY_CLOSE_TIME", "19:00")).split(":")
    return clock.now_dt().time() < time(int(hh), int(mm))


def day_word() -> str:
    """'today, day open' or 'today, day closed'."""
    return "today, day open" if day_open() else "today, day closed"


def short_of_target() -> str:
    """Status of a 'today' KPI that has not reached its target: amber while the day is open, red after the close."""
    return "amber" if day_open() else "red"                                # our choice, to confirm with the manager


def entry(key, label, value, unit, kind, change_pts, status, caption) -> dict:
    """One KPI entry of 3.13; a None value always has status None."""
    return {"key": key, "label": label, "value": value, "unit": unit, "kind": kind, "change_pts": change_pts,
            "status": None if value is None else status, "caption": caption}


def unavailable(key, label, unit, why, kind="FACT") -> dict:
    """The KPI cannot be computed: the key stays, the value and status are None and the caption says why."""
    return entry(key, label, None, unit, kind, None, None, why)


def to_end(per: dict) -> str:
    """Window of the completed days: '1 Dec to 9 Dec' (from period_for), or the no-day text."""
    return ex.words_span(per["start"], per["end"]) if per["end"] else "no completed working day yet"


def to_today(per: dict) -> str:
    """Window of a V_KPI figure that includes the open day: '1 Dec to 10 Dec, day open'."""
    return f"{ex.words_span(per['start'], per['as_of'].isoformat())}, day {'open' if day_open() else 'closed'}"


def through(summary: dict) -> str:
    """Window of the score and completion: the data's own last completed day (score_through)."""
    return f"to {ex.dm(summary['score_through'])}" if summary and summary.get("score_through") else "no completed working day yet"


def trend(summary: dict):
    """change_pts of the score: points, 1 decimal (None when there is no trend)."""
    t = summary.get("score_trend_pts") if summary else None
    return None if t is None else round(t, 1)


# ---------------------------------------------------------------- target, period, envelope
def check(viewer_code: str, persona_code, as_of) -> tuple:
    """(target row, period): NotFound, NotAllowed (target not the viewer or below, by V_SCOPE), BadInput (as_of not the demo date)."""
    persona = persona_code or viewer_code
    for code in (viewer_code, persona):
        if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code]) is None:
            raise NotFound(f"Unknown person {code}")
    if as_of is not None:
        try:
            day = parse_date(as_of)
        except (ValueError, TypeError) as err:
            raise BadInput("as_of must look like 'YYYY-MM-DD'") from err
        if day != parse_date(clock.today()):
            raise BadInput(f"as_of must be the demo date {clock.today()}: the KPI views read the demo clock")
    kpi._person(viewer_code, persona)                                      # NotAllowed outside the viewer's V_SCOPE
    row = fetch_one("SELECT persona_code, persona_name, role, reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?",
                    [persona])
    return row, ex.period_for(None)


def need_role(row: dict, *roles: str) -> None:
    """BadInput when the target's role does not fit the function."""
    if row["role"] not in roles:
        raise BadInput(f"This KPI strip is for {' or '.join(roles)}; {row['persona_code']} is a {row['role']}")


def envelope(row: dict, per: dict, kpis: list, lowest=None, highest=None) -> dict:
    """The return value of every strip."""
    return {"role": row["role"], "persona_code": row["persona_code"], "persona_name": row["persona_name"],
            "as_of": per["as_of"].isoformat(), "period_start": per["start"], "period_end": per["end"], "kpis": kpis,
            "lowest": lowest, "highest": highest}


# ---------------------------------------------------------------- KPI builders (shared by the roles)
def score_kpi(s, key: str, label: str, who: str) -> dict:
    """Days on target: green when kpi_summary says score_on_target (KPI_SCORE_TARGET_PCT), else red."""
    if not s or s["score_pct"] is None:
        return unavailable(key, label, "share", "no completed working day with a plan yet")
    if who == "DSR":
        cap = f"{s['score_days_met']} of {s['score_days']} completed days at or above the daily target, {through(s)}"
    else:
        cap = f"average of the DSRs' scores, {through(s)}; target {pct(s['score_target_pct'])}"
    return entry(key, label, ex.r4(s["score_pct"]), "share", "FACT", trend(s), "green" if s["score_on_target"] else "red", cap)


def completion_kpi(s, key: str, label: str) -> dict:
    """Genuine visits against planned visits of the completed days; green at DSR_MIN_COMPLETION_PCT or more, else red."""
    if not s or not s["planned_done"] or s["completion_done_pct"] is None:
        return unavailable(key, label, "share", "no planned visits on a completed working day yet")
    floor = num("DSR_MIN_COMPLETION_PCT", "0.66")
    return entry(key, label, ex.r4(s["completion_done_pct"]), "share", "FACT", None,
                 "green" if s["completion_done_pct"] >= floor else "red",
                 f"{s['genuine_done']} of {s['planned_done']} planned visits, {through(s)}; target {pct(floor)}")


def invalid_kpi(q, key: str, label: str, per: dict) -> dict:
    """Invalid visits this month (V_KPI_QUALITY, includes the open day): green below INVALID_PCT_ALERT, red at or above."""
    if not q or not q["visits"] or q["invalid_pct"] is None:
        return unavailable(key, label, "share", "no visits this month yet")
    alert = num("INVALID_PCT_ALERT", "0.05")
    return entry(key, label, ex.r4(q["invalid_pct"]), "share", "FACT", None, "green" if q["invalid_pct"] < alert else "red",
                 f"{q['invalid']} of {q['visits']} visits: {q['invalid_geofence']} outside geo-fence, {q['invalid_mock']} mock GPS, "
                 f"{q['invalid_too_short']} too short; {to_today(per)}; alert at {pct(alert)}")


def billing_kpi(rows: list, per: dict, key: str, label: str) -> dict:
    """Month-end billing at this pace (ESTIMATE, ex.month_end_pace as card 5): green above the target, else amber, never red."""
    if not per["completed"]:
        return unavailable(key, label, "INR", "no completed working day yet, so there is no pace", "ESTIMATE")
    invoiced, target, run = ex.month_end_pace(rows, per["completed"], per["month_days"])
    if not rows or not target:
        return unavailable(key, label, "INR", "no sales target this month", "ESTIMATE")
    status = "green" if run > target else "amber"                          # our choice: green or amber only (as card 5)
    return entry(key, label, run, "INR", "ESTIMATE", None, status,
                 f"ESTIMATE: {ex.n(invoiced)} invoiced / {per['completed']} completed working days x {per['month_days']} working "
                 f"days; target {ex.n(target)}; {to_end(per)}")


def team_today_kpi(t, key: str, label: str) -> dict:
    """DSRs on target today: green at KPI_TEAM_TARGET_PCT or more; below it amber while the day is open, red after the close."""
    if not t or not t["dsrs_working"]:
        return unavailable(key, label, "share", "no DSR has a plan today")
    floor = num("KPI_TEAM_TARGET_PCT", "0.80")
    share = t["dsrs_on_target"] / t["dsrs_working"]
    return entry(key, label, ex.r4(share), "share", "FACT", None, "green" if share >= floor else short_of_target(),
                 f"{t['dsrs_on_target']} of {t['dsrs_working']} DSRs at or above their target; team target {pct(floor)}; {day_word()}")


def team_absent_kpi(t) -> dict:
    """DSRs absent or on leave today: no setting says how many is too many, so the status is None."""
    if not t or not t["dsr_count"]:
        return unavailable("team_absent_today", "DSRs absent or on leave today", "people", "no DSR in the team")
    return entry("team_absent_today", "DSRs absent or on leave today", t["dsrs_absent"] + t["dsrs_on_leave"], "people", "FACT",
                 None, None, f"{t['dsrs_absent']} absent and {t['dsrs_on_leave']} on leave of {t['dsr_count']} DSRs; {day_word()}; no limit is set")


def team_strip(viewer: str, row: dict, per: dict) -> list:
    """The six KPIs of an ASM or an RSM: the person's own row of each view (the row already covers everyone below)."""
    s, t = kpi.kpi_summary(viewer, row["persona_code"]), kpi.today_progress(viewer, row["persona_code"])
    q = next(iter(kpi.kpi_quality(viewer, row["persona_code"])), None)
    sales = ex.dsr_sales_rows(row["persona_code"], per["start"], per["q_end"])
    return [team_today_kpi(t, "team_on_target_today", "DSRs on target today"),
            score_kpi(s, "team_score", "Team days on target", "TEAM"),
            completion_kpi(s, "team_completion", "Visits made against plan"),
            invalid_kpi(q, "team_invalid_visits", "Invalid visits", per),
            team_absent_kpi(t),
            billing_kpi(sales, per, "team_month_end_billing", "Team month-end billing at this pace")]


def lowest_highest(row: dict) -> tuple:
    """(lowest, highest): the DSRs below the person with a score, sorted by (score, persona_code); first and last.

    Both hold the same person only when exactly one DSR is scored; none scored gives (None, None).
    """
    dsrs = [r for r in kpi.kpi_people(row["persona_code"], "DSR") if r["score_pct"] is not None]
    if not dsrs:
        return None, None
    dsrs.sort(key=lambda r: (r["score_pct"], r["persona_code"]))

    def one(r: dict) -> dict:
        return {"persona_code": r["persona_code"], "persona_name": r["persona_name"], "role": r["role"],
                "reports_to": r["reports_to"], "value": ex.r4(r["score_pct"]), "unit": "share",
                "status": "green" if r["score_on_target"] else "red",
                "caption": f"{r['score_days_met']} of {r['score_days']} completed days at or above the daily target, {through(r)}"}
    return one(dsrs[0]), one(dsrs[-1])


# ---------------------------------------------------------------- the five strips
def dsr_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """Six KPIs of one DSR (CONTRACT 3.13 A)."""
    row, per = check(viewer_code, persona_code, as_of)
    need_role(row, "DSR")
    me = row["persona_code"]
    s, t = kpi.kpi_summary(viewer_code, me), kpi.today_progress(viewer_code, me)
    q = next(iter(kpi.kpi_quality(viewer_code, me)), None)
    att = next(iter(kpi.attendance_counts(viewer_code, persona_codes=[me])), None)
    kpis = [visits_today_kpi(t), score_kpi(s, "month_score", "Days on target this month", "DSR"),
            completion_kpi(s, "month_completion", "Visits made against plan"), invalid_kpi(q, "invalid_visits", "Invalid visits", per),
            absent_kpi(att, per), billing_kpi(ex.dsr_sales_rows(me, per["start"], per["q_end"]), per, "month_end_billing",
                                              "Month-end billing at this pace")]
    return envelope(row, per, kpis)


def visits_today_kpi(t) -> dict:
    """Genuine visits today against the DSR_MIN_COMPLETION_PCT target; short of it: red when behind the pace, else amber."""
    key, label = "visits_today", "Genuine visits today"
    if not t or not t["dsrs_working"]:
        return unavailable(key, label, "visits", "no plan today (absent, on leave or not a working day)")
    met = t["genuine_today"] >= t["target_today"]
    status = "green" if met else ("red" if (t["behind_pace"] or not day_open()) else "amber")     # our choice: amber, red when behind or closed
    cap = f"of {t['planned_today']} planned, target {t['target_today']}; {day_word()}" + ("; behind the usual pace" if t["behind_pace"] else "")
    return entry(key, label, t["genuine_today"], "visits", "FACT", None, status, cap)


def absent_kpi(att, per: dict) -> dict:
    """Absent days this month: red at ABSENT_DAYS_ALERT or more, else green."""
    key, label = "absent_days", "Absent days this month"
    if att is None:
        return unavailable(key, label, "days", "no attendance record this month yet")
    alert = num("ABSENT_DAYS_ALERT", "2")
    return entry(key, label, att["absent_days"], "days", "FACT", None, "red" if att["absent_days"] >= alert else "green",
                 f"{att['leave_days']} leave days, {att['late_days']} late starts; {to_today(per)}; alert at {alert:g} absent days")


def tse_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """Six KPIs of one TSE: own market work, then the team of DSRs (CONTRACT 3.13 B)."""
    row, per = check(viewer_code, persona_code, as_of)
    need_role(row, "TSE")
    me = row["persona_code"]
    s, t = kpi.kpi_summary(viewer_code, me), kpi.today_progress(viewer_code, me)
    plan = next((r for r in ex.plan_rows(me, per["start"], per["q_end"]) if r["persona_code"] == me), None)
    kpis = [market_days_kpi(s, per), own_visits_kpi(t), plan_kpi(plan, per), team_today_kpi(t, "team_on_target_today", "DSRs on target today"),
            score_kpi(s, "team_score", "Team days on target", "TEAM"),
            billing_kpi(ex.dsr_sales_rows(me, per["start"], per["q_end"]), per, "team_month_end_billing",
                        "Team month-end billing at this pace")]
    return envelope(row, per, kpis)


def market_days_kpi(s, per: dict) -> dict:
    """Market days this month (V_TSE_DAY, includes the open day): green at MIN_MARKET_DAY_PCT of working days or more, else red."""
    key, label = "market_days", "Market days this month"
    if not s or not s["tse_working_days"]:
        return unavailable(key, label, "days", "no TSE working day this month yet")
    floor = num("MIN_MARKET_DAY_PCT", "0.66")
    return entry(key, label, s["tse_market_days"], "days", "FACT", None,
                 "green" if s["tse_market_days"] / s["tse_working_days"] >= floor else "red",
                 f"of {s['tse_working_days']} working days; a market day is {ex.value_of('MIN_VISITS_MARKET_DAY_TSE'):g} or more genuine "
                 f"visits; {to_today(per)}; target {pct(floor)} of working days")


def own_visits_kpi(t) -> dict:
    """The TSE's own genuine visits today against the market-day minimum; short of it: amber while open, red after close."""
    key, label = "own_visits_today", "Own genuine visits today"
    if not t or t["tse_genuine_today"] is None or not t["tse_planned_today"]:
        return unavailable(key, label, "visits", "no TSE plan today")
    ok = t["tse_genuine_today"] >= t["tse_min_visits"]
    return entry(key, label, t["tse_genuine_today"], "visits", "FACT", None, "green" if ok else short_of_target(),
                 f"of the {t['tse_min_visits']} that make a market day; {day_word()}")


def plan_kpi(plan, per: dict) -> dict:
    """The TSE's own visited / planned lines of the completed days (as card 4): green at ADHERENCE_MIN or more, else red."""
    key, label = "plan_adherence", "Visits made in plan"
    if not plan or not plan["planned"]:
        return unavailable(key, label, "share", "no planned visits on a completed working day yet")
    floor = num("ADHERENCE_MIN", "0.70")
    share = plan["visited"] / plan["planned"]
    return entry(key, label, ex.r4(share), "share", "FACT", None, "green" if share >= floor else "red",
                 f"{plan['visited']} of {plan['planned']} planned visits, {to_end(per)}; minimum {pct(floor)}")


def asm_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """Six KPIs of an ASM for the team below, plus the lowest and highest DSR (CONTRACT 3.13 C)."""
    row, per = check(viewer_code, persona_code, as_of)
    need_role(row, "ASM")
    low, high = lowest_highest(row)
    return envelope(row, per, team_strip(viewer_code, row, per), low, high)


def rsm_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """The same six KPIs for an RSM (in the demo data an RSM has one ASM, so the figures equal that ASM's)."""
    row, per = check(viewer_code, persona_code, as_of)
    need_role(row, "RSM")
    low, high = lowest_highest(row)
    return envelope(row, per, team_strip(viewer_code, row, per), low, high)


# ---------------------------------------------------------------- CH: strip and cards cannot disagree
def card_kpi(card: dict, key: str, label: str, unit: str, caption: str, part=None) -> dict:
    """A KPI copied from a card: value (the headline, or the part named `part`), change_pts and status are the card's."""
    value = card["headline_value"] if part is None else next((p["value"] for p in card["parts"] if p["key"] == part), None)
    return entry(key, label, value, unit, card["kind"] if part is None else "ESTIMATE", card["change_pts"], card["status"], caption)


def ch_kpi_strip(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """The cluster strip of a CH (CONTRACT 3.13 D): four KPIs copied from cards 1, 5, 3 and 4, two from the V_KPI views.

    The viewer must be that CH or the GT. build_cards is called with the CH as the scope, so a CH never sees the other cluster.
    """
    row, per = check(viewer_code, persona_code, as_of)
    need_role(row, "CH")
    if fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])["role"] not in ("GT", "CH"):
        raise NotAllowed("The cluster strip is for the Cluster Head or the Head of GT")        # build_cards allows only GT and CH
    cards = {c["id"]: c for c, _facts in ex.build_cards(row["persona_code"])}
    span = to_end(per)
    me = row["persona_code"]
    s, t = kpi.kpi_summary(viewer_code, me), kpi.today_progress(viewer_code, me)
    kpis = [card_kpi(cards["not_working_share"], "not_working_share", "People not working", "share",
                     f"people not working, {span}"),
            card_kpi(cards["mjp_adherence"], "mjp_adherence", "Visits made in plan", "share",
                     f"visits made in plan by DSRs and TSEs, {span}"),
            card_kpi(cards["month_end_forecast"], "month_end_attainment", "Month-end billing against target", "share",
                     "ESTIMATE: baseline month-end billing / target; " + str(cards["month_end_forecast"]["method"]), part="attainment"),
            card_kpi(cards["no_tse_outlets"], "no_tse_outlets", "Outlets with no TSE in market", "outlets",
                     f"outlets whose TSE had no market day, {span}"),
            score_kpi(s, "team_score", "Cluster days on target", "TEAM"),
            team_today_kpi(t, "team_on_target_today", "DSRs on target today")]
    return envelope(row, per, kpis)


# ---------------------------------------------------------------- one call for the screen
STRIPS = {"DSR": dsr_kpis, "TSE": tse_kpis, "ASM": asm_kpis, "RSM": rsm_kpis, "CH": ch_kpi_strip}


def role_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """The strip for the target's role; a GT target raises BadInput (GT uses the cards of 3.12)."""
    persona = persona_code or viewer_code
    row = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [persona])
    if row is None:
        raise NotFound(f"Unknown person {persona}")
    if row["role"] not in STRIPS:
        raise BadInput("The Head of GT uses the cards of the executive screen, not a KPI strip")
    return STRIPS[row["role"]](viewer_code, persona_code, as_of)
