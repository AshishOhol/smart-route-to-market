# App guide: escalations
Written from: engine/escalation.py, engine/messages.py, pages/5_Messages.py, docs/policies/escalation-rules.md, pages/4_Team.py

## How escalations work
Escalations are automatic: nobody triggers them by hand, except the Escalate button on a task. They run from the jobs the Head of GT starts on the Admin page. Each escalation creates a log entry, a notification for both people and an email.

## How an escalation reaches you: where it shows up
When something is escalated to you, you get a notification in the bell. The Team page has an Escalations column with the open escalations about each person. The Dashboard shows Open escalations with me.

## When each rule fires
The rules for when an escalation is raised (task past due, nudge unread, escalated item open, DSR not checked in, DSR below the daily target or with invalid visits, plan not approved) are in the escalation rules file.

## How to reply to an escalation
Every escalation has two people: the person it was escalated to and the person it is about. Only those two can answer it. The bell only lets you Mark read. To answer, open the Messages page, pick the direct chat with the other person in the Chat box (your manager, your team and your peers are all listed), type your Message and press Send. Tick Send as email if you also want it emailed.
