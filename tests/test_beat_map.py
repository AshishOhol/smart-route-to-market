"""engine/beat_map.py (CONTRACT 3.16) on a private CSV-built database (never data/srtm.duckdb).

Real cases at the demo clock 2026-12-10 12:00: DS001 (BT004, 25 plan lines), TS001 (BT004, 12 joint lines),
GT001 (8 DSR beats, 215 lines), DS005 (BT024 with 4 invalid visits possible).
"""
import json
import os
from pathlib import Path

import pytest

from core import db
from engine import beat_map as bm
from engine import clock, visits
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

SAMPLE = Path(__file__).resolve().parent.parent / "docs" / "samples" / "beat_map_DS001.json"
COUNT_KEYS = ["visited", "missed", "invalid", "pending", "outlets", "without_location"]
BEAT_KEYS = ["beat_code", "beat_name", "locality", "area", "centre_lat", "centre_lon", "owner_code", "owner_name",
             "owner_role", "counts", "outlets"]
OUTLET_KEYS = ["outlet_code", "outlet_name", "outlet_class", "latitude", "longitude", "status", "miss_reason", "source",
               "carry_from_beat", "plan_seq", "permanently_closed"]


@pytest.fixture
def d(test_db):
    """The shared read-only test database at the demo clock 2026-12-10 12:00."""
    assert clock.now() == "2026-12-10 12:00:00"
    return test_db


def scalar(sql: str, params=None):
    return db.query(sql, params).iloc[0, 0]


def all_outlets(res: dict) -> list:
    return [o for b in res["beats"] for o in b["outlets"]]


# ---------------------------------------------------------------- shape and real values
def test_dsr_gets_todays_beat_only_with_the_full_envelope(d):
    res = bm.beat_map("DS001", "DS001")
    assert list(res) == ["role", "persona_code", "persona_name", "as_of", "counts", "beats"]
    assert (res["role"], res["persona_code"], res["as_of"]) == ("DSR", "DS001", "2026-12-10")
    assert list(res["counts"]) == COUNT_KEYS
    assert [b["beat_code"] for b in res["beats"]] == ["BT004"]                     # Thursday beat only
    beat = res["beats"][0]
    assert list(beat) == BEAT_KEYS and (beat["owner_code"], beat["owner_role"]) == ("DS001", "DSR")
    assert beat["owner_name"] == res["persona_name"] and beat["beat_name"]
    assert len(beat["outlets"]) == 25 and all(list(o) == OUTLET_KEYS for o in beat["outlets"])


def test_default_person_is_the_viewer(d):
    assert bm.beat_map("DS001") == bm.beat_map("DS001", "DS001")


def test_tse_gets_own_joint_beat_only_not_the_dsrs(d):
    res = bm.beat_map("TS001", "TS001")
    assert res["role"] == "TSE"
    assert [(b["owner_code"], b["beat_code"], len(b["outlets"])) for b in res["beats"]] == [("TS001", "BT004", 12)]


def test_coordinates_come_from_outlet_master_and_are_never_invented(d):
    for o in all_outlets(bm.beat_map("DS001")):
        row = db.query("SELECT latitude, longitude, outlet_class FROM CORE.OUTLET_MASTER WHERE outlet_code = ?",
                       [o["outlet_code"]]).iloc[0]
        assert (o["latitude"], o["longitude"], o["outlet_class"]) == (row["latitude"], row["longitude"], row["outlet_class"])
    assert bm.beat_map("DS001")["counts"]["without_location"] == 0


def test_carry_overs_are_listed_under_the_plans_beat_with_source(d):
    res = bm.beat_map("DS002")
    beat = res["beats"][0]
    carry = [o for o in beat["outlets"] if o["source"] == "Carry-over"]
    assert beat["beat_code"] == "BT009" and carry
    assert {o["carry_from_beat"] for o in carry} == {"BT008"}
    assert all(o["source"] == "Beat" and o["carry_from_beat"] is None for o in beat["outlets"] if o not in carry)


# ---------------------------------------------------------------- statuses
def test_status_rule_on_the_four_line_kinds():
    assert bm.status_of("Visited", None) == "visited"
    assert bm.status_of("Missed", "Not visited") == "missed"
    assert bm.status_of("Missed", "DSR on leave") == "missed"
    assert bm.status_of("Missed", "Invalid visit - outside geo-fence") == "invalid"
    assert bm.status_of("Open", None) == "pending"
    assert bm.status_of("Awaiting approval", "Carry-over awaiting TSE approval") == "pending"
    with pytest.raises(InvalidState):
        bm.status_of("Cancelled", None)


def test_invalid_prefix_is_the_one_the_visit_engine_writes():
    """Fails if engine/visits.py changes the 'Invalid visit' text that the map relies on."""
    for args in [(900, False, ["outside geo-fence (900 m)"]), (10, True, ["mock location"]),
                 (10, False, ["too short (1.0 min)"]), (10, False, ["outcome not recorded"])]:
        assert visits._miss_reason(*args).startswith(bm.INVALID_PREFIX)
    assert bm.INVALID_PREFIX == "Invalid visit"


def test_status_counts_equal_the_plan_lines_of_the_day(d):
    res = bm.beat_map("DS001")
    rows = db.query("SELECT visit_status, COUNT(*) AS n FROM CORE.JOURNEY_PLAN WHERE persona_code = 'DS001' "
                    "AND plan_date = '2026-12-10' AND visit_status <> 'Removed' GROUP BY visit_status")
    by = dict(zip(rows["visit_status"], rows["n"]))
    c = res["counts"]
    assert c["visited"] == by.get("Visited", 0)
    assert c["pending"] == by.get("Open", 0) + by.get("Awaiting approval", 0)
    assert c["pending"] > 0                                              # the day is open at 12:00
    assert c["missed"] + c["invalid"] == by.get("Missed", 0)


def test_pending_covers_open_and_awaiting_approval(d):
    res = bm.beat_map("GT001")
    n = scalar("SELECT COUNT(*) FROM CORE.JOURNEY_PLAN WHERE role = 'DSR' AND plan_date = '2026-12-10' "
               "AND visit_status IN ('Open', 'Awaiting approval')")
    assert res["counts"]["pending"] == n == 142
    assert {o["status"] for o in all_outlets(res)} <= set(bm.STATUS_KEYS)


def test_invalid_lines_are_the_visits_that_are_not_genuine(d):
    """Every invalid outlet has a VISIT_LOG row with is_genuine = FALSE, and every visited outlet a genuine one."""
    rows = db.query("SELECT p.visit_status, p.miss_reason, v.is_genuine FROM CORE.JOURNEY_PLAN p "
                    "JOIN CORE.VISIT_LOG v ON v.visit_id = p.visit_id WHERE p.visit_status IN ('Visited', 'Missed')")
    for r in rows.itertuples():
        want = bm.status_of(r.visit_status, r.miss_reason)
        assert (want == "visited") == bool(r.is_genuine)
        assert (want == "invalid") == (not r.is_genuine)


def test_invalid_count_matches_v_visit_quality_for_the_day(d):
    """Plan lines with an invalid status equal V_VISIT_QUALITY.invalid, per person, for 10 Dec (who has visits)."""
    q = db.query("SELECT persona_code, invalid FROM APP.V_VISIT_QUALITY WHERE visit_date = '2026-12-10' "
                 "AND role = 'DSR' ORDER BY persona_code")
    for code, invalid in zip(q["persona_code"], q["invalid"]):
        assert bm.beat_map("GT001", code)["counts"]["invalid"] == invalid


# ---------------------------------------------------------------- managers
def test_gt_gets_every_beat_once_grouped_by_owner(d):
    res = bm.beat_map("GT001", "GT001")
    beats = res["beats"]
    assert [b["beat_code"] for b in beats] == ["BT004", "BT009", "BT014", "BT019", "BT024", "BT029", "BT034", "BT039"]
    assert [b["owner_code"] for b in beats] == [f"DS00{i}" for i in range(1, 9)]
    assert len({b["beat_code"] for b in beats}) == len(beats)                       # each beat once
    for b in beats:
        assert b["owner_code"] and b["owner_name"] == scalar(
            "SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [b["owner_code"]])
    assert res["counts"]["outlets"] == 215                                           # the 8 DSRs' lines, TSE lines not doubled


def test_tse_only_beat_is_listed_under_the_tse_when_no_dsr_plans_it(d, monkeypatch):
    rows = [{"owner_code": "TS009", "owner_name": "T", "owner_role": "TSE", "beat_code": "BT900", "beat_name": "x",
             "locality": "l", "area": "a", "centre_lat": 1.0, "centre_lon": 2.0, "outlet_code": "OL1", "plan_seq": 1,
             "source": "Beat", "carry_from_beat": None, "visit_status": "Open", "miss_reason": None, "outlet_name": "o",
             "outlet_class": "A", "latitude": 1.0, "longitude": 2.0, "permanently_closed": False}]
    beats = bm._group(rows, manager=True)
    assert [(b["owner_code"], b["beat_code"]) for b in beats] == [("TS009", "BT900")]


def test_ch_rsm_asm_see_only_their_team(d):
    ch = scalar("SELECT persona_code FROM CORE.HIERARCHY_MASTER WHERE role = 'CH' AND persona_code IN "
                "(SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE role = 'RSM' AND persona_code IN "
                "(SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE role = 'ASM' AND persona_code IN "
                "(SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = 'TS001')))")
    assert ch
    owners = {b["owner_code"] for b in bm.beat_map("GT001", ch)["beats"]}
    assert "DS001" in owners and owners < {f"DS00{i}" for i in range(1, 9)}
    asm = scalar("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = 'TS001'")
    assert {b["owner_code"] for b in bm.beat_map(asm)["beats"]} >= {"DS001", "DS002"}
    assert bm.beat_map("GT001", ch)["role"] == "CH"


def test_counts_add_up_per_beat_and_in_total(d):
    for who in ("GT001", "DS005", "TS003"):
        res = bm.beat_map("GT001", who)
        for b in res["beats"]:
            c = b["counts"]
            assert c["visited"] + c["missed"] + c["invalid"] + c["pending"] == c["outlets"] == len(b["outlets"])
        c = res["counts"]
        assert c["visited"] + c["missed"] + c["invalid"] + c["pending"] == c["outlets"]
        for key in COUNT_KEYS:
            assert c[key] == sum(b["counts"][key] for b in res["beats"])
        assert c["outlets"] == len(all_outlets(res))


def test_order_is_fixed(d):
    res = bm.beat_map("GT001")
    assert [(b["owner_code"], b["beat_code"]) for b in res["beats"]] == sorted((b["owner_code"], b["beat_code"]) for b in res["beats"])
    for b in res["beats"]:
        keys = [(o["plan_seq"], o["outlet_code"]) for o in b["outlets"]]
        assert keys == sorted(keys)
    assert bm.beat_map("GT001") == res                                                # same call, same answer


# ---------------------------------------------------------------- scope and errors
def test_scope_and_errors(d):
    assert bm.beat_map("TS001", "DS001")["persona_code"] == "DS001"                   # a manager sees a DSR below
    with pytest.raises(NotAllowed):
        bm.beat_map("DS002", "DS001")                                                 # a peer
    with pytest.raises(NotAllowed):
        bm.beat_map("DS001", "TS001")                                                 # someone above
    with pytest.raises(NotAllowed):
        bm.beat_map("TS001", "DS003")                                                 # a DSR of another TSE
    with pytest.raises(NotFound):
        bm.beat_map("GT001", "XX999")
    with pytest.raises(NotFound):
        bm.beat_map("XX999")
    for bad in (None, "", "  "):
        with pytest.raises(BadInput):
            bm.beat_map(bad)


def test_person_without_a_plan_today_gets_empty_beats(d, monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: "2026-12-12")                        # a Saturday: no plan lines
    res = bm.beat_map("GT001")
    assert res["beats"] == [] and res["counts"] == dict.fromkeys(COUNT_KEYS, 0) and res["as_of"] == "2026-12-12"


# ---------------------------------------------------------------- read-only and sample
def test_call_writes_nothing(d):
    tables = ("JOURNEY_PLAN", "VISIT_LOG")
    before = [scalar(f"SELECT COUNT(*) FROM CORE.{t}") for t in tables]
    bm.beat_map("GT001")
    bm.beat_map("DS001")
    assert [scalar(f"SELECT COUNT(*) FROM CORE.{t}") for t in tables] == before


def test_sample_file_is_the_function_output(d):
    """docs/samples/beat_map_DS001.json is the real return value. Set BEAT_MAP_WRITE_SAMPLE=1 to rewrite it."""
    res = json.loads(json.dumps(bm.beat_map("DS001", "DS001")))
    if os.environ.get("BEAT_MAP_WRITE_SAMPLE") == "1":
        SAMPLE.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == res
