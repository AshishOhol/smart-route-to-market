"""Nudges, chat threads, @mentions and Send as email (CONTRACT 3.6). No Streamlit imports."""
import re
from datetime import timedelta

from core import db
from engine import accounts, clock, emailer, notifications
from engine._util import fetch, fetch_one, insert_once, next_id, parse_ts
from engine.errors import BadInput, NotAllowed, NotFound

MENTION = re.compile(r"(?<![\w.@])@([A-Za-z][A-Za-z0-9]*)")


def _name(code: str) -> str:
    r = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [code])
    return r["persona_name"] if r else ("System" if code == "SYSTEM" else code)


def _dm(a: str, b: str) -> str:
    """Thread id of a 1:1 chat: the two codes sorted."""
    x, y = sorted([a, b])
    return f"DM:{x}|{y}"


def dm_thread(a: str, b: str) -> str:
    """Thread id of the 1:1 chat of two people (CONTRACT 1.5), e.g. DM:DS008|TS004."""
    return _dm(a, b)


ROLE_GROUPS = [("CH", "Cluster Heads"), ("RSM", "RSMs"), ("ASM", "ASMs"), ("TSE", "TSEs"), ("DSR", "DSRs")]
CODE_TOKEN = re.compile(r"^[A-Za-z]{2,3}\d{3}$")


def _people() -> list:
    """All HIERARCHY_MASTER people (23 rows), by persona_code."""
    return fetch("SELECT persona_code, persona_name, role, reports_to FROM CORE.HIERARCHY_MASTER ORDER BY persona_code")


def _all_groups() -> list:
    """Computed groups: role groups, one TSE team per TSE, one ASM area per ASM. GT001 is only in Cluster Heads."""
    people = _people()
    by_role = lambda role: [p for p in people if p["role"] == role]
    reports = lambda boss: [p["persona_code"] for p in people if p["reports_to"] == boss]
    groups = [{"thread_id": f"GRP:ROLE:{role}", "name": label, "kind": "role",
               "members": [p["persona_code"] for p in by_role("GT") + by_role(role)] if role == "CH"
               else [p["persona_code"] for p in by_role(role)]} for role, label in ROLE_GROUPS]
    for t in by_role("TSE"):
        groups.append({"thread_id": f"GRP:TSE:{t['persona_code']}", "kind": "tse_team",
                       "name": f"TSE team - {t['persona_code']} ({t['persona_name']})",
                       "members": [t["persona_code"]] + reports(t["persona_code"])})
    for a in by_role("ASM"):
        tses = reports(a["persona_code"])
        groups.append({"thread_id": f"GRP:ASM:{a['persona_code']}", "kind": "asm_area",
                       "name": f"ASM area - {a['persona_code']} ({a['persona_name']})",
                       "members": [a["persona_code"]] + tses + [d for t in tses for d in reports(t)]})
    return groups


def chat_groups(viewer_code) -> list:
    """Groups the viewer belongs to: [{thread_id, name, kind, members:[{persona_code, persona_name, role}]}]."""
    people = {p["persona_code"]: p for p in _people()}
    if viewer_code not in people:
        raise NotFound(f"Unknown person {viewer_code}")
    return [{"thread_id": g["thread_id"], "name": g["name"], "kind": g["kind"],
             "members": [{k: people[c][k] for k in ("persona_code", "persona_name", "role")} for c in g["members"]]}
            for g in _all_groups() if viewer_code in g["members"]]


def _resolve(thread_id: str) -> dict:
    """{id, ids, members, kind}: `id` is where new messages go, `ids` every id whose messages belong to the thread
    (the old TEAM:<TSE|ASM> ids are aliases of the GRP: groups). DM, GRP and legacy TEAM threads are understood."""
    if thread_id.startswith("DM:") and "|" in thread_id:
        return {"id": thread_id, "ids": [thread_id], "members": thread_id[3:].split("|"), "kind": "dm"}
    if thread_id.startswith("TEAM:"):
        boss = next((p for p in _people() if p["persona_code"] == thread_id[5:]), None)
        if boss and boss["role"] in ("TSE", "ASM"):                    # alias of the TSE team / ASM area group
            return _resolve(f"GRP:{boss['role']}:{boss['persona_code']}")
        rows = fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE reports_to = ?", [thread_id[5:]])
        if not rows:
            raise NotFound(f"No team for {thread_id[5:]}")
        return {"id": thread_id, "ids": [thread_id], "kind": "team",
                "members": [thread_id[5:]] + [r["persona_code"] for r in rows]}
    if thread_id.startswith("GRP:ROLE:") and thread_id.count(":") == 3:           # cluster group of a leader (new id form)
        return _resolve_cluster_group(thread_id)
    if thread_id.startswith("GRP:"):
        group = next((g for g in _all_groups() if g["thread_id"] == thread_id), None)
        if group is None:
            raise NotFound(f"Unknown group {thread_id}")
        alias = [f"TEAM:{thread_id.split(':')[2]}"] if group["kind"] in ("tse_team", "asm_area") else []
        return {"id": thread_id, "ids": [thread_id] + alias, "members": group["members"], "kind": group["kind"],
                "name": group["name"]}
    raise BadInput(f"Bad thread id {thread_id}")


def _members(thread_id: str) -> list:
    """Persona codes in a thread (DM: the two; GRP: / TEAM: see _resolve)."""
    return _resolve(thread_id)["members"]


def _assert_member(thread_id: str, viewer: str) -> dict:
    thread = _resolve(thread_id)
    if viewer not in thread["members"]:
        raise NotAllowed("You are not in this conversation")
    return thread


def _in(ids: list) -> str:
    """'(?, ?)' placeholders for an IN list."""
    return "(" + ",".join("?" * len(ids)) + ")"


# ---------------------------------------------------------------- nudges
def send_nudge(sender_code, recipient_code, body) -> dict:
    """Nudge someone strictly below (SYSTEM may nudge anyone): MESSAGES row + a Nudge notification."""
    if not body or not str(body).strip():
        raise BadInput("A nudge needs text")
    if sender_code != "SYSTEM" and not fetch_one(
            "SELECT 1 AS ok FROM APP.V_SCOPE WHERE viewer_code = ? AND persona_code = ? AND persona_code <> viewer_code",
            [sender_code, recipient_code]):
        raise NotAllowed("You can only nudge people below you")
    mid, thread = next_id("MS", "APP.MESSAGES", "message_id"), _dm(sender_code, recipient_code)
    insert_once("APP.MESSAGES", {"message_id": mid, "thread_id": thread, "msg_type": "Nudge", "sender": sender_code,
                                 "recipient": recipient_code, "body": body.strip(), "mentions": None,
                                 "created_at": clock.now(), "acknowledged_at": None, "sent_as_email": False,
                                 "email_id": None}, ["message_id"])
    notifications.add(recipient_code, "Nudge", f"Nudge from {_name(sender_code)}", body.strip(), "Message", mid)
    return {"message_id": mid, "thread_id": thread, "msg_type": "Nudge", "sender": sender_code,
            "recipient": recipient_code, "acknowledged_at": None, "text": body.strip(), "recipient_code": recipient_code}


def acknowledge_nudge(message_id, persona_code) -> dict:
    """Recipient acknowledges a nudge (also marks its notification read)."""
    m = fetch_one("SELECT * FROM APP.MESSAGES WHERE message_id = ? AND msg_type = 'Nudge'", [message_id])
    if m is None:
        raise NotFound(f"Unknown nudge {message_id}")
    if m["recipient"] != persona_code:
        raise NotAllowed("Only the recipient can acknowledge a nudge")
    stamp = clock.now()
    db.execute("UPDATE APP.MESSAGES SET acknowledged_at = ? WHERE message_id = ? AND acknowledged_at IS NULL",
               [stamp, message_id])
    db.execute("UPDATE APP.NOTIFICATIONS SET is_read = TRUE, read_at = ? WHERE persona_code = ? "
               "AND ref_type = 'Message' AND ref_id = ? AND is_read = FALSE", [stamp, persona_code, message_id])
    row = fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [message_id])
    return {"message_id": message_id, "acknowledged_at": row["acknowledged_at"]}


# ---------------------------------------------------------------- threads
def chat_threads(viewer_code) -> list:
    """The viewer's groups, legacy team threads and DMs, newest first (empty threads last)."""
    me = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    ids = [g["thread_id"] for g in chat_groups(viewer_code)]
    legacy = []                    # TEAM:<manager> threads that are not a TSE team / ASM area group (RSM, CH, GT)
    if fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE reports_to = ?", [viewer_code]):
        legacy.append(viewer_code)
    if me["reports_to"]:
        legacy.append(me["reports_to"])
    ids += [f"TEAM:{b}" for b in legacy if _resolve(f"TEAM:{b}")["kind"] == "team"]
    for r in fetch("SELECT DISTINCT thread_id FROM APP.MESSAGES WHERE thread_id LIKE 'DM:%' AND "
                   "(sender = ? OR recipient = ?)", [viewer_code, viewer_code]):
        ids.append(r["thread_id"])
    out = [_thread_summary(t, viewer_code) for t in dict.fromkeys(ids)]
    return sorted(out, key=lambda t: t["last_at"] or "", reverse=True)


def _thread_summary(thread_id: str, viewer: str) -> dict:
    thread = _resolve(thread_id)
    members, ids = thread["members"], thread["ids"]
    last = fetch_one(f"SELECT body, created_at FROM APP.MESSAGES WHERE thread_id IN {_in(ids)} "
                     "ORDER BY created_at DESC, message_id DESC LIMIT 1", ids)
    unread = fetch_one("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS n JOIN APP.MESSAGES m ON m.message_id = n.ref_id "
                       "WHERE n.persona_code = ? AND n.notif_type = 'Mention' AND n.ref_type = 'Message' "
                       f"AND n.is_read = FALSE AND m.thread_id IN {_in(ids)}", [viewer] + ids)["n"]
    if thread["kind"] == "dm":
        title = f"Chat with {_name(next(m for m in members if m != viewer))}"
    elif thread["kind"] == "team":
        title = f"Team of {_name(thread_id[5:])}"
    else:
        title = thread["name"]
    return {"thread_id": thread["id"], "title": title, "kind": thread["kind"], "members": members,
            "member_names": {m: _name(m) for m in members},
            "last_message": last["body"] if last else None, "last_at": last["created_at"] if last else None,
            "unread_mentions": unread}


def thread_members(thread_id, viewer_code) -> list:
    """Members of a thread as [{persona_code, persona_name, role}] (for the @ picker). Not a member -> NotAllowed."""
    codes = _assert_member(thread_id, viewer_code)["members"]
    rows = {r["persona_code"]: r for r in fetch(
        "SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code IN ("
        + ",".join("?" * len(codes)) + ")", codes)}
    return [rows[c] for c in codes if c in rows]


def mention_candidates(thread_id, prefix, viewer_code=None) -> list:
    """Thread members whose code, name or any word of the name starts with `prefix` (case-ignored; empty = all).
    Pass viewer_code to require that the viewer is a member (else NotAllowed)."""
    thread = _assert_member(thread_id, viewer_code) if viewer_code else _resolve(thread_id)
    people = {p["persona_code"]: p for p in _people()}
    pre = (prefix or "").strip().lstrip("@").lower()
    out = []
    for code in thread["members"]:
        p = people[code]
        words = [code.lower(), p["persona_name"].lower()] + p["persona_name"].lower().split()
        if any(w.startswith(pre) for w in words):
            out.append({"persona_code": code, "persona_name": p["persona_name"], "role": p["role"]})
    return out


def _typed(rows: list) -> list:
    """Add `type` (Nudge | Reply | Chat) and `reply_to`: a Reply is a chat by the nudged person after a nudge to
    them (until the next nudge to them). Rows must be oldest first."""
    open_nudge = {}                                     # recipient -> message_id of the latest nudge to them
    for r in rows:
        r["type"], r["reply_to"] = r["msg_type"], None
        if r["msg_type"] == "Nudge":
            open_nudge[r["recipient"]] = r["message_id"]
        elif r["sender"] in open_nudge:
            r["type"], r["reply_to"] = "Reply", open_nudge[r["sender"]]
    return rows


def _ts(text):
    """'YYYY-MM-DD[ HH:MM:SS]' -> datetime (date-only values are midnight)."""
    return parse_ts(text + " 00:00:00" if len(text) == 10 else text)


def list_messages(thread_id, viewer_code, limit=None, since_hours=None) -> list:
    """Full history of a thread, oldest first, with sender_name, `type` and `reply_to`. Nothing is ever deleted.
    `since_hours` keeps messages from the last N demo hours; `limit` keeps the newest N. Not a member -> NotAllowed."""
    ids = _assert_member(thread_id, viewer_code)["ids"]
    if limit is not None and int(limit) < 1:
        raise BadInput("limit must be 1 or more")
    if since_hours is not None and float(since_hours) < 0:
        raise BadInput("since_hours must be 0 or more")
    rows = _typed(fetch(f"SELECT * FROM APP.MESSAGES WHERE thread_id IN {_in(ids)} "
                        "ORDER BY created_at, message_id", ids))
    if since_hours is not None:
        cutoff = clock.now_dt() - timedelta(hours=float(since_hours))
        rows = [r for r in rows if _ts(r["created_at"]) >= cutoff]
    if limit is not None:
        rows = rows[-int(limit):]
    for r in rows:
        r["sender_name"] = _name(r["sender"])
    return rows


# ---------------------------------------------------------------- send
def _mentions(body: str, members: list, explicit=None) -> list:
    """Persona codes tagged in `body` (@DS005, or @FirstName when it matches exactly one member) plus `explicit`.
    An unknown or non-member code -> BadInput; an unmatched or ambiguous @FirstName is just text."""
    first = {}
    for p in _people():
        if p["persona_code"] in members:
            first.setdefault(p["persona_name"].split()[0].lower(), []).append(p["persona_code"])
    found = [str(c).strip().upper() for c in (explicit or [])]
    for token in MENTION.findall(body):
        if CODE_TOKEN.match(token):
            found.append(token.upper())
        elif token.isalpha() and len(first.get(token.lower(), [])) == 1:
            found.append(first[token.lower()][0])
    codes = list(dict.fromkeys(found))
    for code in codes:
        if code not in members:
            raise BadInput(f"@{code} is not in this conversation")
    return codes


def send_message(sender_code, thread_id, body, send_as_email=False, mentions=None) -> dict:
    """Post to a thread (members only). Mentions (parsed from the body, plus the optional `mentions` list) each get
    a Mention notification; a reply by a nudged person acknowledges the nudge; send_as_email logs an email per other
    member. Returns the mentioned persona codes in `mentions`."""
    if not body or not str(body).strip():
        raise BadInput("A message needs text")
    thread = _assert_member(thread_id, sender_code)
    members, is_dm = thread["members"], thread["kind"] == "dm"
    other = next(m for m in members if m != sender_code) if is_dm else None
    if is_dm and other not in {c["persona_code"] for c in accounts.chat_contacts(sender_code)}:
        raise NotAllowed("You cannot chat with this person")
    body = body.strip()
    tagged = _mentions(body, members, mentions)
    mid = next_id("MS", "APP.MESSAGES", "message_id")
    insert_once("APP.MESSAGES", {"message_id": mid, "thread_id": thread["id"], "msg_type": "Chat",
                                 "sender": sender_code, "recipient": other,
                                 "body": body, "mentions": ",".join(tagged) or None, "created_at": clock.now(),
                                 "acknowledged_at": None, "sent_as_email": False, "email_id": None}, ["message_id"])
    for code in tagged:
        if code != sender_code:
            notifications.add(code, "Mention", f"{_name(sender_code)} mentioned you", body, "Message", mid)
    acked = _ack_by_reply(thread, sender_code) if is_dm else []
    result = {"message_id": mid, "thread_id": thread["id"], "mentions": tagged, "sent_as_email": False,
              "acknowledged_nudges": acked, "text": body, "recipient_code": other}
    if send_as_email:
        result.update(_email_members(sender_code, members, mid, body))
    return result


# ---------------------------------------------------------------- replies, notification -> thread, email (A11)
def escalation_pair(escalation_id: str) -> dict:
    """The two people of an escalation thread: the holder (to_persona) and the subject (subject_persona, or from_persona
    when the subject is not a person or is the holder). {holder, subject, thread_id, rule_code, status, reason}."""
    esc = fetch_one("SELECT * FROM APP.ESCALATION_LOG WHERE escalation_id = ?", [escalation_id])
    if esc is None:
        raise NotFound(f"Unknown escalation {escalation_id}")
    people = {p["persona_code"] for p in _people()}
    holder, subject = esc["to_persona"], esc["subject_persona"]
    if subject not in people or subject == holder:
        subject = esc["from_persona"]
    if subject not in people or subject == holder:
        raise BadInput(f"Escalation {escalation_id} has no second person to talk to")
    return {"holder": holder, "subject": subject, "thread_id": _dm(holder, subject), "rule_code": esc["rule_code"],
            "status": esc["status"], "reason": esc["reason"]}


def _reply(sender_code: str, thread_id: str, body: str, send_as_email: bool) -> dict:
    """Post a reply into an existing 1:1 thread and return text, recipient_code and thread_id with the message id."""
    result = send_message(sender_code, thread_id, body, send_as_email)
    other = next(m for m in _resolve(thread_id)["members"] if m != sender_code)
    return {**result, "text": body.strip(), "recipient_code": other}


def reply_to_nudge(sender_code, nudge_id, body, send_as_email=False) -> dict:
    """Reply (or follow up) in the thread of a nudge; either of its two people may write. Never sent by itself."""
    n = fetch_one("SELECT * FROM APP.MESSAGES WHERE message_id = ? AND msg_type = 'Nudge'", [nudge_id])
    if n is None:
        raise NotFound(f"Unknown nudge {nudge_id}")
    if sender_code not in (n["sender"], n["recipient"]):
        raise NotAllowed("Only the two people of a nudge can reply to it")
    return _reply(sender_code, n["thread_id"], body, send_as_email)


def reply_to_escalation(sender_code, escalation_id, body, send_as_email=False) -> dict:
    """Reply in the thread of an escalation (holder and subject); either of the two may write."""
    pair = escalation_pair(escalation_id)
    if sender_code not in (pair["holder"], pair["subject"]):
        raise NotAllowed("Only the holder and the subject of an escalation can reply to it")
    return _reply(sender_code, pair["thread_id"], body, send_as_email)


def thread_of_notification(persona_code, notification_id) -> dict:
    """The chat thread a notification points at: {thread_id, ref_type, ref_id}; thread_id is None when there is none.

    A Message notification (nudge, mention) -> the thread of that message; an Escalation notification -> the thread of
    its holder and subject. ref_type and ref_id of the notification are not changed.
    """
    n = fetch_one("SELECT * FROM APP.NOTIFICATIONS WHERE notification_id = ?", [notification_id])
    if n is None:
        raise NotFound(f"Unknown notification {notification_id}")
    if n["persona_code"] != persona_code:
        raise NotAllowed("That notification is not yours")
    thread_id = None
    if n["ref_type"] == "Message":
        m = fetch_one("SELECT thread_id FROM APP.MESSAGES WHERE message_id = ?", [n["ref_id"]])
        if m is not None:
            thread = _resolve(m["thread_id"])
            thread_id = thread["id"] if persona_code in thread["members"] else None
    elif n["ref_type"] == "Escalation":
        try:
            pair = escalation_pair(n["ref_id"])
        except (NotFound, BadInput):
            pair = None
        thread_id = pair["thread_id"] if pair and persona_code in (pair["holder"], pair["subject"]) else None
    return {"thread_id": thread_id, "ref_type": n["ref_type"], "ref_id": n["ref_id"]}


def email_message(sender_code, message_id) -> dict:
    """Email one direct message the sender wrote (nudge, chat or reply) to its recipient: {email_id, status, error}.

    Goes through emailer.send_email with trigger type "Message" and the message id, so a repeat returns the same email.
    Only the sender of the message may do this, only in a 1:1 thread, only to someone they may chat with.
    """
    m = fetch_one("SELECT * FROM APP.MESSAGES WHERE message_id = ?", [message_id])
    if m is None:
        raise NotFound(f"Unknown message {message_id}")
    if m["sender"] != sender_code:
        raise NotAllowed("You can only email a message you sent")
    if sender_code == "SYSTEM":
        raise BadInput("The system has no mailbox")
    thread = _resolve(m["thread_id"])
    if thread["kind"] != "dm":
        raise BadInput("Only a direct message can be emailed from here")
    other = next(c for c in thread["members"] if c != sender_code)
    if other == "SYSTEM":
        raise BadInput("The system has no mailbox")
    if other not in {c["persona_code"] for c in accounts.chat_contacts(sender_code)}:
        raise NotAllowed("You cannot email this person")
    subject = f"{'Nudge' if m['msg_type'] == 'Nudge' else 'Message'} from {_name(sender_code)}"
    sent = emailer.send_email("Message", message_id, other, subject, m["body"])
    db.execute("UPDATE APP.MESSAGES SET sent_as_email = TRUE, email_id = ? WHERE message_id = ? AND email_id IS NULL",
               [sent["email_id"], message_id])
    return {"email_id": sent["email_id"], "status": sent["status"], "error": sent.get("error")}


def _ack_by_reply(thread: dict, sender: str) -> list:
    """A reply in the DM sets acknowledged_at on the nudges sent to `sender` (their notification stays as it is)."""
    ids = [r["message_id"] for r in fetch(
        f"SELECT message_id FROM APP.MESSAGES WHERE thread_id IN {_in(thread['ids'])} AND msg_type = 'Nudge' "
        "AND recipient = ? AND acknowledged_at IS NULL ORDER BY message_id", thread["ids"] + [sender])]
    for mid in ids:
        db.execute("UPDATE APP.MESSAGES SET acknowledged_at = ? WHERE message_id = ? AND acknowledged_at IS NULL",
                   [clock.now(), mid])
    return ids


def _email_members(sender: str, members: list, message_id: str, body: str) -> dict:
    """Email every other member (routed to the test inbox); update MESSAGES; return email fields."""
    sent = [emailer.send_email("Chat", message_id, m, f"Message from {_name(sender)}", body)
            for m in members if m != sender]
    statuses = [s["status"] for s in sent]
    status = "Failed" if "Failed" in statuses else ("Sent" if "Sent" in statuses else "Skipped")
    first = sent[0]["email_id"] if sent else None
    db.execute("UPDATE APP.MESSAGES SET sent_as_email = TRUE, email_id = ? WHERE message_id = ?", [first, message_id])
    return {"sent_as_email": True, "email_id": first, "email_status": status}


# ---------------------------------------------------------------- named groups: assignments and the Messages lists (additive)
LEADER_ROLES = ("GT", "CH")                       # who gets named groups (the Top 5 is for them)
ALL_NAMES = {"CH": "Cluster Heads", "RSM": "All RSMs", "ASM": "All ASMs", "TSE": "All TSEs", "DSR": "All DSRs"}
PLURAL = dict(ROLE_GROUPS)                         # CH -> "Cluster Heads", TSE -> "TSEs", ...
GROUP_ID = re.compile(r"^GRP:ROLE:(CH|RSM|ASM|TSE|DSR)(?::([A-Z]{2}\d{3}))?$")


def _member(p: dict) -> dict:
    """{persona_code, persona_name, role} of a person row."""
    return {k: p[k] for k in ("persona_code", "persona_name", "role")}


def _ch_by_cluster() -> dict:
    """{cluster_code: Cluster Head persona_code}."""
    return {r["cluster_code"]: r["persona_code"] for r in
            fetch("SELECT persona_code, cluster_code FROM CORE.HIERARCHY_MASTER WHERE role = 'CH'")}


def _cluster_people(role: str, ch_code: str) -> list:
    """People of `role` in the cluster of the Cluster Head `ch_code`, by persona_code (NotFound for a code that is not a CH)."""
    ch = fetch_one("SELECT cluster_code FROM CORE.HIERARCHY_MASTER WHERE persona_code = ? AND role = 'CH'", [ch_code])
    if ch is None:
        raise NotFound(f"Unknown cluster {ch_code}")
    return fetch("SELECT persona_code, persona_name, role FROM CORE.HIERARCHY_MASTER WHERE role = ? AND cluster_code = ? "
                 "ORDER BY persona_code", [role, ch["cluster_code"]])


def _resolve_cluster_group(thread_id: str) -> dict:
    """GRP:ROLE:<ROLE>:<CH code> as a thread: that role in the cluster, plus the Cluster Head and the Head of GT."""
    match = GROUP_ID.match(thread_id)
    if match is None or match.group(1) == "CH" or match.group(2) is None:
        raise NotFound(f"Unknown group {thread_id}")
    role, ch = match.group(1), match.group(2)
    people = _cluster_people(role, ch)
    leaders = [r["persona_code"] for r in fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE role = 'GT' "
                                                "ORDER BY persona_code")] + [ch]
    return {"id": thread_id, "ids": [thread_id], "members": leaders + [p["persona_code"] for p in people],
            "kind": "role_cluster", "name": f"{PLURAL[role]} · Cluster {ch}"}


def groups(viewer_code: str) -> list:
    """Named role groups strictly below the viewer (same set as assignable_people), for assignments; GT or CH only.

    GT: 'All X' plus one group per cluster; CH: the cluster form only. Item: {group_id, name, role, scope, size, members}.
    The viewer is never a member; a group with nobody below the viewer is not listed.
    """
    me = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me is None:
        raise NotFound(f"Unknown person {viewer_code}")
    if me["role"] not in LEADER_ROLES:
        raise NotAllowed("Named groups are for the Head of GT and Cluster Heads")
    below = fetch("SELECT s.persona_code, s.persona_name, s.role, h.cluster_code FROM APP.V_SCOPE s "
                  "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = s.persona_code "
                  "WHERE s.viewer_code = ? AND s.persona_code <> s.viewer_code ORDER BY s.persona_code", [viewer_code])
    chs, out = _ch_by_cluster(), []
    for role, label in ROLE_GROUPS:
        if me["role"] == "GT" and any(p["role"] == role for p in below):
            members = [_member(p) for p in below if p["role"] == role]
            out.append({"group_id": f"GRP:ROLE:{role}", "name": ALL_NAMES[role], "role": role, "scope": "Whole company",
                        "size": len(members), "members": members})
        for cluster, ch in ([] if role == "CH" else sorted(chs.items())):           # one Cluster Head per cluster: no group
            members = [_member(p) for p in below if p["role"] == role and p["cluster_code"] == cluster]
            if members:
                out.append({"group_id": f"GRP:ROLE:{role}:{ch}", "name": f"{label} · Cluster {ch}", "role": role,
                            "scope": f"Cluster {ch}", "size": len(members), "members": members})
    return out


def group_by_id(viewer_code: str, group_id: str) -> dict:
    """One item of groups(viewer). NotFound: unknown or malformed id; NotAllowed: a real group outside the viewer's scope."""
    for g in groups(viewer_code):
        if g["group_id"] == group_id:
            return g
    match = GROUP_ID.match(group_id) if isinstance(group_id, str) else None
    if match is None or (match.group(1) == "CH") != (match.group(2) is None):
        raise NotFound(f"Unknown group {group_id}")
    if match.group(2) is not None and fetch_one("SELECT 1 AS ok FROM CORE.HIERARCHY_MASTER WHERE persona_code = ? AND role = 'CH'",
                                                [match.group(2)]) is None:
        raise NotFound(f"Unknown group {group_id}")
    raise NotAllowed("This group is outside your team")


def message_groups(viewer_code: str) -> list:
    """Every group the viewer is in today (chat_groups, new human names for role groups, legacy team threads), plus the
    cluster groups of a leader. Item: {thread_id, name, kind, members:[{persona_code, persona_name, role}]}."""
    out = []
    for g in chat_groups(viewer_code):
        name = ALL_NAMES[g["thread_id"].split(":")[2]] if g["kind"] == "role" else g["name"]
        out.append({**g, "name": name})
    for t in chat_threads(viewer_code):
        if t["kind"] == "team":
            out.append({"thread_id": t["thread_id"], "name": t["title"], "kind": "team",
                        "members": thread_members(t["thread_id"], viewer_code)})
    me = fetch_one("SELECT role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer_code])
    if me["role"] in LEADER_ROLES:
        for g in groups(viewer_code):
            if g["scope"] != "Whole company":                    # 'All X' threads exist without the leader: not offered
                out.append({"thread_id": g["group_id"], "name": g["name"], "kind": "role_cluster",
                            "members": thread_members(g["group_id"], viewer_code)})
    return out


def message_people(viewer_code: str) -> list:
    """One-to-one chats: the viewer's DM threads plus a direct chat for every contact, threads with messages first.
    Item: {thread_id, title, kind 'dm', persona_code, persona_name, role, last_message, last_at, unread_mentions}."""
    threads = {t["thread_id"]: t for t in chat_threads(viewer_code) if t["kind"] == "dm"}
    people = {p["persona_code"]: p for p in _people()}
    out = []
    for contact in accounts.chat_contacts(viewer_code):
        threads.setdefault(dm_thread(viewer_code, contact["persona_code"]), None)
    for thread_id, t in threads.items():
        other = next(c for c in thread_id[3:].split("|") if c != viewer_code)
        p = people.get(other)
        name = p["persona_name"] if p else _name(other)
        out.append({"thread_id": thread_id, "title": t["title"] if t else f"Chat with {name}", "kind": "dm",
                    "persona_code": other, "persona_name": name, "role": p["role"] if p else None,
                    "last_message": t["last_message"] if t else None, "last_at": t["last_at"] if t else None,
                    "unread_mentions": t["unread_mentions"] if t else 0})
    return sorted(out, key=lambda r: r["last_at"] or "", reverse=True)
