# App guide: escalations
Written from: engine/escalation.py, docs/policies/escalation-rules.md, pages/4_Team.py

## How escalations work
Escalations are automatic: nobody triggers them by hand, except the Escalate button on a task. They run from the jobs the Head of GT starts on the Admin page. Each escalation creates a log entry, a notification for both people and an email.

## Where an escalation shows up for you
When something is escalated to you, you get a notification in the bell. The Team page has an Escalations column with the open escalations about each person. The Dashboard shows Open escalations with me.

## When each rule fires
The rules for when an escalation is raised (task past due, nudge unread, escalated item open, DSR not checked in, DSR below the daily target or with invalid visits, plan not approved) are in the escalation rules file.
