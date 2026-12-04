"""Day-by-day simulation, START .. AS_OF (AS_OF stops at AS_OF_TIME).

For each working day:  plan (built last evening) -> attendance -> DSR visits -> orders
-> TSE visits -> day close (outcomes, counters) -> re-plan for next working day.
Invoices, targets and claims are derived after the loop.
"""
import math
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from common import (AS_OF, AS_OF_TIME, CFG, RNG, START, T, at, d, haversine_m, is_working,
                    minutes, next_working_day, offset_point, working_days, add_working_days)
from replan import build_next_plan

S = CFG["stories"]
PROFILE_KEYS = ["absent", "late", "skip", "productivity", "lines_mean", "loc_mismatch", "short_visit", "mock"]
NO_ORDER_REASONS = ["Stock sufficient", "Owner not available", "Credit limit issue", "Competitor scheme", "Price concern"]
CUTOFF = datetime.combine(AS_OF, AS_OF_TIME)


class Sim:
    def __init__(self, hier, beats, outlets, skus):
        self.hier = hier.set_index("persona_code")
        self.beats = beats.set_index("beat_code")
        self.outlets = outlets
        self.ob = {r["outlet_code"]: r for r in outlets.to_dict("records")}
        self.by_beat = defaultdict(list)
        for r in self.ob.values():
            self.by_beat[r["beat_code"]].append(r)
        self.skus = skus.to_dict("records")
        w = np.array([3.0 if s["is_must_sell"] else 1.0 for s in self.skus])
        self.sku_p = w / w.sum()
        self.dsrs = [p for p in self.hier.index if self.hier.loc[p, "role"] == "DSR"]
        self.tses = [p for p in self.hier.index if self.hier.loc[p, "role"] == "TSE"]
        self.prof = {k: dict(zip(PROFILE_KEYS, v)) for k, v in CFG["dsr_profiles"].items()}
        self.closed = {c for c, r in self.ob.items() if r["permanently_closed"]}
        # rolling state used by the re-plan score
        self.last_valid = {c: START - timedelta(days=int(RNG.integers(1, 8))) for c in self.ob}
        self.last_bill = {c: START - timedelta(days=int(RNG.integers(1, 15))) for c in self.ob}
        self.missed_month = defaultdict(int)
        self.closed_wd = defaultdict(int)
        self.pending_bills = defaultdict(list)
        self.order_inv = {}
        # output buffers
        self.plan, self.plan_hdr, self.visits, self.orders, self.att, self.leave = [], [], [], [], [], []
        self.suggest, self.dropped = [], []
        self.n = defaultdict(int)
        self._story_sets()

    # ---------- planted stories ----------
    def _story_sets(self):
        ds6 = [r for r in self.ob.values() if r["dsr_code"] == "DS006" and r["outlet_class"] == "C"
               and not r["permanently_closed"]]
        self.ds6_never = {r["outlet_code"] for r in sorted(ds6, key=lambda r: r["outlet_code"])[:6]}
        wed = self.beats[(self.beats.dsr_code == "DS005") & (self.beats.weekday_iso == 3)].index[0]
        self.ds5_wed_closed = {r["outlet_code"] for r in sorted(self.by_beat[wed], key=lambda r: r["route_seq"])[6:8]}
        self.ds8_mock_left = S["ds008_mock_visits_dec"]
        self.leave_days = self._make_leave()

    def _make_leave(self):
        """Approved leave (applied in advance). Unplanned absence is drawn per day."""
        out = set()
        days = working_days(START, AS_OF)
        for p in self.dsrs + self.tses:
            rate = self.prof[p]["absent"] * 0.6 if p in self.prof else 0.03
            for x in days:
                if RNG.random() < rate and x not in {d(s) for s in S["ds006_absent_days"]}:
                    out.add((p, x))
        out.add(("TS002", d(S["ts002_leave_with_visits"])))
        for p, x in sorted(out, key=lambda t: (t[1], t[0])):
            self.n["lv"] += 1
            self.leave.append({"leave_id": f"LV{self.n['lv']:05d}", "persona_code": p, "leave_date": x,
                               "leave_type": str(RNG.choice(["Casual", "Sick", "Earned"], p=[.5, .3, .2])),
                               "applied_on": x - timedelta(days=int(RNG.integers(1, 6))),
                               "approved_by": self.hier.loc[p, "reports_to"], "status": "Approved"})
        return out

    # ---------- helpers ----------
    def beat_for(self, dsr, day):
        b = self.beats[(self.beats.dsr_code == dsr) & (self.beats.weekday_iso == day.isoweekday())]
        return b.index[0]

    def _id(self, k, prefix, width=7):
        self.n[k] += 1
        return f"{prefix}{self.n[k]:0{width}d}"

    def profile(self, dsr, day):
        p = dict(self.prof[dsr])
        if dsr == "DS004" and day >= date(2026, 12, 1):
            p["productivity"] = S["ds004_productivity_dec"]
        if dsr == "DS002" and day >= date(2026, 11, 1):
            p["lines_mean"] = S["ds002_lines_mean_from_nov"]
        if dsr == "DS008" and day >= d(S["ds008_mismatch_from"]):
            p["loc_mismatch"] = S["ds008_mismatch_rate"]
        return p

    # ---------- plan creation ----------
    def write_plan(self, dsr, day, rows, status, created_at, approve=True):
        beat = self.beat_for(dsr, day)
        tse = self.hier.loc[dsr, "tse_code"]
        keep_pending = dsr == "DS005" and day == d(S["ds005_pending_plan_date"])
        final = status if (status == "Auto" or keep_pending or not approve) else "Approved"
        appr_at = None if final in ("Auto", "Pending") else at(created_at.date(), 19, 30)
        hid = self._id("ph", "PH", 6)
        self.plan_hdr.append({"plan_header_id": hid, "plan_date": day, "persona_code": dsr, "role": "DSR",
                              "beat_code": beat, "total_outlets": len(rows),
                              "beat_outlets": sum(r["source"] == "Beat" for r in rows),
                              "carry_outlets": sum(r["source"] == "Carry-over" for r in rows),
                              "plan_status": final, "needs_approval_from": tse if status == "Pending" else None,
                              "approved_by": tse if final == "Approved" else None, "approved_at": appr_at,
                              "created_at": created_at})
        out = []
        for i, r in enumerate(rows, 1):
            out.append({"plan_id": self._id("jp", "JP"), "plan_header_id": hid, "plan_date": day,
                        "persona_code": dsr, "role": "DSR", "beat_code": beat, "outlet_code": r["outlet_code"],
                        "plan_seq": i, "source": r["source"], "carry_from_beat": r["carry_from_beat"],
                        "priority_score": r["priority_score"], "visit_status": None, "miss_reason": None,
                        "visit_id": None, "joint_with": None})
        self.plan.extend(out)
        return out, final

    def first_plan(self, dsr, day):
        beat = self.beat_for(dsr, day)
        rows, status, _ = build_next_plan(self.beats.loc[beat].to_dict() | {"beat_code": beat},
                                          self.by_beat[beat], [], self.ob, day, self.last_valid,
                                          self.last_bill, self.missed_month, self.closed)
        return self.write_plan(dsr, day, rows, status, at(day - timedelta(days=1), 19, 5))

    # ---------- a DSR day ----------
    def run_dsr_day(self, dsr, day, plan_rows, plan_status):
        p, is_asof = self.profile(dsr, day), day == AS_OF
        on_leave = (dsr, day) in self.leave_days
        absent = (dsr == "DS006" and day in {d(s) for s in S["ds006_absent_days"]}) or \
                 (not on_leave and RNG.random() < p["absent"] / 2)
        beat = self.beat_for(dsr, day)
        b = self.beats.loc[beat]
        if on_leave or absent:
            self.att.append(self._att(dsr, "DSR", day, "Leave" if on_leave else "Absent", None, None, None, None))
            for r in plan_rows:
                r["visit_status"], r["miss_reason"] = "Missed", "DSR on leave" if on_leave else "DSR absent"
            return
        late = (dsr == "DS004" and day in {d(s) for s in S["ds004_late_days"]}) or RNG.random() < p["late"]
        start = at(day, 10, 45) + timedelta(minutes=int(RNG.integers(0, 56))) if late else \
            at(day, 9, 0) + timedelta(minutes=int(RNG.integers(0, 76)))
        end = at(day, 17, 30) + timedelta(minutes=int(RNG.integers(0, 91)))
        slat, slon = offset_point(b.centre_lat, b.centre_lon, RNG.uniform(200, 900), RNG.uniform(0, 2 * math.pi))
        self.att.append(self._att(dsr, "DSR", day, "Present", start, None if is_asof else end, slat, slon))
        t = start
        skip12 = set()
        if dsr == "DS005" and day == d(S["ds005_skip12_day"]):
            skip12 = {r["outlet_code"] for r in plan_rows[-12:]}
        pend_day = d(S["ds005_pending_plan_date"])
        if dsr == "DS005" and next_working_day(day) == pend_day:
            nb = self.beats.loc[self.beat_for(dsr, pend_day)]
            near = sorted(plan_rows, key=lambda r: haversine_m(self.ob[r["outlet_code"]]["latitude"],
                          self.ob[r["outlet_code"]]["longitude"], nb.centre_lat, nb.centre_lon))
            skip12 |= {r["outlet_code"] for r in near[:4]}
        for r in plan_rows:
            code = r["outlet_code"]
            if plan_status == "Pending" and r["source"] == "Carry-over":
                r["visit_status"], r["miss_reason"] = "Awaiting approval", "Carry-over awaiting TSE approval"
                continue
            if code in skip12 or (code in self.ds6_never and day >= d(S["ds006_never_visited_from"])) \
                    or RNG.random() < p["skip"]:
                r["visit_status"], r["miss_reason"] = "Missed", "Not visited"
                continue
            t = minutes(t, RNG.integers(3, 10))
            if t >= end:
                r["visit_status"], r["miss_reason"] = "Missed", "Ran out of time"
                continue
            v = self._visit(dsr, "DSR", day, self.ob[code], t, p, beat, r["plan_id"])
            if is_asof and v["check_out"] > CUTOFF:
                self.visits.pop()
                self.n["vs"] -= 1
                r["visit_status"] = "Open"
                for rr in plan_rows[plan_rows.index(r) + 1:]:
                    if rr["visit_status"] is None:
                        rr["visit_status"] = "Open"
                break
            t = v["check_out"]
            r["visit_id"] = v["visit_id"]
            r["visit_status"] = "Visited" if v["is_genuine"] else "Missed"
            r["miss_reason"] = None if v["is_genuine"] else self._miss_kind(v)
            if v["outcome"] == "Order":
                self._order(v, dsr, p)

    @staticmethod
    def _miss_kind(v):
        if v["mock_location"]:
            return "Invalid visit - mock location"
        if v["distance_m"] > T["GEOFENCE_M"]:
            return "Invalid visit - outside geo-fence"
        return "Invalid visit - too short"

    def _att(self, p, role, day, status, start, end, lat, lon):
        return {"attendance_id": self._id("at", "AT", 6), "persona_code": p, "role": role, "att_date": day,
                "status": status, "day_start": start, "day_end": end,
                "start_lat": None if lat is None else round(lat, 6),
                "start_lon": None if lon is None else round(lon, 6),
                "hours_worked": None if (start is None or end is None) else round((end - start).seconds / 3600, 2)}

    def _visit(self, who, role, day, o, t, p, beat, plan_id, joint=None, tse_call=False):
        code = o["outlet_code"]
        mismatch = RNG.random() < p["loc_mismatch"]
        dist = RNG.uniform(150, 600) if mismatch else RNG.uniform(5, 90)
        glat, glon = offset_point(o["latitude"], o["longitude"], dist, RNG.uniform(0, 2 * math.pi))
        dist = haversine_m(glat, glon, o["latitude"], o["longitude"])
        mock = False
        if who == "DS008" and day.month == 12 and self.ds8_mock_left > 0 and RNG.random() < 0.15:
            mock, self.ds8_mock_left = True, self.ds8_mock_left - 1
        closed = (code in self.ds5_wed_closed and day >= d(S["ds005_wed_closed_from"]) and day.isoweekday() == 3) \
            or (not tse_call and RNG.random() < 0.01)
        if closed:
            dur, outcome = RNG.uniform(3, 5), "Shop closed"
        else:
            dur = float(np.clip(RNG.lognormal(math.log(9), 0.35), 4, 25 if tse_call else 20))
            if RNG.random() < p["short_visit"]:
                dur = RNG.uniform(1.0, 2.9)
            if tse_call:
                outcome = "No order"
            else:
                outcome = "Order" if RNG.random() < p["productivity"] else "No order"
        reasons = []
        if dist > T["GEOFENCE_M"]:
            reasons.append(f"outside geo-fence ({dist:.0f} m)")
        if dur < T["MIN_VISIT_MIN"]:
            reasons.append(f"too short ({dur:.1f} min)")
        if mock:
            reasons.append("mock location")
        v = {"visit_id": self._id("vs", "VS"), "visit_date": day, "persona_code": who, "role": role,
             "outlet_code": code, "beat_code": beat, "plan_id": plan_id, "check_in": t,
             "check_out": t + timedelta(minutes=dur), "duration_min": round(dur, 1),
             "gps_lat": round(glat, 6), "gps_lon": round(glon, 6), "distance_m": round(dist, 1),
             "mock_location": mock, "outcome": outcome,
             "no_order_reason": ("TSE review call" if tse_call else str(RNG.choice(NO_ORDER_REASONS)))
             if outcome == "No order" else None,
             "is_genuine": not reasons, "invalid_reason": "; ".join(reasons) or None, "joint_with": joint}
        v["check_out"] = v["check_out"].replace(microsecond=0)
        v["check_in"] = v["check_in"].replace(microsecond=0)
        self.visits.append(v)
        if v["is_genuine"]:
            self.last_valid[code] = day
        if outcome == "Shop closed":
            self.closed_wd[(code, day.isoweekday())] += 1
            if self.closed_wd[(code, day.isoweekday())] == 2 and not tse_call:
                self._suggest_move(o, day)
        return v

    def _suggest_move(self, o, day):
        dsr = o["dsr_code"]
        own = self.beats.loc[o["beat_code"]]
        others = self.beats[(self.beats.dsr_code == dsr) & (self.beats.index != o["beat_code"])]
        best = min(others.index, key=lambda bc: haversine_m(o["latitude"], o["longitude"],
                                                            others.loc[bc, "centre_lat"], others.loc[bc, "centre_lon"]))
        wd = ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        self.suggest.append({"suggestion_id": self._id("sg", "SG", 5), "created_at": at(day, 19, 10),
                             "outlet_code": o["outlet_code"], "dsr_code": dsr, "current_beat": o["beat_code"],
                             "current_day": wd[int(own.weekday_iso)], "suggested_beat": best,
                             "suggested_day": wd[int(others.loc[best, "weekday_iso"])],
                             "reason": f"Shop closed on {wd[day.isoweekday()]} twice", "status": "Open"})

    def _order(self, v, dsr, p):
        n_lines = int(np.clip(RNG.poisson(p["lines_mean"]), 1, 8))
        oid = "OR" + v["visit_id"][2:]
        dist = self.hier.loc[dsr, "distributor_code"]
        lag = int(RNG.choice([0, 1, 2], p=[.5, .35, .15]))
        inv_date = add_working_days(v["visit_date"], lag)
        self.order_inv[oid] = inv_date
        if inv_date <= AS_OF:
            self.pending_bills[inv_date].append(v["outlet_code"])
        for s in RNG.choice(len(self.skus), n_lines, replace=False, p=self.sku_p):
            sku = self.skus[s]
            qty = int(RNG.integers(2, 13))
            self.orders.append({"order_line_id": self._id("ln", "LN"), "order_id": oid, "order_date": v["visit_date"],
                                "order_time": v["check_out"], "visit_id": v["visit_id"], "outlet_code": v["outlet_code"],
                                "dsr_code": dsr, "distributor_code": dist, "sku_code": sku["sku_code"],
                                "qty": qty, "ptr": sku["ptr"], "line_value": round(qty * sku["ptr"], 2)})

    # ---------- TSE day ----------
    def run_tse_day(self, tse, day, dsr_plans):
        is_asof = day == AS_OF
        on_leave = (tse, day) in self.leave_days
        story_leave_visits = tse == "TS002" and day == d(S["ts002_leave_with_visits"])
        share = CFG["tse_market_share"][tse][day.month]
        if tse == "TS004" and S["ts004_zero_dec"] and day.month == 12:
            share = 0.0
        my_dsrs = [x for x in self.dsrs if self.hier.loc[x, "tse_code"] == tse]
        if on_leave and not story_leave_visits:
            self.att.append(self._att(tse, "TSE", day, "Leave", None, None, None, None))
            return
        market = RNG.random() < share
        joint_dsr = my_dsrs[int(RNG.integers(0, len(my_dsrs)))] if (market and RNG.random() < 0.4) else None
        # plan: 12 outlets from one DSR's beat today
        src_dsr = joint_dsr or my_dsrs[int(RNG.integers(0, len(my_dsrs)))]
        beat = self.beat_for(src_dsr, day)
        pool = [r for r in self.by_beat[beat] if r["outlet_code"] not in self.closed]
        pool.sort(key=lambda r: r["route_seq"])
        pick = pool[:12] if joint_dsr else [pool[i] for i in sorted(RNG.choice(len(pool), 12, replace=False))]
        hid = self._id("ph", "PH", 6)
        self.plan_hdr.append({"plan_header_id": hid, "plan_date": day, "persona_code": tse, "role": "TSE",
                              "beat_code": beat, "total_outlets": 12, "beat_outlets": 12, "carry_outlets": 0,
                              "plan_status": "Auto", "needs_approval_from": None, "approved_by": None,
                              "approved_at": None, "created_at": at(day - timedelta(days=1), 19, 5)})
        rows = []
        for i, o in enumerate(pick, 1):
            rows.append({"plan_id": self._id("jp", "JP"), "plan_header_id": hid, "plan_date": day,
                         "persona_code": tse, "role": "TSE", "beat_code": beat, "outlet_code": o["outlet_code"],
                         "plan_seq": i, "source": "Beat", "carry_from_beat": None, "priority_score": None,
                         "visit_status": None, "miss_reason": None, "visit_id": None, "joint_with": joint_dsr})
        self.plan.extend(rows)
        start = at(day, 9, 30) + timedelta(minutes=int(RNG.integers(0, 46)))
        end = at(day, 17, 45) + timedelta(minutes=int(RNG.integers(0, 76)))
        b = self.beats.loc[beat]
        self.att.append(self._att(tse, "TSE", day, "Leave" if on_leave else "Present", start,
                                  None if is_asof else end, b.centre_lat, b.centre_lon))
        n_visit = int(RNG.integers(11, 13)) if market else int(RNG.integers(0, 7))
        p = {"loc_mismatch": 0.005, "short_visit": 0.005}
        t = start + (timedelta(minutes=60) if not market else timedelta(0))
        for k, r in enumerate(rows):
            if k >= n_visit:
                r["visit_status"], r["miss_reason"] = "Missed", "Office / review work"
                continue
            t = minutes(t, RNG.integers(5, 15))
            v = self._visit(tse, "TSE", day, self.ob[r["outlet_code"]], t, p, beat, r["plan_id"],
                            joint=joint_dsr, tse_call=True)
            if is_asof and v["check_out"] > CUTOFF:
                self.visits.pop(); self.n["vs"] -= 1
                for rr in rows[k:]:
                    rr["visit_status"] = "Open"
                break
            t = v["check_out"]
            r["visit_id"], r["visit_status"] = v["visit_id"], "Visited" if v["is_genuine"] else "Missed"
            r["miss_reason"] = None if v["is_genuine"] else self._miss_kind(v)
        # 1-2 unplanned visits on market days
        if market and not is_asof:
            for _ in range(int(RNG.integers(1, 3))):
                o = self.ob[pool[int(RNG.integers(0, len(pool)))]["outlet_code"]]
                t = minutes(t, RNG.integers(5, 15))
                self._visit(tse, "TSE", day, o, t, p, beat, None, joint=joint_dsr, tse_call=True)
                t = self.visits[-1]["check_out"]

    # ---------- day close ----------
    def close_counters(self, day, all_rows):
        for rows in all_rows:
            for r in rows:
                if r["visit_status"] == "Missed":
                    self.missed_month[r["outlet_code"]] += 1
        if next_working_day(day).month != day.month:
            self.missed_month.clear()
        for code in self.pending_bills.pop(day, []):
            self.last_bill[code] = day

    def day_close(self, dsr, day, rows):
        nxt = next_working_day(day)
        missed = [r["outlet_code"] for r in rows if r["visit_status"] == "Missed"]
        beat = self.beat_for(dsr, nxt)
        excluded = set(self.closed)
        plan_rows, status, dropped = build_next_plan(
            self.beats.loc[beat].to_dict() | {"beat_code": beat}, self.by_beat[beat], missed, self.ob, nxt,
            self.last_valid, self.last_bill, self.missed_month, excluded)
        for code, why in dropped:
            self.dropped.append({"close_date": day, "dsr_code": dsr, "outlet_code": code, "reason": why})
        return self.write_plan(dsr, nxt, plan_rows, status, at(day, 19, 5))

    # ---------- run ----------
    def run(self):
        days = working_days(START, AS_OF)
        today_plans = {dsr: self.first_plan(dsr, days[0]) for dsr in self.dsrs}
        for day in days:
            for dsr in self.dsrs:
                rows, status = today_plans[dsr]
                self.run_dsr_day(dsr, day, rows, status)
            for tse in self.tses:
                self.run_tse_day(tse, day, today_plans)
            if day == AS_OF:
                break
            self.close_counters(day, [today_plans[x][0] for x in self.dsrs])
            for dsr in self.dsrs:
                today_plans[dsr] = self.day_close(dsr, day, today_plans[dsr][0])
        return self
