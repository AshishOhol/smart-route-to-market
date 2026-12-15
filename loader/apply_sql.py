"""Apply sql/02_app_tables.sql, 03_views.sql, 04_kpi_views.sql and 05_action_tables.sql through core.db (A2, A8, A18).

Run:  python -m loader.apply_sql      (safe to run twice)
"""
import re
from pathlib import Path

from core import db

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
FILES = ["02_app_tables.sql", "03_views.sql", "04_kpi_views.sql", "05_action_tables.sql"]


def split_statements(text: str) -> list:
    """Drop '--' comments and split on ';' into non-empty statements."""
    no_comments = re.sub(r"--[^\n]*", "", text)
    return [s.strip() for s in no_comments.split(";") if s.strip()]


def apply_all() -> int:
    """Run every statement of every file in FILES in order; return how many ran."""
    count = 0
    for name in FILES:
        for stmt in split_statements((SQL_DIR / name).read_text(encoding="utf-8")):
            try:
                db.execute(stmt)
            except Exception as err:
                raise RuntimeError(f"{name}: failed on: {stmt[:80]!r} -> {err}") from err
            count += 1
    return count


if __name__ == "__main__":
    n = apply_all()
    print(f"OK: applied {n} statements ({', '.join(FILES)}) in DB_MODE={db.get_mode()}")
