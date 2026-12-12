"""Read-only MCP server for one sandbox. Tokens are stored as hashes."""

import asyncio
import base64
import hashlib
import secrets
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from urllib.parse import urlparse
from uuid import UUID

import psycopg
from fastapi import APIRouter, Cookie, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from app import llm
from app.cookies import attach_session
from app.practice import _schedule
from app.prep import (
    PREP_PROMPT,
    PREP_SCHEMA,
    _appointment,
    _latest_brief,
    _model_input,
    _store_brief,
    get_client_history,
)
from app.runs import Run
from app.seed import practice_today
from app.settings import settings
from app.store import claim_model_call, open_session, record_run
from app.validators import validate_brief

router = APIRouter()
OFF = "This connection is switched off."
INVALID = "This token is not valid."
CAP = "This practice already has three assistant tokens. Revoke one to create another."
NOT_IN_PRACTICE = "That session is not in this practice."
NO_CLIENT = "That client is not in this practice."
GUARD = (
    "Returns only practitioner-signed notes. Flags are verbatim quotes. "
    "Does not diagnose or assess risk."
)
PREP_CALL = "Called via MCP: get_prep_brief"
ACTIVE_LIMIT = 3
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_session: ContextVar[str | None] = ContextVar("mcp_session", default=None)


def _connect():
    return psycopg.connect(settings.database_url)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")


def _public_base() -> str:
    return settings.public_url.rstrip("/")


def _host_name() -> str:
    parsed = urlparse(_public_base())
    return parsed.hostname or "marginalia"


def resolve_token(token: str) -> str | None:
    if not token:
        return None
    with _connect() as conn:
        row = conn.execute(
            """
            select demo_session_id::text
            from mcp_tokens
            where token_hash = %s and revoked_at is null
            """,
            (_hash(token),),
        ).fetchone()
    if row is None:
        return None
    return row[0]


def _active_count(session_id: str) -> int:
    with _connect() as conn:
        row = conn.execute(
            """
            select count(*) from mcp_tokens
            where demo_session_id = %s and revoked_at is null
            """,
            (session_id,),
        ).fetchone()
    return int(row[0])


def issue_token(session_id: str) -> tuple[str, str, str]:
    if _active_count(session_id) >= ACTIVE_LIMIT:
        raise LimitError(CAP)
    token = _new_token()
    with _connect() as conn:
        row = conn.execute(
            """
            insert into mcp_tokens (token_hash, demo_session_id)
            values (%s, %s)
            returning token_hash, created_at
            """,
            (_hash(token), session_id),
        ).fetchone()
    return token, row[0], _iso(row[1])


def list_tokens(session_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            select token_hash, created_at
            from mcp_tokens
            where demo_session_id = %s and revoked_at is null
            order by created_at
            """,
            (session_id,),
        ).fetchall()
    return [{"id": row[0], "created_at": _iso(row[1])} for row in rows]


def revoke_token(session_id: str, token_id: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            """
            update mcp_tokens
            set revoked_at = now()
            where token_hash = %s and demo_session_id = %s and revoked_at is null
            returning token_hash
            """,
            (token_id, session_id),
        ).fetchone()
    return row is not None


class LimitError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _citation(session_number: int, iso_date: str) -> str:
    year, month, day = (int(part) for part in iso_date.split("-"))
    del year
    return f"Session {session_number} · {day} {_MONTHS[month - 1]}"


def _labels(notes: list[dict]) -> dict[str, str]:
    return {
        note["id"]: _citation(note["session_number"], note["date"])
        for note in notes
        if note.get("id") and note.get("date")
    }


def _cite(value, labels: dict[str, str]):
    if isinstance(value, dict):
        cited = {}
        for key, item in value.items():
            if key == "source_note_ids" and isinstance(item, list):
                citations = [labels[note_id] for note_id in item if note_id in labels]
                if citations:
                    cited["citations"] = citations
                continue
            if key in {"source_note_id", "assigned_in_note_id"} and isinstance(item, str):
                if item in labels:
                    cited["citation"] = labels[item]
                continue
            cited[key] = _cite(item, labels)
        return cited
    if isinstance(value, list):
        return [_cite(item, labels) for item in value]
    return value


def _clock(starts_at: str) -> str:
    return starts_at.split("T", 1)[1][:5]


def _homework(items) -> list[str]:
    if not isinstance(items, list):
        return []
    texts = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            texts.append(item["text"].strip())
        elif isinstance(item, str) and item.strip():
            texts.append(item.strip())
    return texts


def _client_id(session_id: str, alias: str) -> str | None:
    with _connect() as conn:
        row = conn.execute(
            """
            select id::text from clients
            where demo_session_id = %s and alias = %s
            """,
            (session_id, alias),
        ).fetchone()
    if row is None:
        return None
    return row[0]


def _trace(
    session_id: str,
    tool: str,
    summary: str,
    status: str = "ok",
    error: str | None = None,
    dropped: int = 0,
) -> None:
    if settings.feature_live_activity:
        run = Run(session_id, "mcp")
        with run.step(tool, summary) as handle:
            if status != "ok":
                handle.status = "error"
            if dropped:
                handle.dropped = dropped
        run.finish(status, error=error, dropped_items=dropped)
        return
    record_run(
        session_id,
        "mcp",
        status,
        [{"tool": tool, "summary": summary, "status": status, "ms": 0}],
        0,
        error,
        dropped,
    )


def _parse_day(value: str | None) -> date | None:
    if value is None or value == "":
        return practice_today() + timedelta(days=1)
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _sessions(session_id: str, day: date) -> dict:
    rows = _schedule(session_id, day)
    return {
        "date": day.isoformat(),
        "sessions": [
            {
                "appointment_id": row["appointment_id"],
                "alias": row["alias"],
                "time": _clock(row["starts_at"]),
                "session_number": row["session_number"],
            }
            for row in rows
        ],
    }


def _summary(session_id: str, alias: str) -> dict:
    client_id = _client_id(session_id, alias)
    if client_id is None:
        return {"error": NO_CLIENT}
    history = get_client_history(session_id, client_id)
    if history is None:
        return {"error": NO_CLIENT}
    recent = history["notes"][-3:]
    return {
        "alias": history["client"]["alias"],
        "presenting_problem": history["client"]["presenting_problem"],
        "goals": history["client"]["goals"],
        "signed_notes": [
            {
                "date": note["date"],
                "session_number": note["session_number"],
                "homework": _homework(note["homework"]),
            }
            for note in recent
        ],
    }


def _brief_payload(appointment: dict, history: dict, stored: dict) -> dict:
    labels = _labels(history["notes"])
    return {
        "appointment_id": appointment["appointment_id"],
        "alias": appointment["alias"],
        "session_number": appointment["session_number"],
        "session_date": appointment["session_date"].isoformat(),
        "brief": _cite(stored["brief"], labels),
    }


def _prepare(session_id: str, appointment_id: str) -> dict:
    if not _uuid(appointment_id):
        _trace(session_id, "get_prep_brief", PREP_CALL, "error", NOT_IN_PRACTICE)
        return {"error": NOT_IN_PRACTICE}
    appointment = _appointment(session_id, appointment_id)
    if appointment is None:
        _trace(session_id, "get_prep_brief", PREP_CALL, "error", NOT_IN_PRACTICE)
        return {"error": NOT_IN_PRACTICE}
    history = get_client_history(session_id, appointment["client_id"])
    if history is None:
        _trace(session_id, "get_prep_brief", PREP_CALL, "error", NO_CLIENT)
        return {"error": NO_CLIENT}
    stored = _latest_brief(session_id, appointment_id)
    dropped = 0
    if stored is None:
        if not llm.model_configured():
            message = "Add a Gemini key to prepare a brief."
            _trace(session_id, "get_prep_brief", PREP_CALL, "error", message)
            return {"error": message}
        if not claim_model_call(session_id):
            message = "This demo session has used its model calls."
            _trace(session_id, "get_prep_brief", PREP_CALL, "rate_limited", message)
            return {"error": message}
        try:
            raw = llm.generate_json(PREP_PROMPT, _model_input(appointment, history), PREP_SCHEMA)
        except llm.ModelError as exc:
            message = str(exc)
            if "quota" not in message:
                message = "The model could not prepare the brief. Try again in a moment."
            _trace(session_id, "get_prep_brief", PREP_CALL, "error", message)
            return {"error": message}
        goal_ids = {
            goal["id"]
            for goal in history["client"]["goals"]
            if isinstance(goal, dict) and "id" in goal
        }
        brief, dropped = validate_brief(raw, history["notes"], goal_ids)
        brief_id = _store_brief(session_id, appointment_id, brief, dropped)
        stored = {"id": brief_id, "brief": brief, "dropped_items": dropped}
    _trace(session_id, "get_prep_brief", PREP_CALL, dropped=dropped)
    return _brief_payload(appointment, history, stored)


def _allowed_hosts() -> list[str]:
    hosts = [
        "testserver",
        "127.0.0.1:*",
        "localhost:*",
        "demo.delegant.co.za",
        "demo.delegant.co.za:*",
    ]
    netloc = urlparse(_public_base()).netloc
    if netloc:
        hosts.append(netloc)
    return hosts


def _allowed_origins() -> list[str]:
    origins = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "https://demo.delegant.co.za",
    ]
    for value in (settings.public_url, settings.cors_origin):
        parsed = urlparse(value)
        if parsed.scheme and parsed.netloc:
            origins.append(f"{parsed.scheme}://{parsed.netloc}")
    return origins


mcp = FastMCP(
    "Marginalia",
    instructions=(
        "Read-only view of one fictional practice. "
        + GUARD
        + " Does not return drafts, unsigned notes, images, audio, or the raw written or dictated text."
    ),
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_allowed_hosts(),
        allowed_origins=_allowed_origins(),
    ),
)
_READ_ONLY = {"readOnlyHint": True, "destructiveHint": False}


@mcp.tool(annotations=_READ_ONLY)
async def list_upcoming_sessions(
    date: Annotated[
        str | None,
        Field(description="Practice date as YYYY-MM-DD. Defaults to tomorrow in Africa/Johannesburg."),
    ] = None,
) -> dict:
    """List this practice's sessions on a date: alias, time, and session number.

    Returns only practitioner-signed notes. Flags are verbatim quotes. Does not diagnose or assess risk.
    """
    session_id = _session.get()
    if not session_id:
        return {"error": INVALID}

    def work() -> dict:
        day = _parse_day(date)
        if day is None:
            message = "Use a date like 2026-12-13."
            _trace(session_id, "list_upcoming_sessions", "Called via MCP: list_upcoming_sessions", "error", message)
            return {"error": message}
        payload = _sessions(session_id, day)
        _trace(session_id, "list_upcoming_sessions", "Called via MCP: list_upcoming_sessions")
        return payload

    return await asyncio.to_thread(work)


@mcp.tool(annotations=_READ_ONLY)
async def get_client_summary(
    client_alias: Annotated[str, Field(description="The client's alias, for example Client R.")],
) -> dict:
    """Presenting problem, goals, and the last three signed notes' dates and homework.

    Returns only practitioner-signed notes. Flags are verbatim quotes. Does not diagnose or assess risk.
    """
    session_id = _session.get()
    if not session_id:
        return {"error": INVALID}

    def work() -> dict:
        payload = _summary(session_id, client_alias)
        status = "error" if payload.get("error") else "ok"
        _trace(
            session_id,
            "get_client_summary",
            "Called via MCP: get_client_summary",
            status,
            payload.get("error"),
        )
        return payload

    return await asyncio.to_thread(work)


@mcp.tool(
    annotations={"readOnlyHint": False, "destructiveHint": False},
)
async def get_prep_brief(
    appointment_id: Annotated[str, Field(description="The appointment id from list_upcoming_sessions.")],
) -> dict:
    """Latest validated prep brief for this appointment. Creates one when none is stored.

    Citations look like Session N · date. Returns only practitioner-signed notes.
    Flags are verbatim quotes. Does not diagnose or assess risk.
    May store a prep brief when this session does not have one.
    Does not change notes, appointments, or clients.
    """
    session_id = _session.get()
    if not session_id:
        return {"error": INVALID}
    return await asyncio.to_thread(_prepare, session_id, appointment_id)


mcp_http = mcp.streamable_http_app()


async def mcp_auth(request: Request, call_next):
    path = request.url.path
    if path != "/mcp" and not path.startswith("/mcp/"):
        return await call_next(request)
    if not settings.feature_mcp:
        return _error(404, "not_found", OFF)
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    session_id = None
    if scheme.lower() == "bearer" and token.strip():
        session_id = await asyncio.to_thread(resolve_token, token.strip())
    if not session_id:
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "unauthorized", "message": INVALID}},
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_ctx = _session.set(session_id)
    try:
        return await call_next(request)
    finally:
        _session.reset(token_ctx)


def ard_document() -> dict:
    public = _public_base()
    host = _host_name()
    return {
        "specVersion": "0.91",
        "host": {
            "displayName": "Marginalia",
            "identifier": host,
            "documentationUrl": f"{public}/connect",
        },
        "entries": [
            {
                "identifier": f"urn:air:{host}:server:marginalia",
                "displayName": "Marginalia",
                "type": "application/mcp-server-card+json",
                "url": f"{public}/.well-known/mcp/server.json",
                "description": (
                    "Read-only prep for one fictional practice. Signed notes only. Does not diagnose."
                ),
                "version": "0.1.0",
                "metadata": {
                    "endpoint": f"{public}/mcp",
                    "transport": "streamable-http",
                },
            }
        ],
    }


def server_card() -> dict:
    public = _public_base()
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": "za.co.delegant/marginalia",
        "description": "Read-only prep for one fictional practice. Signed notes only. No diagnosis.",
        "version": "0.1.0",
        "websiteUrl": public,
        "remotes": [{"type": "streamable-http", "url": f"{public}/mcp"}],
        "tools": ["list_upcoming_sessions", "get_client_summary", "get_prep_brief"],
    }


@router.get("/.well-known/ard.json")
async def wellknown_ard() -> JSONResponse:
    return JSONResponse(ard_document(), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/.well-known/mcp/server.json")
async def wellknown_server_card() -> JSONResponse:
    return JSONResponse(server_card(), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/api/mcp/tokens")
async def read_tokens(mg_session: Annotated[str | None, Cookie()] = None) -> JSONResponse:
    if not settings.feature_mcp:
        return _error(404, "not_found", OFF)
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    tokens = await asyncio.to_thread(list_tokens, session_id)
    return attach_session(JSONResponse({"tokens": tokens}), session_id)


@router.post("/api/mcp/tokens")
async def create_token(mg_session: Annotated[str | None, Cookie()] = None) -> JSONResponse:
    if not settings.feature_mcp:
        return _error(404, "not_found", OFF)
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    try:
        token, token_id, created_at = await asyncio.to_thread(issue_token, session_id)
    except LimitError as exc:
        return attach_session(_error(409, "limit", exc.message), session_id)
    return attach_session(
        JSONResponse({"token": token, "id": token_id, "created_at": created_at}),
        session_id,
    )


@router.post("/api/mcp/tokens/{token_id}/revoke")
async def revoke(
    token_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if not settings.feature_mcp:
        return _error(404, "not_found", OFF)
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    revoked = await asyncio.to_thread(revoke_token, session_id, token_id)
    if not revoked:
        return attach_session(_error(404, "not_found", "That token is not in this practice."), session_id)
    return attach_session(JSONResponse({"revoked": True}), session_id)
