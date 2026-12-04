"""Generate every CSV into data/.   Usage:  python generator/run_all.py"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "engine")]

import pandas as pd  # noqa: E402

import masters  # noqa: E402
from common import write_csv  # noqa: E402
from derived import build_claims, build_invoices, build_targets  # noqa: E402
from simulate import Sim  # noqa: E402


def main():
    t0 = time.time()
    out = {}
    out["CALENDAR"] = masters.build_calendar()
    out["HIERARCHY_MASTER"] = hier = masters.build_hierarchy()
    out["DISTRIBUTOR_MASTER"] = masters.build_distributors(hier)
    out["BEAT_MASTER"] = beats = masters.build_beats(hier)
    out["OUTLET_MASTER"] = outlets = masters.build_outlets(beats, hier)
    out["SKU_MASTER"] = skus = masters.build_skus()
    out["OUTLET_UNIVERSE"] = masters.build_universe(outlets, beats)
    out["USER_ACCOUNT"] = masters.build_users(hier)
    out["CONFIG_THRESHOLD"] = masters.build_config_threshold()
    print("masters done", round(time.time() - t0, 1), "s")

    sim = Sim(hier, beats, outlets, skus).run()
    print("simulation done", round(time.time() - t0, 1), "s")
    out["LEAVE"] = pd.DataFrame(sim.leave)
    out["ATTENDANCE"] = pd.DataFrame(sim.att)
    out["PLAN_HEADER"] = pd.DataFrame(sim.plan_hdr)
    out["JOURNEY_PLAN"] = pd.DataFrame(sim.plan)
    out["VISIT"] = pd.DataFrame(sim.visits)
    out["ORDER_LINE"] = orders = pd.DataFrame(sim.orders)
    out["INVOICE_LINE"] = inv = build_invoices(sim, orders, outlets, skus)
    out["TARGETS"] = build_targets(inv, hier)
    out["CLAIM"] = build_claims(inv, hier)
    out["MOVE_DAY_SUGGESTION"] = pd.DataFrame(sim.suggest)
    out["CARRY_DROPPED"] = pd.DataFrame(sim.dropped)

    for name, df in out.items():
        write_csv(df, name)
        print(f"  {name:<20} {len(df):>7,} rows")
    print("all done", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
