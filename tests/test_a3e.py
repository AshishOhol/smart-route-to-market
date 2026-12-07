"""A3e: computed chat groups (GRP:), @mentions, nudge replies and message history. Real people from the data."""
import pytest

from engine import clock, messages, notifications
from engine._util import fetch_one, insert_once
from engine.errors import BadInput, NotAllowed, NotFound

TEAM = "GRP:TSE:TS003"


def codes(members):
    return [m["persona_code"] for m in members]


# ---------------------------------------------------------------- 1-2 groups
def test_role_groups_and_sizes(fresh_db):
    sizes = {}
    for who in ("GT001", "CH001", "RS001", "AS001", "TS001", "DS001"):
        for g in messages.chat_groups(who):
            sizes[g["thread_id"]] = (g["name"], len(g["members"]), g["kind"])
    assert sizes["GRP:ROLE:CH"] == ("Cluster Heads", 3, "role")
    assert sizes["GRP:ROLE:RSM"][1:] == (4, "role") and sizes["GRP:ROLE:ASM"][1] == 4
    assert sizes["GRP:ROLE:TSE"][1] == 4 and sizes["GRP:ROLE:DSR"][1] == 8


def test_tse_team_and_asm_area_membership(fresh_db):
    groups = {g["thread_id"]: g for g in messages.chat_groups("DS005")}
    assert set(groups) == {"GRP:ROLE:DSR", TEAM, "GRP:ASM:AS003"}
    assert groups[TEAM]["name"] == "TSE team - TS003 (Kiran Naik)"
    assert codes(groups[TEAM]["members"]) == ["TS003", "DS005", "DS006"]
    assert groups["GRP:ASM:AS003"]["name"] == "ASM area - AS003 (Arjun Singh)"
    assert codes(groups["GRP:ASM:AS003"]["members"]) == ["AS003", "TS003", "DS005", "DS006"]
    assert groups[TEAM]["members"][1] == {"persona_code": "DS005", "persona_name": "Mahesh Rao", "role": "DSR"}
    assert {g["thread_id"] for g in messages.chat_groups("AS003")} == {"GRP:ROLE:ASM", "GRP:ASM:AS003"}


def test_gt001_is_only_in_cluster_heads(fresh_db):
    groups = messages.chat_groups("GT001")
    assert [g["thread_id"] for g in groups] == ["GRP:ROLE:CH"]
    assert codes(groups[0]["members"]) == ["GT001", "CH001", "CH002"]
    for other in ("GRP:ROLE:RSM", "GRP:ROLE:ASM", "GRP:ROLE:TSE", "GRP:ROLE:DSR", TEAM, "GRP:ASM:AS003"):
        assert "GT001" not in codes(messages.chat_groups("DS005")[0]["members"]) and             "GT001" not in [m for g in messages.chat_groups("CH001") if g["thread_id"] == other for m in g["members"]]
        with pytest.raises(NotAllowed):
            messages.list_messages(other, "GT001")
    sent = messages.send_message("GT001", "GRP:ROLE:CH", "@CH001 please review")
    assert sent["mentions"] == ["CH001"] and notifications.unread_count("CH001") == 1
    assert len(messages.list_messages("GRP:ROLE:CH", "CH002")) == 1
    with pytest.raises(NotFound):
        messages.chat_groups("NOPE01")


def test_only_members_read_and_send(fresh_db):
    with pytest.raises(NotAllowed):
        messages.list_messages(TEAM, "DS001")
    with pytest.raises(NotAllowed):
        messages.send_message("DS001", TEAM, "hello")
    with pytest.raises(NotAllowed):
        messages.thread_members("GRP:ROLE:ASM", "TS003")
    with pytest.raises(NotFound):
        messages.list_messages("GRP:TSE:XX999", "DS005")
    sent = messages.send_message("DS006", "GRP:ROLE:DSR", "Anyone free to cover BT024?")
    assert [m["body"] for m in messages.list_messages("GRP:ROLE:DSR", "DS001")] == ["Anyone free to cover BT024?"]
    assert sent["thread_id"] == "GRP:ROLE:DSR"


def test_chat_threads_lists_groups_and_alias_keeps_seeded_messages(fresh_db):
    ids = [t["thread_id"] for t in messages.chat_threads("DS005")]
    assert TEAM in ids and "GRP:ROLE:DSR" in ids and "GRP:ASM:AS003" in ids and "TEAM:TS003" not in ids
    old = {"message_id": "MS900001", "thread_id": "TEAM:TS003", "msg_type": "Chat", "sender": "TS003",
           "recipient": None, "body": "@DS005 please call OL000578", "mentions": "DS005",
           "created_at": "2026-12-09 16:10:00", "acknowledged_at": None, "sent_as_email": False, "email_id": None}
    insert_once("APP.MESSAGES", old, ["message_id"])
    new = messages.send_message("TS003", "TEAM:TS003", "Thanks all")            # old id still accepted
    assert new["thread_id"] == TEAM
    for ident in ("TEAM:TS003", TEAM):
        assert [m["body"] for m in messages.list_messages(ident, "DS005")] == ["@DS005 please call OL000578", "Thanks all"]
    t = next(t for t in messages.chat_threads("DS005") if t["thread_id"] == TEAM)
    assert t["last_message"] == "Thanks all" and t["title"] == "TSE team - TS003 (Kiran Naik)"
    area = messages.list_messages("TEAM:AS003", "TS003")                         # alias of the ASM area group
    assert area == [] and messages.send_message("AS003", "TEAM:AS003", "hi")["thread_id"] == "GRP:ASM:AS003"
    assert messages.list_messages("TEAM:RS003", "AS003") == []                   # legacy manager thread still works


# ---------------------------------------------------------------- 3 mentions
def test_code_mention_in_tse_team_group_notifies_ds005_once(fresh_db):
    before = notifications.unread_count("DS005")
    sent = messages.send_message("TS003", TEAM, "@DS005 please call OL000578 today")
    assert sent["mentions"] == ["DS005"]
    assert notifications.unread_count("DS005") == before + 1
    got = [n for n in notifications.list_notifications("DS005", unread_only=True) if n["notif_type"] == "Mention"]
    assert len(got) == 1 and got[0]["ref_id"] == sent["message_id"]
    assert notifications.unread_count("DS006") == 0


def test_first_name_mention_unique_ambiguous_and_unknown(fresh_db):
    assert messages.send_message("TS003", TEAM, "@Mahesh call me")["mentions"] == ["DS005"]
    assert notifications.unread_count("DS005") == 1
    # "Ganesh" is unique in the DSR group; in the area group too. An unmatched name is plain text.
    assert messages.send_message("TS003", TEAM, "@ganesh and @Nobody ok")["mentions"] == ["DS006"]
    assert messages.send_message("DS001", "GRP:ROLE:DSR", "@Ramesh hi")["mentions"] == ["DS002"]
    with pytest.raises(BadInput, match="DS001"):
        messages.send_message("TS003", TEAM, "@DS001 hello")                     # code of a non-member
    with pytest.raises(BadInput):
        messages.send_message("TS003", TEAM, "@XX999 x")


def test_ambiguous_first_name_is_not_a_mention(fresh_db):
    from core import db
    db.execute("UPDATE CORE.HIERARCHY_MASTER SET persona_name = 'Mahesh Naik' WHERE persona_code = 'DS006'")
    out = messages.send_message("TS003", TEAM, "@Mahesh please call")
    assert out["mentions"] == [] and notifications.unread_count("DS005") == 0


def test_explicit_mentions_and_email_addresses(fresh_db):
    out = messages.send_message("TS003", TEAM, "please call", mentions=["ds006", "DS005"])
    assert out["mentions"] == ["DS006", "DS005"]
    assert notifications.unread_count("DS005") == 1 and notifications.unread_count("DS006") == 1
    with pytest.raises(BadInput):
        messages.send_message("TS003", TEAM, "x", mentions=["DS001"])
    assert messages.send_message("TS003", TEAM, "mail ds005@srtm-demo.local")["mentions"] == []
    both = messages.send_message("TS003", TEAM, "@DS005 and @Mahesh again")
    assert both["mentions"] == ["DS005"]                                          # deduplicated


def test_mention_candidates(fresh_db):
    assert codes(messages.mention_candidates(TEAM, "DS0")) == ["DS005", "DS006"]
    assert codes(messages.mention_candidates(TEAM, "kir")) == ["TS003"]
    assert codes(messages.mention_candidates(TEAM, "@Nayak")) == ["DS006"]        # surname, leading @ ignored
    assert codes(messages.mention_candidates(TEAM, "")) == ["TS003", "DS005", "DS006"]
    assert messages.mention_candidates(TEAM, "zz") == []
    assert messages.mention_candidates(TEAM, "ds005")[0]["persona_name"] == "Mahesh Rao"
    with pytest.raises(NotAllowed):
        messages.mention_candidates(TEAM, "d", viewer_code="DS001")


# ---------------------------------------------------------------- 4 nudge replies
def test_reply_goes_to_the_pair_thread_and_acknowledges_the_nudge(fresh_db):
    nudge = messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    thread = nudge["thread_id"]
    assert thread == "DM:DS005|TS003"
    clock.set_now("2026-12-10 12:30")
    reply = messages.send_message("DS005", thread, "On my way")
    assert reply["thread_id"] == thread and reply["acknowledged_nudges"] == [nudge["message_id"]]
    row = fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [nudge["message_id"]])
    assert row["acknowledged_at"] == "2026-12-10 12:30:00"
    msgs = messages.list_messages(thread, "TS003")
    assert [(m["type"], m["sender"]) for m in msgs] == [("Nudge", "TS003"), ("Reply", "DS005")]
    assert msgs[1]["reply_to"] == nudge["message_id"]
    # the notification is separate: still unread until marked read
    assert notifications.unread_count("DS005") == 1
    assert notifications.mark_read("DS005") == 1


def test_manager_chat_stays_chat_and_second_nudge_needs_a_new_reply(fresh_db):
    n1 = messages.send_nudge("TS003", "DS005", "one")
    messages.send_message("TS003", n1["thread_id"], "also this")
    messages.send_message("DS005", n1["thread_id"], "ok")
    n2 = messages.send_nudge("TS003", "DS005", "two")
    assert fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [n2["message_id"]])["acknowledged_at"] is None
    messages.send_message("DS005", n2["thread_id"], "ok two")
    assert [m["type"] for m in messages.list_messages(n1["thread_id"], "DS005")] == \
        ["Nudge", "Chat", "Reply", "Nudge", "Reply"]


def test_reply_to_a_nudge_from_above_the_tse(fresh_db):
    n = messages.send_nudge("AS003", "DS005", "Finish the plan")
    out = messages.send_message("DS005", n["thread_id"], "Done")
    assert out["acknowledged_nudges"] == [n["message_id"]]


def test_mark_read_still_acknowledges(fresh_db):
    n = messages.send_nudge("TS003", "DS005", "hello")
    notifications.mark_read("DS005")
    assert fetch_one("SELECT acknowledged_at FROM APP.MESSAGES WHERE message_id = ?", [n["message_id"]])["acknowledged_at"]


# ---------------------------------------------------------------- 5 history
def test_history_survives_new_login_and_72_hours(fresh_db):
    from core import db
    from engine import accounts
    n = messages.send_nudge("TS003", "DS005", "Please start with the carry-over outlets")
    messages.send_message("DS005", n["thread_id"], "On it")
    messages.send_message("TS003", TEAM, "@DS005 morning")
    accounts.check_login("ds005", "Demo@123")                                    # fresh login
    db.close()                                                                   # new connection, as after a restart
    for ident in (n["thread_id"], TEAM):
        assert len(messages.list_messages(ident, "DS005")) >= 1
    assert [m["type"] for m in messages.list_messages(n["thread_id"], "DS005")] == ["Nudge", "Reply"]
    clock.set_now("2026-12-13 12:00")                                            # +72 h
    assert [m["type"] for m in messages.list_messages(n["thread_id"], "DS005")] == ["Nudge", "Reply"]
    assert [m["body"] for m in messages.list_messages(TEAM, "DS005")] == ["@DS005 morning"]
    assert any(t["thread_id"] == n["thread_id"] for t in messages.chat_threads("DS005"))
    assert messages.list_messages(n["thread_id"], "DS005", since_hours=24) == []
    assert len(messages.list_messages(n["thread_id"], "DS005", since_hours=73)) == 2
    assert fetch_one("SELECT COUNT(*) AS n FROM APP.MESSAGES")["n"] == 3         # nothing deleted


def test_limit_since_and_bad_values(fresh_db):
    for i in range(5):
        messages.send_message("TS003", TEAM, f"m{i}")
    assert [m["body"] for m in messages.list_messages(TEAM, "DS005")] == [f"m{i}" for i in range(5)]
    assert [m["body"] for m in messages.list_messages(TEAM, "DS005", limit=2)] == ["m3", "m4"]
    assert len(messages.list_messages(TEAM, "DS005", since_hours=0)) == 5
    with pytest.raises(BadInput):
        messages.list_messages(TEAM, "DS005", limit=0)
    with pytest.raises(BadInput):
        messages.list_messages(TEAM, "DS005", since_hours=-1)
