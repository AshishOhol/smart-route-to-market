# Escalation rules

The rules below are proposed and await manager confirmation. They are stored in ESCALATION_RULE and can be configured.

## The six rules
- R1: A task not done by its due time escalates to the assignee's manager (email).
- R2: A nudge not acknowledged in 24 hours escalates one level up (email).
- R3: An escalated item still open after 48 hours goes to the next level up. It stops at GT001 (email).
- R4: A DSR not checked in by 11:00 is reported to the TSE (notification only).
- R5: A DSR below 66% of the day's plan, or with 2 or more invalid visits in a day, is reported to the TSE, then to the ASM after 24 hours (email).
- R6: A next-day plan not approved by 07:30 escalates to the ASM (email).

## What every escalation writes
Every escalation writes an ESCALATION_LOG row, notifications for both people, and an EMAIL_LOG row. Jobs must be idempotent.

## Direction
Assigning and nudging go downward only. Chat is allowed with the manager, the team and peers.
