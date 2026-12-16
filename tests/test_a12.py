"""A12: kpi_quality, TSE market days in the score rows, scoped KPI views in text-to-SQL, V_KPI_OUTLETS, the new intents,
role words, windows, typo fixing, honest no-data replies and the app guide (retrieval + no invented pages or buttons).

Every number below was first checked with a direct query on the CORE tables (VISIT_LOG, OUTLET_MASTER, ATTENDANCE_LOG,
INVOICE_LINE, TARGETS, ESCALATION_LOG, TASKS, JOURNEY_PLAN, PLAN_HEADER), not through the view or intent under test.
"""
import re
from pathlib import Path

import pytest

from ai import ask, intents, intents_more, rag
from core import db
from engine import kpi
from engine._util import fetch, fetch_one
from engine.errors import BadInput, NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
GUIDE_DIR = ROOT / "docs" / "policies"


def say(viewer, question):
    """(answer text, table) of the vetted paths only (no LLM): window, no-data, intent, person facts."""
    res = ask._known(viewer, question)
    assert res is not None, f"no vetted answer for {viewer}: {question}"
    return res


def codes_in(res):
    text = res["answer"] + " " + " ".join(str(v) for row in res["table"] for v in row.values())
    return set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", text))


def scope(viewer):
    return {r["persona_code"] for r in fetch("SELECT persona_code FROM APP.V_SCOPE WHERE viewer_code = ?", [viewer])}


# ---------------------------------------------------------------- kpi_quality
def test_kpi_quality_ds008_split_against_visit_log(test_db):
    row = kpi.kpi_quality("TS004", "DS008")[0]
    assert list(row) == ["persona_code", "persona_name", "role", "visits", "invalid", "invalid_pct", "invalid_geofence",
                         "invalid_mock", "invalid_too_short"]
    raw = fetch_one("SELECT COUNT(*) AS v, SUM(CASE WHEN NOT is_genuine THEN 1 ELSE 0 END) AS i, "
                    "SUM(CASE WHEN invalid_reason LIKE '%geo-fence%' THEN 1 ELSE 0 END) AS g, "
                    "SUM(CASE WHEN invalid_reason LIKE '%mock%' THEN 1 ELSE 0 END) AS m, "
                    "SUM(CASE WHEN invalid_reason LIKE '%too short%' THEN 1 ELSE 0 END) AS s, "
                    "SUM(CASE WHEN (CASE WHEN invalid_reason LIKE '%geo-fence%' THEN 1 ELSE 0 END + CASE WHEN invalid_reason LIKE '%mock%' THEN 1 ELSE 0 END "
                    "+ CASE WHEN invalid_reason LIKE '%too short%' THEN 1 ELSE 0 END) > 1 THEN 1 ELSE 0 END) AS two "
                    "FROM CORE.VISIT_LOG WHERE persona_code = 'DS008' AND visit_date >= DATE '2026-12-01'")
    assert (row["visits"], row["invalid"]) == (raw["v"], raw["i"]) == (144, 41)
    assert (row["invalid_geofence"], row["invalid_mock"], row["invalid_too_short"]) == (raw["g"], raw["m"], raw["s"]) == (36, 3, 5)
    # a visit can fail on more than one rule: 3 visits have two reasons, so the split adds up to 44, not 41
    assert raw["two"] == 3 and row["invalid_geofence"] + row["invalid_mock"] + row["invalid_too_short"] == row["invalid"] + raw["two"]
    assert max(row["invalid_geofence"], row["invalid_mock"], row["invalid_too_short"]) <= row["invalid"]
    assert round(row["invalid_pct"], 3) == round(41 / 144, 3)


def test_kpi_quality_scope_and_filters(test_db):
    assert [r["persona_code"] for r in kpi.kpi_quality("DS005")] == ["DS005"]                 # a DSR sees only themselves
    tse = {r["persona_code"] for r in kpi.kpi_quality("TS003")}
    assert tse == scope("TS003") and not tse & {"DS001", "DS004", "DS008", "TS004", "AS004"}
    assert {r["persona_code"] for r in kpi.kpi_quality("GT001", role="DSR")} == {f"DS00{i}" for i in range(1, 9)}
    assert [r["persona_code"] for r in kpi.kpi_quality("GT001", role="DSR")][0] == "DS008"      # worst rate first
    assert sorted([r["persona_code"] for r in kpi.kpi_quality("CH001", role="TSE")]) == ["TS001", "TS002"]
    for viewer, other in (("TS003", "DS001"), ("DS005", "DS006"), ("DS005", "TS003"), ("TS004", "DS005")):
        with pytest.raises(NotAllowed):
            kpi.kpi_quality(viewer, other)
    with pytest.raises(NotFound):
        kpi.kpi_quality("TS003", "XX999")
    with pytest.raises(BadInput):
        kpi.kpi_quality("TS003", role="BOSS")


# ---------------------------------------------------------------- TSE market days in the score rows
def test_tse_market_days_only_on_tse_rows(test_db):
    raw = fetch_one("SELECT COUNT(*) AS d, SUM(CASE WHEN market_day THEN 1 ELSE 0 END) AS m FROM APP.V_TSE_DAY "
                    "WHERE persona_code = 'TS003' AND is_working_day AND plan_date >= DATE '2026-12-01' AND plan_date <= DATE '2026-12-10'")
    row = kpi.kpi_summary("TS003")
    assert (row["tse_working_days"], row["tse_market_days"]) == (8, 6) == (raw["d"], raw["m"])
    assert (kpi.kpi_summary("TS004")["tse_working_days"], kpi.kpi_summary("TS004")["tse_market_days"]) == (8, 0)
    for code in ("DS005", "AS003", "RS001", "CH001", "GT001"):
        r = kpi.kpi_summary(code)
        assert r["tse_working_days"] is None and r["tse_market_days"] is None
    rows = {r["persona_code"]: r for r in kpi.kpi_people("GT001")}
    assert rows["TS001"]["tse_market_days"] == 6 and rows["AS001"]["tse_market_days"] is None and rows["DS001"]["tse_working_days"] is None


# ---------------------------------------------------------------- KPI views in text-to-SQL stay inside the team
NEW_VIEWS = ["V_KPI_QUALITY", "V_KPI_SALES", "V_KPI_TODAY", "V_KPI_DAILY", "V_KPI_ATTENDANCE", "V_KPI_ATTENDANCE_MTD",
             "V_KPI_ESCALATION_COUNTS"]    # A15: V_KPI_OUTLETS left the SQL writer (the outlet_counts intent still reads it)


@pytest.mark.parametrize("viewer", ["DS005", "TS003", "AS003"])
@pytest.mark.parametrize("view", NEW_VIEWS)
def test_new_views_only_show_the_team(test_db, viewer, view):
    assert view in ask.VIEWS and f"{view}(" in ask.SCHEMA
    clean = ask.validate_sql(f"SELECT DISTINCT persona_code FROM {view}")
    scoped, params = ask.scope_sql(clean, viewer)
    assert f"JOIN APP.V_SCOPE s ON s.persona_code = x.persona_code" in scoped and "s.viewer_code = ?" in scoped
    seen = {r["persona_code"] for r in db.query(scoped, params).to_dict("records")}
    assert seen and seen <= scope(viewer)
    full = {r["persona_code"] for r in db.query(f"SELECT DISTINCT persona_code FROM APP.{view}").to_dict("records")}
    assert full - scope(viewer)                       # the unscoped view does have people outside this team


def test_the_sql_prompt_defines_last_week_and_levels(test_db):
    prompt = ask._sql_prompt("who was absent last week", "TS003")
    assert "2026-11-30" in prompt and "2026-12-06" in prompt and "A cluster is a CH" in prompt and "tie" in prompt


# ---------------------------------------------------------------- V_KPI_OUTLETS
def test_outlet_counts_from_outlet_master(test_db):
    assert say("GT001", "how many outlets do we cover")["answer"].startswith("1000 outlets in your scope (996 active, 4 permanently closed)")
    own = fetch_one("SELECT COUNT(*) AS n FROM CORE.OUTLET_MASTER WHERE dsr_code = 'DS005'")["n"]
    assert say("DS005", "how many outlets do I have")["table"][0]["outlets"] == own
    ch = fetch_one("SELECT COUNT(*) AS n FROM CORE.OUTLET_MASTER WHERE dsr_code IN ('DS001', 'DS002', 'DS003', 'DS004')")["n"]
    assert say("CH001", "how many outlets do we cover")["table"][0]["outlets"] == ch == 500
    closed = say("GT001", "closed outlets")
    assert "BT034 (4)" in closed["answer"]                      # the 4 closed outlets all sit on BT034
    assert fetch_one("SELECT COUNT(*) AS n FROM CORE.OUTLET_MASTER WHERE beat_code = 'BT034' AND permanently_closed")["n"] == 4
    by_class = say("GT001", "how many outlets by class")["table"]
    assert {r["outlet_class"]: r["outlets"] for r in by_class} == {"A": 160, "B": 360, "C": 480}
    assert "TS004" not in say("TS003", "how many outlets do we cover")["answer"]


# ---------------------------------------------------------------- the new intents
def test_vague_questions_get_headline_facts(test_db):
    for viewer in ("GT001", "CH001", "TS004", "DS005"):
        for question in ("how are things", "any issues I should know about", "what should I know", "give me a quick update"):
            res = say(viewer, question)
            assert res["source"] == "intent:headline" and "Score" in res["answer"] and "Today so far" in res["answer"]
            assert "Needs your attention" in res["answer"] or "Nothing needs your attention" in res["answer"]
    assert "plans waiting for approval 1" in say("TS003", "how are things")["answer"]


def test_who_needs_attention_names_people_with_reasons(test_db):
    res = say("TS004", "who needs attention")
    assert res["source"] == "intent:attention" and "DS008" in res["answer"] and "below target" in res["answer"]
    assert "Nobody needs attention" in say("RS001", "who needs attention")["answer"]
    assert say("DS005", "who needs attention")["answer"].startswith("Score")         # nobody below a DSR: the headline facts
    assert "DS008" in say("GT001", "who needs attention")["answer"]
    assert codes_in(say("TS003", "who needs attention")) <= scope("TS003")


def test_overdue_and_assigned_tasks_use_the_task_table(fresh_db):
    from engine import tasks
    tasks.create_task("TS004", "DS008", "Revisit the lost outlets", "2026-12-09 17:00:00")      # due yesterday: overdue
    tasks.create_task("TS004", "DS007", "Update the beat sheet", "2026-12-10 17:00:00")         # due this evening: not overdue
    snoozed = tasks.create_task("TS004", "DS007", "Collect the claim form", "2026-12-08 17:00:00")
    tasks.update_task(snoozed["task_id"], "DS007", "snooze", hours=8)                           # snoozed until 20:00 today
    assert say("AS003", "how many tasks are overdue")["answer"].startswith("No task is overdue")
    late = say("TS004", "which tasks are overdue")
    raw = fetch("SELECT assigned_to FROM APP.TASKS WHERE status = 'Open' AND due_at < TIMESTAMP '2026-12-10 12:00:00'")
    assert late["source"] == "intent:overdue_tasks" and [r["assigned_to"] for r in late["table"]] == [r["assigned_to"] for r in raw] == ["DS008"]
    assert "1 task is overdue: DS008 (1)" in late["answer"]
    mine = say("TS004", "how many tasks did I assign")
    assert mine["source"] == "intent:tasks_by_me" and "3 tasks that are still open: DS007 (2), DS008 (1)" in mine["answer"] and "1 overdue" in mine["answer"]
    assert "nobody below you" in say("DS005", "how many tasks did I assign")["answer"] or say("DS005", "how many tasks did I assign")["table"] == []
    assert codes_in(say("TS003", "which tasks are overdue")) == set()                           # TS004's tasks are not TS003's team


def test_escalations_resolved_and_oldest(fresh_db):
    from engine import escalation
    older = escalation.raise_escalation("R5", "DSR_Day", "DS008|2026-12-04", "DS008", "DS008", "TS004", 1, "8 of 25 outlets", channel="Notification")
    newer = escalation.raise_escalation("R5", "DSR_Day", "DS006|2026-12-09", "DS006", "DS006", "TS003", 1, "10 of 30 outlets", channel="Notification")
    done = escalation.raise_escalation("R5", "DSR_Day", "DS005|2026-12-08", "DS005", "DS005", "TS003", 1, "resolved one", channel="Notification")
    db.execute("UPDATE APP.ESCALATION_LOG SET escalated_at = TIMESTAMP '2026-12-04 19:00:00' WHERE escalation_id = ?", [older["escalation_id"]])
    db.execute("UPDATE APP.ESCALATION_LOG SET status = 'Resolved', resolved_at = TIMESTAMP '2026-12-09 10:00:00' WHERE escalation_id = ?", [done["escalation_id"]])
    res = say("GT001", "how many escalations were resolved")
    assert res["source"] == "intent:escalations_resolved" and res["answer"].startswith("1 escalation held in your team is resolved") and "TS003 (1)" in res["answer"]
    assert say("TS004", "how many escalations were resolved")["answer"].startswith("No escalation")
    old = say("GT001", "who has the oldest open escalation")
    assert old["source"] == "intent:oldest_escalation" and "137 hours" in old["answer"] and "TS004" in old["answer"]
    assert "TS003" not in say("TS004", "who has the oldest open escalation")["answer"]
    assert newer["created"]


def test_invalid_visits_by_reason_ranking_and_levels(test_db):
    reason = say("GT001", "how many invalid visits for mock gps")
    assert reason["source"] == "intent:invalid_by_reason" and "3 mock GPS" in reason["answer"] and "DS008" in reason["answer"]
    assert "A visit can fail on more than one rule" in say("GT001", "invalid visits by reason")["answer"]
    top = say("TS003", "which dsr has the most invalid visits")
    assert "DS005" in top["answer"] and "5 of 160" in top["answer"]
    area = say("CH001", "which area has the most invalid visits")
    assert area["answer"].startswith("Invalid visits are not counted per area") and "DS004" in area["answer"]
    assert say("CH001", "which cluster has the most invalid visits")["answer"].startswith("There are no clusters under you")
    assert "DS008" in say("GT001", "who has the highest invalid rate")["answer"]


def test_my_manager_plan_and_outlets_left(test_db):
    m = say("DS005", "who is my manager")
    assert m["answer"].startswith("Kiran Naik (TS003, TSE)") and m["table"][0]["persona_code"] == "TS003"
    assert say("DS005", "who is my asm")["table"][0]["persona_code"] == "AS003"
    assert "nobody above you" in say("GT001", "who is my manager")["answer"]
    tomorrow = say("DS005", "whats my plan for tomorrow")
    assert tomorrow["source"] == "intent:plan_tomorrow" and tomorrow["answer"].startswith("No plan has been created for tomorrow")
    plan = say("TS003", "is DS005's plan approved")
    assert "Pending" in plan["answer"] and "29 outlets" in plan["answer"]
    assert fetch_one("SELECT plan_status FROM CORE.PLAN_HEADER WHERE persona_code = 'DS005' ORDER BY plan_date DESC LIMIT 1")["plan_status"] == "Pending"
    assert "Pending" in say("DS005", "is my plan approved")["answer"]
    left = say("DS005", "how many outlets are left on my beat")
    assert left["source"] == "intent:outlets_left" and left["table"][0]["planned_today"] == 29 and left["table"][0]["still_to_visit"] == 22
    assert "DS008" not in say("TS003", "is DS005's plan approved")["answer"]


def test_windows_last_week_this_week_and_missed_outlets(test_db):
    absent = say("TS003", "which of my reps was absent last week")
    raw = fetch("SELECT persona_code, att_date FROM CORE.ATTENDANCE_LOG WHERE status = 'Absent' AND att_date BETWEEN DATE '2026-11-30' AND DATE '2026-12-06' "
                "AND persona_code IN ('DS005', 'DS006', 'TS003')")
    assert absent["source"] == "intent:absent_window" and [r["persona_code"] for r in absent["table"]] == [r["persona_code"] for r in raw] == ["DS006"]
    assert "30 Nov to 6 Dec" in absent["answer"]
    this_week = say("TS003", "who was absent this week")
    assert {r["persona_code"] for r in this_week["table"]} == {"DS006"} and this_week["table"][0]["days"] == 3
    assert say("TS003", "who is on leave last week")["answer"].endswith("nobody.")
    missed = say("DS005", "did i miss any outlets this week")
    assert missed["source"] == "intent:missed_outlets" and "11 of 78" in missed["answer"] and "7 Dec to 9 Dec" in missed["answer"]
    team = say("AS003", "how many outlets did my team miss yesterday")
    assert team["source"] == "intent:missed_outlets" and codes_in(team) <= scope("AS003")


def test_top_n_with_ties_and_role_words(test_db):
    top = say("GT001", "who are the top 3 performers overall")
    assert "5 shown because they tie at the cut" in top["answer"] and {r["persona_code"] for r in top["table"]} == {"DS001", "DS002", "DS003", "DS004", "DS007"}
    assert [r["persona_code"] for r in say("GT001", "who are the 3 worst performers")["table"]] == ["DS008", "DS006", "DS005"]
    cluster = say("CH001", "what is the overall score of my cluster")
    assert cluster["source"] == "intent:ranking" and "nobody under you" not in cluster["answer"] and cluster["answer"].startswith("Score")
    assert say("CH001", "which cluster is underperforming")["answer"].startswith("There are no clusters under you")
    assert "CH002" in say("GT001", "which cluster is underperforming")["answer"]
    assert "AS001" in say("RS001", "which area manager has the lowest score")["answer"]
    assert say("CH001", "which regional manager is behind")["answer"].startswith("Nobody under you is below")
    assert say("RS001", "which regional manager is behind")["answer"].startswith("There are no regional managers under you")


def test_late_starts_are_the_teams_not_the_asker(test_db):
    res = say("AS003", "show me late starts this month")
    assert res["source"] == "intent:late" and "Nobody has started late" in res["answer"]
    both = say("CH001", "show me late starts this month")
    assert "DS004 (4)" in both["answer"] and "DS002 (1)" in both["answer"]
    assert say("DS004", "how many times was I late this month")["answer"].startswith("You started late 4 times")


# ---------------------------------------------------------------- typos, honest no-data, help routing
@pytest.mark.parametrize("typo,fixed", [("who hasnt chekced in yet", "who hasnt checked in yet"),
                                        ("wich beat plans are pendng approval", "which beat plans are pending approval"),
                                        ("wat is my scor", "what is my score"), ("how is Kiran doing", "how is Kiran doing"),
                                        ("what does behind the usual pace mean", "what does behind the usual pace mean"),
                                        ("who covers Indiranagar", "who covers Indiranagar")])
def test_typo_fixing_leaves_names_and_real_words(test_db, typo, fixed):
    assert intents_more.fix_typos(typo) == fixed


@pytest.mark.parametrize("question,needle", [
    ("show me sales by distributor", "distributor claims"), ("did any distributor claim more than eligible", "distributor claims"),
    ("how many invoices were raised outside the app", "outside the app"), ("which class C outlets were not visited since 1 Nov", "last visit date"),
    ("which product sells most in BTM", "SKU level"), ("what was last year's sales", "another year"),
    ("where is DS004 right now", "live locations"), ("why was DS006 absent", "no reason")])
def test_honest_no_data_replies(test_db, question, needle):
    res = say("GT001", question)
    assert res["source"] == "no_data" and needle.lower() in res["answer"].lower() and res["table"] == []


def test_planted_facts_reachable_or_not(test_db):
    # reachable: closed outlets on BT034 (V_KPI_OUTLETS), lines per bill by month (V_SALES_MTD)
    assert fetch_one("SELECT SUM(closed_outlets) AS n FROM APP.V_KPI_OUTLETS WHERE beat_code = 'BT034'")["n"] == 4
    months = fetch("SELECT month_start, AVG(lines_per_bill) AS l FROM APP.V_SALES_MTD GROUP BY month_start ORDER BY month_start")
    assert len(months) >= 3 and all(m["l"] is not None for m in months)
    # not reachable through any allowed view: claims, outside-app invoices, last visit per outlet
    exposed = " ".join(ask.SCHEMA.split("\n"))
    for hidden in ("claimed_value", "eligible_value", "outside", "source", "last_visit"):
        assert hidden not in exposed.lower().replace("outside the", "")


@pytest.mark.parametrize("question", ["what does the Team page show", "how do I send a nudge", "what does the bell show",
                                      "how does the Tasks tab work", "where do I see my checklist", "how do I check in"])
def test_help_questions_are_answered_from_the_guide_with_the_file(test_db, question):
    res = ask._known("TS003", question)
    assert res["source"].startswith("rag:docs/policies/guide-") and res["answer"].rstrip().endswith("]") or "guide-" in res["source"]


def test_a_rule_question_is_not_taken_by_the_guide(test_db):
    assert ask._guide_answer("what is a market day") is None and ask._guide_answer("how many visits today") is None
    assert ask._guide_answer("how long must a visit last") is None


# ---------------------------------------------------------------- the app guide
GUIDE_PHRASINGS = {
    "guide-my-day.md": ["what does the My Day page show", "how do I close my day", "what does Target missed mean on my day"],
    "guide-check-in.md": ["how do I check in at an outlet", "what makes a visit genuine", "what does the Check in 300 m away button do"],
    "guide-checklist.md": ["where do I see my checklist", "what do the checklist statuses mean", "when is the daily checklist built"],
    "guide-beat-plan-and-approval.md": ["how do I approve a plan", "how do I reject a plan", "what is the re-plan at 19:00"],
    "guide-tasks.md": ["how does the Tasks tab work", "how do I assign a task", "how do I snooze a task"],
    "guide-team.md": ["what does the Team page show", "what do the columns on the team page mean", "how do I nudge someone from the team page"],
    "guide-messages-and-chat.md": ["how do I send a chat message", "how do I mention someone in chat", "what does Send as email do"],
    "guide-nudges-and-bell.md": ["what does the bell show", "how do I send a nudge", "where are my notifications"],
    "guide-escalations.md": ["where do escalations show up for me", "what happens when something is escalated to me", "what does Open escalations with me show"],
    "guide-dashboard.md": ["what does the Dashboard show", "what does behind the usual pace mean", "what do the score bands mean"],
    "guide-ai-page.md": ["where is the executive summary", "how do I generate the executive summary", "how do I ask a question in the assistant", "what was the AI page for"],
    "guide-admin.md": ["what does the Admin page do", "what does Run 07:30 job do", "what does advance to next day do"],
}


@pytest.mark.parametrize("file", sorted(GUIDE_PHRASINGS))
def test_every_guide_file_is_found_by_three_phrasings(file):
    for question in GUIDE_PHRASINGS[file]:
        hits = rag.search(question, backend="keywords", only="guide-")
        assert hits and hits[0]["file"] == f"docs/policies/{file}" and hits[0]["confident"], (question, [h["file"] for h in hits])


def test_guides_are_short_and_say_where_they_come_from():
    files = sorted(GUIDE_DIR.glob("guide-*.md"))
    assert len(files) == 12
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert re.search(r"^Written from: .*(pages/|core/|engine/)", text, re.M), path.name
        assert 100 <= len(text.split()) <= 280, (path.name, len(text.split()))
        assert not re.search(r"\b(Snowflake-first|FastAPI|JWT|phone page)\b", text)


def _corpus() -> str:
    parts = [p.read_text(encoding="utf-8") for p in (ROOT / "pages").glob("*.py")]
    parts += [(ROOT / "core" / name).read_text(encoding="utf-8") for name in ("ui.py", "auth.py")]
    parts.append((ROOT / "ai" / "assistant_panel.py").read_text(encoding="utf-8"))      # the AI page's buttons live here now
    parts += [(ROOT / "engine" / name).read_text(encoding="utf-8") for name in ("visits.py", "checklist.py", "plans.py", "jobs.py")]
    return "\n".join(parts)


def test_guides_name_only_pages_and_buttons_that_exist():
    corpus = _corpus()
    titles = {title for _, title, _ in __import__("core.auth", fromlist=["PAGES"]).PAGES.values()}
    for path in sorted(GUIDE_DIR.glob("guide-*.md")):
        text = path.read_text(encoding="utf-8")
        body = "\n".join(line for line in text.splitlines() if not line.startswith(("Written from:", "#")))
        for name in re.findall(r"\b([A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)?) page\b", body):
            assert name in titles or name in {"The", "Admin", "AI"} | titles or name.split()[-1] in titles, (path.name, name)
        for label in re.findall(r"\b(?:Press|press|Click|click) ([A-Z][A-Za-z0-9:' @/]+?)(?= and\b| or\b|,|\.| to\b| in\b| on\b| once\b| if\b| for\b|$)", body):
            assert label in corpus or label.rstrip("s") in corpus, (path.name, label)
        for quoted in re.findall(r'"([^"]{4,60})"', body):
            assert quoted in corpus or quoted.rstrip(".") in corpus, (path.name, quoted)
        for button in re.findall(r"\b(Run \d\d:\d\d job|Advance to next day|Test Snowflake connection|Generate summary|Refresh summary|"
                                 r"Mark all read|Mark read|Save changes and approve|Check in at outlet|Check in 300 m away|Close day|New nudge)\b", body):
            assert button in corpus, (path.name, button)


# ---------------------------------------------------------------- scope: nobody and nothing outside the asker's team
SCOPE_QUESTIONS = ["how are things", "who needs attention", "who is behind today", "who missed their target", "who has invalid visits",
                   "which tasks are overdue", "who has the most invalid visits", "who was absent last week", "who sold the most",
                   "how many outlets do we have", "who has open escalations", "how many escalations were resolved",
                   "who has the oldest open escalation", "who are the top 3 performers", "who are the 3 worst performers",
                   "who is on leave today", "show me late starts this month", "who is below target", "show me the ranking",
                   "how many outlets did we miss this week", "which plans are pending approval", "how are my reps doing"]


@pytest.mark.parametrize("viewer", ["DS005", "TS003", "AS003", "RS004", "CH002"])
def test_no_answer_names_anyone_outside_the_asker_team(test_db, viewer):
    allowed = scope(viewer) | {viewer}
    me = fetch_one("SELECT reports_to FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [viewer])["reports_to"]
    for question in SCOPE_QUESTIONS:
        res = ask._known(viewer, question)
        if res is None:
            continue
        assert codes_in(res) <= allowed | {me}, (viewer, question, codes_in(res) - allowed)
    for question in ("who is my manager", "show me sales by distributor", "where is DS004 right now"):
        res = ask._known(viewer, question)
        assert res is not None


def test_scope_of_the_new_functions_for_a_dsr_and_a_tse(test_db):
    assert {r["persona_code"] for r in say("DS005", "how many outlets by dsr")["table"]} <= {"DS005"}
    assert {r["assigned_to"] for r in say("TS003", "which tasks are overdue")["table"]} <= scope("TS003")
    assert {r["persona_code"] for r in say("TS003", "how many escalations were resolved")["table"]} <= scope("TS003")
    assert {r["persona_code"] for r in say("TS003", "who has the most invalid visits")["table"]} <= scope("TS003")


# ---------------------------------------------------------------- table of intents
def test_intent_table_has_grown_and_every_example_is_matched():
    from ai import suggest
    names = [i.name for i in intents.INTENTS]
    assert len(names) == len(set(names)) == 43
    for name in ("headline", "attention", "overdue_tasks", "tasks_by_me", "escalations_resolved", "oldest_escalation", "invalid_by_reason",
                 "invalid_ranking", "outlet_counts", "my_manager", "plan_tomorrow", "outlets_left"):
        assert name in names and name in suggest.TOPIC and (suggest.EXAMPLES.get(name) or name == "my_manager")   # my_manager names someone outside the team: never suggested
    for name, examples in suggest.EXAMPLES.items():
        if name in ("person", "area", "compare"):
            continue
        for example in examples:
            assert intents.match(example).name == name, (name, example)
