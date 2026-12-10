# App guide: escalations
Written from: engine/escalation.py, engine/messages.py, pages/5_Messages.py, docs/policies/escalation-rules.md, pages/4_Team.py

## How escalations work
Escalations are automatic: nobody triggers them by hand, except the Escalate button on a task. They run from the jobs the Head of GT starts on the Admin page. Each escalation creates a log entry, a notification for both people and an email.

## How an escalation reaches you: where it shows up
When something is escalated to you, you get a notification in the bell. The Team page has an Escalations column with the open escalations about each person. The Dashboard shows Open escalations with me.

## When each rule fires
The rules (task past due, nudge unread, escalated item open, DSR not checked in, DSR below target or with invalid visits, plan not approved) are in the escalation rules file.

## How to reply to an escalation
Every escalation has two people: the person it was escalated to and the person it is about. Only those two can answer it. The bell only lets you Mark read. To answer, open the Messages page, pick the direct chat with the other person in the Chat box, type your Message and press Send. Tick Send as email if you also want it emailed.

## When an escalation is resolved
An escalation is marked Resolved by itself when its cause is fixed: the task is Done, the plan is no longer Pending, the nudge is acknowledged, or, for a DSR day issue, its holder has read the notification. This is checked every time a job runs. A resolved escalation leaves the open counts and goes no higher.
