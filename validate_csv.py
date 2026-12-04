"""Check every CSV in data/ before loading.   Usage:  python validate_csv.py
Prints PASS/FAIL per check and exits with code 1 if anything fails."""
import math
import os
import sys

import pandas as pd

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
AS_OF, CUTOFF = pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-10 12:00")
results = []


def load(name, dates=()):
    return pd.read_csv(os.path.join(DATA, f"{name}.csv"), parse_dates=list(dates))


def check(cid, desc, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {cid:<4} {desc}" + (f"   [{detail}]" if detail else ""))


def hav(a, b, c, d_):
    r = 6371000
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d_ - b) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(x))


cal = load("calendar", ["cal_date"])
hier, beat, out = load("hierarchy_master"), load("beat_master"), load("outlet_master")
sku, dist = load("sku_master"), load("distributor_master")
att = load("attendance", ["att_date", "day_start", "day_end"])
ph = load("plan_header", ["plan_date"])
jp = load("journey_plan", ["plan_date"])
vs = load("visit", ["visit_date", "check_in", "check_out"])
ol = load("order_line", ["order_date"])
il = load("invoice_line", ["invoice_date"])
tg, cl = load("targets"), load("claim", ["claim_month"])
lv = load("leave", ["leave_date"])
sg = load("move_day_suggestion")
work = set(cal[cal.is_working_day].cal_date)

# ---------- structure ----------
pks = {"hierarchy_master": "persona_code", "beat_master": "beat_code", "outlet_master": "outlet_code",
       "sku_master": "sku_code", "distributor_master": "distributor_code", "attendance": "attendance_id",
       "plan_header": "plan_header_id", "journey_plan": "plan_id", "visit": "visit_id",
       "order_line": "order_line_id", "invoice_line": "invoice_line_id", "claim": "claim_id", "leave": "leave_id"}
bad = [t for t, k in pks.items() if not load(t)[k].is_unique]
check("V01", "Primary keys unique in 13 tables", not bad, ",".join(bad))

fk = [
    ("hierarchy.reports_to", hier.reports_to.dropna().isin(hier.persona_code).all()),
    ("beat.dsr_code", beat.dsr_code.isin(hier.persona_code).all()),
    ("outlet.beat_code", out.beat_code.isin(beat.beat_code).all()),
    ("plan.outlet_code", jp.outlet_code.isin(out.outlet_code).all()),
    ("plan.plan_header_id", jp.plan_header_id.isin(ph.plan_header_id).all()),
    ("visit.outlet_code", vs.outlet_code.isin(out.outlet_code).all()),
    ("visit.plan_id", vs.plan_id.dropna().isin(jp.plan_id).all()),
    ("plan.visit_id", jp.visit_id.dropna().isin(vs.visit_id).all()),
    ("order.visit_id", ol.visit_id.isin(vs.visit_id).all()),
    ("order.sku_code", ol.sku_code.isin(sku.sku_code).all()),
    ("invoice.order_id", il.order_id.dropna().isin(ol.order_id).all()),
    ("invoice.distributor", il.distributor_code.isin(dist.distributor_code).all()),
]
check("V02", "Foreign keys resolve", all(x for _, x in fk), ",".join(n for n, x in fk if not x))

rc = hier.role.value_counts().to_dict()
check("V03", "23 personas: GT1 CH2 RSM4 ASM4 TSE4 DSR8",
      rc == {"DSR": 8, "RSM": 4, "ASM": 4, "TSE": 4, "CH": 2, "GT": 1}, str(rc))

per_beat = out.groupby("beat_code").size()
wd_ok = beat.groupby("dsr_code").weekday_iso.apply(lambda s: sorted(s) == [1, 2, 3, 4, 5]).all()
check("V04", "40 beats, 5 per DSR (Mon-Fri), 25 outlets per beat",
      len(beat) == 40 and (per_beat == 25).all() and wd_ok)
check("V05", "Outlet names unique", out.outlet_name.is_unique, f"{out.outlet_name.nunique()} unique")

off = (~jp.plan_date.isin(work)).sum() + (~vs.visit_date.isin(work)).sum() + (~att.att_date.isin(work)).sum()
check("V06", "No plans / visits / attendance on weekends or holidays", off == 0, f"{off} rows")

dsr_ph = ph[ph.role == "DSR"]
first_carry = jp[jp.role == "DSR"].groupby("plan_header_id").apply(
    lambda g: (g.sort_values("plan_seq").source.tolist() ==
               sorted(g.source.tolist(), key=lambda s: s != "Carry-over")), include_groups=False).all()
cj = jp[jp.source == "Carry-over"].merge(out[["outlet_code", "latitude", "longitude"]], on="outlet_code") \
    .merge(beat[["beat_code", "centre_lat", "centre_lon"]], on="beat_code")
far = (cj.apply(lambda r: hav(r.latitude, r.longitude, r.centre_lat, r.centre_lon), axis=1) > 2000).sum()
check("V07", "Re-plan: cap 30, carry-overs first, all within 2 km",
      dsr_ph.total_outlets.max() <= 30 and first_carry and far == 0,
      f"max {dsr_ph.total_outlets.max()}, carry rows {len(cj)}, far {far}")

vv = vs.merge(out[["outlet_code", "latitude", "longitude"]], on="outlet_code")
recalc = vv.apply(lambda r: hav(r.gps_lat, r.gps_lon, r.latitude, r.longitude), axis=1)
gen = (vv.distance_m <= 100) & (vv.duration_min >= 3) & (~vv.mock_location) & vv.outcome.notna()
check("V08", "distance_m matches GPS; is_genuine matches the rule",
      (abs(recalc - vv.distance_m) < 1.5).all() and (gen == vv.is_genuine).all(),
      f"genuine {vv.is_genuine.mean():.1%}")

s = vs.sort_values(["persona_code", "check_in"])
overlap = (s.groupby("persona_code").check_in.shift(-1) < s.check_out).sum()
va = vs.merge(att[["persona_code", "att_date", "day_start", "day_end"]],
              left_on=["persona_code", "visit_date"], right_on=["persona_code", "att_date"], how="left")
outside = ((va.check_in < va.day_start) | (va.day_end.notna() & (va.check_out > va.day_end))).sum()
check("V09", "No overlapping visits, all inside the working day, none after AS_OF 12:00",
      overlap == 0 and outside == 0 and (vs.check_out <= CUTOFF).all(), f"overlap {overlap}, outside {outside}")

exp = len(work & set(pd.date_range("2026-09-01", AS_OF))) * 12
check("V10", "Attendance: one row per DSR/TSE per working day",
      len(att) == exp and not att.duplicated(["persona_code", "att_date"]).any(), f"{len(att)} vs {exp}")

check("V11", "Every DSR plan row has a status; Visited rows link to a genuine visit",
      jp[jp.role == "DSR"].visit_status.notna().all() and
      vs.set_index("visit_id").loc[jp[jp.visit_status == "Visited"].visit_id, "is_genuine"].all())

o_out = vs.set_index("visit_id").loc[ol.visit_id.unique(), "outcome"]
od = ol.groupby("order_id").order_date.first()
lag_ok = (il.dropna(subset=["order_id"]).apply(lambda r: r.invoice_date >= od[r.order_id], axis=1)).all()
check("V12", "Orders only on 'Order' visits; invoices on/after order date, <= AS_OF, qty <= ordered",
      (o_out == "Order").all() and lag_ok and (il.invoice_date <= AS_OF).all()
      and (il.dropna(subset=["ordered_qty"]).eval("invoiced_qty <= ordered_qty")).all())

# ---------- planted stories ----------
tv = vs[(vs.role == "TSE") & vs.is_genuine].groupby(["persona_code", "visit_date"]).size()
ts4 = tv.loc["TS004"]
check("S-1", "TS004 has zero market days in December", (ts4[ts4.index >= "2026-12-01"] < 10).all())
t2 = att[(att.persona_code == "TS002") & (att.att_date == "2026-12-04")]
check("S-2", "TS002 on leave 4 Dec but has visits",
      t2.status.eq("Leave").all() and ((vs.persona_code == "TS002") & (vs.visit_date == "2026-12-04")).any())
d4 = att[(att.persona_code == "DS004") & att.att_date.between("2026-12-07", "2026-12-10")]
check("S-3", "DS004 started after 10:30 on 7-10 Dec", (d4.day_start.dt.strftime("%H:%M") > "10:30").all())
d6 = att[(att.persona_code == "DS006") & att.att_date.between("2026-12-07", "2026-12-09")]
check("S-4", "DS006 absent 7-9 Dec", (d6.status == "Absent").all() and len(d6) == 3)
m5 = jp[(jp.persona_code == "DS005") & (jp.plan_date == "2026-12-03") & (jp.visit_status == "Missed")]
check("S-5", "DS005 missed >= 12 outlets on 3 Dec", len(m5) >= 12, f"{len(m5)}")
c6 = out[(out.dsr_code == "DS006") & (out.outlet_class == "C")]
last = vs[vs.is_genuine & (vs.role == "DSR")].groupby("outlet_code").visit_date.max()
never = (last.reindex(c6.outlet_code) < "2026-11-01").sum()
check("S-6", "DS006 has 6 class C outlets with no valid DSR visit since 1 Nov", never >= 6, f"{never}")
check("S-7", "BT034 has 4 permanently closed outlets (beat below 25)",
      out[(out.beat_code == "BT034")].permanently_closed.sum() == 4)
lpo = ol[ol.dsr_code == "DS002"].groupby("order_id").agg(n=("sku_code", "size"), d=("order_date", "first"))
before, after = lpo[lpo.d < "2026-11-01"].n.mean(), lpo[lpo.d >= "2026-11-01"].n.mean()
check("S-8", "DS002 lines per order dropped >10% from Nov", after < before * 0.9, f"{before:.2f} -> {after:.2f}")
d8 = vs[(vs.persona_code == "DS008") & (vs.visit_date >= "2026-12-03")]
check("S-9", "DS008 invalid-visit rate in last 7 days > 10%, 3 mock visits in Dec",
      (1 - d8.is_genuine.mean()) > 0.10 and vs[(vs.persona_code == "DS008")].mock_location.sum() == 3,
      f"{1 - d8.is_genuine.mean():.0%}")
c8 = cl[(cl.dsr_code == "DS008") & (cl.claim_month == "2026-11-01")]
check("S-10", "DS008 Nov claim is ~1.25x eligible", (c8.claimed_value / c8.eligible_value).round(2).eq(1.25).all())
b2 = il[(il.distributor_code == "DB002") & (il.invoice_date >= "2026-11-01")]
share = b2[b2.source == "Outside app"].invoice_id.nunique() / b2.invoice_id.nunique()
check("S-11", "DB002 outside-app invoices > 5% since Nov", share > 0.05, f"{share:.1%}")
check("S-12", "Move-day suggestion exists for DS005 Wednesday closures",
      ((sg.dsr_code == "DS005") & (sg.current_day == "Wednesday")).any())
p5 = ph[(ph.persona_code == "DS005") & (ph.plan_date == "2026-12-10")]
check("S-13", "DS005 plan for 10 Dec is Pending TSE approval", (p5.plan_status == "Pending").all() and len(p5) == 1)

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
