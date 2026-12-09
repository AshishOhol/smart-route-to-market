# App guide: beat plan, re-plan and plan approval (Plans page)
Written from: pages/2_Plans.py, engine/plans.py, docs/policies/replan-and-approval.md

## The plan
Each DSR has a beat plan of 25 outlets, Monday to Friday. At 19:00 the outlets missed today are added to the next day's plan: carry-overs come first, the plan is capped at 30 outlets, and an outlet from another beat is added only within 2 km.

## Approval
A changed plan is Pending until the TSE approves it. The DSR cannot check in until it is approved. If it is not approved by 07:30, it escalates to the ASM. Plan status shown: Pending, Approved, Auto (the standard plan, no approval needed) or Rejected.

## How to approve on the Plans page
The Plans page is open to GT, CH, RSM, ASM and TSE; only a TSE or ASM can act, others see it read-only. Under Waiting for you, each plan has Approve; or change it with Remove outlets and Add outlets and press Save changes and approve; or type a Reject note (required) and press Reject. Today's DSR plans lets you pick a DSR under Show outlets of.
