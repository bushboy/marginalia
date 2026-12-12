import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import APIRouter, Cookie
from fastapi.responses import JSONResponse
from psycopg.types.json import Json

from app import llm
from app.cookies import attach_session
from app.seed import PRACTICE_TZ
from app.runs import Run
from app.settings import settings
from app.store import claim_model_call, open_session, record_run
from app.validators import validate_brief

router = APIRouter()
PROMPTS = Path(__file__).resolve().parent / "prompts"
PREP_PROMPT = (PROMPTS / "build_prep_brief.txt").read_text(encoding="utf-8")
PREP_SCHEMA = json.loads((PROMPTS / "build_prep_brief.schema.json").read_text(encoding="utf-8"))


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _connect():
    return psycopg.connect(settings.database_url)


def _practice_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=PRACTICE_TZ)
    return value.astimezone(PRACTICE_TZ).isoformat()


def _date_text(value) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=PRACTICE_TZ)
        return value.astimezone(PRACTICE_TZ).date().isoformat()
    return value.isoformat()


def _appointment(session_id: str, appointment_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            select a.id::text, a.session_number, a.starts_at,
                   c.id::text, c.alias, c.presenting_problem, c.goals
            from appointments a
            join clients c on c.id = a.client_id
            where a.id = %s and a.demo_session_id = %s
            """,
            (appointment_id, session_id),
        ).fetchone()
    if row is None:
        return None
    starts = row[2].astimezone(PRACTICE_TZ)
    return {
        "appointment_id": row[0],
        "session_number": row[1],
        "starts_at": starts,
        "session_date": starts.date(),
        "client_id": row[3],
        "alias": row[4],
        "presenting_problem": row[5],
        "goals": row[6],
    }


def get_client_history(session_id: str, client_id: str) -> dict | None:
    """Profile plus signed notes, oldest first, with amendments on each note."""
    with _connect() as conn:
        client = conn.execute(
            """
            select id::text, alias, presenting_problem, goals
            from clients
            where id = %s and demo_session_id = %s
            """,
            (client_id, session_id),
        ).fetchone()
        if client is None:
            return None
        rows = conn.execute(
            """
            select id::text, session_number, session_date, format, body, homework,
                   practitioner_flags
            from notes
            where demo_session_id = %s and client_id = %s and status = 'signed'
            order by session_date, session_number
            """,
            (session_id, client_id),
        ).fetchall()
        note_ids = [row[0] for row in rows]
        amendments: dict[str, list[dict]] = {note_id: [] for note_id in note_ids}
        if note_ids:
            for row in conn.execute(
                """
                select note_id::text, body, reason, created_at
                from amendments
                where note_id = any(%s)
                order by created_at
                """,
                (note_ids,),
            ).fetchall():
                amendments[row[0]].append(
                    {
                        "date": _date_text(row[3]),
                        "body": row[1],
                        "reason": row[2],
                    }
                )
    notes = [
        {
            "id": row[0],
            "date": row[2].isoformat(),
            "session_number": row[1],
            "format": row[3],
            "body": row[4],
            "homework": row[5],
            "practitioner_flags": row[6],
            "amendments": amendments.get(row[0], []),
        }
        for row in rows
    ]
    return {
        "client": {
            "id": client[0],
            "alias": client[1],
            "presenting_problem": client[2],
            "goals": client[3],
        },
        "notes": notes,
    }


def _model_input(appointment: dict, history: dict) -> dict:
    return {
        "appointment": {
            "id": appointment["appointment_id"],
            "date": appointment["session_date"].isoformat(),
            "session_number": appointment["session_number"],
        },
        "client": {
            "alias": history["client"]["alias"],
            "presenting_problem": history["client"]["presenting_problem"],
            "goals": history["client"]["goals"],
        },
        "notes": history["notes"],
    }


def _store_brief(session_id: str, appointment_id: str, brief: dict, dropped: int) -> str:
    from app.audio_cache import drop

    with _connect() as conn:
        previous = conn.execute(
            """
            select id::text from prep_briefs
            where demo_session_id = %s and appointment_id = %s
            """,
            (session_id, appointment_id),
        ).fetchall()
        row = conn.execute(
            """
            insert into prep_briefs (
              demo_session_id, appointment_id, body, dropped_items, model, from_fallback
            )
            values (%s, %s, %s, %s, %s, false)
            returning id::text
            """,
            (session_id, appointment_id, Json(brief), dropped, settings.llm_model),
        ).fetchone()
    for (old_id,) in previous:
        drop(old_id)
    return row[0]


def _latest_brief(session_id: str, appointment_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            select id::text, body, dropped_items
            from prep_briefs
            where demo_session_id = %s and appointment_id = %s
            order by created_at desc
            limit 1
            """,
            (session_id, appointment_id),
        ).fetchone()
    if row is None:
        return None
    return {"id": row[0], "brief": row[1], "dropped_items": row[2]}


def _public(appointment: dict, history: dict, stored: dict, run_id: str | None) -> dict:
    return {
        "id": stored["id"],
        "run_id": run_id,
        "dropped_items": stored["dropped_items"],
        "alias": appointment["alias"],
        "session_number": appointment["session_number"],
        "session_date": appointment["session_date"].isoformat(),
        "starts_at": _practice_iso(appointment["starts_at"]),
        "goals": history["client"]["goals"],
        "brief": stored["brief"],
        "sources": [
            {
                "id": note["id"],
                "session_number": note["session_number"],
                "session_date": note["date"],
            }
            for note in history["notes"]
        ],
    }


def _removed(count: int) -> str:
    noun = "item" if count == 1 else "items"
    return f"Validated citations, removed {count} {noun}."


def _citation_count(value) -> int:
    count = 0
    if isinstance(value, dict):
        ids = value.get("source_note_ids")
        if isinstance(ids, list):
            count += sum(isinstance(item, str) for item in ids)
        if isinstance(value.get("assigned_in_note_id"), str):
            count += 1
        if isinstance(value.get("source_note_id"), str):
            count += 1
        for key, child in value.items():
            if key in {"source_note_ids", "assigned_in_note_id", "source_note_id"}:
                continue
            count += _citation_count(child)
    elif isinstance(value, list):
        count += sum(_citation_count(item) for item in value)
    return count


async def _prep_live(appointment_id: str, mg_session: str | None) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    appointment = await asyncio.to_thread(_appointment, session_id, appointment_id)
    if appointment is None:
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )
    run = Run(session_id, "prep")
    try:
        with run.step("get_schedule", "Reading the session…") as current:
            current.summary = f"Read session {appointment['session_number']} for {appointment['alias']}"
        with run.step("get_client_history", "Reading the signed notes…") as current:
            history = await asyncio.to_thread(get_client_history, session_id, appointment["client_id"])
            if history is None:
                current.status = "error"
                current.summary = "That client is not in this practice."
            else:
                note_count = len(history["notes"])
                note_word = "note" if note_count == 1 else "notes"
                current.summary = f"Read {note_count} signed {note_word} for {appointment['alias']}"
        if history is None:
            run.finish("error", error="That client is not in this practice.")
            return attach_session(
                _error(404, "not_found", "That client is not in this practice."),
                session_id,
            )
        if not llm.model_configured():
            with run.step("build_prep_brief", "No model is configured.") as current:
                current.status = "error"
            run.finish("error", error="Model is not configured.")
            return attach_session(
                _error(503, "model_unconfigured", "Add a Gemini key to prepare a brief."),
                session_id,
            )
        if not await asyncio.to_thread(claim_model_call, session_id):
            with run.step("build_prep_brief", "Model call limit reached."):
                pass
            run_id = run.finish("rate_limited", error="This demo session has used its model calls.")
            return attach_session(
                _error(
                    429,
                    "rate_limited",
                    "This demo session has used its model calls. Start a fresh browser window to continue.",
                    run_id=run_id,
                ),
                session_id,
            )
        raw = None
        failure: llm.ModelError | None = None
        with run.step(
            "build_prep_brief",
            "Drafting the prep brief…",
            done="Drafted a prep brief from the signed notes.",
        ) as current:
            try:
                raw = await asyncio.to_thread(
                    llm.generate_json,
                    PREP_PROMPT,
                    _model_input(appointment, history),
                    PREP_SCHEMA,
                )
            except llm.ModelError as exc:
                failure = exc
                current.summary = "The model call failed."
                current.status = "error"
        if failure or raw is None:
            message = str(failure) if failure else "The model could not prepare the brief."
            if "quota" not in message:
                message = "The model could not prepare the brief. Try again in a moment."
            run_id = run.finish("error", error=str(failure) if failure else message)
            return attach_session(
                _error(503, "model_unavailable", message, run_id=run_id),
                session_id,
            )
        citations = _citation_count(raw)
        with run.step(
            "validate_prep_brief",
            f"Validating {citations} citations…",
            done="",
        ) as current:
            goal_ids = {
                goal["id"] for goal in history["client"]["goals"] if isinstance(goal, dict) and "id" in goal
            }
            brief, dropped = validate_brief(raw, history["notes"], goal_ids)
            current.summary = _removed(dropped)
            current.dropped = dropped
        brief_id = await asyncio.to_thread(_store_brief, session_id, appointment_id, brief, dropped)
        run_id = run.finish("ok", dropped_items=dropped)
        stored = {"id": brief_id, "brief": brief, "dropped_items": dropped}
        return attach_session(
            JSONResponse(_public(appointment, history, stored, run_id)),
            session_id,
        )
    except Exception as exc:
        run.finish("error", error=str(exc))
        raise


@router.get("/api/appointments/{appointment_id}/prep-brief")
async def read_prep_brief(
    appointment_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    appointment = await asyncio.to_thread(_appointment, session_id, appointment_id)
    if appointment is None:
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )
    stored = await asyncio.to_thread(_latest_brief, session_id, appointment_id)
    if stored is None:
        return attach_session(
            _error(404, "not_found", "No prep brief for this session yet."),
            session_id,
        )
    history = await asyncio.to_thread(get_client_history, session_id, appointment["client_id"])
    return attach_session(
        JSONResponse(_public(appointment, history, stored, None)),
        session_id,
    )


@router.post("/api/appointments/{appointment_id}/prep-brief")
async def create_prep_brief(
    appointment_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if settings.feature_live_activity:
        return await _prep_live(appointment_id, mg_session)
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    started = time.perf_counter()
    appointment = await asyncio.to_thread(_appointment, session_id, appointment_id)
    appointment_ms = int((time.perf_counter() - started) * 1000)
    if appointment is None:
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )

    history_started = time.perf_counter()
    history = await asyncio.to_thread(get_client_history, session_id, appointment["client_id"])
    history_ms = int((time.perf_counter() - history_started) * 1000)
    if history is None:
        return attach_session(
            _error(404, "not_found", "That client is not in this practice."),
            session_id,
        )
    note_count = len(history["notes"])
    note_word = "note" if note_count == 1 else "notes"
    steps = [
        {
            "tool": "get_schedule",
            "summary": f"Read session {appointment['session_number']} for {appointment['alias']}",
            "ms": appointment_ms,
        },
        {
            "tool": "get_client_history",
            "summary": f"Read {note_count} signed {note_word} for {appointment['alias']}",
            "ms": history_ms,
        },
    ]
    if not llm.model_configured():
        return attach_session(
            _error(503, "model_unconfigured", "Add a Gemini key to prepare a brief."),
            session_id,
        )
    if not await asyncio.to_thread(claim_model_call, session_id):
        run_id = await asyncio.to_thread(
            record_run,
            session_id,
            "prep",
            "rate_limited",
            steps + [{"tool": "build_prep_brief", "summary": "Model call limit reached.", "ms": 0}],
            appointment_ms + history_ms,
            "This demo session has used its model calls.",
        )
        return attach_session(
            _error(
                429,
                "rate_limited",
                "This demo session has used its model calls. Start a fresh browser window to continue.",
                run_id=run_id,
            ),
            session_id,
        )

    model_started = time.perf_counter()
    try:
        raw = await asyncio.to_thread(
            llm.generate_json,
            PREP_PROMPT,
            _model_input(appointment, history),
            PREP_SCHEMA,
        )
    except llm.ModelError as exc:
        model_ms = int((time.perf_counter() - model_started) * 1000)
        message = str(exc)
        if "quota" not in message:
            message = "The model could not prepare the brief. Try again in a moment."
        run_id = await asyncio.to_thread(
            record_run,
            session_id,
            "prep",
            "error",
            steps + [{"tool": "build_prep_brief", "summary": "The model call failed.", "ms": model_ms}],
            appointment_ms + history_ms + model_ms,
            str(exc),
        )
        return attach_session(
            _error(503, "model_unavailable", message, run_id=run_id),
            session_id,
        )

    model_ms = int((time.perf_counter() - model_started) * 1000)
    goal_ids = {
        goal["id"] for goal in history["client"]["goals"] if isinstance(goal, dict) and "id" in goal
    }
    validate_started = time.perf_counter()
    brief, dropped = validate_brief(raw, history["notes"], goal_ids)
    validate_ms = int((time.perf_counter() - validate_started) * 1000)
    brief_id = await asyncio.to_thread(_store_brief, session_id, appointment_id, brief, dropped)
    steps.extend(
        [
            {
                "tool": "build_prep_brief",
                "summary": "Drafted a prep brief from the signed notes.",
                "ms": model_ms,
            },
            {
                "tool": "validate_prep_brief",
                "summary": _removed(dropped),
                "ms": validate_ms,
            },
        ]
    )
    run_id = await asyncio.to_thread(
        record_run,
        session_id,
        "prep",
        "ok",
        steps,
        appointment_ms + history_ms + model_ms + validate_ms,
        None,
        dropped,
    )
    stored = {"id": brief_id, "brief": brief, "dropped_items": dropped}
    return attach_session(
        JSONResponse(_public(appointment, history, stored, run_id)),
        session_id,
    )
