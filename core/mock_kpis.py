"""Stand-in role KPI strips (CONTRACT 3.13) until engine/role_kpis.py exists.

The four JSON examples are copied unchanged from docs/kpi_signatures.md (DS008, TS004, AS004, CH002). There is no RSM
example: the document says rsm_kpis("RS004") has the same six KPIs and the same lowest and highest as the ASM, only the
role and the person change, so RS004 (Mohan Das, the real name in hierarchy_master) is built from the ASM example.

The functions have the signatures and the errors of the real ones. For a person other than the one in the example, the
example's people (the person, the DSRs DS007 and DS008, the TSE TS004) are swapped for the real people in the target's
own scope, so a screen never shows someone outside the viewer's scope. The values are the example's: invented.
"""
import copy
import json
import re

from engine import accounts
from engine.errors import BadInput, NotAllowed

DSR_DS008 = r"""
{"role":"DSR","persona_code":"DS008","persona_name":"Basava Raj","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"visits_today","label":"Genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"red","caption":"of 25 planned, target 17; behind the usual pace at 12:00"},
 {"key":"month_score","label":"Days on target this month","value":0.5714,"unit":"share","kind":"FACT","change_pts":-9.5,"status":"red","caption":"4 of 7 completed days at or above the daily target; target 66%"},
 {"key":"month_completion","label":"Visits made against plan","value":0.5723,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"95 of 166 planned visits, 1-9 Dec; target 66%"},
 {"key":"invalid_visits","label":"Invalid visits","value":0.2847,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"41 of 144 visits: 36 outside geo-fence, 3 mock GPS, 5 too short; limit 5%"},
 {"key":"absent_days","label":"Absent days this month","value":1,"unit":"days","kind":"FACT","change_pts":null,"status":"green","caption":"0 leave days, 2 late starts; alert at 2 absent days"},
 {"key":"month_end_billing","label":"Month-end billing at this pace","value":1760000,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 560,000 invoiced in 7 working days x 22 working days; target 1,800,000 (97.8%)"}],
 "lowest":null,"highest":null}
"""

TSE_TS004 = r"""
{"role":"TSE","persona_code":"TS004","persona_name":"Lakshmi Bhat","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"market_days","label":"Market days this month","value":0,"unit":"days","kind":"FACT","change_pts":null,"status":"red","caption":"of 7 working days; a market day is 10 or more genuine visits; 66% of working days needed"},
 {"key":"own_visits_today","label":"Own genuine visits today","value":4,"unit":"visits","kind":"FACT","change_pts":null,"status":"amber","caption":"of the 10 that make a market day; the day is not closed"},
 {"key":"plan_adherence","label":"Visits made in plan","value":0.1786,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"15 of 84 planned visits, 1-9 Dec; minimum 70%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of DS007 0.7143 and DS008 0.5714; target 66%"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":null,"highest":null}
"""

ASM_AS004 = r"""
{"role":"ASM","persona_code":"AS004","persona_name":"Meena Krishnan","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.5,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"1 of 2 DSRs; team target 80%; the day is not closed"},
 {"key":"team_score","label":"Team days on target","value":0.6429,"unit":"share","kind":"FACT","change_pts":-2.4,"status":"red","caption":"average of the DSRs' scores; target 66%"},
 {"key":"team_completion","label":"Visits made against plan","value":0.7725,"unit":"share","kind":"FACT","change_pts":null,"status":"green","caption":"275 of 356 planned visits, 1-9 Dec; target 66%"},
 {"key":"team_invalid_visits","label":"Invalid visits","value":0.1549,"unit":"share","kind":"FACT","change_pts":null,"status":"red","caption":"44 of 284 visits; limit 5%"},
 {"key":"team_absent_today","label":"DSRs absent or on leave today","value":1,"unit":"people","kind":"FACT","change_pts":null,"status":null,"caption":"1 absent, 0 on leave, of 2 DSRs"},
 {"key":"team_month_end_billing","label":"Team month-end billing at this pace","value":2954286,"unit":"INR","kind":"ESTIMATE","change_pts":null,"status":"amber","caption":"ESTIMATE: 940,000 invoiced in 7 working days x 22 working days; target 3,300,000 (89.5%)"}],
 "lowest":{"persona_code":"DS008","persona_name":"Basava Raj","role":"DSR","reports_to":"TS004","value":0.5714,"unit":"share","status":"red","caption":"4 of 7 completed days at or above the daily target"},
 "highest":{"persona_code":"DS007","persona_name":"Venkat Swamy","role":"DSR","reports_to":"TS004","value":0.7143,"unit":"share","status":"green","caption":"5 of 7 completed days at or above the daily target"}}
"""

CH_CH002 = r"""
{"role":"CH","persona_code":"CH002","persona_name":"Priya Nair","as_of":"2026-12-10","period_start":"2026-12-01","period_end":"2026-12-09","kpis":[
 {"key":"not_working_share","label":"People not working","value":0.3095,"unit":"share","kind":"FACT","change_pts":10.1,"status":"red","caption":"CL002, 1-9 Dec: 13 market days lost of 42 person-days; target 15%, cluster limit 20%, rise limit 5 points"},
 {"key":"mjp_adherence","label":"Visits made in plan","value":0.7126,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"558 of 783 planned visits: DSR 75.6%, TSE 55.4%; minimum 70%"},
 {"key":"month_end_attainment","label":"Month-end billing against target","value":1.0549,"unit":"share","kind":"ESTIMATE","change_pts":null,"status":"green","caption":"ESTIMATE: baseline 5,592,165 against a target of 5,300,900"},
 {"key":"no_tse_outlets","label":"Outlets with no TSE in market","value":250,"unit":"outlets","kind":"FACT","change_pts":null,"status":"amber","caption":"the outlets of TS004, who had 0 market days of 7"},
 {"key":"team_score","label":"Cluster days on target","value":0.625,"unit":"share","kind":"FACT","change_pts":-1.8,"status":"red","caption":"average of the RSMs' scores; target 66%"},
 {"key":"team_on_target_today","label":"DSRs on target today","value":0.75,"unit":"share","kind":"FACT","change_pts":null,"status":"amber","caption":"3 of 4 DSRs; team target 80%; the day is not closed"}],
 "lowest":null,"highest":null}
"""

DEMO_DATE = "2026-12-10"
# role -> the person of the example (code, name); RSM is the ASM example for RS004
EXAMPLE_PERSON = {"DSR": ("DS008", "Basava Raj"), "TSE": ("TS004", "Lakshmi Bhat"), "ASM": ("AS004", "Meena Krishnan"),
                  "RSM": ("RS004", "Mohan Das"), "CH": ("CH002", "Priya Nair")}
EXAMPLE_DSRS = (("DS007", "Venkat Swamy"), ("DS008", "Basava Raj"))      # highest, lowest of the ASM example


def example(role: str) -> dict:
    """The stand-in strip of a role as written in the document (RSM: the ASM example for RS004)."""
    if role == "RSM":
        data = json.loads(ASM_AS004)
        data.update(role="RSM", persona_code="RS004", persona_name="Mohan Das")
        return data
    return json.loads({"DSR": DSR_DS008, "TSE": TSE_TS004, "ASM": ASM_AS004, "CH": CH_CH002}[role])


def _swap_people(data: dict, role: str, target: dict, below: list) -> dict:
    """Replace the example's people with the target and the people below the target, in one pass."""
    swaps = {EXAMPLE_PERSON[role][0]: target["persona_code"], EXAMPLE_PERSON[role][1]: target["persona_name"]}
    dsrs = [r for r in below if r["role"] == "DSR"]
    tses = [r for r in below if r["role"] == "TSE"]
    if role != "DSR" and dsrs:
        for number, (code, name) in enumerate(EXAMPLE_DSRS):
            row = dsrs[min(number, len(dsrs) - 1)]
            swaps.update({code: row["persona_code"], name: row["persona_name"]})
    if role in ("ASM", "RSM") and tses:
        swaps.update({"TS004": tses[0]["persona_code"], "Lakshmi Bhat": tses[0]["persona_name"]})
    pattern = re.compile("|".join(re.escape(old) for old in sorted(swaps, key=len, reverse=True)))
    return json.loads(pattern.sub(lambda match: swaps[match.group(0)], json.dumps(data)))


def _strip(viewer_code: str, persona_code, as_of, role: str) -> dict:
    """The stand-in strip of `role` for the target; the errors of CONTRACT 3.13."""
    if as_of not in (None, DEMO_DATE):
        raise BadInput("as_of must be the demo date until the KPI views take a date")
    in_scope = {r["persona_code"]: r for r in accounts.scope(viewer_code)}          # NotFound: unknown viewer
    code = persona_code or viewer_code
    if code not in in_scope:
        accounts.scope(code)                                                        # NotFound: unknown person
        raise NotAllowed("That person is outside your scope")
    target = in_scope[code]
    if target["role"] == "GT":
        raise BadInput("The Head of GT uses the cards of CONTRACT 3.12")
    if target["role"] != role:
        raise BadInput(f"{code} is a {target['role']}, not a {role}")
    if role == "CH" and code != EXAMPLE_PERSON["CH"][0]:
        raise BadInput("The stand-in has the strip of CH002 only")
    below = [r for r in accounts.scope(code) if not r["is_self"]]
    data = _swap_people(copy.deepcopy(example(role)), role, target, below)
    dsr_rows = {r["persona_code"]: r for r in below if r["role"] == "DSR"}
    for entry in (data["lowest"], data["highest"]):
        if entry and entry["persona_code"] in dsr_rows:
            entry["reports_to"] = dsr_rows[entry["persona_code"]]["reports_to"]
    return data


def dsr_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    return _strip(viewer_code, persona_code, as_of, "DSR")


def tse_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    return _strip(viewer_code, persona_code, as_of, "TSE")


def asm_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    return _strip(viewer_code, persona_code, as_of, "ASM")


def rsm_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    return _strip(viewer_code, persona_code, as_of, "RSM")


def ch_kpi_strip(viewer_code: str, persona_code=None, as_of=None) -> dict:
    return _strip(viewer_code, persona_code, as_of, "CH")


def role_kpis(viewer_code: str, persona_code=None, as_of=None) -> dict:
    """The strip for the target's role (DSR, TSE, ASM, RSM, CH); a GT target raises BadInput."""
    code = persona_code or viewer_code
    role = {r["persona_code"]: r["role"] for r in accounts.scope(viewer_code)}.get(code)
    if role is None:
        accounts.scope(code)
        raise NotAllowed("That person is outside your scope")
    if role == "GT":
        raise BadInput("The Head of GT uses the cards of CONTRACT 3.12")
    return _strip(viewer_code, persona_code, as_of, role)
