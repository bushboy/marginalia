"""One-time phone links. The token is never stored, and the phone does not need the session cookie."""

import asyncio
import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import APIRouter, Cookie, Request, UploadFile
from fastapi.responses import JSONResponse

from app import fallbacks, llm
from app.capture import IMAGE_TYPES, _mime, _read_limited
from app.cookies import attach_session
from app.runs import Run
from app.settings import settings
from app.store import claim_model_call, open_session, record_run

router = APIRouter()
START_AGAIN = "Start again on your computer."
UNAVAILABLE = "Phone capture is not available."
TTL = timedelta(minutes=10)
EXTRACT_PROMPT = (
    Path(__file__).resolve().parent / "prompts" / "extract_written_note.txt"
).read_text(encoding="utf-8")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _connect():
    return psycopg.connect(settings.database_url)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _closed(row) -> bool:
    if row is None:
        return True
    _session_id, _appointment_id, expires_at, used_at = row
    if used_at is not None:
        return True
    return _aware(expires_at) <= datetime.now(timezone.utc)


def _lookup(token: str):
    with _connect() as conn:
        return conn.execute(
            """
            select demo_session_id::text, appointment_id::text, expires_at, used_at
            from demo_handoffs
            where token_hash = %s
            """,
            (_hash(token),),
        ).fetchone()


def _appointment_in_session(session_id: str, appointment_id: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            """
            select 1 from appointments
            where id = %s and demo_session_id = %s
            """,
            (appointment_id, session_id),
        ).fetchone()
    return row is not None


def _create(session_id: str, appointment_id: str, replace_token: str | None) -> tuple[str, datetime]:
    token = _new_token()
    expires_at = datetime.now(timezone.utc) + TTL
    with _connect() as conn:
        if replace_token:
            conn.execute(
                """
                update demo_handoffs
                set expires_at = now() - interval '1 minute'
                where token_hash = %s
                  and demo_session_id = %s
                  and appointment_id = %s
                  and used_at is null
                """,
                (_hash(replace_token), session_id, appointment_id),
            )
        conn.execute(
            """
            insert into demo_handoffs (token_hash, demo_session_id, appointment_id, expires_at)
            values (%s, %s, %s, %s)
            """,
            (_hash(token), session_id, appointment_id, expires_at),
        )
    return token, expires_at


def _mark_used(token: str) -> str | None:
    with _connect() as conn:
        row = conn.execute(
            """
            update demo_handoffs
            set used_at = now()
            where token_hash = %s and used_at is null and expires_at > now()
            returning demo_session_id::text
            """,
            (_hash(token),),
        ).fetchone()
    return row[0] if row else None


def _store_text(token: str, text: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            """
            update demo_handoffs
            set capture_text = %s, used_at = now()
            where token_hash = %s and used_at is null and expires_at > now()
            returning token_hash
            """,
            (text, _hash(token)),
        ).fetchone()
    return row is not None


def _status(session_id: str, appointment_id: str):
    with _connect() as conn:
        return conn.execute(
            """
            select capture_text, expires_at
            from demo_handoffs
            where demo_session_id = %s and appointment_id = %s
            order by (capture_text is not null) desc, expires_at desc
            limit 1
            """,
            (session_id, appointment_id),
        ).fetchone()


def _read_note(session_id: str, data: bytes, mime: str) -> tuple[str, str, str | None]:
    """Return status, text or empty, and an error message."""
    saved = fallbacks.lookup(data)
    if not llm.model_configured():
        if saved and "text" in saved:
            return "fallback", saved["text"], None
        return "error", "", "Add a Gemini key to read a new file. The samples still run without one."
    if not claim_model_call(session_id):
        return "rate_limited", "", "This demo session has used its model calls. Start a fresh browser window to continue."
    try:
        text = llm.extract_text(EXTRACT_PROMPT, data, mime)
    except llm.ModelError as exc:
        if saved and "text" in saved:
            return "fallback", saved["text"], str(exc)
        return "error", "", "The note could not be read. Take the photo again."
    return "ok", text, None


def _record(session_id: str, status: str, summary: str, error: str | None) -> None:
    if settings.feature_live_activity:
        run = Run(session_id, "extract")
        with run.step("extract_written_note", "Reading handwriting…", done="Read the handwritten note.") as current:
            if status != "ok":
                current.summary = summary
                if status == "error":
                    current.status = "error"
        run.finish(status, error=error)
        return
    record_run(
        session_id,
        "extract",
        status,
        [{"tool": "extract_written_note", "summary": summary, "ms": 0}],
        0,
        error,
    )


@router.post("/api/handoffs")
async def create_handoff(
    request: Request,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if not settings.feature_qr_handoff:
        return _error(404, "not_available", UNAVAILABLE)
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        payload = None
    payload = payload if isinstance(payload, dict) else {}
    appointment_id = payload.get("appointment_id")
    replace_token = payload.get("replace_token")
    if not isinstance(appointment_id, str) or not appointment_id:
        return _error(400, "missing_appointment", "Choose the session this note belongs to.")
    if replace_token is not None and not isinstance(replace_token, str):
        replace_token = None
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    if not await asyncio.to_thread(_appointment_in_session, session_id, appointment_id):
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )
    token, expires_at = await asyncio.to_thread(_create, session_id, appointment_id, replace_token)
    url = f"{settings.public_url.rstrip('/')}/m/capture?t={token}"
    return attach_session(
        JSONResponse({"url": url, "expires_at": expires_at.isoformat()}),
        session_id,
    )


@router.get("/api/handoffs/status")
async def handoff_status(
    appointment_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if not settings.feature_qr_handoff:
        return _error(404, "not_available", UNAVAILABLE)
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    if not await asyncio.to_thread(_appointment_in_session, session_id, appointment_id):
        return attach_session(
            _error(404, "not_found", "That session is not in this practice."),
            session_id,
        )
    row = await asyncio.to_thread(_status, session_id, appointment_id)
    if row is None:
        body = {"received": False}
    elif row[0]:
        body = {"received": True, "text": row[0], "expires_at": row[1].isoformat()}
    else:
        body = {"received": False, "expires_at": row[1].isoformat()}
    return attach_session(JSONResponse(body), session_id)


@router.post("/api/handoffs/{token}/redeem")
async def redeem_handoff(token: str) -> JSONResponse:
    if not settings.feature_qr_handoff:
        return _error(404, "not_available", UNAVAILABLE)
    session_id = await asyncio.to_thread(_mark_used, token)
    if session_id is None:
        return _error(404, "handoff_closed", START_AGAIN)
    return attach_session(JSONResponse({"ok": True}), session_id)


@router.post("/api/handoffs/{token}/image")
async def upload_handoff_image(token: str, image: UploadFile) -> JSONResponse:
    if not settings.feature_qr_handoff:
        return _error(404, "not_available", UNAVAILABLE)
    mime = _mime(image, IMAGE_TYPES)
    if mime is None:
        return _error(400, "unsupported_type", "Upload a JPG, PNG, or HEIC photo of the notes.")
    data = await _read_limited(image)
    if data is None:
        return _error(400, "file_too_large", "That file is over 10 MB. Use a smaller photo.")
    if not data:
        return _error(400, "empty_file", "That file is empty.")
    row = await asyncio.to_thread(_lookup, token)
    if _closed(row):
        return _error(404, "handoff_closed", START_AGAIN)
    session_id = row[0]
    status, text, error = await asyncio.to_thread(_read_note, session_id, data, mime)
    summary = {
        "ok": "Read the handwritten note.",
        "fallback": "Read the handwritten note.",
        "rate_limited": "Model call limit reached.",
        "error": "The model call failed.",
    }[status]
    await asyncio.to_thread(_record, session_id, status, summary, error)
    if not text:
        code = "rate_limited" if status == "rate_limited" else "model_unavailable"
        http_status = 429 if status == "rate_limited" else 503
        return _error(http_status, code, error or "The note could not be read. Take the photo again.")
    stored = await asyncio.to_thread(_store_text, token, text)
    if not stored:
        return _error(404, "handoff_closed", START_AGAIN)
    return JSONResponse({"text": text})
