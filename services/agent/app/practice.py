import asyncio
import json
import uuid
from datetime import date, datetime, time
from typing import Annotated

from fastapi import APIRouter, Cookie
from fastapi.responses import JSONResponse, StreamingResponse

from app import live as live_bus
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
              ),
              exists (
                select 1 from notes n
                where n.client_id = a.client_id
                  and n.demo_session_id = a.demo_session_id
                  and n.status = 'signed'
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
            "has_signed_history": row[6],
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


def _excerpt(body: dict, note_format: str) -> str:
    keys = ("data", "assessment", "plan") if note_format == "DAP" else ("subjective", "objective", "assessment", "plan")
    for key in keys:
        value = body.get(key) if isinstance(body, dict) else None
        if isinstance(value, str):
            text = " ".join(value.split())
            if text and text != "[Practitioner to complete]":
                return text[:180]
    return ""


def _moment(value: datetime | None, day: date) -> datetime:
    if value is not None:
        if value.tzinfo is None:
            value = value.replace(tzinfo=PRACTICE_TZ)
        return value.astimezone(PRACTICE_TZ)
    return datetime.combine(day, time(12, 0), tzinfo=PRACTICE_TZ)


def _timeline(session_id: str, client_id: str) -> dict | None:
    import psycopg

    found = _client(session_id, client_id)
    if found is None:
        return None
    with psycopg.connect(settings.database_url) as conn:
        note_rows = conn.execute(
            """
            select n.id::text, n.session_number, n.session_date, n.status, n.format, n.body,
                   n.appointment_id::text, a.starts_at
            from notes n
            left join appointments a on a.id = n.appointment_id
            where n.demo_session_id = %s and n.client_id = %s
            """,
            (session_id, client_id),
        ).fetchall()
        note_ids = [row[0] for row in note_rows]
        amendments: dict[str, list[dict]] = {note_id: [] for note_id in note_ids}
        if note_ids:
            for row in conn.execute(
                """
                select note_id::text, id::text, body, reason, created_at
                from amendments
                where note_id = any(%s)
                order by created_at
                """,
                (note_ids,),
            ).fetchall():
                amendments[row[0]].append(
                    {
                        "id": row[1],
                        "body": row[2],
                        "reason": row[3],
                        "created_at": _practice_iso(row[4]),
                    }
                )
        appointment_rows = conn.execute(
            """
            select id::text, starts_at, session_number, status
            from appointments
            where demo_session_id = %s and client_id = %s
            """,
            (session_id, client_id),
        ).fetchall()
    ranked: list[tuple[datetime, int, dict]] = []
    for row in note_rows:
        moment = _moment(row[7], row[2])
        ranked.append(
            (
                moment,
                1,
                {
                    "kind": "note",
                    "id": row[0],
                    "session_number": row[1],
                    "session_date": row[2].isoformat(),
                    "status": row[3],
                    "format": row[4],
                    "excerpt": _excerpt(row[5], row[4]),
                    "appointment_id": row[6],
                    "amendments": amendments.get(row[0], []),
                },
            )
        )
    for row in appointment_rows:
        moment = _moment(row[1], row[1].astimezone(PRACTICE_TZ).date())
        ranked.append(
            (
                moment,
                0,
                {
                    "kind": "appointment",
                    "id": row[0],
                    "starts_at": _practice_iso(row[1]),
                    "session_number": row[2],
                    "status": row[3],
                },
            )
        )
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"client": found, "entries": [item[2] for item in ranked]}


def _parse_since(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _runs(
    session_id: str,
    limit: int,
    *,
    active: bool = False,
    since: datetime | None = None,
) -> list[dict]:
    import psycopg

    bounded = min(max(limit, 1), 50)
    clauses = ["demo_session_id = %s"]
    params: list = [session_id]
    if active and since is not None:
        clauses.append("(status = 'running' or created_at >= %s)")
        params.append(since)
    elif active:
        clauses.append("status = 'running'")
    elif since is not None:
        clauses.append("created_at >= %s")
        params.append(since)
    params.append(bounded)
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            f"""
            select id::text, kind, status, steps, dropped_items, duration_ms, created_at
            from agent_runs
            where {" and ".join(clauses)}
            order by created_at desc
            limit %s
            """,
            params,
        ).fetchall()
    return [
        {
            "id": row[0],
            "kind": row[1],
            "status": row[2],
            "steps": row[3],
            "dropped_items": row[4],
            "duration_ms": row[5],
            "created_at": _practice_iso(row[6]),
        }
        for row in rows
    ]


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


async def _stream(session_id: str):
    queue = live_bus.subscribe(session_id)
    try:
        yield _sse("ready", {"run_id": "", "kind": "", "step": None})
        while True:
            try:
                event, payload = await asyncio.wait_for(queue.get(), timeout=live_bus.HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": heartbeat\n\n"
                continue
            yield _sse(event, payload)
    finally:
        live_bus.unsubscribe(session_id, queue)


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


@router.get("/api/clients/{client_id}/timeline")
async def client_timeline(
    client_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    found = await asyncio.to_thread(_timeline, session_id, client_id)
    if found is None:
        return attach_session(
            _error(404, "not_found", "That client is not in this practice."),
            session_id,
        )
    return attach_session(JSONResponse(found), session_id)


@router.get("/api/agent-runs/stream")
async def agent_runs_stream(
    mg_session: Annotated[str | None, Cookie()] = None,
) -> StreamingResponse:
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    response = StreamingResponse(
        _stream(session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
    return attach_session(response, session_id)


@router.get("/api/agent-runs")
async def agent_runs(
    limit: int = 20,
    active: int = 0,
    since: str | None = None,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if since and _parse_since(since) is None:
        return _error(400, "invalid_since", "That time could not be read.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    rows = await asyncio.to_thread(
        _runs,
        session_id,
        limit,
        active=active == 1,
        since=_parse_since(since),
    )
    return attach_session(JSONResponse(rows), session_id)
