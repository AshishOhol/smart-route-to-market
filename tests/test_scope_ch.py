"""A16: a cluster head sees only their own chain, through ai_summary and ai_ask (sources, rows and highlights included).

CH001 = AS001, AS002, RS001, RS002, TS001, TS002, DS001..DS004; CH002 = AS003, AS004, RS003, RS004, TS003, TS004, DS005..DS008.
Open escalations about DS008 (CH002's chain) are seeded, so a leak into CH001's answers would show.
"""
import json
import re

import pytest

from ai import ask, llm, rag, summary
from engine._util import fetch
from tests.test_verify import QUESTIONS, seed_open_items

CODE = re.compile(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b")
CHAIN = {
    "CH001": {"CH001", "RS001", "RS002", "AS001", "AS002", "TS001", "TS002", "DS001", "DS002", "DS003", "DS004"},
    "CH002": {"CH002", "RS003", "RS004", "AS003", "AS004", "TS003", "TS004", "DS005", "DS006", "DS007", "DS008"},
}
EXTRA = ["ranking of all clusters", "who is the best cluster head", "sales by area", "who covers Yelahanka", "how many outlets do we cover",
         "compare CH001 and CH002", "how is DS005 doing", "how is DS001 doing", "who is on leave", "who took the most leaves",
         "which region sold the least", "who needs attention", "what should I do today", "how many outlets did my team miss this month"]


@pytest.fixture
def stub_llm(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "- Coach the lowest scoring DSRs first.")
    monkeypatch.setattr(rag, "embeddings_available", lambda: False)


def people():
    return {r["persona_code"]: r["persona_name"] for r in fetch("SELECT persona_code, persona_name FROM CORE.HIERARCHY_MASTER")}


def leaks(viewer: str, payload) -> list:
    """Codes and names in the payload that belong to somebody outside the viewer's chain (the viewer's own manager excluded)."""
    text = json.dumps(payload, default=str)
    allowed = CHAIN[viewer] | {"GT001"}
    found = [c for c in set(CODE.findall(text)) if c not in allowed]
    found += [name for code, name in people().items() if code not in allowed and name in text]
    return sorted(found)


@pytest.mark.parametrize("viewer", ["CH001", "CH002"])
def test_the_summary_of_a_cluster_head_names_only_their_chain(fresh_db, stub_llm, viewer):
    res = summary.ai_summary(viewer)
    assert leaks(viewer, res) == [] and "GT001" not in json.dumps(res)
    codes = {c for c in CODE.findall(json.dumps(res["numbers"]))}
    assert codes and codes <= CHAIN[viewer]
    assert {r["persona_code"] for s in res["sources"] for r in s["rows"]} <= CHAIN[viewer]
    assert {c["row"] for p in res["pointers"] for c in p["cells"]} <= CHAIN[viewer]
    assert summary.ai_summary_cached(viewer)["sources"] == res["sources"]


@pytest.mark.parametrize("viewer", ["CH001", "CH002"])
def test_ask_answers_of_a_cluster_head_never_show_somebody_outside(fresh_db, stub_llm, viewer):
    seed_open_items()
    for question in [q for i, (_v, q) in QUESTIONS.items()] + EXTRA:
        try:
            res = ask.ai_ask(viewer, question)
        except Exception as err:                        # a clean refusal is fine, a leak is not
            res = {"error": str(err), "suggestions": getattr(err, "suggestions", [])}
        assert leaks(viewer, res) == [], (viewer, question, leaks(viewer, res))
        for src in res.get("sources", []):
            assert {r.get("persona_code") for r in src["rows"]} - {None} <= CHAIN[viewer], (viewer, question)
        for mark in res.get("highlights", []):
            assert {c["row"].split("|")[0] for c in mark["cells"]} - CHAIN[viewer] <= set(["score %", "visit completion %", "invoiced value",
                "sales against target %", "absent days this month", "leave days this month", "late starts this month",
                "invalid visits this month", "CH", "RSM", "ASM", "TSE", "DSR"]), (viewer, question)


@pytest.mark.parametrize("viewer, other", [("CH001", "DS005"), ("CH002", "DS001")])
def test_a_person_of_the_other_cluster_is_not_found(fresh_db, stub_llm, viewer, other):
    res = ask.ai_ask(viewer, f"how is {other} doing")
    assert res["answer"].startswith("I can't find that person in your team") and res["sources"] == [] and other not in json.dumps(res["table"])
    pair = ask.ai_ask(viewer, f"compare {other} and {sorted(CHAIN[viewer] & {'DS001', 'DS005'} or {'DS002'})[0]}")
    assert other not in json.dumps(pair["table"])


@pytest.mark.parametrize("viewer", ["CH001", "CH002"])
def test_a_model_query_is_scoped_to_the_chain(fresh_db, monkeypatch, viewer):
    monkeypatch.setattr(llm, "complete", lambda prompt, system=None: "SELECT persona_code, persona_name, score_pct FROM V_KPI_SUMMARY ORDER BY persona_code")
    res = ask.with_provenance(viewer, "x", ask._data_answer(viewer, "list everybody's scores"))
    assert {r["persona_code"] for r in res["table"]} == CHAIN[viewer]
    assert res["sources"][0]["tier"] == "model" and leaks(viewer, res) == []


# ------------------------------------------------------------------ the GT-only view: only GT001 sees both clusters
def test_only_the_head_of_gt_sees_both_clusters(fresh_db, stub_llm):
    gt = summary.ai_summary("GT001")
    assert {"CH001", "CH002"} <= set(gt["numbers"]["reports"])
    codes = {c["row"] for p in gt["pointers"] for c in p["cells"]}
    assert "GT001" in codes
    for ch, other in (("CH001", "CH002"), ("CH002", "CH001")):
        mine = summary.ai_summary(ch)
        assert other not in json.dumps(mine) and ch not in gt["numbers"]["dsrs"]
        ranking = ask.ai_ask(ch, "ranking")
        assert other not in json.dumps(ranking) and {r["persona_code"] for r in ranking["table"]} <= CHAIN[ch]
    whole = ask.ai_ask("GT001", "ranking")
    assert {"CH001", "CH002"} <= {r["persona_code"] for r in whole["table"]}
