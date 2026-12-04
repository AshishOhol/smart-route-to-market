"""Shared helpers: config, random generator, geo maths, CSV writing."""
import math
import os
from datetime import date, datetime, time, timedelta

import numpy as np
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")


def load_config():
    with open(os.path.join(ROOT, "config", "config.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


CFG = load_config()
RNG = np.random.default_rng(CFG["seed"])          # the ONLY source of randomness
AS_OF = date.fromisoformat(CFG["as_of_date"])
AS_OF_TIME = time.fromisoformat(CFG["as_of_time"])
START = date.fromisoformat(CFG["start_date"])
T = CFG["thresholds"]
M_PER_DEG = 111_320.0


def d(s):
    return date.fromisoformat(s)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def offset_point(lat, lon, dist_m, angle_rad):
    """Point dist_m metres from (lat, lon) in direction angle_rad."""
    dlat = dist_m * math.cos(angle_rad) / M_PER_DEG
    dlon = dist_m * math.sin(angle_rad) / (M_PER_DEG * math.cos(math.radians(lat)))
    return lat + dlat, lon + dlon


def random_point_within(lat, lon, radius_m):
    r = radius_m * math.sqrt(RNG.random())
    return offset_point(lat, lon, r, RNG.random() * 2 * math.pi)


def holidays():
    return {d(h["date"]): h["name"] for h in CFG["holidays"]}


def is_working(day):
    return day.isoweekday() in CFG["working_weekdays"] and day not in holidays()


def working_days(start, end):
    out, x = [], start
    while x <= end:
        if is_working(x):
            out.append(x)
        x += timedelta(days=1)
    return out


def next_working_day(day):
    x = day + timedelta(days=1)
    while not is_working(x):
        x += timedelta(days=1)
    return x


def add_working_days(day, n):
    x = day
    for _ in range(n):
        x = next_working_day(x)
    return x


def at(day, hh, mm=0):
    return datetime.combine(day, time(int(hh), int(mm)))


def minutes(dt, m):
    return dt + timedelta(minutes=float(m))


def write_csv(df, name):
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, f"{name.lower()}.csv")
    df.to_csv(path, index=False, date_format="%Y-%m-%d %H:%M:%S")
    return path
