"""Run 10 questions (5 data, 5 rules) through ai_ask and print question, SQL and answer.

  python -m tests.ten_questions          # the real LLM from .streamlit/secrets.toml (LLM_MODE, keys)
  python -m tests.ten_questions --stub   # an offline stub LLM (checks the pipeline, not the model)

Runs on a throw-away copy of data/srtm.duckdb, so CHAT_LOG in the real database is not touched.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

from ai import ask, llm
from core import db
from engine.errors import AIError

QUESTIONS = [
    ("AS003", "How many outlets did DS005 not visit on 3 Dec?"),
    ("GT001", "Which DSRs met the 66% target on fewer than half of their working days in December?"),
    ("GT001", "How many invalid visits did DS008 have in December, and how many were mock GPS?"),
    ("GT001", "Which TSE had the most market days in December?"),
    ("GT001", "What is the sales achievement percentage of each DSR for December?"),
    ("GT001", "What is the geo-fence rule?"),
    ("GT001", "How is the DSR daily target calculated?"),
    ("GT001", "When does a plan that is not approved escalate to the ASM?"),
    ("GT001", "What is the cap on a re-planned day and how far can carry-over outlets be?"),
    ("GT001", "When does the app suggest moving an outlet to another day?"),
]

STUB_SQL = {
    "not visit": "SELECT persona_code, planned - visited AS not_visited FROM V_DSR_DAY "
                 "WHERE persona_code = 'DS005' AND plan_date = DATE '2026-12-03'",
    "fewer than half": "SELECT persona_code, SUM(CASE WHEN target_met THEN 1 ELSE 0 END) AS target_days, "
                       "SUM(CASE WHEN is_working_day AND planned > 0 THEN 1 ELSE 0 END) AS working_days FROM V_DSR_DAY "
                       "WHERE plan_date >= DATE '2026-12-01' GROUP BY persona_code "
                       "HAVING SUM(CASE WHEN target_met THEN 1 ELSE 0 END) * 2 < "
                       "SUM(CASE WHEN is_working_day AND planned > 0 THEN 1 ELSE 0 END) ORDER BY persona_code",
    "invalid visits": "SELECT persona_code, SUM(invalid) AS invalid_visits, SUM(invalid_mock) AS mock_gps FROM V_VISIT_QUALITY "
                      "WHERE persona_code = 'DS008' AND visit_date >= DATE '2026-12-01' GROUP BY persona_code",
    "market days": "SELECT t.persona_code, n.persona_name, SUM(CASE WHEN t.market_day THEN 1 ELSE 0 END) AS market_days "
                   "FROM V_TSE_DAY t JOIN V_SCOPE n ON n.persona_code = t.persona_code WHERE t.plan_date >= DATE '2026-12-01' "
                   "GROUP BY t.persona_code, n.persona_name ORDER BY market_days DESC LIMIT 1",
    "sales achievement": "SELECT persona_code, ROUND(achievement_pct * 100) AS achievement_pct FROM V_SALES_MTD "
                         "WHERE month_start = DATE '2026-12-01' ORDER BY persona_code",
}


def stub_llm(prompt, system=None):
    """Offline stand-in: picks SQL by keyword, answers with the first row, refuses rule prompts (RAG then shows the chunk)."""
    if prompt.startswith("Is this question"):
        return "rule" if "?" in prompt and not any(c.isdigit() for c in prompt.split("Question:")[1]) else "data"
    if "Write ONE read-only SELECT" in prompt:
        question = prompt.split("Question: ", 1)[1].split("\n\nYour last query")[0]
        return next(sql for key, sql in STUB_SQL.items() if key in question)
    if prompt.startswith("Answer the question in one or two"):
        rows = json.loads(prompt.split("Rows (JSON): ", 1)[1])
        return "First row: " + ", ".join(f"{k} {v}" for k, v in rows[0].items() if isinstance(v, (int, float))) + "."
    raise AIError("stub has no answer for rule questions")


def main() -> int:
    use_stub = "--stub" in sys.argv
    tmp = Path(tempfile.mkdtemp()) / "ten.duckdb"
    db.close()
    shutil.copy(db.duckdb_path(), tmp)
    db.duckdb_path = lambda: tmp
    db.close()
    if use_stub:
        llm.complete = stub_llm
    failures = 0
    for i, (viewer, question) in enumerate(QUESTIONS, 1):
        print(f"\n=== {i}. [{viewer}] {question}")
        try:
            res = ask.ai_ask(viewer, question)
        except AIError as err:
            failures += 1
            print("ERROR:", err)
            continue
        print("source:", res["source"])
        print("SQL   :", res["sql"] or "(none - rule question)")
        print("answer:", res["answer"])
        for row in res["table"][:3]:
            print("   row:", row)
        if len(res["table"]) > 3:
            print(f"   ... {len(res['table'])} rows")
    db.close()
    print(f"\n{len(QUESTIONS) - failures}/{len(QUESTIONS)} answered. Provider: {'stub' if use_stub else llm.provider_name()}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
