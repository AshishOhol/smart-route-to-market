"""Next-day re-plan. Shared by the data generator and (later) the nightly engine.

Rule (Build Plan 3.x):
  next-day plan = tomorrow's beat outlets + top carry-overs, cap REPLAN_CAP, carry-overs first.
  score = class weight (A3/B2/C1) + days since valid visit / 7 + days since bill / 7
          + times missed this month
  A carry-over from another beat is allowed only within CARRY_RADIUS_KM of tomorrow's beat centre.
  A plan containing carry-overs from another beat needs TSE approval (Pending), otherwise Auto.
"""
from common import T, haversine_m

CLASS_W = {"A": T["SCORE_W_CLASS_A"], "B": T["SCORE_W_CLASS_B"], "C": T["SCORE_W_CLASS_C"]}


def score(outlet, as_of, last_valid, last_bill, missed_month):
    lv = (as_of - last_valid[outlet["outlet_code"]]).days
    lb = (as_of - last_bill[outlet["outlet_code"]]).days
    return round(CLASS_W[outlet["outlet_class"]] + lv / 7 + lb / 7 + missed_month.get(outlet["outlet_code"], 0), 2)


def build_next_plan(tomorrow_beat, beat_outlets, missed, outlets_by_code, as_of,
                    last_valid, last_bill, missed_month, excluded=()):
    """Return (rows, status, dropped).
    rows   : list of dict(outlet_code, source, priority_score, carry_from_beat)
    status : 'Auto' or 'Pending'
    dropped: carry candidates not taken (with reason) - feeds the checklist."""
    base = [o for o in beat_outlets if o["outlet_code"] not in excluded]
    base_codes = {o["outlet_code"] for o in base}
    slots = max(0, T["REPLAN_CAP"] - len(base))
    cands, dropped = [], []
    for code in missed:
        if code in base_codes or code in excluded:
            continue
        o = outlets_by_code[code]
        dist_km = haversine_m(o["latitude"], o["longitude"],
                              tomorrow_beat["centre_lat"], tomorrow_beat["centre_lon"]) / 1000
        if o["beat_code"] != tomorrow_beat["beat_code"] and dist_km > T["CARRY_RADIUS_KM"]:
            dropped.append((code, "Outside carry radius - waits for own beat"))
            continue
        cands.append((score(o, as_of, last_valid, last_bill, missed_month), code))
    cands.sort(key=lambda x: (-x[0], x[1]))
    taken, overflow = cands[:slots], cands[slots:]
    dropped += [(c, "Over daily cap") for _, c in overflow]
    rows = [{"outlet_code": c, "source": "Carry-over", "priority_score": s,
             "carry_from_beat": outlets_by_code[c]["beat_code"]} for s, c in taken]
    base.sort(key=lambda o: o["route_seq"])
    rows += [{"outlet_code": o["outlet_code"], "source": "Beat",
              "priority_score": score(o, as_of, last_valid, last_bill, missed_month),
              "carry_from_beat": None} for o in base]
    status = "Pending" if any(r["carry_from_beat"] and r["carry_from_beat"] != tomorrow_beat["beat_code"]
                              for r in rows) else "Auto"
    return rows, status, dropped
