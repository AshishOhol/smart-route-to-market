# App guide: beat plan, re-plan and plan approval (Plans page)
Written from: pages/2_Plans.py, engine/plans.py, docs/policies/replan-and-approval.md

## The plan
Each DSR has a beat plan of 25 outlets, Monday to Friday. At 19:00 the outlets missed today are re-planned into the next day.

## Approval
A changed plan is Pending until the TSE approves it. The DSR cannot check in until it is approved. If it is not approved by 07:30, it escalates to the ASM. Plan status shown: Pending, Approved, Auto (the standard plan, no approval needed) or Rejected.

## How to approve on the Plans page
The Plans page is open to GT, CH, RSM, ASM and TSE; only a TSE or ASM can act, others see it read-only. Under Waiting for you, each plan has Approve; or change it with Remove outlets and Add outlets and press Save changes and approve; or type a Reject note (required) and press Reject. Today's DSR plans lets you pick a DSR under Show outlets of.

## How the 19:00 re-plan works
At 19:00 the app adds the outlets missed today to tomorrow's beat. Each missed outlet is scored: class weight (A 3, B 2, C 1), plus days since the last valid visit divided by 7, plus days since the last bill divided by 7, plus times missed this month. Carry-overs come first, the plan is capped at 30 outlets, and a carry-over from another beat is added only within 2 km of tomorrow's beat centre. You cannot ask for a re-plan: it runs by itself when the Head of GT starts the job on the Admin page.
