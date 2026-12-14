"""Signal rules (item 3): pure functions over DSR-level and person-level rows. No SQL and no Streamlit in the rules.

Every threshold comes from the `settings` dict, which `load_settings()` fills from CONFIG_THRESHOLD; nothing is hard-coded.
Group figures (a cluster, the company) are built by summing the DSR-level or person-level rows passed in, never by
summing leader roll-up rows. All meanings are working readings, not confirmed (docs/working_assumptions.md).

A signal is a dict:
  {"signal_code", "subject_type", "subject_code", "period_start", "period_end", "numbers": {...},
   "setting": {"name", "value"}, "breach_ratio", "severity": "breach"}
breach_ratio = how far past the setting the measured value is (1.0 = exactly on it): value / limit for an upper limit,
limit / value for a floor, None when the value is 0 under a floor.
"""

from engine._util import config_value

SETTING_NAMES = ["NO_MARKET_DAY_STREAK", "MIN_VISITS_MARKET_DAY", "ABSENT_DAYS_ALERT", "ADHERENCE_MIN", "RUNRATE_GAP",
                 "OUTSIDE_APP_RATE", "INVALID_PCT_ALERT", "INVALID_VISITS_ESCALATE"]
# A rule, not a setting: the order in which one person's signals are ranked; the first is the headline (not confirmed).
HEADLINE_ORDER = ["NO_MARKET_DAY_STREAK", "ABSENT_DAYS", "RUNRATE_GAP", "OUTSIDE_APP_RATE", "ADHERENCE_FLOOR",
                  "INVALID_SHARE", "INVALID_DAY"]
OPTIONAL_NAMES = ["MIN_VISITS_MARKET_DAY_DSR", "MIN_VISITS_MARKET_DAY_TSE"]      # used when present, else the plain key


def load_settings() -> dict:
    """Read the setting values from CONFIG_THRESHOLD as floats; the per-role market-day keys only when they exist."""
    out = {name: float(config_value(name)) for name in SETTING_NAMES}
    for name in OPTIONAL_NAMES:
        try:
            out[name] = float(config_value(name))
        except KeyError:
            continue                                                       # not in the table yet: fall back, by design
    return out


def market_day_min(settings: dict, role: str) -> float:
    """Genuine visits that make a market day: the role's own key when set, else MIN_VISITS_MARKET_DAY."""
    own = settings.get(f"MIN_VISITS_MARKET_DAY_{role}")
    return own if own is not None else settings["MIN_VISITS_MARKET_DAY"]


def _signal(code, subject_type, subject, start, end, numbers, setting, settings, ratio) -> dict:
    """Build one signal dict."""
    return {"signal_code": code, "subject_type": subject_type, "subject_code": subject, "period_start": start,
            "period_end": end, "numbers": numbers, "setting": {"name": setting, "value": settings[setting]},
            "breach_ratio": None if ratio is None else round(ratio, 3), "severity": "breach"}


def _by_person(rows: list, key: str = "persona_code") -> dict:
    """Group rows by a key, each group sorted by date."""
    groups = {}
    for r in rows:
        groups.setdefault(r[key], []).append(r)
    for g in groups.values():
        g.sort(key=lambda r: r["date"])
    return groups


def no_market_day_streak(person_days: list, settings: dict) -> list:
    """Rows {persona_code, role, date, status, genuine_visits}, completed days only. Trailing run of Present days under the
    market-day minimum, ending at the person's last Present day; Absent and Leave days are skipped (neither counted nor
    breaking the run). Fires when the run is at least NO_MARKET_DAY_STREAK."""
    out = []
    for person, days in sorted(_by_person(person_days).items()):
        present = [d for d in days if d["status"] == "Present"]
        floor = market_day_min(settings, days[0]["role"])
        run = []
        for d in reversed(present):
            if d["genuine_visits"] >= floor:
                break
            run.append(d)
        if run and len(run) >= settings["NO_MARKET_DAY_STREAK"]:
            out.append(_signal("NO_MARKET_DAY_STREAK", "person", person, run[-1]["date"], run[0]["date"],
                               {"streak_days": len(run), "min_visits": floor, "present_days": len(present)},
                               "NO_MARKET_DAY_STREAK", settings, len(run) / settings["NO_MARKET_DAY_STREAK"]))
    return out


def _longest_absent_run(days: list) -> int:
    """Longest run of consecutive Absent rows (Present or Leave rows break it)."""
    best = run = 0
    for d in days:
        run = run + 1 if d["status"] == "Absent" else 0
        best = max(best, run)
    return best


def absent_days(person_days: list, settings: dict) -> list:
    """Rows {persona_code, date, status}, one window. Fires when the Absent days (Leave excluded) reach ABSENT_DAYS_ALERT."""
    out = []
    for person, days in sorted(_by_person(person_days).items()):
        n = sum(1 for d in days if d["status"] == "Absent")
        if n and n >= settings["ABSENT_DAYS_ALERT"]:
            out.append(_signal("ABSENT_DAYS", "person", person, days[0]["date"], days[-1]["date"],
                               {"absent_days": n, "longest_run": _longest_absent_run(days)},
                               "ABSENT_DAYS_ALERT", settings, n / settings["ABSENT_DAYS_ALERT"]))
    return out


def _sum_rows(rows: list, key, fields: list) -> dict:
    """Sum person-level rows into groups: {group: {field: total, ...}}. key is a column name or None (one person each)."""
    groups = {}
    for r in rows:
        g = groups.setdefault(r[key or "persona_code"], dict.fromkeys(fields, 0))
        for f in fields:
            g[f] += r[f]
    return groups


def adherence_floor(rows: list, settings: dict, period: tuple, group_key: str = None) -> list:
    """Rows {persona_code, planned, visited[, role, ...]} at person level. Fires when visited / planned is under ADHERENCE_MIN.
    With group_key (e.g. 'role') the person rows are summed into that group first."""
    out = []
    for subject, g in sorted(_sum_rows(rows, group_key, ["planned", "visited"]).items()):
        if not g["planned"]:
            continue
        share = g["visited"] / g["planned"]
        if share < settings["ADHERENCE_MIN"]:
            out.append(_signal("ADHERENCE_FLOOR", group_key or "person", subject, period[0], period[1],
                               {"planned": g["planned"], "visited": g["visited"], "adherence": round(share, 4)},
                               "ADHERENCE_MIN", settings, settings["ADHERENCE_MIN"] / share if share else None))
    return out


def run_rate_gap(dsr_rows: list, settings: dict, period: tuple, completed_days: int, month_days: int,
                 group_key: str = None) -> list:
    """Rows {persona_code, target_value, invoiced[, cluster_code, ...]} at DSR level. Run rate = invoiced / completed working
    days x working days in the month; gap = (target - run rate) / target. Fires when the gap is above RUNRATE_GAP."""
    out = []
    for subject, g in sorted(_sum_rows(dsr_rows, group_key, ["target_value", "invoiced"]).items()):
        if not g["target_value"] or not completed_days:
            continue
        run_rate = g["invoiced"] / completed_days * month_days
        gap = (g["target_value"] - run_rate) / g["target_value"]
        if gap > settings["RUNRATE_GAP"]:
            out.append(_signal("RUNRATE_GAP", group_key or "person", subject, period[0], period[1],
                               {"target": g["target_value"], "invoiced": round(g["invoiced"], 2),
                                "run_rate": round(run_rate, 2), "gap": round(gap, 4),
                                "completed_days": completed_days, "month_days": month_days},
                               "RUNRATE_GAP", settings, gap / settings["RUNRATE_GAP"]))
    return out


def outside_app_rate(invoice_lines: list, settings: dict, period: tuple, group_key: str = "distributor_code") -> list:
    """Invoice-line rows {distributor_code, source, line_value}. Fires when the value with source 'Outside app' is above
    OUTSIDE_APP_RATE of the group's total invoice value."""
    out = []
    totals = {}
    for r in invoice_lines:
        t = totals.setdefault(r[group_key], {"all": 0.0, "outside": 0.0})
        t["all"] += r["line_value"]
        if r["source"] == "Outside app":
            t["outside"] += r["line_value"]
    for subject, t in sorted(totals.items()):
        share = t["outside"] / t["all"] if t["all"] else 0.0
        if share > settings["OUTSIDE_APP_RATE"]:
            out.append(_signal("OUTSIDE_APP_RATE", group_key, subject, period[0], period[1],
                               {"outside_value": round(t["outside"], 2), "total_value": round(t["all"], 2),
                                "share": round(share, 4)},
                               "OUTSIDE_APP_RATE", settings, share / settings["OUTSIDE_APP_RATE"]))
    return out


def invalid_visits(visits: list, settings: dict, period: tuple) -> list:
    """Visit rows {persona_code, visit_date, is_genuine}. INVALID_SHARE: invalid / all visits in the period is at least
    INVALID_PCT_ALERT. INVALID_DAY: a person has at least INVALID_VISITS_ESCALATE invalid visits on one day."""
    out, per_person, per_day = [], {}, {}
    for v in visits:
        p = per_person.setdefault(v["persona_code"], [0, 0])
        p[1] += 1
        if not v["is_genuine"]:
            p[0] += 1
            per_day[(v["persona_code"], v["visit_date"])] = per_day.get((v["persona_code"], v["visit_date"]), 0) + 1
    for person, (bad, total) in sorted(per_person.items()):
        if total and bad / total >= settings["INVALID_PCT_ALERT"]:
            out.append(_signal("INVALID_SHARE", "person", person, period[0], period[1],
                               {"invalid": bad, "visits": total, "share": round(bad / total, 4)},
                               "INVALID_PCT_ALERT", settings, bad / total / settings["INVALID_PCT_ALERT"]))
    for (person, day), n in sorted(per_day.items()):
        if n >= settings["INVALID_VISITS_ESCALATE"]:
            out.append(_signal("INVALID_DAY", "person", person, day, day, {"invalid_visits": n},
                               "INVALID_VISITS_ESCALATE", settings, n / settings["INVALID_VISITS_ESCALATE"]))
    return out


def _check_signal(sig: dict) -> None:
    """Raise ValueError for a signal with no subject_code or a signal_code that HEADLINE_ORDER does not know."""
    if not sig.get("subject_code"):
        raise ValueError(f"signal without a subject_code: {sig.get('signal_code')!r}")
    if sig.get("signal_code") not in HEADLINE_ORDER:
        raise ValueError(f"unknown signal_code {sig.get('signal_code')!r}; add it to HEADLINE_ORDER")


def _ratio(sig: dict) -> float:
    """breach_ratio for sorting; None (a value of 0 under a floor) counts as the largest."""
    return float("inf") if sig["breach_ratio"] is None else sig["breach_ratio"]


def group_by_person(signals: list) -> dict:
    """Group person-level signals by person; distributor, cluster and pooled signals stay separate in 'other'.
    Returns {"people": [{"person", "headline", "also_flagged", "all", "count"}], "other": [...]}. A person's signals are
    ordered by HEADLINE_ORDER, then period_start, then breach_ratio (largest first); the first is the headline. People are
    ordered by headline breach_ratio (largest first), then person code. Every input signal is in exactly one place and
    none is copied or changed."""
    for sig in signals:
        _check_signal(sig)
    mine = {}
    other = [sig for sig in signals if sig["subject_type"] != "person"]
    for sig in signals:
        if sig["subject_type"] == "person":
            mine.setdefault(sig["subject_code"], []).append(sig)
    people = []
    for person, sigs in mine.items():
        ordered = sorted(sigs, key=lambda s: (HEADLINE_ORDER.index(s["signal_code"]), s["period_start"], -_ratio(s)))
        people.append({"person": person, "headline": ordered[0], "also_flagged": ordered[1:], "all": ordered,
                       "count": len(ordered)})
    people.sort(key=lambda p: (-_ratio(p["headline"]), p["person"]))
    return {"people": people, "other": other}

