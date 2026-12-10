"""ai/metrics.py: the certified metrics layer. Real numbers from the demo data (a private copy of data/srtm.duckdb, read only);
the model is always a stub. Hand-verified values: DS008 71 missed of 166, DS004 4 late days, DS008 41 of 144 invalid,
AS003 area invoiced value 735,851."""
import re
import shutil
from pathlib import Path

import pytest

from ai import ask, llm, metrics
from core import db
from engine import kpi
from engine.errors import AIError

SOURCE = Path(__file__).resolve().parent.parent / "data" / "srtm.duckdb"
pytestmark = pytest.mark.skipif(not SOURCE.exists(), reason="data/srtm.duckdb is not built")


@pytest.fixture(autouse=True)
def private_db(tmp_path, monkeypatch):
    """A private copy of the demo database, so nothing here can touch data/srtm.duckdb."""
    db.close()
    copy = tmp_path / "metrics.duckdb"
    shutil.copy(SOURCE, copy)
    monkeypatch.setattr(db, "duckdb_path", lambda: copy)
    yield
    db.close()


def run(viewer, **plan):
    return metrics.run_spec(metrics.validate_spec(plan), viewer)


# ---------------------------------------------------------------- the hand-verified numbers
def test_ds008_missed_outlets_71_of_166():
    r = run("GT001", metric="missed_outlets", filters={"persona_code": ["DS008"]})
    assert r["table"] == [{"missed_outlets": 71, "planned": 166, "genuine": 95}]
    assert r["tier"] == "certified" and r["source"] == "metric:missed_outlets"


def test_ds004_late_starts_4():
    r = run("GT001", metric="late_starts", filters={"persona_code": ["DS004"]})
    assert r["table"] == [{"late_starts": 4}] and r["tier"] == "certified"


def test_ds008_invalid_41_of_144():
    r = run("GT001", metric="invalid_pct", filters={"persona_code": ["DS008"]})
    assert r["table"] == [{"invalid_pct": 28.5, "invalid_visits": 41, "visits": 144}]
    assert r["tier"] == "certified"


def test_as003_area_invoiced_value_735851():
    r = run("AS003", metric="invoiced_value")
    assert r["table"] == [{"invoiced_value": 735851}] and r["tier"] == "certified"


# ---------------------------------------------------------------- agrees with the dashboard code (a different implementation)
def test_score_matches_kpi_summary_for_every_person():
    r = run("GT001", metric="score", group_by=["person"])
    assert r["tier"] == "certified" and r["table"]
    for row in r["table"]:
        card = kpi.kpi_summary("GT001", row["persona_code"])
        assert abs(row["score_pct"] - round(100 * card["score_pct"], 1)) < 0.11, row


def test_own_score_without_group_by():
    r = run("AS003", metric="score")
    assert len(r["table"]) == 1 and r["tier"] == "certified"
    assert abs(r["table"][0]["score_pct"] - round(100 * kpi.kpi_summary("AS003")["score_pct"], 1)) < 0.11


def test_outlets_left_matches_today_progress():
    t = kpi.today_progress("AS003")
    r = run("AS003", metric="outlets_left")
    assert r["table"][0]["planned"] == t["planned_today"] and r["table"][0]["genuine"] == t["genuine_today"]
    assert r["table"][0]["outlets_left"] == max(t["planned_today"] - t["genuine_today"], 0) and r["tier"] == "certified"


def test_missed_last_week_matches_the_intent_table():
    from ai import intents_more
    intent = intents_more.windowed("how many outlets did my team miss last week", "GT001")
    r = run("GT001", metric="missed_outlets", window="last_week")
    said = re.search(r"missed (\d+) of (\d+) planned", intent["answer"])
    assert said and r["tier"] == "certified"
    assert (r["table"][0]["missed_outlets"], r["table"][0]["planned"]) == (int(said.group(1)), int(said.group(2)))


def test_overdue_tasks_matches_the_intent():
    from ai import intents_more
    text, rows = intents_more.overdue_tasks("GT001", "overdue tasks")
    r = run("GT001", metric="overdue_tasks")
    assert r["tier"] == "certified"
    assert (r["table"][0]["overdue_tasks"] if r["table"] else 0) == len(rows)


# ---------------------------------------------------------------- every metric, every group_by
CASES = [(name, dim) for name, m in metrics.CATALOGUE.items() for dim in m.dims]


@pytest.mark.parametrize("name, dim", CASES, ids=[f"{n}|{d}" for n, d in CASES])
def test_every_metric_and_dimension_reconciles(name, dim):
    window = {"month": "this_month"}.get(metrics.CATALOGUE[name].window)
    r = run("GT001", metric=name, group_by=[dim], **({"window": window} if window else {}))
    assert r["reconciliation"]["checks"], "nothing was compared"
    assert r["tier"] == "certified", [c for c in r["reconciliation"]["checks"] if not c["ok"]][:3]


def test_catalogue_is_complete():
    need = {"score", "completion_pct", "missed_outlets", "invalid_visits", "invalid_pct", "late_starts", "absent_days", "leave_days",
            "invoiced_value", "bills", "visits", "outlets_left", "overdue_tasks"}
    assert need <= set(metrics.CATALOGUE)
    for m in metrics.CATALOGUE.values():
        assert m.definition and m.formula and m.grain and m.dims and m.filters and m.recon in metrics.RECONCILERS, m.name
        assert m.name in metrics.catalogue_text()


# ---------------------------------------------------------------- scope and SQL safety
def test_other_teams_people_are_invisible():
    r = run("AS003", metric="missed_outlets", filters={"persona_code": ["DS008"]})        # DS008 is not in AS003's team
    assert r["table"] == [] and "No data" in r["answer"]


def test_a_dsr_sees_only_themselves():
    r = run("DS005", metric="invalid_visits", group_by=["person"])
    assert {x["persona_code"] for x in r["table"]} <= {"DS005"}


def test_sql_is_fixed_text_with_bound_values_and_wrapped_in_vscope():
    spec = metrics.validate_spec({"metric": "invalid_visits", "group_by": ["person"], "filters": {"persona_code": ["DS008", "DS004"]}})
    sql, params = metrics.build_sql(spec, "GT001")
    assert sql.count("?") == len(params) and "DS008" not in sql and "2026-12" not in sql
    scoped, shadow = ask.scope_sql(sql, "GT001")
    assert scoped.startswith("WITH ") and "V_SCOPE" in scoped and shadow and "GT001" not in scoped
    names = re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z_.]+)", sql)
    assert set(names) <= set(ask.VIEWS) | {"APP.TASKS"}
    assert sql.rstrip().endswith("LIMIT 200")


@pytest.mark.parametrize("bad", [
    {"metric": "does_not_exist"}, {"metric": "visits", "group_by": ["beat"]}, {"metric": "visits", "group_by": ["person", "person"]},
    {"metric": "visits", "filters": {"tse_code": ["TS003"]}}, {"metric": "visits", "filters": {"persona_code": ["DS008' OR '1'='1"]}},
    {"metric": "visits", "filters": {"role": ["BOSS"]}}, {"metric": "invoiced_value", "window": "last_week"},
    {"metric": "score", "window": "last_week"}, {"metric": "visits", "window": "next year"}, {"metric": "visits", "window": {"from": "2026-12-09", "to": "2026-12-01"}},
    {"metric": "outlets_left", "window": "last_month"}, "not a dict",
], ids=lambda d: str(d)[:40])
def test_bad_plans_are_rejected(bad):
    with pytest.raises(metrics.MetricRejected):
        metrics.validate_spec(bad)


def test_windows_use_the_demo_clock():
    assert metrics.resolve_window("this_week", "day")[1:] == (metrics.date(2026, 12, 7), metrics.date(2026, 12, 10))
    assert metrics.resolve_window("last_week", "day")[1:] == (metrics.date(2026, 11, 30), metrics.date(2026, 12, 6))
    assert metrics.resolve_window("last month", "day")[1:] == (metrics.date(2026, 11, 1), metrics.date(2026, 11, 30))
    assert metrics.resolve_window({"month": "2026-10"}, "month")[1:] == (metrics.date(2026, 10, 1), metrics.date(2026, 10, 31))
    assert metrics.resolve_window(None, "day")[1:] == (metrics.date(2026, 12, 1), metrics.date(2026, 12, 10))


# ---------------------------------------------------------------- certified only when reconciled
def test_a_wrong_number_is_not_certified(monkeypatch):
    real = metrics.RECONCILERS["attendance"]

    def off_by_one(spec, viewer):
        return {c: {**v, "late_starts": v["late_starts"] + 1} for c, v in real(spec, viewer).items()}
    monkeypatch.setitem(metrics.RECONCILERS, "attendance", off_by_one)
    spec = metrics.validate_spec({"metric": "late_starts", "filters": {"persona_code": ["DS004"]}})
    r = metrics.run_spec(spec, "GT001")
    assert r["tier"] == "model" and not r["reconciliation"]["ok"]
    assert [c for c in r["reconciliation"]["checks"] if not c["ok"]][0]["raw_value"] == 5


# ---------------------------------------------------------------- the flag and the model call (stubbed)
def stub(monkeypatch, reply):
    calls = []

    def fake(prompt, system=None):
        calls.append(prompt)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(llm, "complete", fake)
    return calls


def test_off_by_default_and_no_model_call(monkeypatch):
    monkeypatch.delenv("METRICS_LAYER", raising=False)
    calls = stub(monkeypatch, '{"metric": "visits"}')
    assert metrics.enabled() is False and metrics.answer("GT001", "how many visits") is None and calls == []


def test_flag_on_gives_a_certified_answer(monkeypatch):
    monkeypatch.setenv("METRICS_LAYER", "on")
    calls = stub(monkeypatch, '```json\n{"metric": "missed_outlets", "group_by": [], "filters": {"persona_code": ["DS008"]}, "window": "this_month"}\n```')
    r = metrics.answer("GT001", "how many outlets did DS008 miss this month?")
    assert metrics.enabled() and len(calls) == 1
    assert r["tier"] == "certified" and r["source"] == "metric:missed_outlets" and r["table"][0]["missed_outlets"] == 71
    assert "71" in r["answer"] and r["metric"]["metric"] == "missed_outlets" and "V_SCOPE" in r["sql"]


@pytest.mark.parametrize("reply, reason", [
    ('{"metric": null}', "no_metric"), ("I think it is about visits", "bad_json"), ("{broken json", "bad_json"),
    ('{"metric": "weather"}', "rejected"), ('{"metric": "visits", "window": "someday"}', "rejected"),
])
def test_unusable_plans_fall_back(monkeypatch, reply, reason):
    stub(monkeypatch, reply)
    plan = metrics.plan_metric("anything", "GT001")
    assert plan.spec is None and plan.reason == reason


def test_llm_error_falls_back(monkeypatch):
    monkeypatch.setenv("METRICS_LAYER", "on")
    stub(monkeypatch, AIError("down"))
    assert metrics.plan_metric("x", "GT001").reason == "llm_error" and metrics.answer("GT001", "x") is None


def test_mismatch_falls_back_to_the_free_path(monkeypatch):
    monkeypatch.setenv("METRICS_LAYER", "on")
    stub(monkeypatch, '{"metric": "late_starts"}')
    monkeypatch.setitem(metrics.RECONCILERS, "attendance", lambda spec, viewer: {"DS004": {"late_starts": 99.0}})
    assert metrics.answer("GT001", "late starts") is None
    assert metrics.answer("GT001", "late starts", fallback_on_mismatch=False)["tier"] == "model"


def test_after_day_close_today_counts_as_completed():
    before = run("GT001", metric="missed_outlets")["table"][0]["planned"]
    db.execute("UPDATE CORE.CONFIG_THRESHOLD SET value = '2026-12-10 19:30:00' WHERE param_name = 'DEMO_NOW'")
    r = run("GT001", metric="missed_outlets")
    assert r["table"][0]["planned"] > before and r["tier"] == "certified"      # the view path and the raw path agree on the cut-off


def test_tier_of_each_source():
    assert [metrics.tier_of(x) for x in ("intent:sales", "metric:score", "sql", "rag:docs/policies/geofence.md", None, "no_data")] == [
        "certified", "certified", "model", "guide", "none", "none"]


# ---------------------------------------------------------------- double counting on the real data (GT001, December 2026)
def _free(sql, viewer="GT001"):
    scoped, params = ask.scope_sql(ask.validate_sql(sql), viewer)
    return db.query(scoped, params).iloc[0, 0]


def test_summing_v_kpi_sales_for_a_leader_counts_every_level():
    from ai import fit
    wrong_sql = "SELECT SUM(invoiced_value) AS total_sales FROM V_KPI_SALES WHERE is_current_month = TRUE"
    right_sql = wrong_sql + " AND role = 'DSR'"
    wrong, right = _free(wrong_sql), _free(right_sql)
    assert round(wrong, 2) == 24235747.80 and round(right, 2) == 4039291.30        # 6.0 times too high
    assert abs(right - _free("SELECT SUM(invoiced_value) FROM V_SALES_MTD WHERE month_start = DATE '2026-12-01'")) < 0.01
    assert metrics.run_spec(metrics.validate_spec({"metric": "invoiced_value"}), "GT001")["table"] == [{"invoiced_value": 4039291}]
    assert fit.rollup_problems(wrong_sql) and not fit.rollup_problems(right_sql)


@pytest.mark.parametrize("view, column, extra, wrong, right", [
    ("V_KPI_SUMMARY", "genuine_visits", "", 6534, 1089), ("V_KPI_QUALITY", "invalid", "", 384, 64),
    ("V_KPI_TODAY", "planned_today", "", 1290, 215), ("V_KPI_DAILY", "planned", " AND plan_date = DATE '2026-12-09'", 924, 154),
])
def test_other_rollup_views_double_count_too(view, column, extra, wrong, right):
    assert _free(f"SELECT SUM({column}) FROM {view} WHERE 1 = 1{extra}") == wrong
    dsr = f"persona_code IN (SELECT persona_code FROM V_SCOPE WHERE role = 'DSR')"
    assert _free(f"SELECT SUM({column}) FROM {view} WHERE {dsr}{extra}") == right


# ---------------------------------------------------------------- the audit of every view the AI reads (GT001, local demo data)
def _raw(sql):
    return round(float(db.query(sql).iloc[0, 0]), 2)


IN_SCOPE = "JOIN APP.V_SCOPE s ON s.persona_code = {c} WHERE s.viewer_code = 'GT001'"
INDEPENDENT_VIEWS = [      # (view query through the scoped path, expected, the same number from the raw tables)
    ("SELECT SUM(planned) FROM V_DSR_DAY", 14133, "SELECT COUNT(*) FROM CORE.JOURNEY_PLAN j " + IN_SCOPE.format(c="j.persona_code")
     + " AND j.role = 'DSR' AND j.visit_status <> 'Removed' AND j.persona_code IN (SELECT persona_code FROM CORE.PLAN_HEADER)"),
    ("SELECT SUM(genuine_visits) FROM V_TSE_DAY", 2518, "SELECT COUNT(*) FROM CORE.VISIT_LOG j " + IN_SCOPE.format(c="j.persona_code") + " AND j.role = 'TSE' AND j.is_genuine = TRUE"),
    ("SELECT SUM(items_total) FROM V_TEAM_CHECKLIST", 2127, "SELECT COUNT(*) FROM APP.DAILY_CHECKLIST j " + IN_SCOPE.format(c="j.persona_code")),
    ("SELECT SUM(invoiced_value) FROM V_SALES_MTD WHERE month_start = DATE '2026-12-01'", 4039291.3,
     "SELECT SUM(i.line_value) FROM CORE.INVOICE_LINE i " + IN_SCOPE.format(c="i.dsr_code") + " AND i.invoice_date >= DATE '2026-12-01'"),
    # the demo database is built from the CSVs and has no open check-in (14,071 visits); an open check-in appears only after a demo check-in
    ("SELECT SUM(visits) FROM V_VISIT_QUALITY", 14071, "SELECT COUNT(*) FROM CORE.VISIT_LOG j " + IN_SCOPE.format(c="j.persona_code")),
    ("SELECT SUM(planned_outlets) FROM V_KPI_AREA", 1000, "SELECT SUM(planned_outlet_count) FROM CORE.BEAT_MASTER"),
    ("SELECT COUNT(*) FROM V_KPI_ATTENDANCE", 816, "SELECT COUNT(*) FROM CORE.ATTENDANCE_LOG j " + IN_SCOPE.format(c="j.persona_code")),
    ("SELECT SUM(present_days + absent_days + leave_days) FROM V_KPI_ATTENDANCE_MTD", 96,
     "SELECT COUNT(*) FROM CORE.ATTENDANCE_LOG j " + IN_SCOPE.format(c="j.persona_code") + " AND j.att_date >= DATE '2026-12-01'"),
    ("SELECT SUM(received_total) FROM V_KPI_ESCALATION_COUNTS", 28, "SELECT COUNT(*) FROM APP.ESCALATION_LOG"),
    ("SELECT COUNT(*) FROM V_SCOPE", 23, "SELECT COUNT(*) FROM CORE.HIERARCHY_MASTER"),
]


@pytest.mark.parametrize("view_sql, expected, raw_sql", INDEPENDENT_VIEWS, ids=[v.split(" FROM ")[1].split()[0] for v, _, _ in INDEPENDENT_VIEWS])
def test_independent_views_sum_to_the_raw_truth(view_sql, expected, raw_sql):
    from ai import fit
    assert round(float(_free(view_sql)), 2) == expected == _raw(raw_sql)
    assert fit.rollup_problems(view_sql) == []


ROLLUP_AUDIT = [          # (view query over ALL rows, wrong total, the true total, where the truth comes from)
    ("SELECT SUM(invoiced_value) FROM V_KPI_SALES WHERE is_current_month = TRUE", 24235747.8, 4039291.3,
     "SELECT SUM(i.line_value) FROM CORE.INVOICE_LINE i " + IN_SCOPE.format(c="i.dsr_code") + " AND i.invoice_date >= DATE '2026-12-01'"),
    ("SELECT SUM(genuine_visits) FROM V_KPI_SUMMARY", 6534, 1089,
     "SELECT SUM(genuine_visits) FROM APP.V_DSR_DAY WHERE plan_date >= DATE '2026-12-01' AND is_working_day"),
    ("SELECT SUM(genuine_visits) FROM V_KPI_BY_REPORT", 5445, 1089,
     "SELECT SUM(genuine_visits) FROM APP.V_DSR_DAY WHERE plan_date >= DATE '2026-12-01' AND is_working_day"),
    ("SELECT SUM(invalid) FROM V_KPI_QUALITY", 384, 64,
     "SELECT COUNT(*) FROM CORE.VISIT_LOG WHERE role = 'DSR' AND is_genuine = FALSE AND visit_date >= DATE '2026-12-01'"),
    ("SELECT SUM(planned_today) FROM V_KPI_TODAY", 1290, 215, "SELECT SUM(planned) FROM APP.V_DSR_DAY WHERE plan_date = DATE '2026-12-10' AND is_working_day"),
    ("SELECT SUM(planned) FROM V_KPI_DAILY WHERE plan_date = DATE '2026-12-09'", 924, 154,
     "SELECT SUM(planned) FROM APP.V_DSR_DAY WHERE plan_date = DATE '2026-12-09' AND is_working_day"),
    ("SELECT SUM(open_tasks) FROM V_KPI_OPEN", 46, 9, "SELECT COUNT(*) FROM APP.TASKS t " + IN_SCOPE.format(c="t.assigned_to") + " AND t.status <> 'Done'"),
]


@pytest.mark.parametrize("view_sql, wrong, right, raw_sql", ROLLUP_AUDIT, ids=[v.split(" FROM ")[1].split()[0] for v, _, _, _ in ROLLUP_AUDIT])
def test_rollup_views_double_count_and_the_detector_sees_it(view_sql, wrong, right, raw_sql):
    from ai import fit
    assert round(float(_free(view_sql)), 2) == wrong and _raw(raw_sql) == right
    assert fit.rollup_problems(view_sql)


def test_v_kpi_open_dsr_rows_are_not_the_fix():
    """Leaders hold tasks of their own: DSR rows give 5, the GT001 row and the raw tables give 9."""
    assert _free("SELECT SUM(open_tasks) FROM V_KPI_OPEN WHERE role = 'DSR'") == 5
    assert _free("SELECT open_tasks FROM V_KPI_OPEN WHERE persona_code = 'GT001'") == 9
    assert _raw("SELECT COUNT(*) FROM APP.TASKS WHERE status <> 'Done'") == 9


def test_v_kpi_outlets_is_dsr_only_and_not_readable_by_the_sql_writer():
    assert "V_KPI_OUTLETS" not in ask.VIEWS
    db.execute(re.search(r"CREATE OR REPLACE VIEW APP\.V_KPI_OUTLETS.*?;", (SOURCE.parent.parent / "sql" / "04_kpi_views.sql").read_text(encoding="utf-8"), re.S).group(0).rstrip(";"))
    assert _raw("SELECT COUNT(*) FROM APP.V_KPI_OUTLETS o JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = o.persona_code WHERE h.role <> 'DSR'") == 0
    assert _raw("SELECT SUM(outlets) FROM APP.V_KPI_OUTLETS") == _raw("SELECT COUNT(*) FROM CORE.OUTLET_MASTER") == 1000
