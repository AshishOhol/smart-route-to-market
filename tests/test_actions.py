"""engine/actions.py: top_actions (docs/executive_signatures.md block C, with chips).

Real cases from the committed CSV files through the throw-away CSV-built test_db (never data/srtm.duckdb, never a model, never
the open demo check-in). as_of '2026-12-10' means 1-9 Dec 2026. The ranking is also tested on hand-built candidates.
"""
import hashlib
import json
import re
from pathlib import Path

import pytest

from ai.guard import numbers_in_text, unknown_numbers
from core import db
from engine import actions as ac
from engine import executive as ex
from engine.errors import BadInput, NotAllowed, NotFound

AS_OF = "2026-12-10"
ROW_KEYS = ["rank", "action_id", "title", "problem", "evidence", "action", "owner_code", "owner_name", "priority", "due_date",
            "expected_impact", "kpi", "status", "task_id", "chips", "assignable"]
FIGURE_KEYS = {"key", "value", "unit", "kind", "label", "method", "caption"}


@pytest.fixture(scope="module")
def gt(test_db):
    return ac.top_actions("GT001", AS_OF, limit=20)


def find(rows, text):
    return next(r for r in rows if text in r["title"])


# ---------------------------------------------------------------- shape
def test_rows_have_exactly_the_sheets_keys_in_order(gt):
    assert gt and all(list(r) == ROW_KEYS for r in gt)
    for i, r in enumerate(gt, start=1):
        assert r["rank"] == i and r["priority"] == min(i, 5) and r["status"] == "Open" and r["task_id"] is None
        assert re.fullmatch(r"AC\d{6}", r["action_id"]) and r["due_date"] == "2026-12-14"
        assert FIGURE_KEYS == set(r["expected_impact"]) and r["kpi"] in (
            "not_working_share", "field_cost", "no_tse_outlets", "mjp_adherence", "month_end_forecast")
    assert len({r["action_id"] for r in gt}) == len(gt)


def test_the_default_limit_is_top_actions_n_and_limit_cuts_the_list(test_db):
    assert len(ac.top_actions("GT001", AS_OF)) == 5
    assert [r["rank"] for r in ac.top_actions("GT001", AS_OF, limit=2)] == [1, 2]
    assert len(ac.top_actions("GT001", AS_OF, limit=50)) == 7                # the day's candidates for the company; was 10 before the INVALID_DAY recency rule dropped 3


def put_setting(name, value):
    """Replace one CONFIG_THRESHOLD row (sql/05 seeds TOP_ACTIONS_N and INTERVENTION_RECOVERY_PCT, so delete first)."""
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = ?", [name])
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES (?, ?)", [name, value])


def test_a_table_value_changes_the_default_limit(fresh_db):
    put_setting("TOP_ACTIONS_N", "3")
    assert len(ac.top_actions("GT001", AS_OF)) == 3


@pytest.mark.parametrize("bad", [0, -1, "5", 2.5, True])
def test_a_limit_below_one_or_not_a_whole_number_is_bad_input(test_db, bad):
    with pytest.raises(BadInput):
        ac.top_actions("GT001", AS_OF, limit=bad)


def test_errors_match_block_a(test_db):
    with pytest.raises(NotFound):
        ac.top_actions("XX999", AS_OF)
    for code in ("RS004", "AS004", "TS004", "DS008"):
        with pytest.raises(NotAllowed):
            ac.top_actions(code, AS_OF)
    for bad in ("2026-13-45", "tomorrow"):
        with pytest.raises(BadInput):
            ac.top_actions("GT001", bad)


def test_no_completed_working_day_gives_an_empty_list(test_db):
    assert ac.top_actions("GT001", "2026-12-01") == [] and ac.top_actions("CH002", "2026-12-01", limit=3) == []


# ---------------------------------------------------------------- candidates
def test_one_action_per_person_and_the_other_list_as_separate_actions(test_db):
    ctx = ex.context("GT001", AS_OF)
    cands = ac.all_candidates(ac.environment("GT001", ctx))
    people = [c["subject"] for c in cands if c["kind"] == "person"]
    assert len(people) == len(set(people)) and {"TS004", "DS006", "DS004", "DS008"} <= set(people)
    keys = {(c["rule_code"], c["entity_code"]) for c in cands}
    assert ("OUTSIDE_APP_RATE", "DB002") in keys and ("RUNRATE_GAP", "CL001") in keys
    assert ("NO_MARKET_DAY_STREAK", "TS004") in keys and (ac.PATCH_RULE, "TS004") in keys       # TS004 has both


def test_pooled_role_signals_are_not_actions(test_db):
    cands = ac.all_candidates(ac.environment("GT001", ex.context("GT001", AS_OF)))
    assert not {c["entity_code"] for c in cands} & {"TSE", "DSR", "role"}
    assert all(c["kind"] in ("person", "cluster", "distributor", "patch") for c in cands)


def test_a_person_with_several_signals_is_one_action_with_also_flagged(gt):
    ts4 = find(gt, "Meet TS004")
    assert "also flagged: 15 of 84 planned visits made" in ts4["evidence"]
    ds8 = find(gt, "DS008")
    assert "also flagged: 38 of 133 visits invalid" in ds8["evidence"]
    assert "invalid visits on 8 Dec" in ds8["evidence"] and "invalid visits on 9 Dec" in ds8["evidence"]
    assert not re.search(r"invalid visits on [1-7] Dec", ds8["evidence"])             # older INVALID_DAY signals dropped by the recency rule
    assert sum("DS008" in r["title"] for r in gt) == 1


def test_evidence_of_the_ts004_action_states_the_audit_numbers(gt):
    ev = find(gt, "Meet TS004")["evidence"]
    for part in ("0 of 7 market days", "13 working days with no market day", "7 present-not-market days of 84 person-days",
                 "4 genuine visits on 9 Dec", "146 plan lines 'Office / review work' since 17 Nov, to 9 Dec"):
        assert part in ev


# ---------------------------------------------------------------- owners and assignable
def test_owners_follow_the_hierarchy(gt):
    expect = {"Meet TS004": "AS004", "Cover TS004": "AS004", "DB002": "AS002", "CL001": "CH001", "DS006": "TS003",
              "DS004": "TS002"}
    for text, owner in expect.items():
        assert find(gt, text)["owner_code"] == owner, text
    assert find(gt, "Meet TS004")["owner_name"] == "Meena Krishnan"


def test_ds008_owner_moves_one_up_because_ts004_is_the_subject_of_a_higher_action(gt):
    ds8, ts4 = find(gt, "DS008"), find(gt, "Meet TS004")
    assert ts4["rank"] < ds8["rank"] and ds8["owner_code"] == "AS004"                  # reports_to is TS004


def test_the_owner_is_not_moved_when_the_subject_action_ranks_lower():
    hier = {"D1": {"persona_name": "D", "reports_to": "T1"}, "T1": {"persona_name": "T", "reports_to": "A1"},
            "A1": {"persona_name": "A", "reports_to": None}}
    env = {"hier": hier}
    low_first = [{"kind": "person", "subject": "D1"}, {"kind": "person", "subject": "T1"}]
    ac.assign_owners(low_first, env)
    assert low_first[0]["owner"] == "T1" and low_first[1]["owner"] == "A1"              # T1 is above only for later rows
    high_first = [{"kind": "person", "subject": "T1"}, {"kind": "person", "subject": "D1"}]
    ac.assign_owners(high_first, env)
    assert high_first[1]["owner"] == "A1"


def test_assignable_means_the_owner_is_strictly_below_the_viewer(test_db):
    assert all(r["assignable"] for r in ac.top_actions("GT001", AS_OF, limit=20))
    ch1 = ac.top_actions("CH001", AS_OF, limit=20)
    cluster = find(ch1, "CL001")
    assert cluster["owner_code"] == "CH001" and cluster["assignable"] is False         # the viewer's own: "for CH001"
    assert all(r["assignable"] for r in ch1 if r is not cluster)


# ---------------------------------------------------------------- scope
def test_a_ch_sees_only_their_cluster(test_db):
    c2 = ac.top_actions("CH002", AS_OF, limit=20)
    text2 = " ".join(" ".join(str(r[k]) for k in ("title", "problem", "evidence", "action", "owner_code")) for r in c2)
    for other in ("CL001", "DB002", "DS002", "DS004", "TS001", "TS002", "CH001"):
        assert other not in text2
    for title in ("Cover TS004", "Meet TS004", "DS008", "DS006"):
        assert any(title in r["title"] for r in c2), title
    c1 = ac.top_actions("CH001", AS_OF, limit=20)
    text1 = " ".join(" ".join(str(r[k]) for k in ("title", "problem", "evidence", "action", "owner_code")) for r in c1)
    for other in ("CL002", "TS004", "DS008", "DS006", "CH002", "AS004"):
        assert other not in text1
    assert any("CL001" in r["title"] for r in c1) and any("DB002" in r["title"] for r in c1)


# ---------------------------------------------------------------- stable and pure
def test_two_calls_give_the_same_list_and_ids_do_not_depend_on_the_limit(test_db):
    a, b = ac.top_actions("GT001", AS_OF, limit=20), ac.top_actions("GT001", AS_OF, limit=20)
    assert a == b
    assert [r["action_id"] for r in ac.top_actions("GT001", AS_OF, limit=2)] == [r["action_id"] for r in a[:2]]


def test_the_id_is_a_stable_hash_of_as_of_rule_and_entity(gt):
    digest = int(hashlib.sha256(b"2026-12-10|NO_MARKET_DAY_STREAK|TS004").hexdigest(), 16) % 999_999 + 1
    assert find(gt, "Meet TS004")["action_id"] == f"AC{digest:06d}"


def test_a_different_day_gives_a_different_id(test_db):
    other = find(ac.top_actions("GT001", "2026-12-11", limit=20), "Meet TS004")["action_id"]
    assert other != find(ac.top_actions("GT001", AS_OF, limit=20), "Meet TS004")["action_id"]


def test_an_id_collision_is_resolved_deterministically(monkeypatch):
    class Fixed:
        def __init__(self, _data):
            pass

        def hexdigest(self):
            return "10"                                                              # every key hashes to 16 + 1

    monkeypatch.setattr(ac.hashlib, "sha256", Fixed)
    cands = [{"rule_code": "B", "entity_code": "X"}, {"rule_code": "A", "entity_code": "Y"}, {"rule_code": "A", "entity_code": "X"}]
    ids = ac.derive_ids("2026-12-10", cands)
    assert ids == {("A", "X"): "AC000017", ("A", "Y"): "AC000018", ("B", "X"): "AC000019"}
    assert ids == ac.derive_ids("2026-12-10", list(reversed(cands)))


def test_the_function_writes_nothing(test_db):
    before = db.query("SELECT COUNT(*) AS n FROM APP.TASKS")["n"][0], db.query("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS")["n"][0]
    ac.top_actions("GT001", AS_OF)
    after = db.query("SELECT COUNT(*) AS n FROM APP.TASKS")["n"][0], db.query("SELECT COUNT(*) AS n FROM APP.NOTIFICATIONS")["n"][0]
    assert before == after


# ---------------------------------------------------------------- ranking on hand-built candidates
def hand(rule, subject, impact=0.0, ratio=1.0, affected=1, total=10, owner0="BOSS", kind="person", **extra):
    return {"rule_code": rule, "entity_code": subject, "subject": subject, "kind": kind, "ratio": ratio, "has_ratio": True,
            "impact_value": impact, "affected": affected, "affected_total": total, "owner0": owner0, **extra}


def stub_env(days_left=10, month_days=20):
    hier = {s: {"reports_to": "BOSS"} for s in ("A", "B", "C", "D")}
    return {"days_left": days_left, "per": {"month_days": month_days}, "hier": hier, "people": {"BOSS": {}},
            "recovery": 0.5}


def test_scale_is_each_value_over_the_largest(test_db):
    assert ac.scale([2, 4, 0]) == [0.5, 1.0, 0.0] and ac.scale([0, 0]) == [0.0, 0.0] and ac.scale([]) == []


def test_score_is_the_weighted_sum_of_the_scaled_criteria(test_db):
    a, b = hand("ABSENT_DAYS", "A", impact=0, ratio=2.0), hand("ABSENT_DAYS", "B", impact=0, ratio=4.0)
    ac.score_candidates([a, b], stub_env())
    # severity 0.5 / 1; urgency, affected, feasibility and evidence equal (1 each); recoverability 0 (a past event); impact 0
    assert a["score"] == pytest.approx(20 * 0.5 + 15 * 1 + 0 + 10 * 1 + 10 * 1 + 5 * 1)
    assert b["score"] == pytest.approx(20 * 1.0 + 15 * 1 + 0 + 10 * 1 + 10 * 1 + 5 * 1)


def test_impact_severity_urgency_recoverability_affected_feasibility_and_evidence_each_move_the_score(test_db):
    base = hand("ADHERENCE_FLOOR", "A", impact=100, ratio=2.0, affected=1)
    other = hand("RUNRATE_GAP", "B", impact=50, ratio=4.0, affected=5, owner0="NOBODY", kind="cluster")
    ac.score_candidates([base, other], stub_env(days_left=10, month_days=20))
    exp_base = 25 * 1 + 20 * 0.5 + 15 * 1 + 15 * 1 + 10 * (0.1 / 0.5) + 10 * 1 + 5 * 1
    exp_other = 25 * 0.5 + 20 * 1 + 15 * 1 + 15 * 1 + 10 * 1 + 10 * 0 + 5 * 0.5
    assert base["score"] == pytest.approx(exp_base) and other["score"] == pytest.approx(exp_other)


def test_an_accruing_rule_has_the_top_urgency_and_a_month_end_rule_less(test_db):
    streak = hand("NO_MARKET_DAY_STREAK", "A")
    month_end = hand("OUTSIDE_APP_RATE", "B")
    ac.score_candidates([streak, month_end], stub_env(days_left=3))
    assert streak["score"] - month_end["score"] == pytest.approx(15 * (1 - (1 / 4)))        # urgency 1 vs 1/(1+3), scaled by 1


def test_a_none_breach_ratio_counts_as_the_largest_finite_one(test_db):
    zero, big = hand("ADHERENCE_FLOOR", "A", ratio=None), hand("ADHERENCE_FLOOR", "B", ratio=3.0)
    ac.score_candidates([zero, big], stub_env())
    assert zero["score"] == pytest.approx(big["score"])


def test_the_weights_are_the_signed_ones_and_come_from_settings(test_db, monkeypatch):
    assert {k: ex.value_of(n) for k, n in ac.WEIGHTS.items()} == {
        "impact": 25, "severity": 20, "urgency": 15, "recoverability": 15, "affected": 10, "feasibility": 10, "evidence": 5}
    monkeypatch.setattr(ac.ex, "value_of", lambda name: 1000.0 if name == "TOP_ACTIONS_W_IMPACT" else 0.0)
    a, b = hand("ABSENT_DAYS", "A", impact=10), hand("ABSENT_DAYS", "B", impact=20)
    ac.score_candidates([a, b], stub_env())
    assert (a["score"], b["score"]) == (500.0, 1000.0)


def test_ties_break_by_due_date_then_action_id(test_db):
    x = {"rule_code": "R", "entity_code": "X", "score": 5.0}
    y = {"rule_code": "R", "entity_code": "Y", "score": 5.0}
    z = {"rule_code": "R", "entity_code": "Z", "score": 5.0, "due_date": "2026-12-11"}
    top = {"rule_code": "R", "entity_code": "W", "score": 9.0}
    ids = {("R", "X"): "AC000002", ("R", "Y"): "AC000001", ("R", "Z"): "AC000009", ("R", "W"): "AC000008"}
    got = [c["entity_code"] for c in ac.order([x, y, z, top], ids, "2026-12-14")]
    assert got == ["W", "Z", "Y", "X"]                                           # score, then the earlier due date, then id


def test_changing_a_weight_in_the_table_changes_the_order(fresh_db):
    for name in ac.WEIGHTS.values():
        db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES (?, ?)", [name, "1000" if name.endswith("SEVERITY") else "0"])
    top2 = ac.top_actions("GT001", AS_OF, limit=2)
    assert len(top2) == 2 and all("TS004" in r["title"] for r in top2)               # breach ratio 2.6 is the largest


def test_the_patch_action_has_the_severity_of_its_tses_headline_signal(test_db):
    cands = ac.all_candidates(ac.environment("GT001", ex.context("GT001", AS_OF)))
    ac.score_candidates(cands, ac.environment("GT001", ex.context("GT001", AS_OF)))
    patch = next(c for c in cands if c["rule_code"] == ac.PATCH_RULE)
    streak = next(c for c in cands if c["rule_code"] == "NO_MARKET_DAY_STREAK")
    assert patch["severity_raw"] == streak["severity_raw"] == 2.6


# ---------------------------------------------------------------- expected impact
def test_expected_impact_figures(gt):
    ts4 = find(gt, "Meet TS004")["expected_impact"]
    assert (ts4["key"], ts4["value"], ts4["kind"], ts4["label"]) == ("field_cost_no_market_work", 17_500, "ESTIMATE", "ESTIMATE")
    assert "7 present-not-market person-days x 2,500 (DEMO value)" == ts4["method"]
    patch = find(gt, "Cover TS004")["expected_impact"]
    assert (patch["key"], patch["value"], patch["kind"]) == ("secondary_sales_at_risk", 63_984, "ESTIMATE")
    assert "1,066,401 A-class potential x 0.6 x 0.10 (DEMO values), per month" == patch["method"]
    gap = find(gt, "CL001")["expected_impact"]
    assert gap["kind"] == "ESTIMATE" and gap["key"] == "gap_to_target" and abs(gap["value"] - 728_401) <= 5
    out = find(gt, "DB002")["expected_impact"]
    assert (out["key"], out["value"], out["kind"], out["label"], out["method"]) == ("outside_app_invoice_value", 99_651, "FACT", None, None)
    for r in gt:
        fig = r["expected_impact"]
        assert (fig["label"] == "ESTIMATE") == (fig["kind"] == "ESTIMATE") and (fig["method"] is not None) == (fig["kind"] == "ESTIMATE")


# ---------------------------------------------------------------- chips
def evidence_numbers(row) -> list:
    """Numbers an action's chips may print: its evidence, its expected impact, and the pts chip's computed number."""
    nums = numbers_in_text(row["evidence"]) + [float(row["expected_impact"]["value"])]
    m = re.search(r"(\d+) present-not-market days of (\d+) person-days", row["evidence"])
    if m:
        nums.append(round(int(m[1]) * 0.5 / int(m[2]) * 100, 1))
    return nums


@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002"])
def test_every_chip_passes_the_number_guard_against_its_own_evidence(test_db, viewer):
    for r in ac.top_actions(viewer, AS_OF, limit=20):
        assert 1 <= len(r["chips"]) <= 3 and all(set(c) == {"text", "kind"} for c in r["chips"])
        for c in r["chips"]:
            assert c["kind"] in ("FACT", "ESTIMATE") and (c["kind"] == "ESTIMATE") == c["text"].startswith("ESTIMATE: ")
            assert unknown_numbers(c["text"], evidence_numbers(r)) == [], (r["title"], c)


def test_the_guard_rejects_a_chip_with_an_invented_number(gt):
    row = find(gt, "Meet TS004")
    assert unknown_numbers("99 working days with no market day", evidence_numbers(row)) == [99]


def test_the_ts004_chips_are_the_signed_example(gt):
    assert find(gt, "Meet TS004")["chips"] == [{"text": "Biggest gap", "kind": "FACT"},
                                                {"text": "13 working days with no market day", "kind": "FACT"},
                                                {"text": "ESTIMATE: -4.2 pts if half recover", "kind": "ESTIMATE"}]
    assert find(gt, "Cover TS004")["chips"] == [{"text": "40 A-class outlets", "kind": "FACT"},
                                                 {"text": "16 of 250 outlets reached", "kind": "FACT"},
                                                 {"text": "ESTIMATE: 63,984 a month at risk", "kind": "ESTIMATE"}]


def test_biggest_gap_is_on_exactly_one_action_the_largest_breach_ratio(gt):
    flagged = [r for r in gt if {"text": "Biggest gap", "kind": "FACT"} in r["chips"]]
    assert [r["title"] for r in flagged] == ["Meet TS004 about the days without market work"]      # 2.6 beats DB002's 2.08


def test_the_patch_action_never_gets_biggest_gap(test_db):
    for viewer in ("GT001", "CH002"):
        assert "Biggest gap" not in [c["text"] for c in find(ac.top_actions(viewer, AS_OF, limit=20), "Cover TS004")["chips"]]


def test_chips_per_rule_code(gt):
    texts = lambda title: [c["text"] for c in find(gt, title)["chips"]]
    assert texts("CL001") == ["ESTIMATE: run rate 10.8% under target", "7 of 22 working days done"]
    assert texts("DB002") == ["10.4% billed outside the app", "limit 5%"]
    assert texts("DS006") == ["3 absent days", "3 days in a row"]
    assert texts("Fix DS008") == ["95 of 166 planned visits made", "57.2% against a 70% minimum"]
    assert find(gt, "CL001")["chips"][0]["kind"] == "ESTIMATE"


def test_a_one_day_absence_has_no_in_a_row_chip():
    nums = {"absent_days": 2, "longest_run": 1}
    sig = {"signal_code": "ABSENT_DAYS", "numbers": nums}
    assert ac.chips_for(sig, {"sig": {}}) == [("2 absent days", "FACT")]


def test_invalid_share_and_invalid_day_chips(test_db):
    env = ac.environment("GT001", ex.context("GT001", AS_OF))
    share = {"signal_code": "INVALID_SHARE", "numbers": {"invalid": 38, "visits": 133}}
    day = {"signal_code": "INVALID_DAY", "numbers": {"invalid_visits": 8}}
    assert ac.chips_for(share, env) == [("38 of 133 visits invalid", "FACT"), ("28.6% against a 5% limit", "FACT")]
    assert ac.chips_for(day, env) == [("8 invalid visits in one day", "FACT"), ("escalates at 2", "FACT")]


def test_the_pts_chip_follows_the_scope_and_the_recovery_setting(test_db, fresh_db):
    ch2 = find(ac.top_actions("CH002", AS_OF, limit=20), "Meet TS004")
    assert ch2["chips"][2]["text"] == "ESTIMATE: -8.3 pts if half recover"              # 7 x 0.5 / 42 person-days of CL002
    put_setting("INTERVENTION_RECOVERY_PCT", "0.3")
    gt = find(ac.top_actions("GT001", AS_OF, limit=20), "Meet TS004")
    assert gt["chips"][2] == {"text": "ESTIMATE: -2.5 pts if 30% recover", "kind": "ESTIMATE"}


# ---------------------------------------------------------------- wording and settings
def test_texts_name_no_table_view_or_all_time_count(gt):
    blob = json.dumps(gt)
    assert not re.search(r"\b(CORE|APP)\.|\bV_[A-Z_]+|(?i:HIERARCHY_MASTER|VISIT_LOG|JOURNEY_PLAN|\bSELECT\b|all time)", blob)


def test_the_due_date_follows_the_setting(fresh_db):
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('TOP_ACTIONS_DUE_DAYS', '1')")
    assert {r["due_date"] for r in ac.top_actions("GT001", AS_OF, limit=20)} == {"2026-12-11"}


# ---------------------------------------------------------------- the committed real sample for the CH screen
def test_the_ch002_sample_is_the_real_output_and_names_no_table_or_view(test_db):
    raw = (Path(__file__).resolve().parent.parent / "docs" / "samples" / "top_actions_CH002.json").read_text(encoding="utf-8")
    assert json.loads(raw) == json.loads(json.dumps(ac.top_actions("CH002", AS_OF)))      # regenerate the file if the figures change
    assert not re.search(r"\b(CORE|APP)\.|\bV_[A-Z_]+|(?i:HIERARCHY_MASTER|VISIT_LOG|JOURNEY_PLAN|ATTENDANCE_LOG|INVOICE_LINE|"
                         r"OUTLET_MASTER|CONFIG_THRESHOLD|\bSELECT\b)", raw)


# ---------------------------------------------------------------- INVALID_DAY recency (ESCALATION_HOURS 48 = 2 whole calendar days)
def invalid_day_titles(viewer, as_of):
    return [r["title"] for r in ac.top_actions(viewer, as_of, limit=50) if "invalid visits on" in r["title"]]


def test_invalid_day_is_kept_only_within_escalation_hours_of_as_of(test_db):
    assert invalid_day_titles("GT001", "2026-12-10") == []                           # latest INVALID_DAY of the company: 7 Dec (3 days)
    assert invalid_day_titles("CH002", "2026-12-10") == []                           # DS005 on 4 Dec
    assert invalid_day_titles("CH001", "2026-12-10") == []                           # DS002 on 1 Dec, DS003 on 7 Dec
    assert invalid_day_titles("CH001", "2026-12-14") == []


def test_invalid_day_recency_boundary_is_two_days_and_period_end_is_a_date(test_db):
    from datetime import date
    sig = {"period_end": "2026-12-07"}
    assert ac.invalid_day_is_recent(sig, date(2026, 12, 9)) and not ac.invalid_day_is_recent(sig, date(2026, 12, 10))
    assert ac.invalid_day_is_recent({"period_end": date(2026, 12, 7)}, date(2026, 12, 7))


def test_invalid_day_recency_reads_escalation_hours_from_the_table(fresh_db):
    from datetime import date
    sig = {"period_end": "2026-12-07"}
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'ESCALATION_HOURS'")
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('ESCALATION_HOURS', '96')")
    assert ac.invalid_day_is_recent(sig, date(2026, 12, 11)) and not ac.invalid_day_is_recent(sig, date(2026, 12, 12))
    assert any("invalid visits on 7 Dec" in t for t in invalid_day_titles("CH001", "2026-12-10"))   # 3 days old, within 96 h


def test_dropping_stale_invalid_day_leaves_fewer_than_five_for_ch001_and_ch002_not_padded(test_db):
    assert [len(ac.top_actions(v, AS_OF)) for v in ("GT001", "CH001", "CH002")] == [5, 3, 4]


def test_patch_action_title_has_no_this_week(test_db):
    for as_of in (AS_OF, "2026-12-14"):
        titles = [r["title"] for r in ac.top_actions("CH002", as_of, limit=50)]
        assert "Cover TS004's 40 A-class outlets first" in titles and not any("this week" in t for t in titles)


def test_due_date_rule_is_unchanged_as_of_plus_two_working_days(test_db):
    assert {r["due_date"] for r in ac.top_actions("CH002", AS_OF)} == {"2026-12-14"}
    assert {r["due_date"] for r in ac.top_actions("CH002", "2026-12-14")} == {"2026-12-16"}


def test_the_run_rate_action_is_in_ch001s_top_five_on_10_dec(test_db):
    assert ac.top_actions("CH001", AS_OF)[0]["title"] == "Recover the CL001 month-end gap"


def test_also_flagged_counts_the_rest_as_and_n_more_when_nothing_is_dropped_for_age(fresh_db):
    db.execute("DELETE FROM CORE.CONFIG_THRESHOLD WHERE param_name = 'ESCALATION_HOURS'")
    db.execute("INSERT INTO CORE.CONFIG_THRESHOLD (param_name, value) VALUES ('ESCALATION_HOURS', '9999')")
    ds8 = find(ac.top_actions("GT001", AS_OF, limit=20), "DS008")
    assert "also flagged: 38 of 133 visits invalid" in ds8["evidence"] and re.search(r"; and \d+ more", ds8["evidence"])
