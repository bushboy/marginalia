from pathlib import Path

from app.sql_split import split_sql

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "001_init.sql"


def test_trigger_function_stays_one_statement():
    statements = split_sql(MIGRATION.read_text(encoding="utf-8"))
    functions = [s for s in statements if s.lower().startswith("create or replace function")]
    assert len(functions) == 1
    assert functions[0].rstrip().endswith("language plpgsql")
    assert "raise exception 'Signed notes are append-only" in functions[0]
    assert "raise exception 'Amendments cannot be changed or removed.'" in functions[0]
    assert not any(stmt.lstrip().lower().startswith("if ") for stmt in statements)
    triggers = [stmt for stmt in statements if stmt.lower().startswith("create trigger")]
    assert len(triggers) == 2
