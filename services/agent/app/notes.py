import asyncio
import json
import time
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import APIRouter, Cookie, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Json

from app import fallbacks, llm
from app.cookies import attach_session
from app.seed import PRACTICE_TZ
from app.runs import Run
from app.settings import settings
from app.store import claim_model_call, open_session, record_run
from app.validators import unresolved_questions, validate_decisions, validate_draft, validate_sections

router = APIRouter()
PROMPTS = Path(__file__).resolve().parent / "prompts"
DRAFT_PROMPT = (PROMPTS / "draft_note.txt").read_text(encoding="utf-8")
DRAFT_SCHEMA = json.loads((PROMPTS / "draft_note.schema.json").read_text(encoding="utf-8"))
FORMATS = {"SOAP", "DAP"}


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _connect():
    return psycopg.connect(settings.database_url)


def _appointment(session_id: str, appointment_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            select a.id::text, a.session_number, a.starts_at, a.duration_min,
                   c.id::text, c.alias, c.goals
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
        "session_date": starts.date(),
        "duration_min": row[3],
        "client_id": row[4],
        "alias": row[5],
        "goals": row[6],
    }


def _amendments(conn, note_id: str) -> list[dict]:
    rows = conn.execute(
        """
        select id::text, body, reason, created_at
        from amendments
        where note_id = %s
        order by created_at
        """,
        (note_id,),
    ).fetchall()
    return [
        {
            "id": row[0],
            "body": row[1],
            "reason": row[2],
            "created_at": row[3].isoformat(),
        }
        for row in rows
    ]


def _load_note(session_id: str, note_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            select n.id::text, n.appointment_id::text, n.client_id::text, c.alias,
                   n.session_number, n.session_date, n.format, n.body, n.homework,
                   n.goals_touched, n.practitioner_flags, n.open_questions, n.decisions,
                   n.written_text, n.dictation_transcript, n.status, n.signed_at
            from notes n
            join clients c on c.id = n.client_id
            where n.id = %s and n.demo_session_id = %s
            """,
            (note_id, session_id),
        ).fetchone()
        if row is None:
            return None
        amendments = _amendments(conn, note_id)
    return _note_dict(row, amendments)


def _note_dict(row, amendments: list[dict]) -> dict:
    signed_at = row[16]
    return {
        "id": row[0],
        "appointment_id": row[1],
        "client_id": row[2],
        "alias": row[3],
        "session_number": row[4],
        "session_date": row[5].isoformat(),
        "format": row[6],
        "body": row[7],
        "homework": row[8],
        "goals_touched": row[9],
        "practitioner_flags": row[10],
        "open_questions": row[11],
        "decisions": row[12],
        "written_text": row[13],
        "dictation_transcript": row[14],
        "status": row[15],
        "signed_at": signed_at.isoformat() if signed_at else None,
        "amendments": amendments,
    }


def _insert_draft(session_id: str, appointment: dict, sources: dict, draft: dict) -> str:
    with _connect() as conn:
        row = conn.execute(
            """
            insert into notes (
              demo_session_id, client_id, appointment_id, session_number, session_date,
              format, body, homework, goals_touched, practitioner_flags, open_questions,
              decisions, written_text, dictation_transcript, status
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '[]', %s, %s, 'draft')
            returning id::text
            """,
            (
                session_id,
                appointment["client_id"],
                appointment["appointment_id"],
                appointment["session_number"],
                appointment["session_date"],
                draft["format"],
                Json(draft["body"]),
                Json(draft["homework"]),
                Json(draft["goals_touched"]),
                Json(draft["practitioner_flags"]),
                Json(draft["open_questions"]),
                sources["written"],
                sources["dictation"],
            ),
        ).fetchone()
        return row[0]


def _update_draft(session_id: str, note_id: str, body: dict | None, decisions: list | None) -> bool:
    assignments = ["updated_at = now()"]
    values: list = []
    if body is not None:
        assignments.append("body = %s")
        values.append(Json(body))
    if decisions is not None:
        assignments.append("decisions = %s")
        values.append(Json(decisions))
    values.extend([note_id, session_id])
    with _connect() as conn:
        row = conn.execute(
            f"""
            update notes
            set {", ".join(assignments)}
            where id = %s and demo_session_id = %s and status = 'draft'
            returning id::text
            """,
            values,
        ).fetchone()
        return row is not None


def _sign(session_id: str, note_id: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            """
            update notes
            set status = 'signed', signed_at = now(), updated_at = now()
            where id = %s and demo_session_id = %s and status = 'draft'
            returning id::text
            """,
            (note_id, session_id),
        ).fetchone()
        return row is not None


def _add_amendment(note_id: str, body: str, reason: str) -> dict:
    with _connect() as conn:
        row = conn.execute(
            """
            insert into amendments (note_id, body, reason)
            values (%s, %s, %s)
            returning id::text, body, reason, created_at
            """,
            (note_id, body, reason),
        ).fetchone()
    return {
        "id": row[0],
        "body": row[1],
        "reason": row[2],
        "created_at": row[3].isoformat(),
    }


def _quote_count(raw: dict) -> int:
    count = 0
    for flag in raw.get("practitioner_flags") or []:
        if isinstance(flag, dict) and isinstance(flag.get("quote"), str) and flag["quote"].strip():
            count += 1
    for item in raw.get("open_questions") or []:
        if not isinstance(item, dict):
            continue
        for key in ("written_quote", "dictation_quote"):
            quote = item.get(key)
            if isinstance(quote, str) and quote.strip():
                count += 1
    return count


def _citation_count(raw: dict) -> int:
    goals = [item for item in (raw.get("goals_touched") or []) if isinstance(item, str)]
    flags = [item for item in (raw.get("practitioner_flags") or []) if isinstance(item, dict)]
    return len(goals) + len(flags)


def _counted(verb: str, count: int, singular: str, plural: str) -> str:
    noun = singular if count == 1 else plural
    return f"{verb} {count} {noun}"


async def _draft_live(
    session_id: str,
    appointment: dict,
    note_format: str,
    written: str,
    dictation: str,
    saved: dict | None,
) -> JSONResponse:
    run = Run(session_id, "draft")
    goal_ids = {goal["id"] for goal in appointment["goals"] if isinstance(goal, dict) and "id" in goal}
    sources = {"written": written, "dictation": dictation}

    async def store(raw: dict, status: str, reason: str | None) -> JSONResponse:
        quotes = _quote_count(raw)
        citations = _citation_count(raw)
        with run.step(
            "check_quotes",
            f"{_counted('Checking', quotes, 'quote', 'quotes')} against sources…",
            done=f"{_counted('Checked', quotes, 'quote', 'quotes')} against sources.",
        ):
            pass
        with run.step(
            "validate_citations",
            f"{_counted('Validating', citations, 'citation', 'citations')}…",
            done=f"{_counted('Validated', citations, 'citation', 'citations')}.",
        ) as current:
            draft, dropped = validate_draft(
                raw,
                note_format=note_format,
                written=written,
                dictation=dictation,
                goal_ids=goal_ids,
            )
            current.dropped = dropped
        note_id = await asyncio.to_thread(_insert_draft, session_id, appointment, sources, draft)
        run_id = run.finish(status, error=reason, dropped_items=dropped)
        note = await asyncio.to_thread(_load_note, session_id, note_id)
        note["run_id"] = run_id
        note["dropped_items"] = dropped
        note["from_fallback"] = status == "fallback"
        return attach_session(JSONResponse(note), session_id)

    try:
        if not llm.model_configured():
            if saved:
                with run.step(
                    "draft_note",
                    "Drafting from 2 sources…",
                    done="Used the saved example because the live model was unavailable.",
                ):
                    pass
                return await store(saved, "fallback", "Model is not configured.")
            with run.step("draft_note", "No model is configured.") as current:
                current.status = "error"
            run.finish("error", error="Model is not configured.")
            return attach_session(
                _error(503, "model_unconfigured", "Add a Gemini key to draft a note."),
                session_id,
            )
        if not await asyncio.to_thread(claim_model_call, session_id):
            with run.step("draft_note", "Model call limit reached."):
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

        model_input = {
            "format": note_format,
            "session": {
                "date": appointment["session_date"].isoformat(),
                "session_number": appointment["session_number"],
                "duration_min": appointment["duration_min"],
                "modality": "in-person",
            },
            "client": {"alias": appointment["alias"], "goals": appointment["goals"]},
            "sources": sources,
        }
        raw = None
        failure: llm.ModelError | None = None
        with run.step(
            "draft_note",
            "Drafting from 2 sources…",
            done="Drafted a note from the two confirmed sources.",
        ) as current:
            try:
                raw = await asyncio.to_thread(llm.generate_json, DRAFT_PROMPT, model_input, DRAFT_SCHEMA)
            except llm.ModelError as exc:
                failure = exc
                if saved:
                    current.summary = "Used the saved example because the live model was unavailable."
                else:
                    current.summary = "The model call failed."
                    current.status = "error"
        if failure and not saved:
            message = str(failure)
            if "quota" not in message:
                message = "The model could not draft the note. Try again in a moment."
            run_id = run.finish("error", error=str(failure))
            return attach_session(
                _error(503, "model_unavailable", message, run_id=run_id),
                session_id,
            )
        if failure and saved:
            return await store(saved, "fallback", str(failure))
        return await store(raw or {}, "ok", None)
    except Exception as exc:
        run.finish("error", error=str(exc))
        raise


@router.post("/api/notes/draft")
async def create_draft(
    request: Request,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return _error(400, "invalid_body", "The draft request could not be read.")
    if not isinstance(payload, dict):
        return _error(400, "invalid_body", "The draft request could not be read.")
    appointment_id = payload.get("appointment_id")
    note_format = payload.get("format") or "SOAP"
    sources = payload.get("sources") if isinstance(payload.get("sources"), dict) else {}
    written = sources.get("written")
    dictation = sources.get("dictation")
    if not isinstance(appointment_id, str) or not appointment_id:
        return _error(400, "missing_appointment", "Choose the session this note belongs to.")
    if note_format not in FORMATS:
        return _error(400, "invalid_format", "Choose SOAP or DAP.")
    if not isinstance(written, str) or not isinstance(dictation, str):
        return _error(400, "missing_sources", "Confirm the written note and the dictation before drafting.")

    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    appointment = await asyncio.to_thread(_appointment, session_id, appointment_id)
    if appointment is None:
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )
    saved = fallbacks.lookup_texts(written, dictation)
    if settings.feature_live_activity:
        return await _draft_live(session_id, appointment, note_format, written, dictation, saved)

    async def serve_saved(reason: str, ms: int) -> JSONResponse:
        goal_ids = {goal["id"] for goal in appointment["goals"] if isinstance(goal, dict) and "id" in goal}
        draft, dropped = validate_draft(
            saved,
            note_format=note_format,
            written=written,
            dictation=dictation,
            goal_ids=goal_ids,
        )
        note_id = await asyncio.to_thread(
            _insert_draft,
            session_id,
            appointment,
            {"written": written, "dictation": dictation},
            draft,
        )
        run_id = await asyncio.to_thread(
            record_run,
            session_id,
            "draft",
            "fallback",
            [
                {
                    "tool": "draft_note",
                    "summary": "Used the saved example because the live model was unavailable.",
                    "ms": ms,
                }
            ],
            ms,
            reason,
            dropped,
        )
        note = await asyncio.to_thread(_load_note, session_id, note_id)
        note["run_id"] = run_id
        note["dropped_items"] = dropped
        note["from_fallback"] = True
        return attach_session(JSONResponse(note), session_id)

    if not llm.model_configured():
        if saved:
            return await serve_saved("Model is not configured.", 0)
        return attach_session(
            _error(503, "model_unconfigured", "Add a Gemini key to draft a note."),
            session_id,
        )
    if not await asyncio.to_thread(claim_model_call, session_id):
        run_id = await asyncio.to_thread(
            record_run,
            session_id,
            "draft",
            "rate_limited",
            [{"tool": "draft_note", "summary": "Model call limit reached.", "ms": 0}],
            0,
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

    model_input = {
        "format": note_format,
        "session": {
            "date": appointment["session_date"].isoformat(),
            "session_number": appointment["session_number"],
            "duration_min": appointment["duration_min"],
            "modality": "in-person",
        },
        "client": {"alias": appointment["alias"], "goals": appointment["goals"]},
        "sources": {"written": written, "dictation": dictation},
    }
    started = time.perf_counter()
    try:
        raw = await asyncio.to_thread(llm.generate_json, DRAFT_PROMPT, model_input, DRAFT_SCHEMA)
    except llm.ModelError as exc:
        ms = int((time.perf_counter() - started) * 1000)
        if saved:
            return await serve_saved(str(exc), ms)
        message = str(exc)
        if "quota" not in message:
            message = "The model could not draft the note. Try again in a moment."
        run_id = await asyncio.to_thread(
            record_run,
            session_id,
            "draft",
            "error",
            [{"tool": "draft_note", "summary": "The model call failed.", "ms": ms}],
            ms,
            str(exc),
        )
        return attach_session(
            _error(503, "model_unavailable", message, run_id=run_id),
            session_id,
        )

    goal_ids = {goal["id"] for goal in appointment["goals"] if isinstance(goal, dict) and "id" in goal}
    draft, dropped = validate_draft(
        raw,
        note_format=note_format,
        written=written,
        dictation=dictation,
        goal_ids=goal_ids,
    )
    note_id = await asyncio.to_thread(
        _insert_draft,
        session_id,
        appointment,
        {"written": written, "dictation": dictation},
        draft,
    )
    ms = int((time.perf_counter() - started) * 1000)
    run_id = await asyncio.to_thread(
        record_run,
        session_id,
        "draft",
        "ok",
        [{"tool": "draft_note", "summary": "Drafted a note from the two confirmed sources.", "ms": ms}],
        ms,
        None,
        dropped,
    )
    note = await asyncio.to_thread(_load_note, session_id, note_id)
    note["run_id"] = run_id
    note["dropped_items"] = dropped
    note["from_fallback"] = False
    return attach_session(JSONResponse(note), session_id)


@router.get("/api/notes/{note_id}")
async def read_note(
    note_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    note = await asyncio.to_thread(_load_note, session_id, note_id)
    if note is None:
        return attach_session(_error(404, "not_found", "That note is not in this practice."), session_id)
    return attach_session(JSONResponse(note), session_id)


@router.patch("/api/notes/{note_id}")
async def update_note(
    note_id: str,
    request: Request,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return _error(400, "invalid_body", "The update could not be read.")
    if not isinstance(payload, dict):
        return _error(400, "invalid_body", "The update could not be read.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    note = await asyncio.to_thread(_load_note, session_id, note_id)
    if note is None:
        return attach_session(_error(404, "not_found", "That note is not in this practice."), session_id)
    if note["status"] == "signed":
        return attach_session(
            _error(409, "signed", "Signed notes are append-only. Add an amendment instead."),
            session_id,
        )
    body = None
    decisions = None
    if "body" in payload:
        try:
            body = validate_sections(payload["body"], note["format"])
        except ValueError as exc:
            return attach_session(_error(400, "invalid_body", str(exc)), session_id)
    if "decisions" in payload:
        try:
            decisions = validate_decisions(payload["decisions"], note["open_questions"])
        except ValueError as exc:
            return attach_session(_error(400, "invalid_decisions", str(exc)), session_id)
    if body is None and decisions is None:
        return attach_session(JSONResponse(note), session_id)
    saved = await asyncio.to_thread(_update_draft, session_id, note_id, body, decisions)
    if not saved:
        return attach_session(
            _error(409, "signed", "Signed notes are append-only. Add an amendment instead."),
            session_id,
        )
    updated = await asyncio.to_thread(_load_note, session_id, note_id)
    return attach_session(JSONResponse(updated), session_id)


@router.post("/api/notes/{note_id}/sign")
async def sign_note(
    note_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    note = await asyncio.to_thread(_load_note, session_id, note_id)
    if note is None:
        return attach_session(_error(404, "not_found", "That note is not in this practice."), session_id)
    if note["status"] == "signed":
        return attach_session(JSONResponse(note), session_id)
    open_ids = unresolved_questions(note["open_questions"], note["decisions"])
    if open_ids:
        return attach_session(
            _error(409, "unresolved", "Resolve every open question before signing."),
            session_id,
        )
    signed = await asyncio.to_thread(_sign, session_id, note_id)
    if not signed:
        return attach_session(
            _error(409, "signed", "Signed notes are append-only. Add an amendment instead."),
            session_id,
        )
    updated = await asyncio.to_thread(_load_note, session_id, note_id)
    return attach_session(JSONResponse(updated), session_id)


@router.post("/api/notes/{note_id}/amendments")
async def add_amendment(
    note_id: str,
    request: Request,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return _error(400, "invalid_body", "The amendment could not be read.")
    if not isinstance(payload, dict):
        return _error(400, "invalid_body", "The amendment could not be read.")
    body = payload.get("body")
    reason = payload.get("reason")
    if not isinstance(body, str) or not body.strip() or not isinstance(reason, str) or not reason.strip():
        return _error(400, "invalid_body", "An amendment needs the corrected wording and a reason.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    note = await asyncio.to_thread(_load_note, session_id, note_id)
    if note is None:
        return attach_session(_error(404, "not_found", "That note is not in this practice."), session_id)
    if note["status"] != "signed":
        return attach_session(
            _error(409, "not_signed", "Sign the note before adding an amendment."),
            session_id,
        )
    amendment = await asyncio.to_thread(_add_amendment, note_id, body.strip(), reason.strip())
    return attach_session(JSONResponse(amendment), session_id)
