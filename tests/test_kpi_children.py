"""kpi_children: hierarchy drill-down. Runs on a private copy of data/srtm.duckdb (the real file is only read)."""
import shutil
from pathlib import Path

import pytest

from core import db
from engine import kpi
from engine._util import config_value, fetch
from engine.errors import NotAllowed, NotFound

REAL = Path(__file__).resolve().parents[1] / "data" / "srtm.duckdb"
NEXT_LEVEL = {"GT": "CH", "CH": "RSM", "RSM": "ASM", "ASM": "TSE", "TSE": "DSR"}


@pytest.fixture(scope="module", autouse=True)
def copy_db(tmp_path_factory):
    """Point the db layer at a private copy of the real database."""
    if not REAL.exists():
        pytest.skip("data/srtm.duckdb not built")
    db.close()
    copy = tmp_path_factory.mktemp("kc") / "copy.duckdb"
    shutil.copy(REAL, copy)
    original = db.duckdb_path
    db.duckdb_path = lambda: copy
    yield
    db.close()
    db.duckdb_path = original


def _team(code):
    return {r["persona_code"]: r for r in fetch("SELECT persona_code, role, reports_to FROM CORE.HIERARCHY_MASTER")}


def test_gt001_sees_cluster_heads_with_summary_scores():
    rows = kpi.kpi_children("GT001")
    assert {r["persona_code"] for r in rows} == {"CH001", "CH002"}
    for r in rows:
        assert r["score_pct"] == kpi.kpi_summary("GT001", r["persona_code"])["score_pct"]
        assert r["level"] == "Cluster Head" and r["has_children"]
        assert [p["persona_code"] for p in r["path"]] == ["GT001"]


def test_ch001_default_is_own_reports_and_drill_adds_breadcrumb():
    own = kpi.kpi_children("CH001")
    assert own and all(r["role"] == "RSM" for r in own)
    drill = kpi.kpi_children("GT001", "CH001")
    assert [r["persona_code"] for r in drill] == [r["persona_code"] for r in own]
    assert [p["persona_code"] for p in drill[0]["path"]] == ["GT001", "CH001"]


def test_ch002_children_belong_to_ch002_only():
    people = _team(None)
    rows = kpi.kpi_children("CH002")
    assert rows and all(people[r["persona_code"]]["reports_to"] == "CH002" for r in rows)
    with pytest.raises(NotAllowed):
        kpi.kpi_children("CH002", "CH001")
    assert not {r["persona_code"] for r in rows} & {r["persona_code"] for r in kpi.kpi_children("CH001")}


def test_nobody_outside_the_viewers_chain_appears():
    scope = {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = 'CH001'")}
    seen, queue = set(), ["CH001"]
    while queue:
        for r in kpi.kpi_children("CH001", queue.pop()):
            seen.add(r["persona_code"])
            queue.append(r["persona_code"])
    assert seen and seen <= scope and "CH002" not in seen and "GT001" not in seen


def test_leaf_tse_returns_dsrs_and_leaf_dsr_returns_empty():
    tse = next(c for c in _team(None) if c.startswith("TS"))
    rows = kpi.kpi_children(tse)
    assert rows and all(r["role"] == "DSR" and not r["has_children"] for r in rows)
    assert kpi.kpi_children(tse, rows[0]["persona_code"]) == []
    assert kpi.kpi_children("GT001", rows[0]["persona_code"]) == []


def test_errors():
    with pytest.raises(NotFound):
        kpi.kpi_children("GT001", "XX999")
    with pytest.raises(NotFound):
        kpi.kpi_children("XX999")
    with pytest.raises(NotAllowed):
        kpi.kpi_children("TS001", "GT001")


def test_every_level_follows_the_rollup_rule():
    """Leader score = plain average of the direct reports that have a score (sql/04_kpi_views.sql sc_tse..sc_gt)."""
    people = _team(None)
    for code, p in people.items():
        if p["role"] == "DSR":
            continue
        rows = kpi.kpi_children("GT001", code)
        assert {r["role"] for r in rows} == {NEXT_LEVEL[p["role"]]}
        scores = [r["score_pct"] for r in rows if r["score_pct"] is not None]
        expected = sum(scores) / len(scores) if scores else None
        got = kpi.kpi_summary("GT001", code)["score_pct"]
        assert (got is None and expected is None) or got == pytest.approx(expected)


def test_order_worst_first_and_none_last():
    scores = [r["score_pct"] for r in kpi.kpi_children("GT001", "CH001")]
    known = [s for s in scores if s is not None]
    assert known == sorted(known) and scores[:len(known)] == known


def test_target_comes_from_config():
    want = float(config_value("KPI_SCORE_TARGET_PCT"))
    rows = kpi.kpi_children("GT001")
    assert rows and all(r["target_pct"] == want for r in rows)
    assert want == pytest.approx(0.66)
    for r in rows:
        assert r["on_target"] == (r["score_pct"] >= want if r["score_pct"] is not None else None)
