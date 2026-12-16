"""core/exec_blocks.py on the stand-in data of core/mock.py: the five cards and the Top 5 actions (CONTRACT 3.12)."""
import json
import re
from datetime import date
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, db, exec_blocks, mock
from engine import actions, executive, messages, tasks
from engine.errors import BadInput, InvalidState, NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "executive_signatures.md").read_text(encoding="utf-8")
CARD_IDS = ["not_working_share", "field_cost", "no_tse_outlets", "mjp_adherence", "month_end_forecast"]

SCRIPT = """
import streamlit as st
from core import exec_blocks
exec_blocks.draw(st.session_state["viewer"])
"""


@pytest.fixture(autouse=True)
def fresh_cache():
    exec_blocks.refresh()


@pytest.fixture
def stand_in(monkeypatch):
    monkeypatch.setattr(exec_blocks, "USE_STAND_IN", True)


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
def test_each_card_shows_why_so_what_now_what_and_a_badge(stand_in):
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


def test_detail_opens_the_rows_with_a_badge_each_and_the_demo_note_for_rupee_estimates(stand_in):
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


def test_estimate_labels_and_demo_note_are_on_the_rupee_cards(stand_in):
    blocks = dict(zip(CARD_IDS, card_blocks(screen("GT001"))))
    for card_id in ("field_cost", "month_end_forecast"):
        assert ">ESTIMATE</span>" in blocks[card_id] and "demo values" in blocks[card_id]
    assert ">FACT</span>" in blocks["mjp_adherence"] and "demo values" not in blocks["mjp_adherence"]


def test_actions_show_rank_owner_due_chips_and_details(stand_in):
    at = screen("GT001")
    text = drawn(at)
    assert "Meet TS004 about the office-work days" in text and "Owner: Meena Krishnan (AS004) · Due 14 Dec" in text
    assert "Biggest gap" in text and "₹17,500" in text
    assert [e.label for e in at.expander] == ["Show more details"] * 2
    assert all(not e.proto.expanded for e in at.expander)


@pytest.mark.parametrize("viewer,other", [("CH001", ("CL002", "TS004", "TS003", "DS006", "AS004")),
                                          ("CH002", ("CL001", "TS001", "TS002", "DS002", "DS004"))])
def test_a_cluster_head_sees_only_their_cluster(viewer, other, stand_in):
    at = screen(viewer)
    for card_id in CARD_IDS:                                   # open every Detail, so its rows are checked too
        at.button(key=f"exec_btn_{card_id}").click().run()
    text = drawn(at) + " ".join(t.value for t in at.text)
    assert not at.exception and not [code for code in other if code in text]


def test_actions_follow_the_cluster(stand_in):
    assert mock_ranks(screen("CH002")) == 2
    empty = screen("CH001")
    assert mock_ranks(empty) == 0 and "No actions for your cluster." in [c.value for c in empty.caption]


def mock_ranks(at) -> int:
    return len([b for b in at.button if b.key.startswith("exec_done_")])


def test_assign_comment_and_done_change_only_the_session(stand_in):
    at = screen("CH002")
    at.button(key="exec_assign_AC000001").click().run()
    assert "0 of 1 done" in drawn(at) and "Meena Krishnan ASM · Open · due 14 Dec 17:00" in " ".join(drawn(at).split())
    assert "exec_assign_AC000001" not in [b.key for b in at.button]          # Assigned: no Assign button any more
    at.text_input(key="exec_text_AC000001").set_value("Please include the A-class list")
    at.button(key="exec_save_AC000001").click().run()
    assert any("Please include the A-class list" in t.value for t in at.text)
    at.button(key="exec_done_AC000001").click().run()
    assert at.button(key="exec_done_AC000001").disabled and at.session_state["exec_mock"]["actions"]["AC000001"]["status"] == "Done"
    assert not at.exception and not at.error
    assert not at.button(key="exec_done_AC000002").disabled          # the other action is untouched


def test_an_empty_comment_gives_a_clean_message(stand_in):
    at = screen("GT001")
    at.button(key="exec_save_AC000001").click().run()
    assert [e.value for e in at.error] == ["Type a comment first"]


def test_one_group_on_the_stand_in(stand_in):
    at = screen("CH002")
    at.radio(key="exec_mode_AC000001").set_value("One group").run()
    assert at.selectbox(key="exec_group_AC000001").options == ["ASMs · Cluster CH002"]
    at.selectbox(key="exec_group_AC000001").set_value("GRP:ROLE:ASM:CH002")
    at.button(key="exec_assign_AC000001").click().run()
    assert not at.exception and not at.error and "0 of 2 done" in drawn(at) and "Arjun Singh" in drawn(at)


# ---- the real functions (the switch is off) ----------------------------------------------------------------------
LOGINS = {"GT001": "gt001", "CH001": "ch001", "CH002": "ch002"}


def open_all_details(at) -> None:
    for card_id in CARD_IDS:
        at.button(key=f"exec_btn_{card_id}").click().run()


def everything(at) -> str:
    """All text the blocks put on the screen: cards, detail rows, actions, expanders, captions."""
    return " ".join([drawn(at)] + [e.value for e in list(at.text) + list(at.caption)])


def buttons(at, prefix: str) -> list:
    return [b.key[len(prefix):] for b in at.button if b.key.startswith(prefix)]


def test_the_stand_in_is_off_and_the_writes_are_real():
    assert exec_blocks.USE_STAND_IN is False and exec_blocks.REAL_WRITES is True


@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002"])
def test_five_real_cards_with_the_functions_own_text(fresh_db, viewer):
    at = screen(viewer)
    assert not at.exception and not at.error
    real_cards = executive.cards(viewer)
    assert [c["id"] for c in real_cards] == CARD_IDS
    for block, card in zip(card_blocks(at), real_cards):
        assert all(card[key] in unescape(block) for key in ("why", "so_what", "now_what"))
        assert f">{card['kind']}</span>" in block
    assert "Stand-in" not in everything(at)


@pytest.mark.parametrize("viewer", ["GT001", "CH001", "CH002"])
def test_real_actions_in_order_with_only_the_functions_chips(fresh_db, viewer):
    at = screen(viewer)
    ranked = actions.top_actions(viewer)
    assert 0 < len(ranked) <= 5 and buttons(at, "exec_done_") == [a["action_id"] for a in ranked]
    heads = [h.proto.body for h in at.get("html") if 'class="x-rank"' in h.proto.body]
    for head, action in zip(heads, ranked):
        assert action["title"] in unescape(head)
        chips = [unescape(c) for c in re.findall(r'<span class="x-chip[^"]*">(.*?)</span>', head)]
        assert chips == [c["text"] for c in action["chips"]]
    assert buttons(at, "exec_assign_") == [a["action_id"] for a in ranked if a["status"] == "Open"]


@pytest.mark.parametrize("count", [0, 2, 7])
def test_however_many_actions_arrive_up_to_five_are_drawn(fresh_db, monkeypatch, count):
    one = actions.top_actions("GT001")[0]
    many = [{**one, "action_id": f"AC{i:06d}", "rank": i + 1} for i in range(count)]
    monkeypatch.setattr(actions, "top_actions", lambda viewer: many)
    at = screen("GT001")
    assert not at.exception and len(buttons(at, "exec_done_")) == min(count, 5)
    assert ("No actions for your cluster." in [c.value for c in at.caption]) is (count == 0)


@pytest.mark.parametrize("viewer", ["CH001", "CH002"])
def test_a_cluster_head_sees_only_their_people_on_real_data(fresh_db, viewer):
    at = screen(viewer)
    open_all_details(at)
    shown = set(re.findall(r"\b(?:CH|RS|AS|TS|DS)\d{3}\b", everything(at)))
    scope = set(auth.check_login(LOGINS[viewer], "Demo@123")["scope"])
    assert shown and shown <= scope
    other = "CL001" if viewer == "CH002" else "CL002"
    assert other not in everything(at)


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_no_source_tables_on_the_screen(fresh_db, viewer):
    at = screen(viewer)
    open_all_details(at)
    assert not at.dataframe and not at.table
    text = everything(at)
    assert not [w for w in ("V_", "CORE.", "APP.", "JOURNEY_PLAN", "VISIT_LOG", "SELECT ") if w in text]


def first_assignable(viewer: str) -> dict:
    """The first of the viewer's Top 5 that the viewer can assign."""
    return next(a for a in actions.top_actions(viewer) if a["assignable"])


def task_count() -> int:
    return len(db.query("select task_id from app.tasks"))


def test_the_note_about_screen_only_saving_is_gone(fresh_db):
    at = screen("CH002")
    assert not [c for c in at.caption if "Saved on this screen only" in c.value]
    assert not hasattr(exec_blocks, "SCREEN_ONLY_NOTE") and not hasattr(exec_blocks, "saved_key")


def who(at) -> str:
    """The assignee lines ('2 of 3 done' and one per person) as readable text."""
    html = "".join(h.proto.body for h in at.get("html") if '<div class="x-who">' in h.proto.body)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", html, flags=re.S))).split())


def latest_tasks(count: int) -> list:
    return db.query(f"select * from app.tasks order by task_id desc limit {count}").to_dict("records")


def test_the_suggested_owner_is_already_picked_so_one_click_assigns(fresh_db):
    action = first_assignable("CH002")
    key = action["action_id"]
    before = task_count()
    at = screen("CH002")
    assert at.radio(key=f"exec_mode_{key}").value == "People"
    assert at.multiselect(key=f"exec_people_{key}").value == [action["owner_code"]]
    assert at.multiselect(key=f"exec_people_{key}").proto.max_selections == 3
    assert at.button(key=f"exec_assign_{key}").label == "Assign"
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and not at.error and task_count() == before + 1
    saved = next(a for a in actions.top_actions("CH002") if a["action_id"] == key)
    assert saved["status"] == "Assigned" and saved["assigned_to"] == action["owner_code"]
    assert "0 of 1 done" in who(at) and f"{action['owner_name']} " in who(at)
    assert f"Open · due {exec_blocks.day(saved['due_at'])} 17:00" in who(at)
    assert f"exec_assign_{key}" not in [b.key for b in at.button]                     # assigned: no form any more
    assert not at.button(key=f"exec_done_{key}").disabled


def test_the_status_survives_a_new_session(fresh_db):
    action = first_assignable("CH002")
    actions.assign_action("CH002", action["action_id"])              # the old one-person save shows the same way
    at = screen("CH002")                                             # a fresh page: no session memory of the click
    assert "0 of 1 done" in who(at) and action["owner_name"] in who(at)
    assert f"exec_assign_{action['action_id']}" not in [b.key for b in at.button]


def test_assign_to_two_people_with_a_due_date_and_a_note(fresh_db):
    key = first_assignable("CH002")["action_id"]
    two = actions.assignable_people("CH002", key)[1:3]
    before = task_count()
    at = screen("CH002")
    at.multiselect(key=f"exec_people_{key}").set_value([p["code"] for p in two])
    at.date_input(key=f"exec_due_{key}").set_value(date(2026, 12, 14))
    at.text_input(key=f"exec_note_{key}").set_value("Start with the A-class list")
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and not at.error and task_count() == before + 2
    rows = latest_tasks(2)
    assert {r["assigned_to"] for r in rows} == {p["code"] for p in two}
    assert all(r["assigned_by"] == "CH002" and str(r["due_at"]).startswith("2026-12-14 17:00") for r in rows)
    assert all("Start with the A-class list" in r["description"] for r in rows)
    assert "0 of 2 done" in who(at) and all(f"{p['name']} {p['role']} · Open · due 14 Dec 17:00" in who(at) for p in two)


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_assign_to_one_group_with_the_names_the_function_gives(fresh_db, viewer):
    key = first_assignable(viewer)["action_id"]
    offered = messages.groups(viewer)
    group = next(g for g in offered if g["role"] == "ASM")
    before = task_count()
    at = screen(viewer)
    at.radio(key=f"exec_mode_{key}").set_value("One group").run()
    assert f"exec_people_{key}" not in [m.key for m in at.multiselect]               # never both
    box = at.selectbox(key=f"exec_group_{key}")
    assert box.value is None and box.options == [g["name"] for g in offered]
    box.set_value(group["group_id"])
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and not at.error and task_count() == before + group["size"]
    assert f"0 of {group['size']} done" in who(at) and all(m["persona_name"] in who(at) for m in group["members"])


@pytest.mark.parametrize("mode", ["People", "One group"])
def test_assign_with_nothing_chosen_says_so(fresh_db, mode):
    key = first_assignable("CH002")["action_id"]
    before = task_count()
    at = screen("CH002")
    if mode == "People":
        at.multiselect(key=f"exec_people_{key}").set_value([])
    else:
        at.radio(key=f"exec_mode_{key}").set_value(mode).run()
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and [e.value for e in at.error] == ["choose at least one person or one group"]
    assert task_count() == before


def test_the_people_list_has_only_people_below_the_viewer(fresh_db):
    at = screen("CH001")
    scope = set(auth.check_login("ch001", "Demo@123")["scope"]) - {"CH001"}
    boxes = [m for m in at.multiselect if m.key.startswith("exec_people_")]
    assert boxes
    for box in boxes:
        codes = set(re.findall(r"\((\w+)\)", " ".join(box.options)))
        assert codes and codes <= scope


def test_each_status_is_read_again_on_every_draw(fresh_db):
    action = first_assignable("CH002")
    key = action["action_id"]
    two = [p["code"] for p in actions.assignable_people("CH002", key)[:2]]
    at = screen("CH002")
    made = actions.assign_action_multi("CH002", key, assignees=two, due_at="2026-12-09 17:00:00")["tasks"]
    first, second = made
    at.run()                                   # assigned elsewhere while the Top 5 is still cached as Open: no form, the lines
    assert not at.exception and "0 of 2 done" in who(at) and f"exec_assign_{key}" not in [b.key for b in at.button]
    assert who(at).count("overdue") == 2
    actions.accept_task(first["task_id"], first["assigned_to"])
    actions.comment_task(second["task_id"], second["assigned_to"], "Visiting on Friday")
    at.run()
    assert "Accepted" in who(at) and f"{second['assigned_to_name']}: Visiting on Friday" in who(at)
    tasks.update_task(second["task_id"], second["assigned_to"], "done")
    at.run()
    assert "1 of 2 done" in who(at) and "Done · due" in who(at) and who(at).count("overdue") == 1
    assert not at.button(key=f"exec_done_{key}").disabled                           # Done stays the assigner's own button


def test_another_leader_sees_the_status_too(fresh_db):
    key = first_assignable("CH002")["action_id"]
    actions.assign_action("CH002", key)
    at = screen("GT001")
    if key not in buttons(at, "exec_done_"):
        pytest.skip("the cluster action is not in the Head of GT's Top 5")
    assert not at.exception and "0 of 1 done" in who(at)


def test_done_removes_the_action_and_the_next_one_moves_up(fresh_db):
    ids = [a["action_id"] for a in actions.top_actions("GT001", limit=6)]
    assert len(ids) == 6
    at = screen("GT001")
    assert buttons(at, "exec_done_") == ids[:5]
    at.button(key=f"exec_done_{ids[0]}").click().run()
    assert not at.exception and not at.error
    assert buttons(at, "exec_done_") == ids[1:6]                           # the sixth moved up into the Top 5
    assert f"Marked done: " in " ".join(s.value for s in at.success)
    assert [a["action_id"] for a in actions.top_actions("GT001")] == ids[1:6]


def test_a_done_action_with_a_task_closes_the_task_too(fresh_db):
    action = first_assignable("CH002")
    at = screen("CH002")
    at.button(key=f"exec_assign_{action['action_id']}").click().run()
    assert "0 of 1 done" in who(at)
    at.button(key=f"exec_done_{action['action_id']}").click().run()
    assert action["action_id"] not in buttons(at, "exec_done_")
    assert actions.assigned_tasks("CH002")[0]["status"] == "Done"


def test_a_comment_appears_in_the_list(fresh_db):
    key = actions.top_actions("GT001")[0]["action_id"]
    at = screen("GT001")
    at.text_input(key=f"exec_text_{key}").set_value("Please include the list")
    at.button(key=f"exec_save_{key}").click().run()
    assert not at.exception and not at.error
    assert any("Please include the list" in t.value for t in at.text)
    assert [c["body"] for c in actions.action_comments("GT001", key)] == ["Please include the list"]


def test_an_empty_real_comment_is_refused(fresh_db):
    at = screen("GT001")
    first = buttons(at, "exec_done_")[0]
    at.button(key=f"exec_save_{first}").click().run()
    assert [e.value for e in at.error] == ["A comment needs text"]


REFUSALS = [NotFound("Action AC000009 is not in today's list"), NotAllowed("Only the action's owner or someone above can change it"),
            InvalidState("Action AC000001 is already assigned"), BadInput("choose an assignee: the suggested owner AS004 is not below you")]


@pytest.mark.parametrize("error", REFUSALS, ids=lambda e: type(e).__name__)
def test_each_refusal_of_assign_shows_its_message_and_does_not_crash(fresh_db, monkeypatch, error):
    def refuse(*args, **kwargs):
        raise error
    monkeypatch.setattr(actions, "assign_action_multi", refuse)
    at = screen("CH002")
    key = first_assignable("CH002")["action_id"]
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and [e.value for e in at.error] == [str(error)]
    assert at.button(key=f"exec_assign_{key}")                                 # still open: the user can try again


@pytest.mark.parametrize("error", REFUSALS, ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("call,button", [("mark_action_done", "done"), ("comment_action", "save")])
def test_each_refusal_of_done_and_comment_shows_its_message(fresh_db, monkeypatch, error, call, button):
    def refuse(*args, **kwargs):
        raise error
    monkeypatch.setattr(actions, call, refuse)
    at = screen("GT001")
    key = buttons(at, "exec_done_")[0]
    at.text_input(key=f"exec_text_{key}").set_value("A comment")
    at.button(key=f"exec_{button}_{key}").click().run()
    assert not at.exception and [e.value for e in at.error] == [str(error)]


@pytest.mark.parametrize("error", REFUSALS, ids=lambda e: type(e).__name__)
def test_each_refusal_of_the_picker_and_the_reads_shows_its_message(fresh_db, monkeypatch, error):
    def refuse(*args, **kwargs):
        raise error
    for name in ("assignable_people", "action_assignees", "action_comments"):
        exec_blocks.refresh()
        with monkeypatch.context() as patch:
            patch.setattr(actions, name, refuse)
            at = screen("CH002")
        assert not at.exception and [e.value for e in at.error].count(str(error)) >= 1, name


def test_each_refusal_of_the_group_list_shows_its_message(fresh_db, monkeypatch):
    def refuse(*args, **kwargs):
        raise NotAllowed("Named groups are for the Head of GT and Cluster Heads")
    monkeypatch.setattr(messages, "groups", refuse)
    key = first_assignable("CH002")["action_id"]
    at = screen("CH002")
    at.radio(key=f"exec_mode_{key}").set_value("One group").run()
    assert not at.exception and "Named groups are for the Head of GT and Cluster Heads" in [e.value for e in at.error]


# ---- what a click recomputes and what it does not ------------------------------------------------------------------
class Counter:
    """Counts the calls to engine functions (and, per first argument, the calls with an action id)."""

    def __init__(self, monkeypatch):
        self.monkeypatch, self.calls, self.by_id = monkeypatch, {}, {}

    def watch(self, module, name, id_position=None):
        original = getattr(module, name)

        def counted(*args, **kwargs):
            self.calls[name] = self.calls.get(name, 0) + 1
            if id_position is not None and len(args) > id_position:
                self.by_id[(name, args[id_position])] = self.by_id.get((name, args[id_position]), 0) + 1
            return original(*args, **kwargs)
        self.monkeypatch.setattr(module, name, counted)

    def __getitem__(self, name):
        return self.calls.get(name, 0)


@pytest.fixture
def counter(fresh_db, monkeypatch):
    seen = Counter(monkeypatch)
    for module, name, position in [(executive, "impact_figures", None), (executive, "cards", None), (actions, "top_actions", None),
                                   (actions, "assigned_tasks", None), (actions, "action_comments", 1),
                                   (actions, "assignable_people", 1), (actions, "action_assignees", 1)]:
        seen.watch(module, name, position)
    return seen


def test_assign_refreshes_the_top_5_and_the_tasks_but_not_the_figures_and_cards(counter):
    key = first_assignable("CH002")["action_id"]
    counter.calls.clear()
    at = screen("CH002")
    assert (counter["impact_figures"], counter["cards"], counter["top_actions"], counter["assigned_tasks"]) == (1, 1, 1, 1)
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and not at.error
    assert (counter["impact_figures"], counter["cards"]) == (1, 1)                 # not computed again
    assert (counter["top_actions"], counter["assigned_tasks"]) == (2, 2)           # the Top 5 and the tasks list were read again
    assert "0 of 1 done" in who(at) and key not in " ".join(buttons(at, "exec_assign_"))
    assert "Tasks you assigned" in [s.value for s in at.subheader] and exec_blocks.NO_TASKS not in [c.value for c in at.caption]


def test_done_refreshes_the_top_5_but_not_the_figures_and_cards(counter):
    ids = [a["action_id"] for a in actions.top_actions("GT001", limit=6)]
    counter.calls.clear()
    at = screen("GT001")
    at.button(key=f"exec_done_{ids[0]}").click().run()
    assert not at.exception and not at.error and buttons(at, "exec_done_") == ids[1:6]
    assert (counter["impact_figures"], counter["cards"], counter["top_actions"]) == (1, 1, 2)


def test_a_comment_on_one_action_does_not_read_the_others_or_recompute_anything(counter):
    ids = [a["action_id"] for a in actions.top_actions("GT001")]
    counter.calls.clear(), counter.by_id.clear()
    at = screen("GT001")
    assert [counter.by_id[("action_comments", i)] for i in ids] == [1] * len(ids)      # each read once, when first drawn
    at.text_input(key=f"exec_text_{ids[0]}").set_value("A note")
    at.button(key=f"exec_save_{ids[0]}").click().run()
    assert not at.exception and not at.error and any("A note" in x.value for x in at.text)
    assert counter.by_id[("action_comments", ids[0])] == 2                             # only the commented action again
    assert [counter.by_id[("action_comments", i)] for i in ids[1:]] == [1] * (len(ids) - 1)
    assert (counter["impact_figures"], counter["cards"], counter["top_actions"]) == (1, 1, 1)
    at.run()                                                                         # a plain rerun reads nothing again
    assert counter["action_comments"] == len(ids) + 1


def test_assign_and_done_read_no_comments_except_for_an_action_that_moves_up(counter):
    ids = [a["action_id"] for a in actions.top_actions("GT001", limit=6)]
    counter.calls.clear()
    at = screen("GT001")
    first_reads = counter["action_comments"]
    key = next(i for i in ids[:5] if f"exec_assign_{i}" in [b.key for b in at.button])
    at.button(key=f"exec_assign_{key}").click().run()
    assert counter["action_comments"] == first_reads                                 # an assignment reads no comment
    at.button(key=f"exec_done_{ids[0]}").click().run()
    assert counter["action_comments"] == first_reads + 1                             # only the sixth, now drawn for the first time


def test_a_write_does_not_clear_the_people_list(counter):
    key = first_assignable("CH002")["action_id"]
    counter.calls.clear(), counter.by_id.clear()
    at = screen("CH002")
    assert counter.by_id[("assignable_people", key)] == 1
    at.text_input(key=f"exec_text_{key}").set_value("A note")
    at.button(key=f"exec_save_{key}").click().run()                                  # a write on the same action
    assert at.multiselect(key=f"exec_people_{key}") and counter.by_id[("assignable_people", key)] == 1


def test_the_assignee_status_is_never_cached(counter):
    ids = [a["action_id"] for a in actions.top_actions("CH002")]
    counter.calls.clear(), counter.by_id.clear()
    at = screen("CH002")
    at.run()                                                                         # as on the 30 second refresh
    assert [counter.by_id[("action_assignees", i)] for i in ids] == [2] * len(ids)
    assert counter["top_actions"] == 1


def test_the_timing_log_goes_to_the_terminal_and_never_to_the_screen(fresh_db, capsys):
    assert exec_blocks.TIMING_LOG is True
    at = screen("CH002")
    key = first_assignable("CH002")["action_id"]
    at.button(key=f"exec_assign_{key}").click().run()
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("[exec timing] Assign"))
    assert key in line and "assign_action_multi " in line and "top_actions " in line and "impact_figures" not in line
    assert "click to redrawn" in line
    assert not [e for e in at.get("html") if "exec timing" in e.proto.body] and not [m for m in at.markdown if "exec timing" in m.value]
    assert not [c for c in at.caption if "exec timing" in c.value] and not [t for t in at.text if "exec timing" in t.value]


@pytest.mark.parametrize("click", ["comment", "remind"])
def test_comment_and_remind_clicks_are_logged_too(fresh_db, capsys, click):
    task = assigned_task()
    at = screen("CH002")
    capsys.readouterr()
    if click == "comment":
        at.text_input(key=f"exec_ttext_{task['task_id']}").set_value("Soon")
        at.button(key=f"exec_tsave_{task['task_id']}").click().run()
    else:
        at.button(key=f"exec_remind_{task['task_id']}").click().run()
    label = "Task comment" if click == "comment" else "Remind"
    assert any(l.startswith(f"[exec timing] {label} {task['task_id']}") for l in capsys.readouterr().out.splitlines())


def test_the_timing_log_can_be_switched_off(fresh_db, capsys, monkeypatch):
    monkeypatch.setattr(exec_blocks, "TIMING_LOG", False)
    at = screen("CH002")
    key = first_assignable("CH002")["action_id"]
    at.button(key=f"exec_assign_{key}").click().run()
    assert not at.exception and "[exec timing]" not in capsys.readouterr().out


def assigned_task(viewer: str = "CH002") -> dict:
    """Assign the viewer's first assignable action (a real write) and return the task it made."""
    actions.assign_action(viewer, first_assignable(viewer)["action_id"])
    return actions.assigned_tasks(viewer)[0]


def test_remind_and_comment_on_a_task(fresh_db):
    task = assigned_task()
    at = screen("CH002")
    assert exec_blocks.NO_TASKS not in [c.value for c in at.caption]
    at.button(key=f"exec_remind_{task['task_id']}").click().run()
    assert not at.exception and not at.error
    assert f"Reminder sent to {task['assigned_to_name']}." in [s.value for s in at.success]
    assert len(db.query("select * from app.action_event where event_type = 'Reminder'")) == 1
    at.button(key=f"exec_remind_{task['task_id']}").click().run()              # again inside the window: refused, not a crash
    assert not at.exception and len(at.error) == 1 and "reminder was already sent" in at.error[0].value
    at.text_input(key=f"exec_ttext_{task['task_id']}").set_value("Meeting set for Friday")
    at.button(key=f"exec_tsave_{task['task_id']}").click().run()
    assert not at.exception
    assert actions.assigned_tasks("CH002")[0]["latest_comment"]["text"] == "Meeting set for Friday"
    assert "Meeting set for Friday" in task_lines(at)


def test_an_empty_task_comment_is_refused(fresh_db):
    task = assigned_task()
    at = screen("CH002")
    at.button(key=f"exec_tsave_{task['task_id']}").click().run()
    assert not at.exception and [e.value for e in at.error] == ["A comment needs text"]


def test_a_done_task_has_no_remind_button_but_keeps_comment(fresh_db):
    task = assigned_task()
    tasks.update_task(task["task_id"], "CH002", "done")
    at = screen("CH002")
    keys = [b.key for b in at.button]
    assert f"exec_remind_{task['task_id']}" not in keys and f"exec_tsave_{task['task_id']}" in keys


def test_a_cluster_head_sees_only_their_own_cluster_after_writes(fresh_db):
    task = assigned_task("CH002")
    actions.comment_action("CH002", first_assignable("CH002")["action_id"], "Check with the A-class list")
    other = screen("CH001")
    assert not other.exception and not other.error
    assert exec_blocks.NO_TASKS in [c.value for c in other.caption] and task["title"] not in task_lines(other)
    assert f"exec_remind_{task['task_id']}" not in [b.key for b in other.button]
    assert "Check with the A-class list" not in everything(other)
    shown = set(re.findall(r"\b(?:CH|RS|AS|TS|DS)\d{3}\b", everything(other)))
    assert shown <= set(auth.check_login("ch001", "Demo@123")["scope"])


# ---- impact figures, tasks you assigned, method and assumptions ----------------------------------------------------
METHOD_SCRIPT = """
import streamlit as st
from core import exec_blocks
exec_blocks.draw_method(st.session_state["viewer"])
"""


def method_screen(viewer: str) -> AppTest:
    at = AppTest.from_string(METHOD_SCRIPT, default_timeout=60)
    at.session_state["viewer"] = viewer
    return at.run()


def impact_cards(at) -> list:
    """The HTML of each small impact card, in order."""
    row = next((h.proto.body for h in at.get("html") if 'class="x-imps"' in h.proto.body), "")
    return row.split('<div class="x-imp" ')[1:]


def task_lines(at) -> str:
    return unescape("".join(h.proto.body for h in at.get("html") if '<div class="x-task">' in h.proto.body))


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_six_impact_figures_exactly_as_the_function_returns_them(fresh_db, viewer):
    at = screen(viewer)
    real_figures = executive.impact_figures(viewer)
    drawn_cards = impact_cards(at)
    assert len(drawn_cards) == len(real_figures) == 6
    for html, figure in zip(drawn_cards, real_figures):
        text = unescape(re.sub(r"<[^>]+>", " ", html))
        assert f"{figure['value']:,}" in text and figure["unit"] in text and figure["caption"] in text
        assert f">{figure['kind']}</span>" in html
    assert "demo values" in drawn(at)


def test_a_cluster_head_gets_their_own_impact_figures(fresh_db):
    company, mine = executive.impact_figures("GT001"), executive.impact_figures("CH002")
    assert [f["value"] for f in mine] != [f["value"] for f in company]
    assert ">20,000<" in impact_cards(screen("CH002"))[0] and ">25,000<" not in impact_cards(screen("CH002"))[0]


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_with_no_real_tasks_yet_the_block_shows_one_grey_line(fresh_db, viewer):
    assert actions.assigned_tasks(viewer) == []                  # the seed database holds no tasks
    at = screen(viewer)
    assert "Tasks you assigned" in [s.value for s in at.subheader] and not task_lines(at)
    assert [c.value for c in at.caption].count(exec_blocks.NO_TASKS) == 1


def test_assigned_tasks_are_listed_without_an_empty_comment_line(stand_in):
    at = screen("CH002")
    rows = mock.assigned_tasks("CH002")
    text = task_lines(at)
    assert rows and "Tasks you assigned" in [s.value for s in at.subheader]
    for row in rows:
        assert row["title"] in text and row["assigned_to_name"] in text and row["status"] in text
    assert text.count('<div class="x-note">') == sum(bool(r["latest_comment"]) for r in rows) < len(rows)
    assert not [c for c in at.caption if c.value == exec_blocks.NO_TASKS]


def test_a_cluster_head_sees_only_their_own_assigned_tasks(stand_in):
    theirs = [r["title"] for r in mock.assigned_tasks("CH002")]
    mine, other = screen("CH002"), screen("CH001")
    assert theirs and all(title in task_lines(mine) for title in theirs)
    assert not [title for title in theirs if title in task_lines(other)]
    assert exec_blocks.NO_TASKS in [c.value for c in other.caption]


def test_a_latest_comment_is_shown_when_there_is_one(stand_in, monkeypatch):
    row = {**mock.assigned_tasks("CH002")[0], "latest_comment": {
        "text": "Meeting <set>", "author": "AS004", "author_name": "Meena Krishnan", "at": "2026-12-10 14:20:00"}}
    monkeypatch.setattr(mock, "assigned_tasks", lambda viewer: [row])
    assert "Meena Krishnan: Meeting <set>" in task_lines(screen("CH002"))


def test_no_assigned_tasks_gives_one_grey_line(fresh_db, monkeypatch):
    monkeypatch.setattr(actions, "assigned_tasks", lambda viewer: [])
    at = screen("GT001")
    assert not at.exception and exec_blocks.NO_TASKS in [c.value for c in at.caption] and not task_lines(at)


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_method_and_assumptions_is_one_closed_expander(fresh_db, viewer):
    at = method_screen(viewer)
    method = executive.method_and_assumptions(viewer)
    assert not at.exception and [e.label for e in at.expander] == ["Method and assumptions"]
    assert not at.expander[0].proto.expanded
    assert method["text"] in [m.value for m in at.markdown]
    lines = [x.value for x in at.text]
    assert len(lines) == len(method["settings"]) == 11
    assert all(line.startswith(f"{s['name']} = {s['value']}") and s["note"] in line
               for line, s in zip(lines, method["settings"]))
    assert not at.dataframe and not at.table


# ---- status colours on the root cause cards ----------------------------------------------------------------------
COLOURS = {"green": "#1F7A4D", "amber": "#8A6500", "red": "#C0392B"}
NO_STATUS = object()                                    # the card has no "status" key at all


def with_status(status) -> dict:
    """The first stand-in card (it has all three coloured parts) with this status."""
    card = mock.cards("GT001")[0]
    return card if status is NO_STATUS else {**card, "status": status}


def tone_of(body: str) -> list:
    """The status classes on a drawn card, its style block left out."""
    return re.findall(r"x-st-(\w+)", re.sub(r"<style>.*?</style>", "", body, flags=re.S))


@pytest.mark.parametrize("status,colour", COLOURS.items())
def test_a_status_colours_the_title_the_value_and_the_change_line(status, colour):
    html = exec_blocks.card_html(with_status(status))
    assert all(f'class="{part} x-st-{status}"' in html for part in ("x-title", "x-value", "x-change"))
    assert tone_of(html) == [status] * 3
    rule = f".x-st-{status}{{color:{colour}}}"
    assert rule in exec_blocks.CSS                       # after the grey rules, or they would win
    assert exec_blocks.CSS.index(rule) > max(exec_blocks.CSS.index(".x-title{"), exec_blocks.CSS.index(".x-change{"))


@pytest.mark.parametrize("status", [None, NO_STATUS, "purple", "Red"], ids=["null", "missing", "unknown", "wrong-case"])
def test_no_or_unknown_status_leaves_the_card_as_it_was(status):
    html = exec_blocks.card_html(with_status(status))
    assert html == exec_blocks.card_html(with_status(NO_STATUS)) and not tone_of(html)


@pytest.mark.parametrize("status", COLOURS)
def test_a_status_changes_no_wording_badge_background_or_border(status):
    coloured, plain = (exec_blocks.card_html(with_status(s)) for s in (status, NO_STATUS))
    assert coloured.replace(f" x-st-{status}", "") == plain
    rules = re.findall(r"\.x-st-\w+\{([^}]*)\}", exec_blocks.CSS)
    assert len(rules) == 3 and all(re.fullmatch(r"color:#[0-9A-F]{6}", body) for body in rules)


# made-up statuses: red, amber, green, null, and none at all on the forecast card
TEST_STATUS = {"not_working_share": "red", "field_cost": "amber", "no_tse_outlets": "green", "mjp_adherence": None}


def cards_with_status(viewer: str) -> list:
    """Copies of the stand-in cards with a status added to some; core/mock.py stays as the sheet has it."""
    return [{**c, "status": TEST_STATUS[c["id"]]} if c["id"] in TEST_STATUS else dict(c) for c in mock.cards(viewer)]


@pytest.mark.parametrize("viewer", ["GT001", "CH002"])
def test_the_screen_colours_the_cards_that_have_a_status(stand_in, monkeypatch, viewer):
    coloured = cards_with_status(viewer)
    monkeypatch.setattr(mock, "cards", lambda who, as_of=None: coloured)
    at = screen(viewer)
    assert not at.exception
    assert [set(tone_of(b)) for b in card_blocks(at)] == [{"red"}, {"amber"}, {"green"}, set(), set()]


# what engine.executive.cards() sends on the seed data, in the order of CARD_IDS
REAL_STATUS = {"GT001": ["red", None, "amber", "amber", "amber"], "CH002": ["red", None, "amber", "amber", "green"]}


@pytest.mark.parametrize("viewer", REAL_STATUS)
def test_the_real_cards_send_these_statuses(fresh_db, viewer):
    cards = executive.cards(viewer)
    assert [c["id"] for c in cards] == CARD_IDS
    assert [c["status"] for c in cards] == REAL_STATUS[viewer]


@pytest.mark.parametrize("viewer", REAL_STATUS)
def test_the_screen_colours_the_real_cards_by_their_status(fresh_db, viewer):
    blocks = card_blocks(screen(viewer))
    cards = executive.cards(viewer)
    assert len(blocks) == len(cards) == 5
    for body, card, status in zip(blocks, cards, REAL_STATUS[viewer]):
        parts = ["x-title", "x-value"] + (["x-change"] if card["change_pts"] is not None else [])
        tone = f" x-st-{status}" if status else ""
        assert all(f'class="{part}{tone}"' in body for part in parts), (card["id"], status)
        assert tone_of(body) == ([status] * len(parts) if status else []), card["id"]
        if status:
            assert f".x-st-{status}{{color:{COLOURS[status]}}}" in body    # the rule travels with the card


def test_the_three_blocks_on_the_stand_in(stand_in):
    gt, ch2, ch1 = screen("GT001"), screen("CH002"), screen("CH001")
    assert len(impact_cards(gt)) == 6 and not impact_cards(ch2)          # the sheet has no Cluster Head figures
    assert "Meeting set for Friday" in task_lines(ch2) and "Confirm DS006 leave record" in task_lines(ch2)
    assert exec_blocks.NO_TASKS in [c.value for c in ch1.caption]
    assert [e.label for e in method_screen("CH001").expander] == ["Method and assumptions"]


def flat(node) -> list:
    """Every element of a page, top to bottom."""
    found = []
    for child in getattr(node, "children", {}).values():
        found += [child] + flat(child)
    return found


@pytest.mark.parametrize("login_name,shown", [("gt001", True), ("ch002", True), ("rs003", False), ("ds005", False)])
def test_the_page_order_for_gt_and_ch(fresh_db, login_name, shown):
    app = dashboard(login_name)
    assert not app.exception and not app.error
    marks = []
    for element in flat(app.main):
        body = getattr(getattr(element, "proto", None), "body", "") if element.type == "html" else ""
        if 'class="hero"' in body:
            marks.append("banner")
        elif 'class="x-imps"' in body:
            marks.append("impact")
        elif element.type == "subheader":
            marks.append(element.value)
        elif element.type == "expander" and element.label == "Method and assumptions":
            marks.append("method")
    if shown:
        assert marks == ["banner", "impact", "Executive summary", "Root causes", "Top 5 next best actions", "Tasks you assigned",
                         "Today so far", "This month", "method"]
    else:
        assert not {"impact", "Executive summary", "Root causes", "Tasks you assigned", "method"} & set(marks)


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
    assert ("Executive summary" in headings) is shown
    assert "Today so far" in headings and "This month" in headings


def test_assigning_on_the_dashboard_writes_one_task(fresh_db):
    count = lambda: len(db.query("select task_id from app.tasks"))
    before = count()
    app = dashboard("ch002")
    app.button(key=f"exec_assign_{first_assignable('CH002')['action_id']}").click().run()
    assert not app.exception and not app.error and count() == before + 1
    assert any("0 of 1 done" in h.proto.body for h in app.get("html"))
