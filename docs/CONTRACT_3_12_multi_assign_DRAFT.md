# DRAFT for CONTRACT.md section 3.12: several assignees and named groups (CONTRACT.md is NOT edited)

Shapes and samples: `docs/SIGNATURES_multi_assign.md`, `docs/samples/{groups_GT001,groups_CH002,assign_multi,action_assignees}.json`.

## Lines of 3.12 that change when this is merged (by current line number)
- 658 heading: add "several assignees and named groups".
- After 810 (`mark_action_done` example): insert the five entries below.
- 816 Write scope: add `assign_action_multi` (owner or above); `action_assignees` needs the visibility of `action_comments`.
- 818 Two viewers: the rule also covers `assign_action_multi` (first to assign wins, the second gets `InvalidState`).
- 819 One transaction: add "all tasks of one `assign_action_multi` call are written together or not at all".
- 883 working assumptions: add the three below. Lines 791-795 (`assign_action`), 814, 817 and `mark_action_done` do not change.

## New entries (text to insert)
**`assign_action_multi(viewer_code, action_id, assignees=None, group_id=None, due_at=None, note=None) -> dict`** – assigns the
action to up to 3 individuals or to one group (never both, never neither); one `engine.tasks.create_task` per person, each with
its notification and checklist item. Same write scope and due-time default as `assign_action`. `ACTION_ITEM` becomes Assigned
with the FIRST assignee in `task_id` / `assigned_to`; every task has its own `ACTION_EVENT` Assigned row (`ref_id` = action,
`related_ref` = task_id). Returns `{"action_id","status":"Assigned","group_id","tasks":[{"task_id","assigned_to","assigned_to_name","due_at"}]}`.
Errors: `NotFound` (action, person, group), `NotAllowed` (not owner or above; person not strictly below the viewer, which
also refuses self-assignment; group outside scope), `BadInput` (both or neither, more than 3, duplicate, bad due_at),
`InvalidState` (action not Open).

**`action_assignees(viewer_code, action_id) -> dict`** – `{"action_id","total","done","summary","counts","assignees":[...]}`, one row per
task of the action: `task_id, persona_code, persona_name, status` (`display_status`: Open, Accepted, Snoozed, Escalated, Done),
`accepted, due_at, last_comment`. Read live from `ACTION_EVENT` and `TASKS` on every call, never from the candidate cache.
Errors: `NotFound`, `NotAllowed` (as `action_comments`).

**`groups(viewer_code) -> list[dict]`** (`engine/messages.py`) – named role groups strictly below the viewer (the `assignable_people` set), GT or CH only.
`{"group_id","name","role","scope","size","members"}`; ids `GRP:ROLE:<ROLE>` and `GRP:ROLE:<ROLE>:<CH code>`; GT sees "All X" and one group per
cluster, a CH only the cluster form ("TSEs · Cluster CH002"). `group_by_id(viewer_code, group_id)` returns one (NotFound / NotAllowed).

**`message_groups(viewer_code)`** – every group the viewer is in today (`chat_groups` incl. team groups, role groups with the human names
"All RSMs" ... "Cluster Heads", legacy `TEAM:` threads) plus the cluster groups for GT and CH (`kind` "role_cluster").
**`message_people(viewer_code)`** – the one-to-one chats (DM threads plus a chat for each contact).
Threads on `GRP:ROLE:<ROLE>:<CH code>` accept `send_message`, `list_messages`, `thread_members` (members: the role in that cluster, the CH, GT001).

## Working assumptions to add (not confirmed)
1. At most 3 individuals per action (`ACTION_MAX_ASSIGNEES`, read with a code fallback of 3, no settings row added).
2. The action-to-task link is the Assigned events; no table or column is added. `mark_action_done` still closes only the first task.
3. Group name format "<Role plural> · Cluster <CH code>" and "All <Role plural>"; "Cluster Heads" for the CH role.
