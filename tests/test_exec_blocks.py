"""core/exec_blocks.py on the stand-in data of core/mock.py: the five cards and the Top 5 actions (CONTRACT 3.12)."""
import json
import re
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, db, mock
from engine.errors import NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "executive_signatures.md").read_text(encoding="utf-8")
CARD_IDS = ["not_working_share", "field_cost", "no_tse_outlets", "mjp_adherence", "month_end_forecast"]

SCRIPT = """
import streamlit as st
from core import exec_blocks
exec_blocks.draw(st.session_state["viewer"])
"""


def screen(viewer: str) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    at.session_state["viewer"] = viewer
    return at.run()


def drawn(at) -> str:
    """Everything drawn with st.html, as readable text."""
    html = "".join(h.proto.body for h in at.get("html"))
    html = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    return unescape(re.sub(r"<[^>]+>", " ", html))


def card_blocks(at) -> list:
    return [h.proto.body for h in at.get("html") if 'class="x-three"' in h.proto.body]


def sheet(marker: str) -> list:
    start = DOC.index("\n", DOC.index(marker)) + 1
    return json.loads(DOC[start:DOC.index("\n```", start)])


# ---- the stand-in data -------------------------------------------------------------------------------------------
def test_the_gt_stand_in_is_the_sheet_unchanged():
    assert mock.cards("GT001") == sheet("# stand-in, not computed: cards(")
    assert json.loads(mock.ACTIONS_GT001) == sheet("# stand-in, not computed: top_actions(")


def test_every_viewer_gets_five_cards_with_four_to_eight_detail_rows():
    for viewer in ("GT001", "CH001", "CH002"):
        cards = mock.cards(viewer)
        assert [c["id"] for c in cards] == CARD_IDS
        for card in cards:
            assert 4 <= len(card["detail"]) <= 8 and card["why"] and card["so_what"] and card["now_what"]
            assert all(set(r) == {"name", "value", "unit", "kind"} for r in card["detail"])


def test_the_two_clusters_add_up_to_the_company_figures():
    gt, one, two = (mock.cards(v) for v in ("GT001", "CH001", "CH002"))
    assert one[1]["headline_value"] + two[1]["headline_value"] == gt[1]["headline_value"]
    assert one[2]["headline_value"] + two[2]["headline_value"] == gt[2]["headline_value"]
    assert abs(one[4]["headline_value"] + two[4]["headline_value"] - gt[4]["headline_value"]) <= 1


def test_only_gt_and_cluster_heads_may_read():
    for code in ("RS003", "AS003", "TS003", "DS005"):
        with pytest.raises(NotAllowed):
            mock.cards(code)
    with pytest.raises(NotFound):
        mock.cards("ZZ999")


# ---- the drawing -------------------------------------------------------------------------------------------------
def test_each_card_shows_why_so_what_now_what_and_a_badge():
    at = screen("GT001")
    assert not at.exception and not at.error
    blocks = card_blocks(at)
    assert len(blocks) == 5
    for block, card in zip(blocks, mock.cards("GT001")):
        text = unescape(block)
        for label, key in (("WHY", "why"), ("SO WHAT", "so_what"), ("NOW WHAT", "now_what")):
            assert f">{label}<" in text and card[key] in text
        assert f">{card['kind']}</span>" in block
    assert [b.label for b in at.button if b.key.startswith("exec_btn_")] == ["Detail"] * 5


def test_detail_opens_the_rows_with_a_badge_each_and_the_demo_note_for_rupee_estimates():
    at = screen("GT001")
    assert "Field cost so far" not in drawn(at)
    at.button(key="exec_btn_field_cost").click().run()
    table = next(h.proto.body for h in at.get("html") if 'class="x-tab"' in h.proto.body)
    rows = mock.cards("GT001")[1]["detail"]
    assert table.count("<tr><td>") == len(rows)
    assert table.count(">ESTIMATE</span>") == sum(r["kind"] == "ESTIMATE" for r in rows)
    assert table.count(">FACT</span>") == sum(r["kind"] == "FACT" for r in rows)
    assert "demo values" in table and "25,000" in table
    at.button(key="exec_btn_field_cost").click().run()
    assert not [h for h in at.get("html") if 'class="x-tab"' in h.proto.body]


def test_estimate_labels_and_demo_note_are_on_the_rupee_cards():
    blocks = dict(zip(CARD_IDS, card_blocks(screen("GT001"))))
    for card_id in ("field_cost", "month_end_forecast"):
        assert ">ESTIMATE</span>" in blocks[card_id] and "demo values" in blocks[card_id]
    assert ">FACT</span>" in blocks["mjp_adherence"] and "demo values" not in blocks["mjp_adherence"]


def test_actions_show_rank_owner_due_chips_and_details():
    at = screen("GT001")
    text = drawn(at)
    assert "Meet TS004 about the office-work days" in text and "Owner: Meena Krishnan (AS004) · Due 14 Dec" in text
    assert "Top priority" in text and "₹17,500" in text
    assert [e.label for e in at.expander] == ["Show more details"] * 2
    assert all(not e.proto.expanded for e in at.expander)


@pytest.mark.parametrize("viewer,other", [("CH001", ("CL002", "TS004", "TS003", "DS006", "AS004")),
                                          ("CH002", ("CL001", "TS001", "TS002", "DS002", "DS004"))])
def test_a_cluster_head_sees_only_their_cluster(viewer, other):
    at = screen(viewer)
    for card_id in CARD_IDS:                                   # open every Detail, so its rows are checked too
        at.button(key=f"exec_btn_{card_id}").click().run()
    text = drawn(at) + " ".join(t.value for t in at.text)
    assert not at.exception and not [code for code in other if code in text]


def test_actions_follow_the_cluster():
    assert mock_ranks(screen("CH002")) == 2
    empty = screen("CH001")
    assert mock_ranks(empty) == 0 and "No actions for your cluster." in [c.value for c in empty.caption]


def mock_ranks(at) -> int:
    return len([b for b in at.button if b.key.startswith("exec_done_")])


def test_assign_comment_and_done_change_only_the_session():
    at = screen("CH002")
    at.button(key="exec_assign_AC000001").click().run()
    assert any("Assigned to Meena Krishnan, due 14 Dec" in s.value for s in at.success)
    assert at.button(key="exec_assign_AC000001").disabled
    at.text_input(key="exec_text_AC000001").set_value("Please include the A-class list")
    next(b for b in at.button if b.label == "Comment").click().run()
    assert "Please include the A-class list" in [t.value for t in at.text]
    at.button(key="exec_done_AC000001").click().run()
    assert at.button(key="exec_done_AC000001").disabled and at.session_state["exec_mock"]["actions"]["AC000001"]["status"] == "Done"
    assert not at.exception and not at.error
    assert not at.button(key="exec_done_AC000002").disabled          # the other action is untouched


def test_an_empty_comment_gives_a_clean_message():
    at = screen("GT001")
    next(b for b in at.button if b.label == "Comment").click().run()
    assert [e.value for e in at.error] == ["Type a comment first"]


# ---- on the dashboard page ----------------------------------------------------------------------------------------
def dashboard(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


@pytest.mark.parametrize("login_name,shown", [("gt001", True), ("ch002", True), ("rs003", False), ("as003", False),
                                              ("ts003", False), ("ds005", False)])
def test_the_dashboard_shows_the_blocks_to_gt_and_ch_only(fresh_db, login_name, shown):
    app = dashboard(login_name)
    assert not app.exception and not app.error
    headings = [s.value for s in app.subheader]
    assert ("Root causes" in headings) is shown and ("Top 5 next best actions" in headings) is shown
    assert "Today so far" in headings and "This month" in headings


def test_assigning_on_the_dashboard_writes_no_task(fresh_db):
    count = lambda: len(db.query("select task_id from app.tasks"))
    before = count()
    app = dashboard("ch002")
    app.button(key="exec_assign_AC000001").click().run()
    assert not app.exception and count() == before
