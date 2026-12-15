### 3.15 Executive report [engine/report.py] (NEW, proposed, additive)

**`executive_report(viewer_code, as_of=None) -> dict`** – read-only. One dict for the Head of GT and Cluster Heads, built only from existing functions (nothing is recomputed). The page side builds the file (PDF or HTML) and the Download button from it.

- **Viewer and scope.** `NotFound` for an unknown code, `NotAllowed` unless the role is GT or CH (checked first, through `engine.executive.viewer_row`). A CH sees only their cluster, because every function used reads through `V_SCOPE`.
- **`as_of`.** `None` means the demo date (`engine.clock.today()`). Any other date than the demo date, or text that is not 'YYYY-MM-DD', raises `BadInput`. The date is resolved once and passed to all four functions, so the figures in one report cannot disagree.
- **Nothing new is invented.** Wording, `kind` (FACT or ESTIMATE) and `label` are exactly what the functions return. Only `title`, `viewer`, `demo_note` and the `title` of each impact figure are written by this function.
- **Early month.** With no completed working day the report still returns: figures `None` or 0, `period_end` null, `top_actions` `[]`.
- **demo_note.** Always present. The demo_note comes out when the manager confirms the rupee values.
- **Top actions.** Default limit, the `TOP_ACTIONS_N` setting (not a fixed 5).

Keys (layout only; `<...>` is the value the named function returns):
```
{"title": "Smart RTM executive report",
 "viewer": {"persona_code": "GT001", "persona_name": "<name>", "role": "GT", "cluster_code": "<code or null>"},   # viewer_row
 "as_of": "YYYY-MM-DD", "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD" or null,
 "impact_figures": [ {"title": "<fixed title>", <the keys of impact_figures() row>} ],                          # 6 rows, in order
 "cards": [ <cards() row> ],                                                                                     # 5 rows, in order
 "top_actions": [ <top_actions() row> ],                                                                         # TOP_ACTIONS_N rows, [] before the first completed day
 "method_and_assumptions": {"text": "<text>", "settings": [ <rows> ]},                                           # method_and_assumptions()
 "demo_note": "Rupee estimates use demo values that the manager has not confirmed."}
```
Impact figure titles (fixed, same as the page): `field_cost_no_market_work` "Field cost, no market work"; `field_cost_forecast` "Field cost, month-end"; `market_days_lost` "Market days lost"; `outlet_visits_not_made` "Outlet visits not made"; `outlets_no_tse_in_market` "Outlets with no TSE in market"; `secondary_sales_at_risk` "Secondary sales at risk".

Real output, not a stand-in: `docs/samples/report_GT001.json` is the return value of `executive_report("GT001", "2026-12-10")` on the database built from the CSV files; a test compares it with the function.
