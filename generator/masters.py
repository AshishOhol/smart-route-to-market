"""Master tables: CALENDAR, HIERARCHY_MASTER, DISTRIBUTOR_MASTER, BEAT_MASTER,
OUTLET_MASTER, SKU_MASTER, OUTLET_UNIVERSE, USER_ACCOUNT, CONFIG_THRESHOLD."""
import math
from datetime import date, timedelta

import bcrypt
import pandas as pd

from common import CFG, RNG, START, d, haversine_m, holidays, is_working, random_point_within


def build_calendar():
    hol, rows, x = holidays(), [], START
    while x <= d(CFG["calendar_end"]):
        rows.append({
            "cal_date": x, "day_name": x.strftime("%A"), "iso_weekday": x.isoweekday(),
            "is_weekend": x.isoweekday() >= 6, "is_holiday": x in hol,
            "holiday_name": hol.get(x), "is_working_day": is_working(x),
            "week_iso": x.isocalendar()[1], "month_start": x.replace(day=1),
            "month_name": x.strftime("%B")})
        x += timedelta(days=1)
    return pd.DataFrame(rows)


def build_hierarchy():
    p = {r[0]: dict(zip(["persona_code", "persona_name", "role", "reports_to", "cluster_code", "area"], r))
         for r in CFG["personas"]}
    dist_of_tse = {r[2]: r[0] for r in CFG["distributors"]}
    rows = []
    for code, r in p.items():
        anc, x = {}, r["reports_to"]
        while x:
            anc[p[x]["role"]] = x
            x = p[x]["reports_to"]
        rows.append({**r,
                     "rsm_code": code if r["role"] == "RSM" else anc.get("RSM"),
                     "asm_code": code if r["role"] == "ASM" else anc.get("ASM"),
                     "tse_code": code if r["role"] == "TSE" else anc.get("TSE"),
                     "distributor_code": dist_of_tse.get(anc.get("TSE")) if r["role"] == "DSR" else None,
                     "employer": "Distributor" if r["role"] == "DSR" else "Company",
                     "email": f"{code.lower()}@srtm-demo.local",
                     "phone": "9" + "".join(str(v) for v in RNG.integers(0, 10, 9)),
                     "join_date": date(int(RNG.integers(2021, 2026)), int(RNG.integers(1, 13)), int(RNG.integers(1, 29))),
                     "status": "Active"})
    cols = ["persona_code", "persona_name", "role", "reports_to", "cluster_code", "rsm_code", "asm_code",
            "tse_code", "distributor_code", "employer", "area", "email", "phone", "join_date", "status"]
    return pd.DataFrame(rows)[cols]


def build_distributors(hier):
    area = hier.set_index("persona_code")["area"]
    return pd.DataFrame([{
        "distributor_code": c, "distributor_name": n, "tse_code": t, "area": area[t],
        "onboard_date": date(int(RNG.integers(2019, 2025)), int(RNG.integers(1, 13)), int(RNG.integers(1, 29))),
        "is_active": True} for c, n, t in CFG["distributors"]])


def build_beats(hier):
    h = hier.set_index("persona_code")
    rows, n = [], 1
    for dsr, names in CFG["dsr_beats"].items():
        area = h.loc[dsr, "area"]
        clat, clon = CFG["area_coords"][area]
        for seq, name in enumerate(names, 1):
            th = math.radians(72 * (seq - 1))
            rows.append({"beat_code": f"BT{n:03d}", "beat_name": f"{name} Beat", "locality": name,
                         "dsr_code": dsr, "tse_code": h.loc[dsr, "tse_code"],
                         "distributor_code": h.loc[dsr, "distributor_code"], "weekday_iso": seq,
                         "area": area, "centre_lat": round(clat + 0.018 * math.cos(th), 6),
                         "centre_lon": round(clon + 0.018 * math.sin(th), 6), "planned_outlet_count": 25})
            n += 1
    return pd.DataFrame(rows)


def _nearest_neighbour_order(points, start_lat, start_lon):
    left, order, cur = list(range(len(points))), [], (start_lat, start_lon)
    while left:
        nxt = min(left, key=lambda i: haversine_m(cur[0], cur[1], points[i][0], points[i][1]))
        order.append(nxt)
        left.remove(nxt)
        cur = points[nxt]
    return order


def build_outlets(beats, hier):
    h = hier.set_index("persona_code")
    types = CFG["outlet_types"]
    tnames, tprobs = list(types), [types[t][0] for t in types]
    prefixes = CFG["outlet_name_prefixes"]
    rows, n = [], 1
    closed_left = CFG["stories"]["bt034_closed_outlets"]
    for _, b in beats.iterrows():
        classes = list(RNG.permutation(["A"] * 4 + ["B"] * 9 + ["C"] * 12))
        pts = [random_point_within(b.centre_lat, b.centre_lon, 1000) for _ in range(25)]
        clat, clon = CFG["area_coords"][b.area]
        order = _nearest_neighbour_order(pts, clat, clon)
        pref = list(RNG.permutation(prefixes))
        dsr = b.dsr_code
        for seq, i in enumerate(order, 1):
            t = str(RNG.choice(tnames, p=tprobs))
            cls = classes[i]
            pot = {"A": (18000, 35000), "B": (7000, 17999), "C": (2000, 6999)}[cls]
            closed = b.beat_code == "BT034" and closed_left > 0 and seq in (5, 11, 17, 23)
            if closed:
                closed_left -= 1
            rows.append({
                "outlet_code": f"OL{n:06d}",
                "outlet_name": f"{pref[seq - 1]} {types[t][1]} {b.locality}",
                "outlet_type": t, "outlet_class": cls, "beat_code": b.beat_code, "dsr_code": dsr,
                "tse_code": h.loc[dsr, "tse_code"], "asm_code": h.loc[dsr, "asm_code"],
                "rsm_code": h.loc[dsr, "rsm_code"], "cluster_code": h.loc[dsr, "cluster_code"],
                "distributor_code": b.distributor_code, "route_seq": seq,
                "latitude": round(pts[i][0], 6), "longitude": round(pts[i][1], 6),
                "address": f"No.{int(RNG.integers(1, 201))}, {b.locality}, Bangalore",
                "pincode": CFG["area_pincodes"][b.area],
                "monthly_potential": float(RNG.integers(pot[0], pot[1] + 1)),
                "status": "Closed" if closed else "Active", "permanently_closed": closed,
                "onboard_date": date(int(RNG.integers(2023, 2026)), int(RNG.integers(1, 13)), int(RNG.integers(1, 29)))})
            n += 1
    return pd.DataFrame(rows)


def build_skus():
    cats = [("Tea", ["250 g", "500 g", "1 kg"]), ("Coffee", ["50 g", "200 g"]), ("Salt", ["1 kg"]),
            ("Pulses", ["500 g", "1 kg"]), ("Spices", ["100 g", "200 g"]), ("Water", ["500 ml", "1 L"]),
            ("Snacks", ["50 g", "150 g"])]
    combos = [(c, p) for c, ps in cats for p in ps]
    rows, n = [], 1
    for brand in "ABCDEF":
        for c, p in [combos[i] for i in RNG.choice(len(combos), 5, replace=False)]:
            mrp = float(round(RNG.uniform(10, 450), 0))
            rows.append({"sku_code": f"SK{n:03d}", "sku_name": f"Brand {brand} {c} {p}", "brand": f"Brand {brand}",
                         "category": c, "pack_size": p, "mrp": mrp, "ptr": round(mrp * 0.82, 2),
                         "is_must_sell": False})
            n += 1
    df = pd.DataFrame(rows)
    df.loc[RNG.choice(len(df), 6, replace=False), "is_must_sell"] = True
    return df


def build_universe(outlets, beats):
    area_of = beats.set_index("beat_code")["area"]
    rows = [{"census_id": f"CN{i + 1:05d}", "area": area_of[o.beat_code], "nearest_beat_code": o.beat_code,
             "outlet_type": o.outlet_type, "est_monthly_potential": o.monthly_potential,
             "latitude": o.latitude, "longitude": o.longitude, "matched_outlet_code": o.outlet_code}
            for i, o in outlets.iterrows()]
    types = CFG["outlet_types"]
    tnames, tprobs = list(types), [types[t][0] for t in types]
    for k in range(400):
        b = beats.iloc[k % len(beats)]
        lat, lon = random_point_within(b.centre_lat, b.centre_lon, 1500)
        rows.append({"census_id": f"CN{len(rows) + 1:05d}", "area": b.area, "nearest_beat_code": b.beat_code,
                     "outlet_type": str(RNG.choice(tnames, p=tprobs)),
                     "est_monthly_potential": float(RNG.integers(2000, 35001)),
                     "latitude": round(lat, 6), "longitude": round(lon, 6), "matched_outlet_code": None})
    return pd.DataFrame(rows)


def build_users(hier):
    pw = bcrypt.hashpw(b"Demo@123", bcrypt.gensalt(rounds=10)).decode()
    return pd.DataFrame([{"persona_code": r.persona_code, "login_name": r.persona_code.lower(),
                          "password_hash": pw, "role": r.role, "scope_code": r.persona_code,
                          "landing_page": "phone" if r.role in ("TSE", "DSR") else "overview"}
                         for r in hier.itertuples()])


def build_config_threshold():
    return pd.DataFrame([{"param_name": k, "value": str(v)} for k, v in CFG["thresholds"].items()])
