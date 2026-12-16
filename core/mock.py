"""Stand-in data for the executive screen (CONTRACT 3.12), until engine/executive.py and engine/actions.py exist.

GT001: the JSON examples of docs/executive_signatures.md, copied unchanged (the sheet gives ranks 1 and 2 of the actions).
CH001 / CH002: the sheet has no Cluster Head example, so their cards hold that cluster's own figures for 1-9 Dec.
The functions have the signatures of the real ones. Assign, comment and done change st.session_state only.
"""
import copy
import json
import re

import streamlit as st

from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

VIEWERS = {"GT001": None, "CH001": "CL001", "CH002": "CL002"}      # viewer -> own cluster (None = everything)
ACTION_CLUSTER = {"AC000001": "CL002", "AC000002": "CL002"}        # both sample actions are about TS004
NOW = "2026-12-10 12:00:00"

CARDS_GT001 = r"""
[{"id":"not_working_share","headline":"Share of people not working","headline_value":0.2262,"headline_unit":"share","change_pts":7.2,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT"},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT"}],
  "detail":[{"name":"Not working, Dec (1-9 Dec)","value":0.2262,"unit":"share","kind":"FACT"},{"name":"Not working, Nov","value":0.154,"unit":"share","kind":"FACT"},{"name":"Not working, CL002, Dec","value":0.31,"unit":"share","kind":"FACT"},{"name":"Not working, CL001, Dec","value":0.143,"unit":"share","kind":"FACT"},{"name":"Absent or leave","value":9,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"Market days lost","value":19,"unit":"person-days","kind":"FACT"},{"name":"Present, not in market: TS004","value":7,"unit":"person-days","kind":"FACT"}],
  "why":"22.6% of person-days in Dec (1-9 Dec) were not working, up 7.2 points on Nov (15.4%). CL002 is at 31.0% and CL001 at 14.3%. 9 person-days were absent or leave and 10 were present but not in the market.",
  "so_what":"19 market days were lost. The share is above the 15% target; CL002 is above the 20% cluster limit; the rise of 7.2 points is above the 5-point limit.",
  "now_what":"Start with TS004 (7 of the 10 present-not-market days) and DS006 (3 absent days): AS004 and TS003 to follow up this week.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE","TARGET_NOT_WORKING_PCT","CLUSTER_NOT_WORKING_MAX","NOT_WORKING_TREND_PTS"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"field_cost","headline":"Field cost with no market work","headline_value":25000,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"10 person-days x 2,500 (DEMO value)",
  "parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT"},{"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Present, not in market","value":10,"unit":"person-days","kind":"FACT"},{"name":"of which TS004","value":7,"unit":"person-days","kind":"FACT"},{"name":"TS004 working days without a market day","value":13,"unit":"days","kind":"FACT"},{"name":"TS004 plan lines Office / review work since 17 Nov","value":156,"unit":"lines","kind":"FACT"},{"name":"Cost per person-day (DEMO value)","value":2500,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost so far","value":25000,"unit":"INR","kind":"ESTIMATE"},{"name":"Field cost by end of December, rate held","value":78571,"unit":"INR","kind":"ESTIMATE"}],
  "why":"10 person-days were paid but not in the market (TS004 7, TS001 1, TS002 1, TS003 1). TS004 has had no market day for 13 working days; the plan shows 'Office / review work' on 156 lines since 17 Nov.",
  "so_what":"ESTIMATE: 25,000 so far this month at the demo cost of 2,500 per person-day, and 78,571 by the end of December if the rate holds.",
  "now_what":"AS004 to review with TS004 why the days are office work and report by 14 Dec.",
  "text_source":"template","assumptions":["FIELD_COST_PER_PERSON_DAY","MIN_VISITS_MARKET_DAY_DSR","MIN_VISITS_MARKET_DAY_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"no_tse_outlets","headline":"Outlets with no TSE in market","headline_value":250,"headline_unit":"outlets","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT"},{"key":"a_class_outlets","value":40,"unit":"outlets","kind":"FACT"},{"key":"outlets_reached","value":16,"unit":"outlets","kind":"FACT"},{"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT"},{"name":"Monthly potential of those outlets","value":2742740,"unit":"INR","kind":"FACT"},{"name":"A-class outlets","value":40,"unit":"outlets","kind":"FACT"},{"name":"Outlets reached by a TSE visit, 1-10 Dec","value":16,"unit":"outlets","kind":"FACT"},{"name":"TS004 market days, 1-9 Dec","value":"0 of 7","unit":"days","kind":"FACT"},{"name":"Invoiced in the patch, 1-9 Dec","value":1087732,"unit":"INR","kind":"FACT"},{"name":"Outlets billed in the patch, 1-9 Dec","value":163,"unit":"outlets","kind":"FACT"},{"name":"Secondary sales at risk","value":164564,"unit":"INR","kind":"ESTIMATE"}],
  "why":"All 250 outlets belong to TS004, who had 0 market days of 7. A TSE visit reached 16 of the 250 in 1-10 Dec (includes today's open day); 40 are A-class.",
  "so_what":"Their potential is 2,742,740 a month. Sales at risk: 164,564 (ESTIMATE). This is a risk, not a loss: billing in this patch has not fallen so far (1,087,732 invoiced in 1-9 Dec).",
  "now_what":"Cover the 40 A-class outlets first: AS004, or a neighbouring TSE through the ASM, by 14 Dec.",
  "text_source":"template","assumptions":["MIN_VISITS_MARKET_DAY_TSE","SALES_REALISATION_RATE","SALES_LOSS_WITHOUT_TSE"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"mjp_adherence","headline":"MJP adherence: in plan and not in plan","headline_value":0.7923,"headline_unit":"share","change_pts":null,"kind":"FACT","label":null,"method":null,
  "parts":[{"key":"dsr_adherence","value":0.8180,"unit":"share","kind":"FACT"},{"key":"tse_adherence","value":0.6964,"unit":"share","kind":"FACT"},{"key":"tse_visits_in_plan","value":234,"unit":"visits","kind":"FACT"},{"key":"tse_visits_not_in_plan","value":30,"unit":"visits","kind":"FACT"},{"key":"tse_genuine_visits","value":264,"unit":"visits","kind":"FACT"},{"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT"}],
  "detail":[{"name":"DSR adherence","value":0.818,"unit":"share","kind":"FACT"},{"name":"TSE adherence","value":0.6964,"unit":"share","kind":"FACT"},{"name":"TSE visits in plan","value":234,"unit":"visits","kind":"FACT"},{"name":"TSE visits not in plan","value":30,"unit":"visits","kind":"FACT"},{"name":"Genuine TSE visits, 1-9 Dec","value":264,"unit":"visits","kind":"FACT"},{"name":"Visits not made","value":331,"unit":"visits","kind":"FACT"},{"name":"Visits not made: DSR","value":229,"unit":"visits","kind":"FACT"},{"name":"Visits not made: TSE","value":102,"unit":"visits","kind":"FACT"}],
  "why":"1,263 of 1,594 planned visits were made in plan (79.2%): DSR 81.8%, TSE 69.6%. TS004 made 15 of 84 (17.9%); the other TSEs 83.3%, 84.5% and 92.9%. Of 264 genuine TSE visits, 234 were in plan and 30 were not in plan.",
  "so_what":"331 planned visits were not made (DSR 229, TSE 102). TSE adherence is 0.4 points under the 70% minimum.",
  "now_what":"Fix TS004's plan: 156 lines are office work. The 30 visits not in plan are shown as a count only.",
  "text_source":"template","assumptions":["ADHERENCE_MIN"],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"id":"month_end_forecast","headline":"Month-end forecast: baseline, target, intervention","headline_value":11611462,"headline_unit":"INR","change_pts":null,"kind":"ESTIMATE","label":"ESTIMATE","method":"3,694,556 invoiced / 7 completed working days x 22 working days in Dec; December only",
  "parts":[{"key":"baseline_with_open_day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"key":"target","value":12048600,"unit":"INR","kind":"FACT"},{"key":"attainment","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"key":"intervention","value":12155328,"unit":"INR","kind":"ESTIMATE"}],
  "detail":[{"name":"Baseline month-end billing (7 completed days)","value":11611462,"unit":"INR","kind":"ESTIMATE"},{"name":"Baseline counting the open day","value":11108809,"unit":"INR","kind":"ESTIMATE"},{"name":"Target","value":12048600,"unit":"INR","kind":"FACT"},{"name":"Attainment of target","value":0.9637,"unit":"share","kind":"ESTIMATE"},{"name":"Gap to target","value":437138,"unit":"INR","kind":"ESTIMATE"},{"name":"Intervention: could reach about","value":12155328,"unit":"INR","kind":"ESTIMATE"},{"name":"Invoiced, 1-9 Dec","value":3694556,"unit":"INR","kind":"FACT"},{"name":"Completed working days","value":7,"unit":"days","kind":"FACT"}],
  "why":"At the pace of the 7 completed working days, December billing reaches about 11,611,462 against a target of 12,048,600 (96.4%). Counting the open day it would be about 11,108,809 (92.2%).",
  "so_what":"ESTIMATE: the gap to target is about 437,138. The month may not behave like its first 7 days.",
  "now_what":"ESTIMATE: if the lost days of TS004's patch are half recovered, the month could reach about 12,155,328.",
  "text_source":"template","assumptions":["INTERVENTION_RECOVERY_PCT"],"period_start":"2026-12-01","period_end":"2026-12-09"}]
"""

ACTIONS_GT001 = r"""
[{"rank":1,"action_id":"AC000001","title":"Meet TS004 about the office-work days","problem":"TS004 had 0 market days of 7 and is present every day.","evidence":"0 of 7 market days; 13 working days with no market day; 7 present-not-market days of 84 person-days; 4 genuine visits on 9 Dec; 156 plan lines 'Office / review work' since 17 Nov","action":"AS004 meets TS004, agrees a plan back into the market and reports back.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":1,"due_date":"2026-12-14",
  "expected_impact":{"key":"field_cost_no_market_work","value":17500,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"7 present-not-market person-days x 2,500 (DEMO value)","caption":"Cost of TS004's days so far"},"kpi":"not_working_share","status":"Open","task_id":null,
  "chips":[{"text":"Biggest gap","kind":"FACT"},{"text":"13 working days with no market day","kind":"FACT"},{"text":"ESTIMATE: -4.2 pts if half recover","kind":"ESTIMATE"}],"assignable":true},
 {"rank":2,"action_id":"AC000002","title":"Cover TS004's 40 A-class outlets this week","problem":"250 outlets have no TSE in market; 40 are A-class.","evidence":"250 outlets, potential 2,742,740 a month; A-class 40, potential 1,066,401; 16 of 250 reached","action":"AS004, or a neighbouring TSE through the ASM, visits the 40 A-class outlets first.","owner_code":"AS004","owner_name":"Meena Krishnan","priority":2,"due_date":"2026-12-11",
  "expected_impact":{"key":"secondary_sales_at_risk","value":63984,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"1,066,401 A-class potential x 0.6 x 0.10 (DEMO values), per month","caption":"Sales at risk on the A-class outlets"},"kpi":"no_tse_outlets","status":"Open","task_id":null,
  "chips":[{"text":"40 A-class outlets","kind":"FACT"},{"text":"16 of 250 outlets reached","kind":"FACT"},{"text":"ESTIMATE: 63,984 a month at risk","kind":"ESTIMATE"}],"assignable":true}]
"""

IMPACT_GT001 = r"""
[{"key":"field_cost_no_market_work","value":25000,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 present-not-market person-days x 2,500 per person-day (DEMO value); leave days not counted","caption":"Paid days with no market work, 1-9 Dec","parts":[{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"TS004 7, TS001 1, TS002 1, TS003 1"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"field_cost_forecast","value":78571,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"10 days / 7 completed working days x 22 working days in Dec x 2,500 (DEMO value); rate held; December only","caption":"Month-end if the rate holds","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"market_days_lost","value":19,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":"9 absent or leave + 10 present, not in market","parts":[{"key":"absent_or_leave_days","value":9,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""},{"key":"present_not_market_days","value":10,"unit":"person-days","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlet_visits_not_made","value":331,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":"Planned visits not made","parts":[{"key":"dsr_visits_not_made","value":229,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""},{"key":"tse_visits_not_made","value":102,"unit":"visits","kind":"FACT","label":null,"method":null,"caption":""}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"outlets_no_tse_in_market","value":250,"unit":"outlets","kind":"FACT","label":null,"method":null,"caption":"Outlets whose TSE had no market day this month","parts":[{"key":"monthly_potential","value":2742740,"unit":"INR","kind":"FACT","label":null,"method":null,"caption":"Potential per month of those outlets"}],"period_start":"2026-12-01","period_end":"2026-12-09"},
 {"key":"secondary_sales_at_risk","value":164564,"unit":"INR","kind":"ESTIMATE","label":"ESTIMATE","method":"2,742,740 potential x 0.6 realisation x 0.10 share lost without a TSE (DEMO values); per month","caption":"A risk, not a loss: billing in these patches has not fallen so far","parts":[],"period_start":"2026-12-01","period_end":"2026-12-09"}]
"""

TASKS_CH002 = r"""
[{"task_id":"TK000007","title":"Meet TS004 about the office-work days","assigned_to":"AS004","assigned_to_name":"Meena Krishnan","due_at":"2026-12-14 17:00:00","status":"Accepted","latest_comment":{"text":"Meeting set for Friday","author":"AS004","author_name":"Meena Krishnan","at":"2026-12-10 14:20:00"},"is_overdue":false},
 {"task_id":"TK000004","title":"Confirm DS006 leave record","assigned_to":"AS003","assigned_to_name":"Arjun Singh","due_at":"2026-12-09 17:00:00","status":"Open","latest_comment":null,"is_overdue":true}]
"""

METHOD = r"""
{"text":"A person-day is a market day when the person was present and made 10 or more genuine visits (same number for DSR and TSE). Field people are DSRs and TSEs. Figures cover completed working days of the month. The month-end forecast is the pace of those days x the month's working days; it covers this month only. Counts and days are facts. Rupee figures use demo values and are labelled ESTIMATE.",
 "settings":[{"name":"MIN_VISITS_MARKET_DAY_DSR","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"MIN_VISITS_MARKET_DAY_TSE","value":10,"is_demo":false,"note":"working assumption, not confirmed"},
             {"name":"FIELD_COST_PER_PERSON_DAY","value":2500,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"},
             {"name":"INTERVENTION_RECOVERY_PCT","value":0.5,"is_demo":true,"note":"DEMO VALUE, replace when the manager confirms"}]}
"""


def _row(name: str, value, unit: str, kind: str = "FACT") -> dict:
    return {"name": name, "value": value, "unit": unit, "kind": kind}


def _card(card_id: str, value, unit: str, rows: list, why: str, so_what: str, now_what: str, change=None, method=None) -> dict:
    """A Cluster Head card: title, assumptions and period are those of the GT card with the same id."""
    base = next(c for c in json.loads(CARDS_GT001) if c["id"] == card_id)
    kind = "ESTIMATE" if method else "FACT"
    return {"id": card_id, "headline": base["headline"], "headline_value": value, "headline_unit": unit, "change_pts": change,
            "kind": kind, "label": "ESTIMATE" if method else None, "method": method, "parts": [], "detail": rows,
            "why": why, "so_what": so_what, "now_what": now_what, "text_source": "template",
            "assumptions": base["assumptions"], "period_start": base["period_start"], "period_end": base["period_end"]}


def _cl001_cards() -> list:
    return [
        _card("not_working_share", 0.1429, "share",
              [_row("Not working, CL001, Dec (1-9 Dec)", 0.1429, "share"), _row("Not working, CL001, Nov", 0.10, "share"),
               _row("Absent or leave", 4, "person-days"), _row("Present, not in market", 2, "person-days"),
               _row("Market days lost", 6, "person-days")],
              "14.3% of person-days in CL001 (1-9 Dec) were not working, up 4.3 points on Nov (10.0%). 4 person-days were absent "
              "or leave and 2 were present but not in the market.",
              "6 market days were lost. The share is below the 15% target and the 20% cluster limit.",
              "Follow up the absences: DS004 (2 days) and DS002 (1 day).", change=4.3),
        _card("field_cost", 5000, "INR",
              [_row("Present, not in market", 2, "person-days"), _row("of which TS001", 1, "person-days"),
               _row("of which TS002", 1, "person-days"), _row("Cost per person-day (DEMO value)", 2500, "INR", "ESTIMATE"),
               _row("Field cost so far", 5000, "INR", "ESTIMATE"),
               _row("Field cost by end of December, rate held", 15714, "INR", "ESTIMATE")],
              "2 person-days were paid but not in the market (TS001 1, TS002 1).",
              "ESTIMATE: 5,000 so far this month at the demo cost of 2,500 per person-day, and 15,714 by the end of December "
              "if the rate holds.",
              "TS001 and TS002 each have one such day: check the reason at the next review.",
              method="2 person-days x 2,500 (DEMO value)"),
        _card("no_tse_outlets", 0, "outlets",
              [_row("Outlets with no TSE in market", 0, "outlets"), _row("Monthly potential of those outlets", 0, "INR"),
               _row("Outlets billed in CL001, 1-9 Dec", 339, "outlets"),
               _row("Secondary sales at risk", 0, "INR", "ESTIMATE")],
              "Both TSEs in CL001 had market days this month, so no outlet is without a TSE.",
              "No sales are counted as at risk for CL001 (ESTIMATE).",
              "No action needed on TSE cover."),
        _card("mjp_adherence", 0.8693, "share",
              [_row("DSR adherence", 0.8771, "share"), _row("TSE adherence", 0.8393, "share"),
               _row("TSE visits in plan", 141, "visits"), _row("TSE visits not in plan", 21, "visits"),
               _row("Genuine TSE visits, 1-9 Dec", 162, "visits"), _row("Visits not made", 106, "visits"),
               _row("Visits not made: DSR", 79, "visits"), _row("Visits not made: TSE", 27, "visits")],
              "705 of 811 planned visits were made in plan (86.9%): DSR 87.7%, TSE 83.9%. Of 162 genuine TSE visits, 141 were "
              "in plan and 21 were not in plan.",
              "106 planned visits were not made (DSR 79, TSE 27). TSE adherence is above the 70% minimum.",
              "Keep the plan follow-up. The 21 visits not in plan are shown as a count only."),
        _card("month_end_forecast", 6019297, "INR",
              [_row("Baseline month-end billing (7 completed days)", 6019297, "INR", "ESTIMATE"),
               _row("Baseline counting the open day", 5847427, "INR", "ESTIMATE"), _row("Target", 6747700, "INR"),
               _row("Attainment of target", 0.892, "share", "ESTIMATE"), _row("Gap to target", 728403, "INR", "ESTIMATE"),
               _row("Invoiced, 1-9 Dec", 1915231, "INR"), _row("Completed working days", 7, "days")],
              "At the pace of the 7 completed working days, December billing reaches about 6,019,297 against a target of "
              "6,747,700 (89.2%).",
              "ESTIMATE: the gap to target is about 728,403. The month may not behave like its first 7 days.",
              "Agree a recovery plan for the gap. The stand-in data has no intervention figure for CL001.",
              method="1,915,231 invoiced / 7 completed working days x 22 working days in Dec; December only"),
    ]


def _cl002_cards() -> list:
    gt = {c["id"]: c for c in json.loads(CARDS_GT001)}
    outlets = gt["no_tse_outlets"]                         # every outlet with no TSE is TS004's, so it is CL002's card
    return [
        _card("not_working_share", 0.3095, "share",
              [_row("Not working, CL002, Dec (1-9 Dec)", 0.3095, "share"), _row("Not working, CL002, Nov", 0.2083, "share"),
               _row("Absent or leave", 5, "person-days"), _row("Present, not in market", 8, "person-days"),
               _row("Market days lost", 13, "person-days"), _row("Present, not in market: TS004", 7, "person-days")],
              "31.0% of person-days in CL002 (1-9 Dec) were not working, up 10.1 points on Nov (20.8%). 5 person-days were "
              "absent or leave and 8 were present but not in the market.",
              "13 market days were lost. The share is above the 15% target and the 20% cluster limit; the rise of 10.1 points "
              "is above the 5-point limit.",
              "Start with TS004 (7 of the 8 present-not-market days) and DS006 (3 absent days): AS004 and TS003 to follow up "
              "this week.", change=10.1),
        _card("field_cost", 20000, "INR",
              [_row("Present, not in market", 8, "person-days"), _row("of which TS004", 7, "person-days"),
               _row("TS004 working days without a market day", 13, "days"),
               _row("Cost per person-day (DEMO value)", 2500, "INR", "ESTIMATE"),
               _row("Field cost so far", 20000, "INR", "ESTIMATE"),
               _row("Field cost by end of December, rate held", 62857, "INR", "ESTIMATE")],
              "8 person-days were paid but not in the market (TS004 7, TS003 1). TS004 has had no market day for 13 working "
              "days; the plan shows 'Office / review work' on 156 lines since 17 Nov.",
              "ESTIMATE: 20,000 so far this month at the demo cost of 2,500 per person-day, and 62,857 by the end of December "
              "if the rate holds.",
              gt["field_cost"]["now_what"], method="8 person-days x 2,500 (DEMO value)"),
        outlets,
        _card("mjp_adherence", 0.7126, "share",
              [_row("DSR adherence", 0.7561, "share"), _row("TSE adherence", 0.5536, "share"),
               _row("TSE visits in plan", 93, "visits"), _row("TSE visits not in plan", 9, "visits"),
               _row("Genuine TSE visits, 1-9 Dec", 102, "visits"), _row("Visits not made", 225, "visits"),
               _row("Visits not made: DSR", 150, "visits"), _row("Visits not made: TSE", 75, "visits")],
              "558 of 783 planned visits were made in plan (71.3%): DSR 75.6%, TSE 55.4%. TS004 made 15 of 84 (17.9%). Of 102 "
              "genuine TSE visits, 93 were in plan and 9 were not in plan.",
              "225 planned visits were not made (DSR 150, TSE 75). TSE adherence is 14.6 points under the 70% minimum.",
              "Fix TS004's plan: 156 lines are office work. The 9 visits not in plan are shown as a count only."),
        _card("month_end_forecast", 5592164, "INR",
              [_row("Baseline month-end billing (7 completed days)", 5592164, "INR", "ESTIMATE"),
               _row("Baseline counting the open day", 5260624, "INR", "ESTIMATE"), _row("Target", 5300900, "INR"),
               _row("Attainment of target", 1.055, "share", "ESTIMATE"),
               _row("Intervention: could reach about", 6136030, "INR", "ESTIMATE"),
               _row("Invoiced, 1-9 Dec", 1779325, "INR"), _row("Completed working days", 7, "days")],
              "At the pace of the 7 completed working days, December billing reaches about 5,592,164 against a target of "
              "5,300,900 (105.5%).",
              "ESTIMATE: about 291,264 above target at this pace. The month may not behave like its first 7 days.",
              "ESTIMATE: if the lost days of TS004's patch are half recovered, the month could reach about 6,136,030.",
              method="1,779,325 invoiced / 7 completed working days x 22 working days in Dec; December only"),
    ]


def _cluster(viewer_code: str):
    """The viewer's cluster (None for GT). NotAllowed for another role, NotFound for an unknown code."""
    if viewer_code in VIEWERS:
        return VIEWERS[viewer_code]
    if re.fullmatch(r"(RS|AS|TS|DS)\d{3}", str(viewer_code)):
        raise NotAllowed("The executive screen is for the Head of GT and Cluster Heads")
    raise NotFound(f"Unknown person {viewer_code}")


def cards(viewer_code: str, as_of=None) -> list:
    """The five cards in the sheet's order."""
    cluster = _cluster(viewer_code)
    if cluster is None:
        return json.loads(CARDS_GT001)
    return copy.deepcopy(_cl001_cards() if cluster == "CL001" else _cl002_cards())


def _state() -> dict:
    return st.session_state.setdefault("exec_mock", {"actions": {}, "tasks": 0, "comments": 0, "action_comments": {},
                                                     "task_comments": {}, "reminded": []})


def top_actions(viewer_code: str, as_of=None, limit=None) -> list:
    """Ranked actions about the viewer's scope, with what this session has done to them."""
    cluster = _cluster(viewer_code)
    if limit is not None and limit < 1:
        raise BadInput("limit must be at least 1")
    changed = _state()["actions"]
    found = [{**a, **changed.get(a["action_id"], {})} for a in json.loads(ACTIONS_GT001)
             if cluster in (None, ACTION_CLUSTER[a["action_id"]])]
    return found[:limit or 5]


def _action(viewer_code: str, action_id: str) -> dict:
    if action_id not in ACTION_CLUSTER:
        raise NotFound(f"Unknown action {action_id}")
    for action in top_actions(viewer_code):
        if action["action_id"] == action_id:
            return action
    raise NotAllowed("This action is outside your cluster")


def assign_action(viewer_code: str, action_id: str, assigned_to=None, due_at=None, note=None) -> dict:
    """Stand-in assign: marks the action Assigned in this session; no task is created."""
    action = _action(viewer_code, action_id)
    if action["status"] != "Open":
        raise InvalidState(f"The action is already {action['status']}")
    state = _state()
    state["tasks"] += 1
    task_id = f"TK9{state['tasks']:05d}"
    state["actions"].setdefault(action_id, {}).update(status="Assigned", task_id=task_id)
    who = assigned_to or action["owner_code"]
    return {"action_id": action_id, "status": "Assigned", "task_id": task_id, "assigned_to": who,
            "assigned_to_name": action["owner_name"] if who == action["owner_code"] else who,
            "due_at": due_at or f"{action['due_date']} 17:00:00"}


def comment_action(viewer_code: str, action_id: str, body: str) -> dict:
    """Stand-in comment: returns the event; nothing is stored in the database."""
    _action(viewer_code, action_id)
    if not str(body or "").strip():
        raise BadInput("Type a comment first")
    state = _state()
    state["comments"] += 1
    event = {"action_id": action_id, "event_id": f"AV{state['comments']:06d}", "by": viewer_code, "at": NOW,
             "body": body.strip()}
    state["action_comments"].setdefault(action_id, []).append(event)
    return event


def action_comments(viewer_code: str, action_id: str) -> list:
    """Stand-in comments of one action, oldest first (this session only)."""
    _action(viewer_code, action_id)
    return [{"event_id": e["event_id"], "by": e["by"], "by_name": e["by"], "at": e["at"], "body": e["body"]}
            for e in _state()["action_comments"].get(action_id, [])]


def assignable_people(viewer_code: str, action_id: str) -> list:
    """Stand-in picker list: the suggested owner first, then one other person."""
    action = _action(viewer_code, action_id)
    others = [("AS003", "Arjun Singh", "ASM")] if action["owner_code"] != "AS003" else []
    return [{"code": action["owner_code"], "name": action["owner_name"], "role": "ASM", "suggested": True}] + [
        {"code": c, "name": n, "role": r, "suggested": False} for c, n, r in others]


def assignable_groups(viewer_code: str) -> list:
    """Stand-in groups for the assign form (the shape of engine.messages.groups): one ASM group."""
    cluster = _cluster(viewer_code)
    members = [{"persona_code": c, "persona_name": n, "role": "ASM"}
               for c, n in (("AS003", "Arjun Singh"), ("AS004", "Meena Krishnan"))]
    return [{"group_id": "GRP:ROLE:ASM:CH002", "name": "ASMs · Cluster CH002", "role": "ASM", "scope": "Cluster CH002",
             "size": len(members), "members": members}] if cluster in (None, "CL002") else []


def assign_action_to(viewer_code: str, action_id: str, assignees=None, group_id=None, due_at=None, note=None) -> dict:
    """Stand-in for assign_action_multi: one Open task per person, kept in this session only."""
    action = _action(viewer_code, action_id)
    if bool(assignees) == bool(group_id):
        raise BadInput("choose at least one person or one group" if not assignees else "choose up to 3 people or one group")
    if action["status"] != "Open":
        raise InvalidState(f"The action is already {action['status']}")
    names = {p["code"]: p["name"] for p in assignable_people(viewer_code, action_id)}
    if group_id:
        group = next((g for g in assignable_groups(viewer_code) if g["group_id"] == group_id), None)
        if group is None:
            raise NotFound(f"Unknown group {group_id}")
        names = {m["persona_code"]: m["persona_name"] for m in group["members"]}
    codes = list(names) if group_id else list(assignees)
    state, due = _state(), due_at or f"{action['due_date']} 17:00:00"
    rows = []
    for code in codes:
        state["tasks"] += 1
        rows.append({"task_id": f"TK9{state['tasks']:05d}", "persona_code": code, "persona_name": names.get(code, code),
                     "status": "Open", "accepted": False, "due_at": due, "last_comment": None})
    state["actions"].setdefault(action_id, {}).update(status="Assigned", task_id=rows[0]["task_id"], assignees=rows)
    return {"action_id": action_id, "status": "Assigned", "group_id": group_id,
            "tasks": [{"task_id": r["task_id"], "assigned_to": r["persona_code"], "assigned_to_name": r["persona_name"],
                       "due_at": due} for r in rows]}


def action_assignments(viewer_code: str, action_id: str) -> dict:
    """Stand-in for action_assignees: the rows this session assigned."""
    rows = _action(viewer_code, action_id).get("assignees", [])
    done = sum(1 for r in rows if r["status"] == "Done")
    return {"action_id": action_id, "total": len(rows), "done": done,
            "summary": f"{done} of {len(rows)} done" if rows else "not assigned", "assignees": rows}


def mark_action_done(viewer_code: str, action_id: str) -> dict:
    """Stand-in done: marks the action Done in this session."""
    action = _action(viewer_code, action_id)
    if action["status"] in ("Done", "Dismissed"):
        raise InvalidState(f"The action is already {action['status']}")
    _state()["actions"].setdefault(action_id, {}).update(status="Done")
    return {"action_id": action_id, "status": "Done", "task_id": action["task_id"], "done_at": NOW}


def impact_figures(viewer_code: str, as_of=None) -> list:
    """The sheet's six figures. It has no Cluster Head example, so a Cluster Head gets none (never the GT figures)."""
    return json.loads(IMPACT_GT001) if _cluster(viewer_code) is None else []


def assigned_tasks(viewer_code: str, status=None, as_of=None) -> list:
    """The sheet's example is CH002's; the other viewers have no stand-in tasks."""
    _cluster(viewer_code)
    rows = json.loads(TASKS_CH002) if viewer_code == "CH002" else []
    for row in rows:
        said = _state()["task_comments"].get(row["task_id"])
        if said:
            row["latest_comment"] = {"text": said[-1]["body"], "author": viewer_code, "author_name": viewer_code, "at": NOW}
    return rows


def _task(viewer_code: str, task_id: str) -> dict:
    row = next((t for t in assigned_tasks(viewer_code) if t["task_id"] == task_id), None)
    if row is None:
        raise NotFound(f"Unknown task {task_id}")
    return row


def remind_task(task_id: str, actor_code: str) -> dict:
    """Stand-in reminder: one per task in this session; refused for a Done task."""
    task = _task(actor_code, task_id)
    if task["status"] == "Done":
        raise InvalidState("Task is already done")
    if task_id in _state()["reminded"]:
        raise InvalidState("A reminder was already sent; wait 24 hours between reminders")
    _state()["reminded"].append(task_id)
    return {"task_id": task_id, "reminded": task["assigned_to"], "message_id": "MS900001", "at": NOW}


def comment_task(task_id: str, actor_code: str, body: str) -> dict:
    """Stand-in task comment (this session only)."""
    _task(actor_code, task_id)
    if not str(body or "").strip():
        raise BadInput("Type a comment first")
    _state()["task_comments"].setdefault(task_id, []).append({"body": body.strip()})
    return {"task_id": task_id, "event_id": "AV900001", "by": actor_code, "at": NOW, "body": body.strip()}


def method_and_assumptions(viewer_code: str) -> dict:
    _cluster(viewer_code)
    return json.loads(METHOD)
