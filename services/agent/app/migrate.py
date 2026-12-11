from pathlib import Path

import psycopg

from app.sql_split import split_sql

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "db" / "migrations"

SCHEMA_MIGRATIONS = """
create table if not exists schema_migrations (
  filename text primary key,
  applied_at timestamptz not null default now()
)
"""


def apply_migrations(database_url: str) -> list[str]:
    """Apply any migration files not yet recorded. Safe to call on every startup."""
    applied: list[str] = []
    with psycopg.connect(database_url) as conn:
        with conn.transaction():
            conn.execute(SCHEMA_MIGRATIONS)
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                cursor = conn.execute(
                    "select 1 from schema_migrations where filename = %s",
                    (path.name,),
                )
                if cursor.fetchone():
                    continue
                for statement in split_sql(path.read_text(encoding="utf-8")):
                    conn.execute(statement)
                conn.execute(
                    "insert into schema_migrations (filename) values (%s)",
                    (path.name,),
                )
                applied.append(path.name)
    return applied
