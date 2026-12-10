"""Independent re-computation of the figures the AI summary and the AI assistant show (CONTRACT 3.10 addendum, A16).

Every metric below is computed from the CORE tables (and APP.ESCALATION_LOG / APP.TASKS for open items) with its own
queries, written from the rules in docs/policies and CONFIG_THRESHOLD, NOT from the V_* views. Two kinds:
  "independent"   the figure follows a rule written in docs/policies (genuine visit, daily target, market day, late
                  start) or is a plain count / sum of raw rows, so the check is a second, separate derivation;
  "re-derivation" the figure needs a definition that only the dashboard fixes (the score = days at target on completed
                  days, a manager = average of the people directly under; completion on completed days; the pace
                  window), so it is re-computed with the same definition from CORE, a different query but not an
                  independent definition. The label says so.
No Streamlit and no LLM here. Nothing in this module writes data.
"""
import logging
import math
import re
from functools import lru_cache
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from engine import clock
from engine._util import fetch

log = logging.getLogger("engine.verify")
INDEPENDENT, REDERIVED = "independent", "re-derivation"


# ---------------------------------------------------------------- the facts, read once from the raw tables
class Facts:
    """A snapshot of the raw tables on the demo clock, with every metric as an `m_<name>(code, **ctx)` method."""

    def __init__(self):
        self.now = clock.now_dt()
        self.today = self.now.strftime("%Y-%m-%d")
        self.month = self.today[:8] + "01"
        self.cfg = {r["param_name"]: r["value"] for r in fetch("SELECT param_name, value FROM CORE.CONFIG_THRESHOLD")}
        self.geofence = float(self.cfg["GEOFENCE_M"])
        self.min_minutes = float(self.cfg["MIN_VISIT_MIN"])
        self.dsr_pct = Decimal(self.cfg["DSR_MIN_COMPLETION_PCT"])
        self.score_target = Decimal(self.cfg.get("KPI_SCORE_TARGET_PCT", "0.66"))
        self.min_market = int(self.cfg["MIN_VISITS_MARKET_DAY"])
        self.late_after = self.cfg.get("LATE_START_AFTER", "10:30") + ":00"
        self.day_closed = self.now.strftime("%H:%M") >= self.cfg.get("KPI_DAY_CLOSE_TIME", "19:00")
        self._load_people()
        self._load_days()
        self._load_money()
        self._load_open_items()

    def _load_people(self) -> None:
        rows = fetch("SELECT persona_code, persona_name, role, reports_to FROM CORE.HIERARCHY_MASTER")
        self.people = {r["persona_code"]: r for r in rows}
        self.kids = defaultdict(list)
        for r in rows:
            if r["reports_to"]:
                self.kids[r["reports_to"]].append(r["persona_code"])

    def _load_days(self) -> None:
        self.att = {(r["persona_code"], r["att_date"]): (r["status"], r["day_start"]) for r in fetch(
            "SELECT persona_code, att_date, status, day_start FROM CORE.ATTENDANCE_LOG WHERE att_date <= CAST(? AS DATE)",
            [self.today])}
        self.plan = Counter()
        for r in fetch("SELECT persona_code, plan_date FROM CORE.JOURNEY_PLAN WHERE visit_status <> 'Removed' "
                       "AND plan_date <= CAST(? AS DATE)", [self.today]):
            self.plan[(r["persona_code"], r["plan_date"])] += 1
        self.visits = defaultdict(Counter)           # (person, day) -> total / genuine / invalid / mock / geo / short
        for r in fetch("SELECT persona_code, visit_date, distance_m, duration_min, mock_location, outcome, check_out "
                       "FROM CORE.VISIT_LOG WHERE visit_date <= CAST(? AS DATE)", [self.today]):
            c = self.visits[(r["persona_code"], r["visit_date"])]
            c["total"] += 1
            if r["check_out"] is None:                  # still open: neither genuine nor invalid yet
                continue
            geo, short, mock = r["distance_m"] > self.geofence, r["duration_min"] < self.min_minutes, bool(r["mock_location"])
            c["geo"] += geo
            c["short"] += short
            c["mock"] += mock
            if geo or short or mock or r["outcome"] is None:
                c["invalid"] += 1
            else:
                c["genuine"] += 1
        spine = {d for (p, d) in self.att if self.people[p]["role"] == "DSR"} | {d for (p, d) in self.plan if self.people[p]["role"] == "DSR"}
        self.done_dates = sorted(d for d in spine if self.month <= d < self.today or (d == self.today and self.day_closed))

    def _load_money(self) -> None:
        win = [self.month, self.today]
        self.sales = {r["dsr_code"]: r for r in fetch(
            "SELECT dsr_code, SUM(line_value) AS value, COUNT(DISTINCT invoice_id) AS bills, COUNT(DISTINCT outlet_code) AS outlets "
            "FROM CORE.INVOICE_LINE WHERE invoice_date >= CAST(? AS DATE) AND invoice_date <= CAST(? AS DATE) GROUP BY dsr_code", win)}
        self.ordered = {r["dsr_code"]: r["value"] for r in fetch(
            "SELECT dsr_code, SUM(line_value) AS value FROM CORE.ORDER_LINE WHERE order_date >= CAST(? AS DATE) "
            "AND order_date <= CAST(? AS DATE) GROUP BY dsr_code", win)}
        self.targets = {r["persona_code"]: r for r in fetch(
            "SELECT persona_code, target_value FROM CORE.TARGETS WHERE role = 'DSR' AND target_month = CAST(? AS DATE)", [self.month])}

    def _load_open_items(self) -> None:
        self.esc = fetch("SELECT status, subject_persona, to_persona, from_persona, escalated_at FROM APP.ESCALATION_LOG")
        self.pending = Counter(r["persona_code"] for r in fetch(
            "SELECT persona_code FROM CORE.PLAN_HEADER WHERE plan_status = 'Pending'"))
        self.tasks = Counter(r["assigned_to"] for r in fetch("SELECT assigned_to FROM APP.TASKS WHERE status <> 'Done'"))
        self.outlets = fetch("SELECT dsr_code, permanently_closed FROM CORE.OUTLET_MASTER")

    # ---- scope
    def scope(self, code: str) -> list:
        """The person and everyone below them, from HIERARCHY_MASTER."""
        out, todo = [], [code]
        while todo:
            c = todo.pop()
            out.append(c)
            todo += self.kids.get(c, [])
        return out

    def dsrs(self, code: str) -> list:
        return sorted(c for c in self.scope(code) if self.people[c]["role"] == "DSR")

    # ---- one DSR day
    def present(self, code: str, day: str) -> bool:
        return self.att.get((code, day), (None, None))[0] == "Present"

    def planned(self, code: str, day: str) -> int:
        return self.plan[(code, day)]

    def genuine(self, code: str, day: str) -> int:
        return self.visits[(code, day)]["genuine"] if (code, day) in self.visits else 0

    def day_target(self, planned: int) -> int:
        """Smallest whole number of genuine visits that is at least DSR_MIN_COMPLETION_PCT of the plan."""
        return math.ceil(self.dsr_pct * planned)

    def target_met(self, code: str, day: str) -> bool:
        planned = self.planned(code, day)
        return self.present(code, day) and planned > 0 and self.genuine(code, day) >= self.day_target(planned)

    def _days(self, code: str, upto=None) -> list:
        return [d for d in self.done_dates if (upto is None or d <= upto) and self.present(code, d) and self.planned(code, d) > 0]

    # ---- scores
    def dsr_score(self, code: str, upto=None):
        """(days met, days) of one DSR over completed working days."""
        days = self._days(code, upto)
        return sum(self.target_met(code, d) for d in days), len(days)

    def score(self, code: str, upto=None):
        """DSR: days met / days. Anyone above: the average of the scores of the people directly under (None are left out)."""
        if self.people[code]["role"] == "DSR":
            met, days = self.dsr_score(code, upto)
            return met / days if days else None
        under = [s for s in (self.score(k, upto) for k in self.kids.get(code, [])) if s is not None]
        return sum(under) / len(under) if under else None

    def through(self):
        return self.done_dates[-1] if self.done_dates else None

    def previous(self):
        return self.done_dates[-2] if len(self.done_dates) > 1 else None

    # ---- metrics: score
    def m_score_pct(self, code, **_):
        s = self.score(code, self.through())
        return None if s is None else round(100 * s, 1)

    def m_score_days_met(self, code, **_):
        return self.dsr_score(code, self.through())[0] if self.people[code]["role"] == "DSR" else None

    def m_score_days(self, code, **_):
        return self.dsr_score(code, self.through())[1] if self.people[code]["role"] == "DSR" else None

    def m_trend_points(self, code, **_):
        now, before = self.score(code, self.through()), self.score(code, self.previous())
        return None if now is None or before is None else round((now - before) * 100, 1)

    m_score_trend_pts = m_trend_points

    def m_on_target(self, code, **_):
        s = self.score(code, self.through())
        return None if s is None else Decimal(repr(s)) >= self.score_target

    def _done_totals(self, code):
        planned = genuine = 0
        for c in self.dsrs(code):
            for d in self.done_dates:
                if self.present(c, d):
                    planned += self.planned(c, d)
                    genuine += self.genuine(c, d)
        return planned, genuine

    def m_planned_done(self, code, **_):
        return self._done_totals(code)[0]

    def m_genuine_done(self, code, **_):
        return self._done_totals(code)[1]

    def m_completion_done_pct(self, code, **_):
        planned, genuine = self._done_totals(code)
        return round(100 * genuine / planned, 1) if planned else None

    def m_missed_outlets(self, code, **_):
        planned, genuine = self._done_totals(code)
        return planned - genuine

    # ---- metrics: visit quality, month to date (the demo day included)
    def _mtd(self, code, key, people=None):
        return sum(self.visits[(c, d)][key] for c in (people or self.dsrs(code)) for d in self._month_days()
                   if (c, d) in self.visits)

    def _month_days(self):
        out, day = [], datetime.strptime(self.month, "%Y-%m-%d")
        while day.strftime("%Y-%m-%d") <= self.today:
            out.append(day.strftime("%Y-%m-%d"))
            day += timedelta(days=1)
        return out

    def m_visits(self, code, **_):
        return self._mtd(code, "total")

    def m_genuine_visits_mtd(self, code, **_):
        return self._mtd(code, "genuine")

    def m_invalid_visits(self, code, **_):
        return self._mtd(code, "invalid")

    def m_mock_gps_visits(self, code, **_):
        return self._mtd(code, "mock")

    def m_invalid_geofence(self, code, **_):
        return self._mtd(code, "geo")

    def m_invalid_too_short(self, code, **_):
        return self._mtd(code, "short")

    def m_invalid_pct(self, code, **_):
        """Whole percent."""
        visits = self._mtd(code, "total")
        return round(100 * self._mtd(code, "invalid") / visits) if visits else None

    def m_invalid_frac(self, code, **_):
        visits = self._mtd(code, "total")
        return self._mtd(code, "invalid") / visits if visits else None

    # ---- metrics: today (team of the person; the working DSRs only)
    def _today_rows(self, code):
        return [(c, self.planned(c, self.today), self.genuine(c, self.today)) for c in self.dsrs(code) if self.present(c, self.today)]

    def m_planned_today(self, code, **_):
        return sum(p for _c, p, _g in self._today_rows(code))

    def m_genuine_today(self, code, **_):
        return sum(g for _c, _p, g in self._today_rows(code))

    def m_invalid_today(self, code, **_):
        return sum(self.visits[(c, self.today)]["invalid"] for c, _p, _g in self._today_rows(code) if (c, self.today) in self.visits)

    def m_target_today(self, code, **_):
        return sum(self.day_target(p) for _c, p, _g in self._today_rows(code))

    def m_remaining_to_target(self, code, **_):
        return sum(max(self.day_target(p) - g, 0) for _c, p, g in self._today_rows(code))

    def m_still_to_visit(self, code, **_):
        return max(self.m_planned_today(code) - self.m_genuine_today(code), 0)

    def m_dsrs_working(self, code, **_):
        return sum(1 for _c, p, _g in self._today_rows(code) if p > 0)

    def m_dsrs_absent(self, code, **_):
        return sum(1 for c in self.dsrs(code) if self.att.get((c, self.today), (None,))[0] == "Absent")

    def m_dsrs_on_leave(self, code, **_):
        return sum(1 for c in self.dsrs(code) if self.att.get((c, self.today), (None,))[0] == "Leave")

    def m_dsr_count(self, code, **_):
        return len(self.dsrs(code))

    def m_dsrs_not_checked_in(self, code, **_):
        return sum(1 for c, p, _g in self._today_rows(code) if p > 0 and (c, self.today) not in self.visits)

    # ---- metrics: pace (a DSR, now)
    def m_expected_genuine(self, code, **_):
        planned = self.planned(code, self.today)
        return round(self._expected(self.day_target(planned)), 1)

    def _expected(self, target) -> float:
        def minutes(text):
            h, m = text.split(":")[:2]
            return int(h) * 60 + int(m)
        start, end = minutes(self.cfg.get("PACE_START_TIME", "09:40")), minutes(self.cfg.get("PACE_END_TIME", "15:30"))
        at = self.now.hour * 60 + self.now.minute
        return float(target) * min(max((at - start) / (end - start), 0.0), 1.0)

    def m_behind_pace(self, code, **_):
        if self.people[code]["role"] != "DSR":
            return None
        planned = self.planned(code, self.today)
        if not self.present(code, self.today) or planned <= 0:
            return False
        tol = float(self.cfg.get("PACE_TOLERANCE", "0.30"))
        return self.genuine(code, self.today) < self._expected(self.day_target(planned)) * (1 - tol)

    def m_dsrs_behind_pace(self, code, **_):
        return sum(1 for c in self.dsrs(code) if self.m_behind_pace(c))

    # ---- metrics: one DSR day (code, day=)
    def m_day_planned(self, code, day=None, **_):
        return self.planned(code, day)

    def m_day_genuine(self, code, day=None, **_):
        return self.genuine(code, day)

    def m_day_target(self, code, day=None, **_):
        return self.day_target(self.planned(code, day))

    def m_day_completion_pct(self, code, day=None, **_):
        planned = self.planned(code, day)
        return round(100 * self.genuine(code, day) / planned, 1) if planned else None

    # ---- metrics: a window of completed working days (start=, end= as YYYY-MM-DD; the DSRs of the person's team)
    def _win(self, code, start, end):
        planned = genuine = 0
        for c in self.dsrs(code):
            for d in self.done_dates:
                if start <= d <= end and self.present(c, d):
                    planned += self.planned(c, d)
                    genuine += self.genuine(c, d)
        return planned, genuine

    def m_win_planned(self, code, start=None, end=None, **_):
        return self._win(code, start, end)[0]

    def m_win_genuine(self, code, start=None, end=None, **_):
        return self._win(code, start, end)[1]

    def m_win_missed(self, code, start=None, end=None, **_):
        planned, genuine = self._win(code, start, end)
        return planned - genuine

    # ---- metrics: attendance (the person's own days)
    def _days_of(self, code, status, window):
        lo = self.month if window == "month" else "0000-00-00"
        return sorted(d for (c, d), (s, _t) in self.att.items() if c == code and s == status and lo <= d <= self.today)

    def _late_days(self, code, window):
        lo = self.month if window == "month" else "0000-00-00"
        return sorted(d for (c, d), (s, t) in self.att.items()
                      if c == code and s == "Present" and t is not None and lo <= d <= self.today and t[11:19] > self.late_after)

    def m_att(self, code, kind="absent", window="month", **_):
        """Days off or late for one DSR / TSE; None for anyone else (no attendance rows)."""
        if self.people[code]["role"] not in ("DSR", "TSE"):
            return None
        if kind == "late":
            return len(self._late_days(code, window))
        if kind == "days_off":
            return len(self._days_of(code, "Absent", window)) + len(self._days_of(code, "Leave", window))
        return len(self._days_of(code, {"absent": "Absent", "leave": "Leave"}[kind], window))

    def m_today_status(self, code, status=None, **_):
        return self.att.get((code, self.today), (None,))[0] == status

    def m_late_today(self, code, **_):
        return self.today in self._late_days(code, "month")

    def m_last_absent_date(self, code, **_):
        days = self._days_of(code, "Absent", "month")
        return days[-1] if days else None

    # ---- metrics: sales, month to date (a person = the DSRs below them)
    def m_invoiced_value(self, code, **_):
        return float(sum(float((self.sales.get(c) or {}).get("value") or 0) for c in self.dsrs(code)))

    def m_ordered_value(self, code, **_):
        return float(sum(float(self.ordered.get(c) or 0) for c in self.dsrs(code)))

    def m_target_value(self, code, **_):
        return float(sum(float((self.targets.get(c) or {}).get("target_value") or 0) for c in self.dsrs(code)))

    def m_achievement_pct(self, code, **_):
        target = self.m_target_value(code)
        return round(100 * self.m_invoiced_value(code) / target) if target > 0 else None

    def m_bills(self, code, **_):
        return int(sum(int((self.sales.get(c) or {}).get("bills") or 0) for c in self.dsrs(code)))

    def m_billed_outlets(self, code, **_):
        return int(sum(int((self.sales.get(c) or {}).get("outlets") or 0) for c in self.dsrs(code)))

    # ---- metrics: TSE market days (the TSE's own genuine visits, docs/policies/tse-market-day.md)
    def m_working_days(self, code, **_):
        if self.people[code]["role"] != "TSE":
            return None
        return sum(1 for d in self._month_days() if self.present(code, d))

    def m_market_days(self, code, **_):
        if self.people[code]["role"] != "TSE":
            return None
        return sum(1 for d in self._month_days() if self.present(code, d) and self.genuine(code, d) >= self.min_market)

    # ---- metrics: open items
    def m_open_escalations(self, code, **_):
        team = set(self.scope(code))
        return sum(1 for e in self.esc if e["status"] == "Open" and e["subject_persona"] in team)

    def m_pending_plans(self, code, **_):
        return sum(self.pending[c] for c in self.scope(code))

    def m_open_tasks(self, code, **_):
        return sum(self.tasks[c] for c in self.scope(code))

    def m_received_open(self, code, **_):
        return sum(1 for e in self.esc if e["status"] == "Open" and e["to_persona"] == code)

    def m_received_resolved(self, code, **_):
        return sum(1 for e in self.esc if e["status"] == "Resolved" and e["to_persona"] == code)

    def m_oldest_open_hours(self, code, **_):
        now = self.now.replace(second=0, microsecond=0)
        ages = [(now - datetime.strptime(e["escalated_at"], "%Y-%m-%d %H:%M:%S").replace(second=0)).total_seconds() / 3600
                for e in self.esc if e["status"] == "Open" and e["to_persona"] == code]
        return max(ages) if ages else None

    # ---- metrics: head counts and outlets
    def m_people(self, code, role=None, **_):
        return sum(1 for c in self.scope(code) if c != code and self.people[c]["role"] == role)

    def _outlet_rows(self, code):
        team = set(self.dsrs(code))
        return [o for o in self.outlets if o["dsr_code"] in team]

    def m_outlets(self, code, **_):
        return len(self._outlet_rows(code))

    def m_closed_outlets(self, code, **_):
        return sum(1 for o in self._outlet_rows(code) if o["permanently_closed"])

    def m_active_outlets(self, code, **_):
        return self.m_outlets(code) - self.m_closed_outlets(code)


# ---------------------------------------------------------------- the registry: metric -> (kind, tolerance)
METRICS = {
    "score_pct": (REDERIVED, 0.05), "score_days_met": (REDERIVED, 0), "score_days": (REDERIVED, 0),
    "trend_points": (REDERIVED, 0.05), "score_trend_pts": (REDERIVED, 0.05), "on_target": (REDERIVED, 0), "planned_done": (REDERIVED, 0),
    "genuine_done": (INDEPENDENT, 0), "completion_done_pct": (REDERIVED, 0.05), "missed_outlets": (REDERIVED, 0),
    "visits": (INDEPENDENT, 0), "genuine_visits_mtd": (INDEPENDENT, 0), "invalid_visits": (INDEPENDENT, 0),
    "mock_gps_visits": (INDEPENDENT, 0), "invalid_geofence": (INDEPENDENT, 0), "invalid_too_short": (INDEPENDENT, 0),
    "invalid_pct": (INDEPENDENT, 0.5), "invalid_frac": (INDEPENDENT, 1e-4),
    "planned_today": (INDEPENDENT, 0), "genuine_today": (INDEPENDENT, 0), "invalid_today": (INDEPENDENT, 0),
    "target_today": (INDEPENDENT, 0), "remaining_to_target": (REDERIVED, 0), "still_to_visit": (REDERIVED, 0),
    "dsrs_working": (INDEPENDENT, 0), "dsrs_absent": (INDEPENDENT, 0), "dsrs_on_leave": (INDEPENDENT, 0),
    "dsr_count": (INDEPENDENT, 0), "dsrs_not_checked_in": (INDEPENDENT, 0),
    "expected_genuine": (REDERIVED, 0.05), "behind_pace": (REDERIVED, 0), "dsrs_behind_pace": (REDERIVED, 0),
    "day_planned": (INDEPENDENT, 0), "day_genuine": (INDEPENDENT, 0), "day_target": (INDEPENDENT, 0),
    "day_completion_pct": (INDEPENDENT, 0.05), "win_planned": (INDEPENDENT, 0), "win_genuine": (INDEPENDENT, 0),
    "win_missed": (REDERIVED, 0),
    "att": (INDEPENDENT, 0), "today_status": (INDEPENDENT, 0), "late_today": (INDEPENDENT, 0),
    "last_absent_date": (INDEPENDENT, 0),
    "invoiced_value": (INDEPENDENT, 0.5), "ordered_value": (INDEPENDENT, 0.5), "target_value": (INDEPENDENT, 0.5),
    "achievement_pct": (INDEPENDENT, 0.5), "bills": (INDEPENDENT, 0), "billed_outlets": (INDEPENDENT, 0),
    "working_days": (INDEPENDENT, 0), "market_days": (INDEPENDENT, 0),
    "open_escalations": (INDEPENDENT, 0), "pending_plans": (INDEPENDENT, 0), "open_tasks": (INDEPENDENT, 0),
    "received_open": (INDEPENDENT, 0), "received_resolved": (INDEPENDENT, 0), "oldest_open_hours": (INDEPENDENT, 0.51),
    "people": (INDEPENDENT, 0), "outlets": (INDEPENDENT, 0), "closed_outlets": (INDEPENDENT, 0), "active_outlets": (INDEPENDENT, 0),
}


def _same(expected, shown, tol) -> bool:
    if expected is None or shown is None:
        return expected is None and shown is None
    if isinstance(expected, (bool, str)) or isinstance(shown, (bool, str)):
        return expected == shown
    return abs(float(expected) - float(shown)) <= tol + 1e-9


def check(facts: Facts, code: str, metric: str, shown, **ctx) -> dict:
    """Compare one shown figure with its re-computation. status: ok | mismatch | error. kind: independent | re-derivation."""
    kind, tol = METRICS[metric]
    try:
        expected = getattr(facts, "m_" + metric)(code, **ctx)
    except Exception as err:                       # the checker must never take the answer down: report and go on
        log.warning("verify %s %s failed: %s: %s", metric, code, type(err).__name__, err)
        return {"status": "error", "kind": kind, "expected": None, "error": f"{type(err).__name__}: {err}"}
    ok = _same(expected, shown, tol)
    if not ok:
        log.warning("verify MISMATCH %s %s %s: shown %r, recomputed %r", code, metric, ctx or "", shown, expected)
    return {"status": "ok" if ok else "mismatch", "kind": kind, "expected": expected}


def resolve_att(column: str):
    """Attendance column names -> (metric, ctx) or None: absent_days, leave_days_this_month, late_days_since_start, days_off_this_month..."""
    m = re.fullmatch(r"(absent|leave|late|days_off)(?:_days)?_(this_month|since_start)", column)
    if m:
        return "att", {"kind": m.group(1), "window": "month" if m.group(2) == "this_month" else "all"}
    plain = {"absent_days": "absent", "leave_days": "leave", "late_days": "late", "late_starts": "late"}
    return ("att", {"kind": plain[column], "window": "month"}) if column in plain else None


def metric_for(column: str, mapping: dict):
    """(metric, ctx) for a table column given an intent's mapping (name or (name, ctx)); attendance names resolve by pattern."""
    if column in mapping.get("_att", ()):
        return resolve_att(column)
    spec = mapping.get(column)
    if spec is None:
        return None
    return (spec, {}) if isinstance(spec, str) else spec


# ---------------------------------------------------------------- intent tables: which column is which metric
def _same_names(*names) -> dict:
    return {n: n for n in names}


SCORE = _same_names("score_pct", "on_target", "trend_points", "completion_done_pct")
TODAY = _same_names("planned_today", "genuine_today", "invalid_today", "target_today", "remaining_to_target")
QUALITY = _same_names("visits", "invalid_visits", "mock_gps_visits", "invalid_geofence", "invalid_too_short", "invalid_pct")
SALES = _same_names("invoiced_value", "ordered_value", "target_value", "achievement_pct", "bills")
ATT = {"_att": ("absent_days", "leave_days", "late_days", "late_starts", "absent_days_this_month", "absent_days_since_start",
                "leave_days_this_month", "leave_days_since_start", "late_days_this_month", "late_days_since_start",
                "days_off_this_month", "days_off_since_start")}
# intent -> (row key columns, {column: metric}).  key ("viewer",) = one row about the asker's own team.
INTENT_FIGURES = {
    "team_status": (("persona_code",), {**SCORE, **TODAY}),
    "headline": (("persona_code",), {**SCORE, **TODAY}),
    "my_score": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "score_trend": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "below_target": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "worst": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "best": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "ranking": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "at_target_count": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days"}),
    "missed_target": (("persona_code", "plan_date"), {"planned": "day_planned", "genuine_visits": "day_genuine",
                                                      "target": "day_target", "completion_pct": "day_completion_pct"}),
    "behind": (("persona_code",), {"planned": "day_planned_today", "target": "target_today_dsr", "genuine_visits": "genuine_today",
                                   "expected_genuine": "expected_genuine"}),
    "completion": (("persona_code",), _same_names("genuine_done", "planned_done", "completion_done_pct")),
    "visits_today": (("persona_code",), TODAY),
    "target_gap_today": (("persona_code",), TODAY),
    "outlets_left": (("viewer",), {**_same_names("planned_today", "genuine_today", "target_today", "remaining_to_target",
                                                  "still_to_visit")}),
    "present_today": (("persona_code",), _same_names("dsr_count", "dsrs_working", "dsrs_absent", "dsrs_on_leave")),
    "not_checked_in": (("persona_code",), _same_names("dsrs_working", "dsrs_not_checked_in")),
    "absent": (("persona_code",), {"last_absent_date": "last_absent_date",
                                   "absent_today": ("today_status", {"status": "Absent"}), **ATT}),
    "leave": (("persona_code",), {"leave_today": ("today_status", {"status": "Leave"}), **ATT}),
    "late": (("persona_code",), {"late_today": "late_today", **ATT}),
    "leave_ranking": (("persona_code",), ATT),
    "person_fact": (("persona_code",), {**ATT, **SALES}),
    "missed_outlets": (("persona_code",), {"planned": "win_planned", "genuine": "win_genuine", "missed": "win_missed"}),
    "open_escalations": (("persona_code",), _same_names("received_open", "oldest_open_hours")),
    "escalations_resolved": (("persona_code",), {"resolved": "received_resolved"}),
    "oldest_escalation": (("persona_code",), {"open_escalations": "received_open", "oldest_open_hours": "oldest_open_hours_int"}),
    "pending_plans": (("persona_code",), _same_names("pending_plans")),
    "open_tasks": (("persona_code",), _same_names("open_tasks")),
    "invalid_visits": (("persona_code",), QUALITY),
    "invalid_by_reason": (("persona_code",), {"visits": "visits", "invalid": "invalid_visits", "invalid_geofence": "invalid_geofence",
                                              "invalid_mock": "mock_gps_visits", "invalid_too_short": "invalid_too_short"}),
    "invalid_ranking": (("persona_code",), {"visits": "visits", "invalid": "invalid_visits", "invalid_pct": "invalid_frac"}),
    "market_day": (("persona_code",), _same_names("market_days", "working_days")),
    "sales": (("persona_code",), SALES),
    "team_size": (("role",), {"people": "people"}),
    "compare": (("measure",), {}),        # checked measure by measure: COMPARE_MEASURES, verify_compare
    "person": (("persona_code",), {**SCORE, "days_at_target": "score_days_met", "completed_days": "score_days",
                                   "absent_days": ("att", {"kind": "absent", "window": "month"}),
                                   "late_starts": ("att", {"kind": "late", "window": "month"}),
                                   "invalid_visits": "invalid_visits", "behind_pace": "behind_pace", "open_escalations": "received_open"}),
}
# Intents whose figures are NOT re-computed here, and why (tests/test_verify.py UNVERIFIED lists the same):
UNVERIFIED = {
    "what_today": "a list of counts taken from five other sources; each count is checked in its own intent",
    "overdue_tasks": "rows of the stored task records; the selection (past due) is the code's own rule",
    "tasks_by_me": "rows of the stored task records",
    "escalations_to_me": "rows of the stored escalation records",
    "attention": "the reasons are text built from several figures",
    "outlet_counts": "only the whole-team row is re-computed; grouped tables are not",
    "my_manager": "a lookup of the hierarchy table, no figure",
    "plan_tomorrow": "a lookup of plan rows, no figure",
    "area": "a lookup of beat master data (which DSR covers which beat), no figure",
    "late_window": "the window is read from the question text, which this module does not see",
    "absent_window": "the window is read from the question text",
    "leave_window": "the window is read from the question text",
}
COMPARE_MEASURES = {
    "score %": "score_pct", "visit completion %": "completion_done_pct", "invoiced value": "invoiced_value",
    "sales against target %": "achievement_pct", "absent days this month": ("att", {"kind": "absent", "window": "month"}),
    "leave days this month": ("att", {"kind": "leave", "window": "month"}),
    "late starts this month": ("att", {"kind": "late", "window": "month"}),
    "invalid visits this month": "invalid_visits"}


def _extra_metrics() -> None:
    """Metrics that only exist under another column name (aliases with a fixed context)."""
    def day_planned_today(self, code, **_):
        return self.planned(code, self.today)

    def target_today_dsr(self, code, **_):
        return self.day_target(self.planned(code, self.today))

    def oldest_int(self, code, **_):
        hours = self.m_oldest_open_hours(code)
        return None if hours is None else round(hours)
    Facts.m_day_planned_today, Facts.m_target_today_dsr, Facts.m_oldest_open_hours_int = day_planned_today, target_today_dsr, oldest_int
    METRICS.update({"day_planned_today": (INDEPENDENT, 0), "target_today_dsr": (INDEPENDENT, 0),
                    "oldest_open_hours_int": (INDEPENDENT, 0.51)})


_extra_metrics()


def verify_table(facts: Facts, intent: str, rows: list, viewer: str, window=None) -> list:
    """Check every mapped cell of an intent table. Returns [{row, col, status, kind, expected, shown}].

    `window` = (start, end) dates, for the intents whose table covers a window read from the question (missed_outlets)."""
    spec = INTENT_FIGURES.get(intent)
    if spec is None or not rows:
        return []
    keys, mapping = spec
    out = []
    for row in rows:
        row_id = viewer if keys == ("viewer",) else "|".join(str(row.get(k)) for k in keys)
        code = viewer if keys in (("viewer",), ("role",)) else row.get("persona_code")
        if code is None or code not in facts.people:
            continue
        for column, shown in row.items():
            found = metric_for(column, mapping)
            if found is None:
                continue
            metric, ctx = found
            ctx = dict(ctx)
            if "plan_date" in keys:
                ctx["day"] = row.get("plan_date")
            if metric.startswith("win_") and window:
                ctx["start"], ctx["end"] = window
            if intent == "team_size":
                ctx["role"] = row.get("role")
            res = check(facts, code, metric, shown, **ctx)
            out.append({"row": row_id, "col": column, "shown": shown, **res})
    return out


def verify_compare(facts: Facts, rows: list) -> list:
    """The compare table: one row per measure, one column per person."""
    out = []
    for row in rows:
        spec = COMPARE_MEASURES.get(row.get("measure"))
        if spec is None:
            continue
        metric, ctx = (spec, {}) if isinstance(spec, str) else spec
        for col, shown in row.items():
            if col in facts.people:
                out.append({"row": row["measure"], "col": col, "shown": shown, **check(facts, col, metric, shown, **ctx)})
    return out


def reconciled_label(cells: list) -> str:
    """The weakest label of a source: mismatch > not_verified > none > re-derivation > independent."""
    if any(c["status"] == "mismatch" for c in cells):
        return "mismatch"
    if any(c["status"] == "error" for c in cells):
        return "not_verified"
    if not cells:
        return "none"
    return REDERIVED if any(c["kind"] == REDERIVED for c in cells) else INDEPENDENT


# ---------------------------------------------------------------- which tables a view sits on (read from sql/*.sql, never guessed)
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
VIEW_DEF = re.compile(r"CREATE OR REPLACE VIEW (?:APP\.)?(V_[A-Z_]+) AS(.*?)(?=CREATE OR REPLACE VIEW|\Z)", re.S)
TABLE_REF = re.compile(r"(CORE|APP)\.([A-Z][A-Z_]+)")


@lru_cache(maxsize=1)
def _view_bodies() -> dict:
    text = chr(10).join(p.read_text(encoding="utf-8") for p in sorted(SQL_DIR.glob("*.sql")))
    text = re.sub(r"--[^" + chr(10) + "]*", "", text)
    return {m.group(1): m.group(2) for m in VIEW_DEF.finditer(text)}


def view_tables(view: str, _seen=None) -> list:
    """The CORE / APP tables a view reads, following the views it is built on (parsed from sql/*.sql)."""
    seen, bodies, out = _seen if _seen is not None else set(), _view_bodies(), set()
    if view.upper() in seen or view.upper() not in bodies:
        return []
    seen.add(view.upper())
    for schema, name in TABLE_REF.findall(bodies[view.upper()]):
        if name.startswith("V_"):
            out.update(view_tables(name, seen))
        else:
            out.add(f"{schema}.{name}")
    return sorted(out)


# ---------------------------------------------------------------- kpi_children (the hierarchy drill-down)
LEVELS = {"GT": "Head of GT", "CH": "Cluster Head", "RSM": "Regional Sales Manager", "ASM": "Area Sales Manager",
          "TSE": "Territory Sales Executive", "DSR": "DSR"}


def verify_children(facts: Facts, viewer: str, person: str, rows: list) -> dict:
    """Reconcile the rows of kpi.kpi_children(viewer, person): who is listed, order, level names, scores, flags, breadcrumb.

    Scores are `re-derivation` (same score definition, recomputed from CORE). Returns {"cells": [...], "problems": [...]};
    cells use the same shape as check() so reconciled_label() applies; problems are structure errors (wrong people, order, path).
    """
    cells, problems = [], []
    expected = sorted(facts.kids.get(person, []))
    if sorted(r["persona_code"] for r in rows) != expected:
        problems.append(f"children of {person}: shown {sorted(r['persona_code'] for r in rows)}, expected {expected}")
    score = {c: facts.score(c, facts.through()) for c in expected}
    order = sorted(expected, key=lambda c: (score[c] is None, score[c] if score[c] is not None else 0, c))
    if [r["persona_code"] for r in rows] != order:
        problems.append("rows are not worst score first with no-score last")
    for r in rows:
        code = r["persona_code"]
        if code not in facts.people:
            continue
        shown = None if r["score_pct"] is None else round(100 * float(r["score_pct"]), 1)
        cells.append({"row": code, "col": "score_pct", "shown": shown, **check(facts, code, "score_pct", shown)})
        on = check(facts, code, "on_target", r["on_target"])
        cells.append({"row": code, "col": "on_target", "shown": r["on_target"], **on})
        if r["level"] != LEVELS[facts.people[code]["role"]] or r["role"] != facts.people[code]["role"]:
            problems.append(f"{code}: level/role {r['role']}/{r['level']}")
        if r["has_children"] != bool(facts.kids.get(code)):
            problems.append(f"{code}: has_children {r['has_children']}")
        if abs(float(r["target_pct"]) - float(facts.score_target)) > 1e-9:
            problems.append(f"{code}: target_pct {r['target_pct']}")
        want = []
        up = person
        while up is not None:
            want.append(up)
            if up == viewer:
                break
            up = facts.people[up]["reports_to"]
        if [p["persona_code"] for p in r["path"]] != want[::-1]:
            problems.append(f"{code}: breadcrumb {[p['persona_code'] for p in r['path']]}")
    return {"cells": cells, "problems": problems}
