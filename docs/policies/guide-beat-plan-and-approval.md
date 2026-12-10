# App guide: beat plan, re-plan and plan approval (Plans page)
Written from: pages/2_Plans.py, engine/plans.py, docs/policies/replan-and-approval.md

## The plan
Each DSR has a beat plan of 25 outlets, Monday to Friday.

## Approval
A changed plan is Pending until the TSE approves it. The DSR cannot check in until it is approved. If it is not approved by 07:30, it escalates to the ASM. Plan status shown: Pending, Approved, Auto (standard plan, no approval) or Rejected.

## How to approve on the Plans page
Everyone above DSR sees the Plans page; only a TSE or ASM can act. Under Waiting for you, each plan has Approve; or change it with Remove outlets and Add outlets and press Save changes and approve; or type a Reject note (required) and press Reject. Today's DSR plans lets you pick a DSR under Show outlets of.

## Who can change a plan
A DSR cannot change a beat or a plan. You cannot ask for a re-plan: it runs by itself at 19:00. Only the TSE, or the ASM the plan was escalated to, can change a plan, and only while it is Pending, never after approval.

## How the 19:00 re-plan works
At 19:00 the outlets missed today are added to tomorrow's beat. Each is scored by class weight (A 3, B 2, C 1), days since the last valid visit / 7, days since the last bill / 7 and times missed this month. Carry-overs come first, the plan is capped at 30 outlets, and a carry-over from another beat is added only within 2 km of tomorrow's beat centre. The Head of GT starts the job on the Admin page.
