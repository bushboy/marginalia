import json
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from psycopg.types.json import Json

PRACTICE_TZ = ZoneInfo("Africa/Johannesburg")
SEED_DIR = Path(__file__).resolve().parents[3] / "db" / "seed"


def practice_today():
    return datetime.now(PRACTICE_TZ).date()


def _load(name: str) -> list[dict]:
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


def _starts(day_offset: int, hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    day = practice_today() + timedelta(days=day_offset)
    return datetime.combine(day, time(hour, minute), tzinfo=PRACTICE_TZ)


def seed_if_empty(conn, session_id: str) -> bool:
    """Insert the fictional practice when this sandbox has no clients.

    The caller holds the transaction and a row lock on the session.
    """
    existing = conn.execute(
        "select 1 from clients where demo_session_id = %s limit 1",
        (session_id,),
    ).fetchone()
    if existing:
        return False

    clients = _load("clients.json")
    appointments = _load("appointments.json")
    notes = _load("notes.json")
    goals_by_client = {client["key"]: {goal["id"] for goal in client["goals"]} for client in clients}

    client_ids: dict[str, str] = {}
    for client in clients:
        row = conn.execute(
            """
            insert into clients (demo_session_id, alias, presenting_problem, goals)
            values (%s, %s, %s, %s)
            returning id::text
            """,
            (session_id, client["alias"], client["presenting_problem"], Json(client["goals"])),
        ).fetchone()
        client_ids[client["key"]] = row[0]

    appointment_ids: dict[tuple[str, int], str] = {}
    for appointment in appointments:
        starts = _starts(appointment["day_offset"], appointment["time"])
        row = conn.execute(
            """
            insert into appointments (
              demo_session_id, client_id, starts_at, session_number, status
            )
            values (%s, %s, %s, %s, %s)
            returning id::text
            """,
            (
                session_id,
                client_ids[appointment["client"]],
                starts,
                appointment["session_number"],
                appointment["status"],
            ),
        ).fetchone()
        appointment_ids[(appointment["client"], appointment["session_number"])] = row[0]

    for note in notes:
        key = (note["client"], note["session_number"])
        appointment_id = appointment_ids.get(key)
        if appointment_id is None:
            raise ValueError(f"No appointment for {note['client']} session {note['session_number']}")
        unknown = set(note["goals_touched"]) - goals_by_client[note["client"]]
        if unknown:
            raise ValueError(f"Unknown goals on {note['client']} session {note['session_number']}: {unknown}")
        appointment = next(
            item
            for item in appointments
            if item["client"] == note["client"] and item["session_number"] == note["session_number"]
        )
        starts = _starts(appointment["day_offset"], appointment["time"])
        row = conn.execute(
            """
            insert into notes (
              demo_session_id, client_id, appointment_id, session_number, session_date,
              format, body, homework, goals_touched, practitioner_flags,
              open_questions, decisions, status, signed_at
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '[]', '[]', 'signed', %s)
            returning id::text
            """,
            (
                session_id,
                client_ids[note["client"]],
                appointment_id,
                note["session_number"],
                starts.date(),
                note["format"],
                Json(note["body"]),
                Json(note["homework"]),
                Json(note["goals_touched"]),
                Json(note["practitioner_flags"]),
                starts,
            ),
        ).fetchone()
        for amendment in note.get("amendments", []):
            conn.execute(
                """
                insert into amendments (note_id, body, reason, created_at)
                values (%s, %s, %s, %s)
                """,
                (row[0], amendment["body"], amendment["reason"], starts + timedelta(days=1)),
            )
    return True
