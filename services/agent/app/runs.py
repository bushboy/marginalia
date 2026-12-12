import time
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg
from psycopg.types.json import Json

from app.live import publish
from app.settings import settings


class StepRecord:
    def __init__(self) -> None:
        self.summary: str | None = None
        self.status = "ok"
        self.dropped: int | None = None


class Run:
    """A run written on every step change so a poll can see it mid-flight."""

    def __init__(self, session_id: str, kind: str) -> None:
        self.session_id = session_id
        self.kind = kind
        self.started = time.perf_counter()
        self._finished = False
        self.id, created_at = _insert_run(session_id, kind)
        publish(
            session_id,
            "run_started",
            {"run_id": self.id, "kind": kind, "step": None, "created_at": created_at},
        )

    @contextmanager
    def step(self, tool: str, summary: str, done: str | None = None):
        handle = StepRecord()
        started = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        current = {
            "tool": tool,
            "summary": summary,
            "status": "running",
            "started_at": started_at,
        }
        index = _append_step(self.id, current)
        publish(
            self.session_id,
            "step_started",
            {"run_id": self.id, "kind": self.kind, "step": current, "index": index},
        )
        try:
            yield handle
        except Exception:
            if handle.status == "ok":
                handle.status = "error"
            raise
        finally:
            final = handle.summary or (done if handle.status == "ok" and done else summary)
            finished = {
                "tool": tool,
                "summary": final,
                "status": handle.status,
                "started_at": started_at,
                "ms": max(0, int((time.perf_counter() - started) * 1000)),
            }
            if handle.dropped is not None:
                finished["dropped"] = handle.dropped
            _replace_step(self.id, index, finished)
            publish(
                self.session_id,
                "step_finished",
                {"run_id": self.id, "kind": self.kind, "step": finished, "index": index},
            )

    def finish(self, status: str, error: str | None = None, dropped_items: int = 0) -> str:
        if self._finished:
            return self.id
        self._finished = True
        duration_ms = max(0, int((time.perf_counter() - self.started) * 1000))
        steps = _complete_run(self.id, status, error, dropped_items, duration_ms)
        publish(
            self.session_id,
            "run_finished",
            {
                "run_id": self.id,
                "kind": self.kind,
                "step": None,
                "status": status,
                "steps": steps,
                "dropped_items": dropped_items,
                "duration_ms": duration_ms,
                "error": error,
            },
        )
        return self.id


def _insert_run(session_id: str, kind: str) -> tuple[str, str]:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            insert into agent_runs (demo_session_id, kind, status, steps)
            values (%s, %s, 'running', '[]')
            returning id::text, created_at
            """,
            (session_id, kind),
        ).fetchone()
    created = row[1]
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return row[0], created.isoformat()


def _append_step(run_id: str, step: dict) -> int:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            update agent_runs
            set steps = steps || %s::jsonb
            where id = %s
            returning jsonb_array_length(steps) - 1
            """,
            (Json([step]), run_id),
        ).fetchone()
    return int(row[0])


def _replace_step(run_id: str, index: int, step: dict) -> None:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "select steps from agent_runs where id = %s for update",
            (run_id,),
        ).fetchone()
        steps = list(row[0])
        steps[index] = step
        conn.execute(
            "update agent_runs set steps = %s where id = %s",
            (Json(steps), run_id),
        )


def _complete_run(
    run_id: str,
    status: str,
    error: str | None,
    dropped_items: int,
    duration_ms: int,
) -> list:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            update agent_runs
            set status = %s, error = %s, dropped_items = %s, duration_ms = %s
            where id = %s
            returning steps
            """,
            (status, error, dropped_items, duration_ms, run_id),
        ).fetchone()
    return row[0]
