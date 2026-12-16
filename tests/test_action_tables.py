"""sql/05_action_tables.sql, the executive settings rows and loader/reset_actions.py (A18).

Real cases on private copies of the CSV-built temp database (never data/srtm.duckdb, never a model).
"""
import hashlib
import json

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, db
from engine import actions as ac
from engine import escalation, jobs
from engine import executive as ex
from engine import action_store as store
from engine import clock, tasks
from engine.errors import BadInput
from loader import apply_sql, reset_actions

ROOT = Path(__file__).resolve().parent.parent
AS_OF = "2026-12-10"
SEEDED = {"MIN_VISITS_MARKET_DAY_DSR": "10", "MIN_VISITS_MARKET_DAY_TSE": "10", "FIELD_COST_PER_PERSON_DAY": "2500",
          "SALES_REALISATION_RATE": "0.6", "SALES_LOSS_WITHOUT_TSE": "0.10", "INTERVENTION_RECOVERY_PCT": "0.5",
          "TOP_ACTIONS_N": "5", "ASSISTANT_SQL_FALLBACK": "on"}
ITEM_COLUMNS = ["action_id", "action_date", "rule_code", "entity_code", "title", "owner_code", "kpi", "status", "assigned_by",
                "assigned_to", "due_at", "task_id", "created_at", "updated_at", "completed_at"]
EVENT_COLUMNS = ["event_id", "ref_type", "ref_id", "event_type", "actor", "body", "related_ref", "created_at"]
OTHER_APP_TABLES = ["DAILY_CHECKLIST", "PLAN_APPROVAL_LOG", "TASKS", "NOTIFICATIONS", "MESSAGES", "ESCALATION_RULE",
                    "ESCALATION_LOG", "EMAIL_LOG", "AI_SUMMARY", "CHAT_LOG"]


def rows(sql, params=None):
    return db.query(sql, params).to_dict("records")


def fingerprint(table):
    """A hash of every row of a table, order independent."""
    data = sorted(json.dumps(r, sort_keys=True, default=str) for r in rows(f"SELECT * FROM {table}"))
    return hashlib.sha256("\n".join(data).encode()).hexdigest()


def config_snapshot(skip=()):
    return {r["param_name"]: r["value"] for r in rows("SELECT param_name, value FROM CORE.CONFIG_THRESHOLD") if r["param_name"] not in skip}


def apply_05_only():
    """Run just sql/05 (the other files are already applied on the test database)."""
    for stmt in apply_sql.split_statements((apply_sql.SQL_DIR / "05_action_tables.sql").read_text(encoding="utf-8")):
        db.execute(stmt)


def undo_05(drop_tables=True):
    """Put a private copy back to the state before sql/05: no action tables (top_actions now reads them, so a test that
    calls it keeps them with drop_tables=False), none of the seeded settings."""
    if drop_tables:
        db.execute("DROP TABLE APP.ACTION_EVENT")
        db.execute("DROP TABLE APP.ACTION_ITEM")
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name IN (" + ", ".join(f"'{n}'" for n in SEEDED) + ")")


def cards_and_actions():
    out = {}
    for viewer in ("GT001", "CH001", "CH002"):
        out[viewer] = {"cards": ex.cards(viewer, AS_OF), "impact": ex.impact_figures(viewer, AS_OF),
                       "actions": ac.top_actions(viewer, AS_OF, limit=50)}
    return json.loads(json.dumps(out, default=str))


# ---------------------------------------------------------------- tables and settings
def test_the_two_tables_exist_empty_with_the_planned_columns(test_db):
    for table, expected in (("ACTION_ITEM", ITEM_COLUMNS), ("ACTION_EVENT", EVENT_COLUMNS)):
        cols = rows("SELECT column_name FROM information_schema.columns WHERE table_schema = 'APP' AND table_name = ? "
                    "ORDER BY ordinal_position", [table])
        assert [c["column_name"] for c in cols] == expected
        assert rows(f"SELECT COUNT(*) AS n FROM APP.{table}")[0]["n"] == 0


def test_the_timestamp_and_date_columns_have_no_default_clock(test_db):
    cols = rows("SELECT column_name, column_default FROM information_schema.columns WHERE table_schema = 'APP' "
                "AND table_name IN ('ACTION_ITEM', 'ACTION_EVENT')")
    assert all(c["column_default"] is None for c in cols)


def test_the_eight_settings_exist_once_with_the_agreed_text_values(test_db):
    cells = rows("SELECT param_name, value FROM CORE.CONFIG_THRESHOLD WHERE param_name IN (" +
                 ", ".join(f"'{n}'" for n in SEEDED) + ")")
    assert sorted(c["param_name"] for c in cells) == sorted(SEEDED)
    assert {c["param_name"]: c["value"] for c in cells} == SEEDED


def test_apply_all_twice_adds_nothing_and_changes_no_existing_row(fresh_db):
    before = {t: fingerprint(f"APP.{t}") for t in OTHER_APP_TABLES + ["ACTION_ITEM", "ACTION_EVENT"]}
    before_cfg, count = config_snapshot(), rows("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD")[0]["n"]
    apply_sql.apply_all()
    apply_sql.apply_all()
    assert {t: fingerprint(f"APP.{t}") for t in before} == before
    assert config_snapshot() == before_cfg and rows("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD")[0]["n"] == count
    assert rows("SELECT COUNT(*) AS n FROM (SELECT param_name FROM CORE.CONFIG_THRESHOLD GROUP BY param_name HAVING COUNT(*) > 1) d")[0]["n"] == 0


def test_applying_sql_05_to_a_database_without_it_adds_only_the_new_things(fresh_db):
    undo_05()
    others = {t: fingerprint(f"APP.{t}") for t in OTHER_APP_TABLES}
    cfg = config_snapshot()
    apply_05_only()
    apply_05_only()                                                                    # twice
    assert {t: fingerprint(f"APP.{t}") for t in OTHER_APP_TABLES} == others
    assert config_snapshot(skip=SEEDED) == cfg and {k: v for k, v in config_snapshot().items() if k in SEEDED} == SEEDED
    assert rows("SELECT COUNT(*) AS n FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'TOP_ACTIONS_N'")[0]["n"] == 1


def test_no_figure_changes_when_the_seeded_rows_are_present(fresh_db):
    with_rows = cards_and_actions()
    undo_05(drop_tables=False)
    without_rows = cards_and_actions()                                                 # the code fallbacks do the work
    for viewer in with_rows:
        assert with_rows[viewer]["impact"] == without_rows[viewer]["impact"]
        assert with_rows[viewer]["actions"] == without_rows[viewer]["actions"]
        for a, b in zip(with_rows[viewer]["cards"], without_rows[viewer]["cards"]):
            assert a == b


def test_the_unique_keys_stop_a_duplicate_action_and_a_duplicate_event(fresh_db):
    item = ("INSERT INTO APP.ACTION_ITEM (action_id, action_date, rule_code, entity_code, status) "
            "VALUES (?, '2026-12-10', 'RUNRATE_GAP', 'CL001', 'Open')")
    db.execute(item, ["AC000001"])
    with pytest.raises(Exception):
        db.execute(item, ["AC000002"])                                                 # same (action_date, rule_code, entity_code)
    event = ("INSERT INTO APP.ACTION_EVENT (event_id, ref_type, ref_id, event_type, actor, created_at) "
             "VALUES (?, 'Task', 'TK000001', 'Accepted', 'AS004', '2026-12-10 14:15:00')")
    db.execute(event, ["AV000001"])
    with pytest.raises(Exception):
        db.execute(event, ["AV000002"])                                                # same (ref_type, ref_id, event_type, actor, created_at)


# ---------------------------------------------------------------- the id is the id top_actions returns
def candidates_and_ids(viewer):
    ctx = ex.context(viewer, AS_OF)
    env = ac.environment(viewer, ctx)
    cands = ac.all_candidates(env)
    ac.score_candidates(cands, env)
    return ctx, cands, ac.derive_ids(ctx["period"]["as_of"].isoformat(), cands)


def test_an_action_item_built_from_top_actions_keeps_the_same_id_and_key(fresh_db):
    ctx, cands, ids = candidates_and_ids("CH002")
    by_id = {v: k for k, v in ids.items()}
    top = ac.top_actions("CH002", AS_OF, limit=50)
    assert top and all(r["action_id"] in by_id for r in top)
    for r in top:
        rule, entity = by_id[r["action_id"]]
        db.execute("INSERT INTO APP.ACTION_ITEM (action_id, action_date, rule_code, entity_code, title, owner_code, kpi, status) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, 'Open')",
                   [r["action_id"], ctx["period"]["as_of"].isoformat(), rule, entity, r["title"], r["owner_code"], r["kpi"]])
    saved = rows("SELECT action_id, CAST(action_date AS VARCHAR) AS action_date, rule_code, entity_code FROM APP.ACTION_ITEM")
    assert len(saved) == len(top) and {s["action_id"] for s in saved} == {r["action_id"] for r in top}
    assert {s["action_date"] for s in saved} == {AS_OF}
    assert {(s["rule_code"], s["entity_code"]): s["action_id"] for s in saved} == {k: ids[k] for k in ((s["rule_code"], s["entity_code"]) for s in saved)}
    assert [r["action_id"] for r in ac.top_actions("CH002", AS_OF, limit=50)] == [r["action_id"] for r in top]   # same day, same ids


# ---------------------------------------------------------------- reset
def make_action_task(fresh_db_marker=None):
    """An action row with a real task made through create_task (as assign_action will)."""
    made = tasks.create_task("CH002", "AS004", "Meet TS004", "2026-12-14 17:00:00")
    db.execute("INSERT INTO APP.ACTION_ITEM (action_id, action_date, rule_code, entity_code, status, task_id) "
               "VALUES ('AC000777', '2026-12-10', 'NO_MARKET_DAY_STREAK', 'TS004', 'Assigned', ?)", [made["task_id"]])
    db.execute("INSERT INTO APP.ACTION_EVENT (event_id, ref_type, ref_id, event_type, actor, body, created_at) "
               "VALUES ('AV000001', 'Action', 'AC000777', 'Comment', 'CH002', 'Please include the A-class list', '2026-12-10 12:05:00')")
    return made["task_id"]


def add_dependents(task_id, persona="DS006"):
    """An escalation (R1) about the task, a later step (R3) of it, and their notifications and emails, as the jobs write them."""
    first = escalation.raise_escalation("R1", "Task", task_id, persona, persona, "TS003", 1, f"Task {task_id} is overdue")
    second = escalation.raise_escalation("R3", "Escalation", first["escalation_id"], persona, "TS003", "AS004", 2, "Still open")
    return [first["escalation_id"], second["escalation_id"]]


def points_at(task_id, esc_ids):
    """How many rows of each table point at this task or at its escalations."""
    marks = "(" + ", ".join("?" for _ in esc_ids) + ")"
    return {
        "APP.NOTIFICATIONS": rows("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE (ref_type = 'Task' AND ref_id = ?) OR "
                                  f"(ref_type = 'Escalation' AND ref_id IN {marks})", [task_id, *esc_ids])[0]["n"],
        "APP.DAILY_CHECKLIST": rows("SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE item_type = 'Task' AND ref_id = ?", [task_id])[0]["n"],
        "APP.ESCALATION_LOG": rows(f"SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE escalation_id IN {marks}", esc_ids)[0]["n"],
        "APP.EMAIL_LOG": rows(f"SELECT COUNT(*) AS n FROM APP.EMAIL_LOG WHERE trigger_type = 'Escalation' AND trigger_ref IN {marks}", esc_ids)[0]["n"],
        "APP.TASKS": rows("SELECT COUNT(*) AS n FROM APP.TASKS WHERE task_id = ?", [task_id])[0]["n"],
    }


def test_reset_removes_the_action_task_and_what_points_at_it_and_keeps_every_seed_row(fresh_db):
    seed = tasks.create_task("TS003", "DS005", "Seed task, not from an action", "2026-12-11 17:00:00")["task_id"]
    seed_esc = add_dependents(seed, "DS005")
    action_task = make_action_task()
    action_esc = add_dependents(action_task)
    seed_before, action_before = points_at(seed, seed_esc), points_at(action_task, action_esc)
    assert all(n >= 1 for n in seed_before.values()) and all(n >= 1 for n in action_before.values())
    assert action_before["APP.ESCALATION_LOG"] == 2 and action_before["APP.EMAIL_LOG"] >= 1
    others = {t: fingerprint(f"APP.{t}") for t in ("PLAN_APPROVAL_LOG", "MESSAGES", "ESCALATION_RULE", "AI_SUMMARY", "CHAT_LOG")}
    cfg = config_snapshot()
    res = reset_actions.reset()
    assert points_at(seed, seed_esc) == seed_before                                         # nothing of the seed task changed
    assert set(points_at(action_task, action_esc).values()) == {0}
    assert {t: res["removed"][t] for t in action_before} == action_before                  # counted, per table
    assert res["removed"]["APP.ACTION_ITEM"] == 1 and res["removed"]["APP.ACTION_EVENT"] == 1 and res["tasks_removed"] == 1
    assert res["after"] == {"APP.ACTION_EVENT": 0, "APP.ACTION_ITEM": 0} and set(res["left_behind"].values()) == {0}
    assert {t: fingerprint(f"APP.{t}") for t in others} == others and config_snapshot() == cfg


def test_the_escalation_chain_is_followed_to_every_step_and_nothing_else_goes(fresh_db):
    action_task = make_action_task()
    chain = add_dependents(action_task)
    other = escalation.raise_escalation("R1", "Task", "TK999999", "DS005", "DS005", "TS003", 1, "Not ours")["escalation_id"]
    assert reset_actions.escalation_chain([action_task]) == sorted(chain)
    reset_actions.reset()
    assert rows("SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE escalation_id = ?", [other])[0]["n"] == 1


def test_my_day_still_renders_after_a_reset(fresh_db):
    jobs.run_job("0730", "GT001")
    seed = tasks.create_task("TS003", "DS006", "Seed task", "2026-12-10 17:00:00")["task_id"]
    action_task = tasks.create_task("TS003", "DS006", "Action task", "2026-12-10 17:30:00")["task_id"]
    add_dependents(action_task)
    db.execute("INSERT INTO APP.ACTION_ITEM (action_id, action_date, rule_code, entity_code, status, task_id) "
               "VALUES ('AC000888', '2026-12-10', 'NO_MARKET_DAY_STREAK', 'TS004', 'Assigned', ?)", [action_task])
    reset_actions.reset()
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login("ds006", "Demo@123")
    app.run()
    if app.title[0].value != "My Day":
        app.switch_page("pages/1_My_Day.py").run()
    assert not app.exception and app.title[0].value == "My Day"
    shown = " ".join(m.value for m in app.markdown)
    assert "Seed task" in shown and "Action task" not in shown
    assert seed in {r["task_id"] for r in rows("SELECT task_id FROM APP.TASKS")}


def test_reset_with_nothing_saved_changes_nothing(fresh_db):
    seed = tasks.create_task("TS003", "DS005", "Seed task", "2026-12-11 17:00:00")["task_id"]
    before = {t: fingerprint(f"APP.{t}") for t in OTHER_APP_TABLES}
    res = reset_actions.reset()
    assert res["tasks_removed"] == 0 and {t: fingerprint(f"APP.{t}") for t in OTHER_APP_TABLES} == before
    assert seed in {r["task_id"] for r in rows("SELECT task_id FROM APP.TASKS")}


def test_the_reset_names_only_the_two_action_tables_and_takes_no_table_argument():
    assert reset_actions.ACTION_TABLES == ("APP.ACTION_EVENT", "APP.ACTION_ITEM")
    with pytest.raises(TypeError):
        reset_actions.reset("APP.TASKS")


# ---------------------------------------------------------------- reset of multi-assigned actions
def two_assignable(viewer="CH002"):
    """Two different Top-5 actions the viewer may assign."""
    ac.clear_candidate_cache()
    return [r["action_id"] for r in ac.top_actions(viewer) if r["assignable"]][:2]


def dsrs_below(viewer, action_id, n):
    return [p["code"] for p in ac.assignable_people(viewer, action_id) if p["role"] == "DSR"][:n]


def pointing(ids, esc_ids):
    """Rows of every table that point at these tasks (and their escalations), plus their Task events."""
    marks = "(" + ", ".join("?" for _ in ids) + ")"
    emarks = "(" + ", ".join("?" for _ in esc_ids) + ")"
    return {
        "APP.TASKS": rows(f"SELECT COUNT(*) AS n FROM APP.TASKS WHERE task_id IN {marks}", ids)[0]["n"],
        "APP.NOTIFICATIONS": rows(f"SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS WHERE (ref_type = 'Task' AND ref_id IN {marks}) "
                                  f"OR (ref_type = 'Escalation' AND ref_id IN {emarks})", ids + esc_ids)[0]["n"],
        "APP.DAILY_CHECKLIST": rows(f"SELECT COUNT(*) AS n FROM APP.DAILY_CHECKLIST WHERE item_type = 'Task' AND ref_id IN {marks}", ids)[0]["n"],
        "APP.ESCALATION_LOG": rows(f"SELECT COUNT(*) AS n FROM APP.ESCALATION_LOG WHERE escalation_id IN {emarks}", esc_ids)[0]["n"],
        "APP.EMAIL_LOG": rows(f"SELECT COUNT(*) AS n FROM APP.EMAIL_LOG WHERE trigger_type = 'Escalation' AND trigger_ref IN {emarks}", esc_ids)[0]["n"],
        "task events": rows(f"SELECT COUNT(*) AS n FROM APP.ACTION_EVENT WHERE ref_type = 'Task' AND ref_id IN {marks}", ids)[0]["n"],
    }


def test_reset_removes_every_task_of_a_multi_assigned_action(fresh_db):
    clock.set_now("2026-12-10 12:00:00")
    seed = tasks.create_task("TS003", "DS005", "Seed task, not from an action", "2026-12-11 17:00:00")["task_id"]
    seed_esc = add_dependents(seed, "DS005")
    a_id, b_id = two_assignable()
    a_dsrs = dsrs_below("CH002", a_id, 3)
    first = ac.assign_action_multi("CH002", a_id, assignees=a_dsrs)["tasks"]
    other = ac.assign_action_multi("CH002", b_id, assignees=dsrs_below("CH002", b_id, 1))["tasks"]
    a_ids, b_ids = [t["task_id"] for t in first], [t["task_id"] for t in other]
    assert len(a_ids) == 3 and not set(a_ids) & set(b_ids) and seed not in a_ids + b_ids
    linked = [r["related_ref"] for r in rows("SELECT related_ref FROM APP.ACTION_EVENT WHERE ref_type = 'Action' AND event_type = 'Assigned'")]
    assert seed not in linked and sorted(linked) == sorted(a_ids + b_ids)                  # the seed task is linked to no action
    esc = add_dependents(a_ids[1], a_dsrs[1])                                              # an escalation on the 2nd task
    store.accept_task(a_ids[1], a_dsrs[1])
    store.accept_task(a_ids[2], a_dsrs[2])
    store.comment_task(a_ids[1], a_dsrs[1], "On it")
    store.comment_task(a_ids[2], a_dsrs[2], "Will start Monday")
    every = a_ids + b_ids
    before = pointing(every, esc)
    assert before["APP.TASKS"] == len(every) and before["task events"] >= 3 and all(n >= 1 for n in before.values())
    seed_before = points_at(seed, seed_esc)
    others = {t: fingerprint(f"APP.{t}") for t in ("PLAN_APPROVAL_LOG", "MESSAGES", "ESCALATION_RULE", "AI_SUMMARY", "CHAT_LOG")}
    res = reset_actions.reset()
    assert set(pointing(every, esc).values()) == {0}
    assert res["tasks_removed"] == before["APP.TASKS"] and set(res["left_behind"].values()) == {0}
    assert {t: res["removed"][t] for t in ("APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.ESCALATION_LOG", "APP.EMAIL_LOG")} == \
           {t: before[t] for t in ("APP.NOTIFICATIONS", "APP.DAILY_CHECKLIST", "APP.ESCALATION_LOG", "APP.EMAIL_LOG")}
    assert res["after"] == {"APP.ACTION_EVENT": 0, "APP.ACTION_ITEM": 0}
    assert points_at(seed, seed_esc) == seed_before and set(seed_before.values()) != {0}   # the seed task is handled as before
    assert {t: fingerprint(f"APP.{t}") for t in others} == others


def test_reset_of_a_single_task_action_is_unchanged(fresh_db):
    clock.set_now("2026-12-10 12:00:00")
    a_id = two_assignable()[0]
    dsr = dsrs_below("CH002", a_id, 1)
    task = ac.assign_action_multi("CH002", a_id, assignees=dsr)["tasks"][0]["task_id"]
    esc = add_dependents(task, dsr[0])
    store.comment_task(task, dsr[0], "Noted")
    before = pointing([task], esc)
    assert all(n >= 1 for n in before.values())
    assert reset_actions.action_task_ids() == [task]
    res = reset_actions.reset()
    assert set(pointing([task], esc).values()) == {0}
    assert res["tasks_removed"] == 1 and res["removed"]["APP.ACTION_ITEM"] == 1 and set(res["left_behind"].values()) == {0}
