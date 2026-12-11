import asyncio
import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie
from fastapi.responses import JSONResponse

from app.cookies import attach_session
from app.seed import PRACTICE_TZ
from app.settings import settings
from app.store import open_session

router = APIRouter()


def _practice_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=PRACTICE_TZ)
    return value.astimezone(PRACTICE_TZ).isoformat()


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _schedule(session_id: str, day: date) -> list[dict]:
    import psycopg

    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            """
            select
              a.id::text,
              a.starts_at,
              a.client_id::text,
              c.alias,
              a.session_number,
              exists (
                select 1 from notes n
                where n.appointment_id = a.id and n.status = 'signed'
              )
            from appointments a
            join clients c on c.id = a.client_id
            where a.demo_session_id = %s
              and (a.starts_at at time zone %s)::date = %s
            order by a.starts_at
            """,
            (session_id, PRACTICE_TZ.key, day),
        ).fetchall()
    return [
        {
            "appointment_id": row[0],
            "starts_at": _practice_iso(row[1]),
            "client_id": row[2],
            "alias": row[3],
            "session_number": row[4],
            "has_signed_note": row[5],
        }
        for row in rows
    ]


def _client(session_id: str, client_id: str) -> dict | None:
    import psycopg

    try:
        uuid.UUID(client_id)
    except ValueError:
        return None
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            select id::text, alias, presenting_problem, goals
            from clients
            where id = %s and demo_session_id = %s
            """,
            (client_id, session_id),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "alias": row[1],
        "presenting_problem": row[2],
        "goals": row[3],
    }


@router.post("/api/session")
async def create_session(mg_session: Annotated[str | None, Cookie()] = None) -> JSONResponse:
    session_id, seeded = await asyncio.to_thread(open_session, mg_session)
    return attach_session(
        JSONResponse({"session_id": session_id, "seeded": seeded}),
        session_id,
    )


@router.get("/api/schedule")
async def schedule(
    date: str | None = None,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    day = _parse_day(date)
    if day is None:
        return _error(400, "invalid_date", "Choose a date as YYYY-MM-DD.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    rows = await asyncio.to_thread(_schedule, session_id, day)
    return attach_session(JSONResponse(rows), session_id)


@router.get("/api/clients/{client_id}")
async def client_detail(
    client_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    found = await asyncio.to_thread(_client, session_id, client_id)
    if found is None:
        return attach_session(
            _error(404, "not_found", "That client is not in this practice."),
            session_id,
        )
    return attach_session(JSONResponse(found), session_id)
