"""Tables derived after the simulation: INVOICE_LINE, TARGETS, CLAIM."""
from collections import defaultdict
from datetime import date

import numpy as np
import pandas as pd

from common import AS_OF, CFG, RNG, d, working_days, START

S = CFG["stories"]


def build_invoices(sim, orders, outlets, skus):
    rows, n, inv_of = [], 0, {}
    for r in orders.itertuples():
        inv_date = sim.order_inv[r.order_id]
        if inv_date > AS_OF:
            continue
        if r.order_id not in inv_of:
            inv_of[r.order_id] = f"IN{len(inv_of) + 1:07d}"
        short = RNG.random() < 0.03
        iq = int(r.qty) - int(RNG.integers(1, max(2, int(r.qty)))) if short else int(r.qty)
        n += 1
        rows.append({"invoice_line_id": f"IL{n:07d}", "invoice_id": inv_of[r.order_id], "invoice_date": inv_date,
                     "distributor_code": r.distributor_code, "outlet_code": r.outlet_code, "dsr_code": r.dsr_code,
                     "order_id": r.order_id, "sku_code": r.sku_code, "ordered_qty": int(r.qty), "invoiced_qty": iq,
                     "ptr": r.ptr, "line_value": round(iq * r.ptr, 2), "source": "App order"})
    inv = pd.DataFrame(rows)
    # invoices raised outside the app (no order behind them)
    extra, k = [], len(inv_of)
    by_dist = outlets[~outlets.permanently_closed].groupby("distributor_code")
    sku_list = skus.to_dict("records")
    for day in working_days(START, AS_OF):
        today = inv[inv.invoice_date == day]
        for dist, g in today.groupby("distributor_code"):
            rate = S["db002_outside_app_rate"] if (dist == "DB002" and day >= d(S["db002_outside_app_from"])) \
                else S["outside_app_rate_default"]
            n_inv = RNG.binomial(g.invoice_id.nunique(), rate)
            pool = by_dist.get_group(dist)
            for _ in range(n_inv):
                o = pool.iloc[int(RNG.integers(0, len(pool)))]
                k += 1
                for s in RNG.choice(len(sku_list), int(RNG.integers(2, 6)), replace=False):
                    sk, q = sku_list[s], int(RNG.integers(2, 13))
                    n += 1
                    extra.append({"invoice_line_id": f"IL{n:07d}", "invoice_id": f"IN{k:07d}", "invoice_date": day,
                                  "distributor_code": dist, "outlet_code": o.outlet_code, "dsr_code": o.dsr_code,
                                  "order_id": None, "sku_code": sk["sku_code"], "ordered_qty": None,
                                  "invoiced_qty": q, "ptr": sk["ptr"], "line_value": round(q * sk["ptr"], 2),
                                  "source": "Outside app"})
    return pd.concat([inv, pd.DataFrame(extra)], ignore_index=True).sort_values(
        ["invoice_date", "invoice_id", "invoice_line_id"]).reset_index(drop=True)


def build_targets(inv, hier):
    inv = inv.copy()
    inv["month"] = pd.to_datetime(inv.invoice_date).dt.to_period("M").dt.to_timestamp().dt.date
    base = inv[inv.month < date(2026, 12, 1)]
    agg = base.groupby(["dsr_code", "month"]).agg(value=("line_value", "sum"),
                                                  outlets=("outlet_code", "nunique")).reset_index()
    avg = agg.groupby("dsr_code")[["value", "outlets"]].mean()
    lines = base.groupby(["dsr_code", "month"]).invoice_id.nunique().groupby("dsr_code").mean()
    rows = []
    months = [date(2026, m, 1) for m in (9, 10, 11, 12)]
    h = hier.set_index("persona_code")
    for dsr in avg.index:
        for m in months:
            rows.append({"target_month": m, "persona_code": dsr, "role": "DSR",
                         "target_value": round(avg.loc[dsr, "value"] * 1.05, -2),
                         "target_billed_outlets": int(round(avg.loc[dsr, "outlets"] * 1.05)),
                         "target_bills": int(round(lines[dsr] * 1.05))})
    t = pd.DataFrame(rows)
    t["tse"] = t.persona_code.map(h["tse_code"])
    tse = t.groupby(["tse", "target_month"])[["target_value", "target_billed_outlets", "target_bills"]].sum().reset_index()
    tse = tse.rename(columns={"tse": "persona_code"}).assign(role="TSE")
    return pd.concat([t.drop(columns="tse"), tse], ignore_index=True)[
        ["target_month", "persona_code", "role", "target_value", "target_billed_outlets", "target_bills"]]


def build_claims(inv, hier):
    """Monthly scheme claim per DSR territory: 3% of eligible (app-order) billing."""
    inv = inv.copy()
    inv["month"] = pd.to_datetime(inv.invoice_date).dt.to_period("M").dt.to_timestamp().dt.date
    elig = inv[(inv.source == "App order") & (inv.month < date(2026, 12, 1))] \
        .groupby(["dsr_code", "distributor_code", "month"]).line_value.sum().reset_index()
    rows = []
    for i, r in enumerate(elig.itertuples(), 1):
        e = round(r.line_value * 0.03, 2)
        f = S["ds008_claim_factor"] if (r.dsr_code == "DS008" and r.month == d(S["ds008_claim_month"])) \
            else float(RNG.uniform(0.98, 1.03))
        rows.append({"claim_id": f"CL{i:05d}", "claim_month": r.month, "distributor_code": r.distributor_code,
                     "dsr_code": r.dsr_code, "scheme": "GT retailer display scheme 3%",
                     "eligible_value": e, "claimed_value": round(e * f, 2),
                     "submitted_on": date(r.month.year + (r.month.month == 12), r.month.month % 12 + 1, 5),
                     "status": "Submitted"})
    return pd.DataFrame(rows)
