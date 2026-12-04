"""Notifications (the bell) - CONTRACT 3.7. No Streamlit imports."""
from core import db
from engine import clock
from engine._util import bump, fetch, fetch_one, insert_once, next_id


def add(persona_code, notif_type, title, body, ref_type, ref_id) -> str:
    """Insert one notification once per (person, type, ref, title); returns its id or None if it existed."""
    nid = next_id("NT", "APP.NOTIFICATIONS", "notification_id")
    row = {"notification_id": nid, "persona_code": persona_code, "created_at": clock.now(),
           "notif_type": notif_type, "title": title, "body": body, "ref_type": ref_type, "ref_id": ref_id,
           "is_read": False, "read_at": None}
    if not insert_once("APP.NOTIFICATIONS", row, ["persona_code", "notif_type", "ref_type", "ref_id", "title"]):
        return None
    bump("notifications_created")
    return nid


def list_notifications(persona_code, unread_only=False, limit=50) -> list:
    """Newest first, all NOTIFICATIONS columns."""
    sql = "SELECT * FROM APP.NOTIFICATIONS WHERE persona_code = ?"
    if unread_only:
        sql += " AND is_read = FALSE"
    return fetch(sql + " ORDER BY created_at DESC, notification_id DESC LIMIT ?", [persona_code, int(limit)])


def unread_count(persona_code) -> int:
    """Number of unread notifications (the bell polls this)."""
    return fetch_one("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE persona_code = ? AND is_read = FALSE",
                     [persona_code])["n"]


def mark_read(persona_code, notification_ids=None) -> int:
    """Mark notifications read (None = all); other people's ids are ignored. Reading a Nudge acknowledges it."""
    where, params = "persona_code = ? AND is_read = FALSE", [persona_code]
    if notification_ids is not None:
        ids = list(notification_ids)
        if not ids:
            return 0
        where += f" AND notification_id IN ({', '.join('?' for _ in ids)})"
        params += ids
    rows = fetch(f"SELECT notification_id, notif_type, ref_type, ref_id FROM APP.NOTIFICATIONS WHERE {where}", params)
    if not rows:
        return 0
    stamp = clock.now()
    db.execute(f"UPDATE APP.NOTIFICATIONS SET is_read = TRUE, read_at = ? WHERE {where}", [stamp] + params)
    for r in rows:
        if r["notif_type"] == "Nudge" and r["ref_type"] == "Message":
            db.execute("UPDATE APP.MESSAGES SET acknowledged_at = ? WHERE message_id = ? AND recipient = ? "
                       "AND acknowledged_at IS NULL", [stamp, r["ref_id"], persona_code])
    return len(rows)
