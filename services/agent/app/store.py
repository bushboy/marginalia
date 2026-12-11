import uuid

import psycopg
from psycopg.types.json import Json

from app.seed import seed_if_empty
from app.settings import settings


def _uuid(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def open_session(cookie_value: str | None) -> tuple[str, bool]:
    """Return the sandbox id and whether this call inserted the seed."""
    existing = _uuid(cookie_value)
    with psycopg.connect(settings.database_url) as conn:
        with conn.transaction():
            if existing:
                row = conn.execute(
                    "select id::text from demo_sessions where id = %s for update",
                    (existing,),
                ).fetchone()
                if row:
                    conn.execute(
                        "update demo_sessions set last_seen_at = now() where id = %s",
                        (existing,),
                    )
                    return existing, seed_if_empty(conn, existing)
            created = conn.execute(
                "insert into demo_sessions default values returning id::text"
            ).fetchone()
            return created[0], seed_if_empty(conn, created[0])


def ensure_session(cookie_value: str | None) -> str:
    existing = _uuid(cookie_value)
    with psycopg.connect(settings.database_url) as conn:
        if existing:
            row = conn.execute(
                "select id::text from demo_sessions where id = %s",
                (existing,),
            ).fetchone()
            if row:
                conn.execute(
                    "update demo_sessions set last_seen_at = now() where id = %s",
                    (existing,),
                )
                return existing
        created = conn.execute(
            "insert into demo_sessions default values returning id::text"
        ).fetchone()
        return created[0]


def claim_model_call(session_id: str) -> bool:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            update demo_sessions
            set model_calls = model_calls + 1, last_seen_at = now()
            where id = %s and model_calls < %s
            returning model_calls
            """,
            (session_id, settings.max_model_calls_per_session),
        ).fetchone()
        return row is not None


def record_run(
    session_id: str,
    kind: str,
    status: str,
    steps: list[dict],
    duration_ms: int,
    error: str | None = None,
    dropped_items: int = 0,
) -> str:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            insert into agent_runs
              (demo_session_id, kind, status, steps, dropped_items, error, duration_ms)
            values (%s, %s, %s, %s, %s, %s, %s)
            returning id::text
            """,
            (session_id, kind, status, Json(steps), dropped_items, error, duration_ms),
        ).fetchone()
        return row[0]
