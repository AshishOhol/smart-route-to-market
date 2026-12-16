# Signatures: multi-assignee actions and named groups (additive)

For Lane B (Ashish): mirror these shapes in `core/mock.py`. Sample JSON is in `docs/samples/` (produced by running the real
functions on the CSV-built test DB, never `data/srtm.duckdb`): `groups_GT001.json`, `groups_CH002.json`,
`assign_multi.json`, `action_assignees.json`. Nothing existing changes: `assign_action`, `assignable_people`,
`mark_action_done`, `chat_groups`, `chat_threads`, `top_actions` keep their signatures and behaviour.
CONTRACT text is drafted in `docs/CONTRACT_3_12_multi_assign_DRAFT.md` (CONTRACT.md is not edited).

## How the pieces link (no table or column change)
One action has one `ACTION_ITEM` row. Each assignee gets one `TASKS` row. The link is the `ACTION_EVENT` rows of type
`Assigned` (`ref_type='Action'`, `ref_id`=action id, `related_ref`=task id). `ACTION_ITEM.task_id` / `assigned_to` hold the
FIRST assignee only (so `with_saved`, `mark_action_done` and the Top 5 row behave as before).

## engine/messages.py

`groups(viewer_code) -> list[dict]` (for assignments). Role groups strictly below the viewer, same set as `assignable_people`;
no team groups. Viewer must be GT or CH (NotFound unknown, NotAllowed otherwise). GT: "All X" plus one group per cluster;
CH: only the cluster form. A group with no member below the viewer is not listed.
Item: `{"group_id","name","role","scope","size","members":[{"persona_code","persona_name","role"}]}`.
- `group_id`: `GRP:ROLE:<ROLE>` (company-wide, the id that already exists for chat) or `GRP:ROLE:<ROLE>:<CH code>` (cluster).
- `name`: "All ASMs", "Cluster Heads", "TSEs · Cluster CH002".  `scope`: "Whole company" or "Cluster CH002".
- The viewer is never in `members`.

`group_by_id(viewer_code, group_id) -> dict` one item of `groups()`. NotFound: unknown or malformed id (team groups
`GRP:TSE:..` / `GRP:ASM:..` are not assignment groups). NotAllowed: a real group outside the viewer's scope (or empty for them).

`message_groups(viewer_code) -> list[dict]` every group the viewer is in today (`chat_groups`, incl. `GRP:TSE:<code>` and
`GRP:ASM:<code>`; role groups carry the new human names "All RSMs" ... "Cluster Heads"), the legacy `TEAM:` threads
(`kind: "team"`), plus for GT and CH the cluster groups of `groups()` (`kind: "role_cluster"`; members include the
leaders above, so the viewer can post). Item: `{"thread_id","name","kind","members":[{persona_code,persona_name,role}]}`.
GT is not a member of the company-wide `GRP:ROLE:<ROLE>` threads, so "All X" is not offered for messaging (it is in `groups()`).

`message_people(viewer_code) -> list[dict]` the one-to-one half: existing `DM:` threads plus a direct chat for every
`accounts.chat_contacts` person. Item: `{"thread_id","title","kind":"dm","persona_code","persona_name","role","last_message","last_at","unread_mentions"}`.
Threads with messages come first (newest first).

`send_message` / `list_messages` / `thread_members` accept the new cluster ids (members = that role in the cluster, the CH, GT001).

## engine/actions.py

`assign_action_multi(viewer_code, action_id, assignees=None, group_id=None, due_at=None, note=None) -> dict`
Up to 3 individuals (setting `ACTION_MAX_ASSIGNEES`, code fallback 3) OR one group, never both; one task per person; each
gets the task notification and checklist item of `tasks.create_task`; one transaction. Same write scope as `assign_action`
(owner or above). Returns
`{"action_id","status":"Assigned","group_id": str|None,"tasks":[{"task_id","assigned_to","assigned_to_name","due_at"}]}`.
Errors: `NotFound` (action, person or group), `NotAllowed` (not owner or above; person not below you; group out of scope),
`BadInput` (both or neither of assignees / group_id, more than 3, duplicate, empty group, bad due_at, not text),
`InvalidState` (action not Open: Assigned, Done or Dismissed).

`action_assignees(viewer_code, action_id) -> dict`  read live from `ACTION_EVENT` + `TASKS`
(`display_status`, `accepted_task_ids`, `latest_comments`); never from the candidate cache.
`{"action_id","total","done","summary":"2 of 3 done","counts":{"Open","Accepted","Snoozed","Escalated","Done"},
"assignees":[{"task_id","persona_code","persona_name","status","accepted","due_at","last_comment":{text,author,author_name,at}|None}]}`.
An action never saved or never assigned: `total 0`, `assignees []`, summary "not assigned". Errors: `NotFound`, `NotAllowed`
(same visibility rule as `action_comments`).

Assignee side: nothing new. The assignee uses `accept_task`, `comment_task`, `tasks.update_task` (done / snooze) and
`tasks.escalate_task`; the Top 5 sees the result through `action_assignees`.
