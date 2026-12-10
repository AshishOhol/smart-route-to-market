# Glossary of terms

## Genuine visit
A visit is genuine only when all four conditions are true: the check-in is within 100 m of the outlet, the visit lasts at least 3 minutes, mock GPS was not used, and an outcome is recorded. The values are stored in CONFIG_THRESHOLD. See geofence.md.

## Invalid visit
An invalid visit is a visit that is not genuine because it failed at least one of the genuine-visit conditions. Visit quality reports split invalid visits into three causes: outside the geo-fence (more than 100 m from the outlet, see geofence.md), too short (under 3 minutes) and mock GPS. A visit with no outcome recorded is also not genuine. Two or more invalid visits by a DSR in one day is an escalation trigger (rule R5).

## Late start
A late start is a present working day on which a DSR or TSE started the day after the cut-off time of 10:30. The cut-off is stored in CONFIG_THRESHOLD as LATE_START_AFTER. Leave and absent days are never late starts.

## Mock GPS
Mock GPS means the location of the check-in was faked. The check-in records a mock-GPS flag. A visit with mock GPS is flagged at once and is not genuine.

## Visit completion
Visit completion for a DSR on one day is genuine visits divided by that day's planned outlets. Carry-over outlets count as planned. Leave and absent days have no completion figure.

## Target day
A target day is a working day on which a DSR's visit completion is at least 66% of the planned outlets, for example 17 of 25 or 20 of 30. A day below 66% counts as target missed. The 66% value is stored in CONFIG_THRESHOLD.

## Days at target
Days at target is the number of a DSR's working days that were target days, shown against the number of working days (for example 2 of 5, which is 40%). For a team it adds up the DSRs' days.

## Market day
A market day is a day on which a TSE's own genuine visits are at least 10. A TSE is expected to have market days on at least 66% of working days. Only the TSE's own visits count, not the visits of the DSRs. This rule is separate from the DSR target.

## Absent and leave
Absent and leave are two day statuses in attendance, next to present. Both are non-working days for that person. They are left out of the visit completion percentage and of the days at target.

## Carry-over
A carry-over is an outlet that was planned but missed today and is added to the next day's plan at 19:00. Carry-overs come first in the plan. The plan is capped at 30 outlets. A carry-over from another beat is added only if it is within 2 km of tomorrow's beat centre. See replan-and-approval.md.

## Plan status: Pending
A Pending plan is a changed next-day plan that waits for the TSE to approve it. The DSR cannot check in while the plan is Pending. If it is not approved by 07:30 it escalates to the ASM (rule R6).

## Plan status: Approved
An Approved plan is a plan the approver accepted.

## Plan status: Rejected
Rejected is a plan status. The TSE can approve, edit or reject a Pending plan.

## Plan status: Auto
Auto is the status the re-plan gives to a next-day plan that has no carry-over from another beat. The plan code sets it and no approval is asked for.

## Escalation
An escalation is raised automatically by a rule, with no manual trigger. The rules are R1 to R6 in escalation-rules.md. Every escalation writes an escalation log row, notifications for both people and an email record. The escalation rules are proposed and await manager confirmation.

## Nudge
A nudge is a short message a manager sends to someone below them, and the system can also send nudges. The person who receives it can acknowledge it or reply in the chat. A nudge that is not acknowledged in 24 hours escalates one level up (rule R2).
