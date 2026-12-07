"""A5: pre-fill the APP tables for 1-10 Dec 2026 so every role's screens show realistic history.

Run (after build_duckdb and apply_sql):   python -m generator.workflow_seed

How it works: a timeline of events (jobs, human actions) is replayed in time order. Before each event the demo
clock is moved to that moment and the real engine function is called, so every rule applies and every timestamp is
in the past. The clock is put back to its original value (2026-12-10 12:00) in a finally block.

Never touches data/*.csv or regenerates data; only APP tables are written (the 19:00 close on past days changes
nothing in CORE because those rows are already final). No randomness. Safe to run twice: every item is checked
by its natural key first, and the engine inserts are WHERE NOT EXISTS.

Deliberately NOT seeded (the live demo does it): rule R6 for DS005's Pending plan PH000800, and the 19:00 job of
10 Dec. PH000800 stays Pending with no R6/R3 rows; its approval item and notification are unread.
"""
from datetime import datetime, time

from core import db
from engine import checklist, clock, emailer, escalation, messages, notifications, plans, tasks, visits
from engine._util import TS_FMT, fetch, fetch_one, insert_once, next_id, parse_date
from engine.errors import ContractError

AS_OF = "2026-12-10 12:00:00"
FIRST_DAY, LAST_DAY = "2026-12-01", "2026-12-10"
IGNORED_DSR_DAY = "DS008|2026-12-04"        # planted: TS004 never reads this R5 escalation, so it climbs the chain
TABLES = ["DAILY_CHECKLIST", "PLAN_APPROVAL_LOG", "TASKS", "NOTIFICATIONS", "MESSAGES", "ESCALATION_LOG",
          "EMAIL_LOG"]


class SeedError(Exception):
    """The database is not in a state the seed can run on (message says what to do)."""


# ---------------------------------------------------------------- the scripted human actions (times are IST)
# (assigned_by, assigned_to, title, created_at, due_at, action, action_at); action = done | snooze48 | None
TASKS = [
    ("GT001", "CH002", "Review DS006 and DS008 attendance and invalid-visit trend for South & West",
     "2026-12-02 10:00", "2026-12-04 17:00", "done", "2026-12-04 15:00"),
    ("GT001", "CH001", "Share the November market-day report for North & East",
     "2026-12-07 10:00", "2026-12-10 17:00", None, None),
    ("CH002", "RS004", "Review the TS004 market-day coverage plan",
     "2026-12-07 10:30", "2026-12-09 17:00", "done", "2026-12-09 14:00"),
    ("CH001", "RS001", "Confirm recovery actions for DS002 lines per order (drop since November)",
     "2026-12-03 11:00", "2026-12-09 17:00", "done", "2026-12-08 12:00"),
    ("RS003", "AS003", "Review DS005 skipped outlets on 3 Dec and the Wednesday shop closures",
     "2026-12-04 16:00", "2026-12-08 17:00", "done", "2026-12-07 15:00"),
    ("RS004", "AS004", "Visit TS004 on a market day and agree a market-day plan",
     "2026-12-08 09:00", "2026-12-10 17:00", None, None),
    ("AS003", "TS003", "Close the open move-day suggestions for DS005 (OL000558, OL000557)",
     "2026-12-07 10:00", "2026-12-10 17:00", None, None),
    ("AS002", "TS002", "Coach DS004 to check in by 11:00 every day",
     "2026-12-07 12:00", "2026-12-09 17:00", "done", "2026-12-09 16:00"),
    ("AS004", "TS004", "Explain low market-day visits and share a recovery plan",
     "2026-12-09 16:00", "2026-12-11 12:00", None, None),
    ("AS002", "DS004", "Start at your first outlet by 11:00 and tell me the reason if you are delayed",
     "2026-12-07 12:30", "2026-12-09 17:00", None, None),            # left open: R1 escalates it on 9 Dec 19:00
    ("TS003", "DS005", "Visit the 4 carry-over outlets first",
     "2026-12-09 19:45", "2026-12-10 17:00", None, None),
    ("TS003", "DS006", "Call me when you are back and confirm your 10 Dec plan",
     "2026-12-09 19:50", "2026-12-10 15:00", None, None),
    ("TS001", "DS002", "Check lines per bill at your top 5 outlets",
     "2026-12-02 09:30", "2026-12-04 17:00", "done", "2026-12-04 14:00"),
    ("TS004", "DS007", "Collect the November claim documents from DB004",
     "2026-12-03 10:00", "2026-12-07 17:00", "done", "2026-12-07 13:00"),
    ("TS004", "DS007", "Confirm the 4 permanently closed outlets on BT034",
     "2026-12-04 10:00", "2026-12-08 17:00", "snooze48", "2026-12-08 10:00"),
    ("TS004", "DS008", "Re-check the outlets flagged for location mismatch on 9 Dec",
     "2026-12-10 08:30", "2026-12-10 16:00", None, None),
]

# (sender, thread_id, body, sent_at, send_as_email)
CHATS = [
    ("TS003", "TEAM:TS003", "Plan approved for today. @DS005 please finish the BT023 carry-over outlets first.",
     "2026-12-02 09:10", False),
    ("DS005", "TEAM:TS003", "Noted @TS003, starting at Jayanagar now.", "2026-12-02 09:25", False),
    ("TS003", "DM:DS005|TS003", "Only 12 of 26 outlets done on 3 Dec. What blocked you?", "2026-12-03 18:45", False),
    ("DS005", "DM:DS005|TS003",
     "Shops closed again at OL000558 and OL000557, and a long wait at the distributor.", "2026-12-03 19:20", False),
    ("RS003", "TEAM:RS003", "@AS003 please review DS005's missed outlets from 3 Dec.", "2026-12-04 09:30", False),
    ("AS003", "TEAM:AS003",
     "@TS003 please look at the Wednesday closures for DS005 and send me a move-day proposal.",
     "2026-12-04 10:00", True),
    ("TS003", "TEAM:AS003",
     "@AS003 yes, I will propose moving OL000558 and OL000557 to Thursday on BT024.", "2026-12-04 11:30", False),
    ("GT001", "TEAM:GT001",
     "@CH001 @CH002 DS006 and DS008 are the two lowest on the 66% target this month. Please review with your RSMs.",
     "2026-12-07 10:00", False),
    ("CH002", "TEAM:GT001", "@GT001 agreed, RS003 and RS004 are on it.", "2026-12-07 12:00", False),
    ("TS002", "TEAM:TS002",
     "@DS004 your first check-in on 7 Dec was after 11:00. Please start earlier from tomorrow.",
     "2026-12-07 14:00", True),
    ("DS004", "DM:DS004|TS002", "Understood, there was traffic at Marathahalli. I will start earlier.",
     "2026-12-07 14:40", False),
    ("TS003", "TEAM:TS003", "@DS006 call me when you are back so we can plan your 10 Dec beat.",
     "2026-12-08 14:00", False),
    ("AS004", "DM:AS004|TS004",
     "@TS004 no day above 4 genuine visits since 1 Dec. Please read my nudge and the task.", "2026-12-09 16:20", False),
    ("TS004", "DM:AS004|TS004", "@AS004 seen. I will send the recovery plan by tomorrow.", "2026-12-10 08:15", False),
    ("TS003", "TEAM:TS003",
     "@DS005 your plan for 10 Dec has 4 carry-overs from BT023 and needs my approval first.",
     "2026-12-09 19:40", False),
]

# (sender, recipient, body, sent_at, acknowledged_at or None)
NUDGES = [
    ("TS003", "DS005", "Only 12 of 26 outlets visited on 3 Dec. Please clear the missed ones tomorrow.",
     "2026-12-03 18:00", "2026-12-03 18:40"),
    ("AS004", "TS004", "Your market-day visits are far below 10. Please send a recovery plan.",
     "2026-12-09 16:00", "2026-12-10 08:10"),
    ("TS002", "DS004", "Please be at your first outlet before 11:00 today.", "2026-12-10 09:00", None),
]


# ---------------------------------------------------------------- small helpers
def _ts(text: str) -> datetime:
    return datetime.strptime(text if len(text) > 16 else text + ":00", TS_FMT)


def _working_days() -> list:
    rows = fetch("SELECT cal_date FROM CORE.CALENDAR WHERE is_working_day = TRUE AND cal_date BETWEEN ? AND ? "
                 "ORDER BY cal_date", [FIRST_DAY, LAST_DAY])
    return [r["cal_date"][:10] for r in rows]


def _check_ready() -> str:
    """Return the current demo clock; raise SeedError unless the DB is built and still at the AS_OF clock."""
    hint = "Database not ready. Run: python -m loader.build_duckdb, then python -m loader.apply_sql"
    try:
        for t in TABLES:
            fetch_one(f"SELECT COUNT(*) AS n FROM APP.{t}")
        fetch_one("SELECT COUNT(*) AS n FROM APP.V_SCOPE")
        original = clock.now()
    except (db.DbError, KeyError) as err:
        raise SeedError(hint) from err
    except Exception as err:        # missing table/view raises the driver's own error class
        if type(err).__module__.split(".")[0] in ("duckdb", "snowflake"):
            raise SeedError(hint) from err
        raise
    if original != AS_OF:
        raise SeedError(f"Demo clock is {original}, not {AS_OF}. Rebuild the database first (build_duckdb -> apply_sql).")
    return original


# ---------------------------------------------------------------- events (each one is called with the clock set)
class Seeder:
    """Collects timeline events, runs them in time order with the demo clock moved to each moment."""

    def __init__(self) -> None:
        self.events, self.new_tasks, self.new_nudges = [], set(), set()
        self._last_task_ids, self._last_nudge_ids = {}, {}

    def at(self, when, name, fn) -> None:
        stamp = _ts(when) if isinstance(when, str) else when
        self.events.append((stamp, len(self.events), name, fn))

    # ---- jobs (same order as engine/jobs.py; R6 and the 10 Dec 19:00 job are left to the live demo)
    def job_0730(self, day: str) -> None:
        checklist.build(day)
        plans.notify_pending(day)
        escalation.sweep_common()

    def job_1100(self, day: str) -> None:
        escalation.rule_r4()
        self._late_check_ins(day)
        escalation.sweep_common()

    def _late_check_ins(self, day: str) -> None:
        """R4 gap: the engine only sees DSRs with no check-in at all. For first check-ins after 11:00 we call
        raise_escalation with the same arguments rule_r4 uses (notification only)."""
        rule = escalation._rule("R4")
        limit = fetch_one("SELECT value FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'DSR_IN_MARKET_BY'")["value"]
        for d in fetch("SELECT d.persona_code, d.tse_code, d.first_check_in, h.persona_name FROM APP.V_DSR_DAY d "
                       "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = d.persona_code WHERE d.plan_date = ? "
                       "AND d.is_working_day = TRUE AND d.first_check_in IS NOT NULL ORDER BY d.persona_code", [day]):
            if rule and d["first_check_in"][11:16] > limit:
                escalation.raise_escalation(
                    "R4", "DSR_Day", f"{d['persona_code']}|{day}", d["persona_code"], d["persona_code"],
                    d["tse_code"], 1, f"{d['persona_name']} has not checked in by {limit}",
                    rule["channel"], f"Not checked in by {limit}")

    def job_1900(self, day: str) -> None:
        escalation.rule_r5_day()
        for p in fetch("SELECT persona_code FROM CORE.HIERARCHY_MASTER ORDER BY persona_code"):
            code = p["persona_code"]
            had_row = visits._attendance(code, day) is not None
            try:
                visits.close_day(code)
            except ContractError:       # a visit still open: skipped (history has none; the live job force-closes)
                continue
            if not had_row:             # close_day (A3f) creates a row; the seed must leave CORE history untouched
                db.execute("DELETE FROM CORE.ATTENDANCE_LOG WHERE persona_code = ? AND att_date = ?", [code, day])
        escalation.sweep_common()

    # ---- everyone reads their bell at 09:00 (except the planted ignored escalation chain)
    def morning_read(self) -> None:
        chain = self._ignored_chain()
        for who in fetch("SELECT DISTINCT persona_code FROM APP.NOTIFICATIONS WHERE is_read = FALSE ORDER BY 1"):
            code = who["persona_code"]
            rows = fetch("SELECT notification_id, notif_type, ref_id FROM APP.NOTIFICATIONS WHERE persona_code = ? "
                         "AND is_read = FALSE AND created_at < ? ORDER BY notification_id", [code, clock.now()])
            ids = [r["notification_id"] for r in rows
                   if not (code != "DS008" and r["notif_type"] == "Escalation" and r["ref_id"] in chain)]
            if ids:
                notifications.mark_read(code, ids)

    @staticmethod
    def _ignored_chain() -> set:
        """Escalation ids of the ignored DS008 R5 item and every R3/R5 hop that follows it."""
        ids = {r["escalation_id"] for r in fetch(
            "SELECT escalation_id FROM APP.ESCALATION_LOG WHERE subject_type = 'DSR_Day' AND subject_id = ?",
            [IGNORED_DSR_DAY])}
        while True:
            more = {r["escalation_id"] for r in fetch(
                "SELECT escalation_id FROM APP.ESCALATION_LOG WHERE subject_type = 'Escalation'")
                if r["escalation_id"] not in ids and _parent_in(r["escalation_id"], ids)}
            if not more:
                return ids
            ids |= more

    # ---- plan history (no engine function backfills it): Submitted + Approved + the TSE's Approval item
    def plan_history(self) -> None:
        for p in fetch("SELECT p.plan_header_id, p.plan_date, p.persona_code, p.plan_status, p.approved_by, "
                       "p.approved_at, p.created_at, h.persona_name FROM CORE.PLAN_HEADER p "
                       "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code "
                       "WHERE p.plan_date BETWEEN ? AND ? AND p.plan_status IN ('Approved', 'Pending') "
                       "ORDER BY p.plan_date, p.plan_header_id", [FIRST_DAY, LAST_DAY]):
            self._log_plan(p, "Submitted", "SYSTEM", p["created_at"], None)
            if p["plan_status"] == "Approved":
                self._log_plan(p, "Approved", p["approved_by"], p["approved_at"], None)
                insert_once("APP.DAILY_CHECKLIST", {
                    "checklist_id": next_id("CK", "APP.DAILY_CHECKLIST", "checklist_id"),
                    "checklist_date": p["plan_date"][:10], "persona_code": p["approved_by"], "item_type": "Approval",
                    "ref_id": p["plan_header_id"], "title": f"Approve plan for {p['persona_name']}",
                    "outlet_code": None, "plan_seq": None, "is_carry_over": None, "due_at": None, "status": "Done",
                    "status_note": None, "updated_at": p["approved_at"]},
                    ["checklist_date", "persona_code", "item_type", "ref_id"])

    @staticmethod
    def _log_plan(plan, action, by, when, note) -> None:
        insert_once("APP.PLAN_APPROVAL_LOG", {
            "approval_id": next_id("AP", "APP.PLAN_APPROVAL_LOG", "approval_id"),
            "plan_header_id": plan["plan_header_id"], "plan_date": plan["plan_date"][:10],
            "dsr_code": plan["persona_code"], "action": action, "acted_by": by, "acted_at": when, "note": note},
            ["plan_header_id", "action", "acted_by", "acted_at"])

    # ---- tasks / chat / nudges: only created when missing, so a second run adds nothing
    def make_task(self, row) -> None:
        by, to, title, created, due, _, _ = row
        if fetch_one("SELECT 1 AS ok FROM APP.TASKS WHERE assigned_by = ? AND assigned_to = ? AND title = ?",
                     [by, to, title]):
            return
        res = tasks.create_task(by, to, title, _ts(due).strftime(TS_FMT))
        self.new_tasks.add((by, to, title))
        self._last_task_ids[(by, to, title)] = res["task_id"]

    def act_task(self, row) -> None:
        by, to, title, _, _, action, _ = row
        if (by, to, title) not in self.new_tasks:
            return
        task_id = self._last_task_ids[(by, to, title)]
        if action == "done":
            tasks.update_task(task_id, to, "done")
        else:
            tasks.update_task(task_id, to, "snooze", hours=48)

    def make_chat(self, row) -> None:
        sender, thread, body, _, email = row
        ids = messages._resolve(thread)["ids"]            # TEAM:<TSE|ASM> messages are stored under the GRP: id
        if fetch_one(f"SELECT 1 AS ok FROM APP.MESSAGES WHERE thread_id IN ({','.join('?' * len(ids))}) "
                     "AND sender = ? AND body = ?", ids + [sender, body]):
            return
        messages.send_message(sender, thread, body, send_as_email=email)

    def make_nudge(self, row) -> None:
        sender, recipient, body, _, _ = row
        thread = messages._dm(sender, recipient)
        if fetch_one("SELECT 1 AS ok FROM APP.MESSAGES WHERE thread_id = ? AND sender = ? AND body = ? "
                     "AND msg_type = 'Nudge'", [thread, sender, body]):
            return
        res = messages.send_nudge(sender, recipient, body)
        self.new_nudges.add((sender, recipient, body))
        self._last_nudge_ids[(sender, recipient, body)] = res["message_id"]

    def ack_nudge(self, row) -> None:
        sender, recipient, body, _, _ = row
        if (sender, recipient, body) in self.new_nudges:
            messages.acknowledge_nudge(self._last_nudge_ids[(sender, recipient, body)], recipient)

    # ---- build and run the timeline
    def build_timeline(self) -> None:
        days = _working_days()
        self.at(f"{FIRST_DAY} 00:01", "plan history", self.plan_history)
        for day in days:
            self.at(f"{day} 07:30", f"07:30 job {day}", lambda d=day: self.job_0730(d))
            self.at(f"{day} 11:00", f"11:00 job {day}", lambda d=day: self.job_1100(d))
            if day != days[0] and day != LAST_DAY:
                self.at(f"{day} 09:00", f"morning read {day}", self.morning_read)
            if day != LAST_DAY:
                self.at(f"{day} 19:00", f"19:00 job {day}", lambda d=day: self.job_1900(d))
        for row in TASKS:
            self.at(row[3], "task", lambda r=row: self.make_task(r))
            if row[5]:
                self.at(row[6], "task action", lambda r=row: self.act_task(r))
        for row in CHATS:
            self.at(row[3], "chat", lambda r=row: self.make_chat(r))
        for row in NUDGES:
            self.at(row[3], "nudge", lambda r=row: self.make_nudge(r))
            if row[4]:
                self.at(row[4], "nudge ack", lambda r=row: self.ack_nudge(r))

    def run(self) -> None:
        self.events.sort(key=lambda e: (e[0], e[1]))
        for stamp, _, name, fn in self.events:
            if stamp > _ts(AS_OF):
                raise SeedError(f"Event '{name}' is after the demo clock")
            clock.set_now(stamp)
            fn()


def _parent_in(escalation_id: str, ids: set) -> bool:
    row = fetch_one("SELECT subject_id FROM APP.ESCALATION_LOG WHERE escalation_id = ?", [escalation_id])
    return row is not None and row["subject_id"] in ids


# ---------------------------------------------------------------- entry points
def counts() -> dict:
    """Row count per APP table the seed writes to."""
    return {t: fetch_one(f"SELECT COUNT(*) AS n FROM APP.{t}")["n"] for t in TABLES}


def seed() -> dict:
    """Run the whole seed; returns row counts per table. The clock is always restored."""
    original = _check_ready()
    real_smtp = emailer._smtp_config
    emailer._smtp_config = lambda: None          # never send real mail from the seed: emails log as Skipped
    s = Seeder()
    try:
        s.build_timeline()
        s.run()
    finally:
        emailer._smtp_config = real_smtp
        clock.set_now(original)
    return counts()


def persona_view(code: str) -> dict:
    """What a persona sees: bell count, tasks not Done assigned to them, latest chat/nudge text."""
    threads = messages.chat_threads(code)
    open_tasks = [t for t in tasks.list_tasks(code, "assigned_to_me") if t["status"] != "Done"]
    return {"bell": notifications.unread_count(code), "open_tasks": len(open_tasks),
            "latest_message": (threads[0]["last_message"], threads[0]["last_at"]) if threads else None}


def main() -> None:
    """CLI: seed, then print the summary."""
    try:
        result = seed()
    except SeedError as err:
        raise SystemExit(f"workflow_seed: {err}")
    print("Rows in APP tables after seeding:")
    for table, n in result.items():
        print(f"  {table:<18}{n:>6}")
    print(f"Demo clock restored to {clock.now()}")
    for code in ("GT001", "TS003", "DS005", "AS003"):
        print(code, persona_view(code))


if __name__ == "__main__":
    main()
