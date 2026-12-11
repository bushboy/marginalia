import json
import time
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.migrate import apply_migrations
from app.seed import PRACTICE_TZ, practice_today
from app.settings import settings

ROOT = Path(__file__).resolve().parents[3]
SEED = ROOT / "db" / "seed"


def _with_database(url: str, name: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{name}"))


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_session_test"
    test_url = _with_database(settings.database_url, name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
            (name,),
        )
        conn.execute(f'drop database if exists "{name}"')
        conn.execute(f'create database "{name}"')
    monkeypatch.setattr(settings, "database_url", test_url)
    apply_migrations(test_url)
    try:
        yield test_url
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(
                "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
                (name,),
            )
            conn.execute(f'drop database if exists "{name}"')


def test_seed_files_match_the_practice():
    clients = json.loads((SEED / "clients.json").read_text(encoding="utf-8"))
    appointments = json.loads((SEED / "appointments.json").read_text(encoding="utf-8"))
    notes = json.loads((SEED / "notes.json").read_text(encoding="utf-8"))
    blob = json.dumps({"clients": clients, "appointments": appointments, "notes": notes})
    assert "202" not in blob

    by_key = {client["key"]: client for client in clients}
    assert set(by_key) == {"T", "R", "L", "M"}
    assert by_key["T"]["presenting_problem"] == "Panic episodes at work since a role change"
    assert by_key["M"]["alias"] == "Client M."
    for client in clients:
        assert 2 <= len(client["goals"]) <= 3

    notes_for = {}
    for note in notes:
        notes_for.setdefault(note["client"], []).append(note)
        assert note["homework"]
    for key, group in notes_for.items():
        assert 3 <= len(group) <= 5, key

    today = [item for item in appointments if item["day_offset"] == 0]
    tomorrow = [item for item in appointments if item["day_offset"] == 1]
    assert [(item["client"], item["session_number"]) for item in today] == [("T", 7)]
    assert [(item["client"], item["time"], item["session_number"]) for item in tomorrow] == [
        ("R", "09:00", 5),
        ("L", "11:00", 4),
        ("M", "14:00", 6),
    ]
    for key in ("T", "R", "L", "M"):
        offsets = sorted(
            item["day_offset"] for item in appointments if item["client"] == key
        )
        assert all(right - left == 7 for left, right in zip(offsets, offsets[1:]))

    flags = [flag for note in notes for flag in note["practitioner_flags"]]
    assert any(flag["quote"] and flag["source"] == "written" for flag in flags)

    amended = next(note for note in notes if note["client"] == "R" and note.get("amendments"))
    original = amended["homework"][0]["text"]
    correction = amended["amendments"][0]["body"]
    assert "25 minutes" in original
    assert "10-minute wind-down" in correction

    discussed = set()
    mentioned = []
    for note in notes_for["M"]:
        discussed.update(note["goals_touched"])
        mentioned.append(json.dumps(note))
    undiscussed = next(goal for goal in by_key["M"]["goals"] if goal["id"] not in discussed)
    assert undiscussed["id"] == "g3"
    assert undiscussed["text"] not in " ".join(mentioned)


def test_session_seeds_once_and_a_new_cookie_is_a_new_sandbox(practice_db):
    with TestClient(app) as client:
        started = time.perf_counter()
        first = client.post("/api/session")
        elapsed = time.perf_counter() - started
        second = client.post("/api/session")
    with TestClient(app) as fresh:
        unknown = fresh.post("/api/session", headers={"cookie": f"mg_session={uuid.uuid4()}"})
    assert elapsed < 3
    assert first.status_code == 200
    assert first.json()["seeded"] is True
    assert first.cookies["mg_session"] == first.json()["session_id"]
    assert second.json() == {"session_id": first.json()["session_id"], "seeded": False}
    assert unknown.json()["seeded"] is True
    assert unknown.json()["session_id"] != first.json()["session_id"]

    with psycopg.connect(practice_db) as conn:
        counts = conn.execute(
            """
            select demo_session_id::text, count(*)
            from clients
            group by demo_session_id
            """
        ).fetchall()
    assert dict(counts) == {first.json()["session_id"]: 4, unknown.json()["session_id"]: 4}


def test_schedule_and_client_stay_inside_the_sandbox(practice_db):
    today = practice_today()
    with TestClient(app) as client:
        opened = client.post("/api/session")
        assert opened.json()["seeded"] is True
        today_rows = client.get("/api/schedule", params={"date": today.isoformat()}).json()
        tomorrow_rows = client.get(
            "/api/schedule", params={"date": (today + timedelta(days=1)).isoformat()}
        ).json()
        past_rows = client.get(
            "/api/schedule", params={"date": (today - timedelta(days=7)).isoformat()}
        ).json()
        missing = client.get("/api/schedule")
        client_id = today_rows[0]["client_id"]
        own = client.get(f"/api/clients/{client_id}")

    assert [(row["alias"], row["session_number"], row["has_signed_note"]) for row in today_rows] == [
        ("Client T.", 7, False)
    ]
    assert today_rows[0]["has_signed_history"] is True
    assert all(row["has_signed_history"] is True for row in tomorrow_rows)
    assert today_rows[0]["starts_at"].startswith(f"{today.isoformat()}T15:00:00")
    assert [(row["alias"], row["session_number"], row["starts_at"][11:16]) for row in tomorrow_rows] == [
        ("Client R.", 5, "09:00"),
        ("Client L.", 4, "11:00"),
        ("Client M.", 6, "14:00"),
    ]
    assert all(row["has_signed_note"] is False for row in tomorrow_rows)
    signed = next(row for row in past_rows if row["alias"] == "Client T.")
    assert signed["session_number"] == 6
    assert signed["has_signed_note"] is True
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "invalid_date"

    assert own.status_code == 200
    body = own.json()
    assert body["alias"] == "Client T."
    assert body["presenting_problem"] == "Panic episodes at work since a role change"
    assert {goal["id"] for goal in body["goals"]} == {"g1", "g2", "g3"}

    with TestClient(app) as other:
        other.post("/api/session")
        foreign = other.get(f"/api/clients/{client_id}")
        other_today = other.get("/api/schedule", params={"date": today.isoformat()}).json()
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"
    assert "goals" not in foreign.json()
    assert other_today[0]["client_id"] != client_id
    assert other_today[0]["alias"] == "Client T."
    assert ZoneInfo("Africa/Johannesburg") == PRACTICE_TZ


def test_timeline_and_runs_stay_inside_the_sandbox(practice_db):
    from psycopg.types.json import Json

    from app.store import record_run

    today = practice_today()
    with TestClient(app) as client:
        opened = client.post("/api/session")
        session_id = opened.json()["session_id"]
        client_id = client.get("/api/schedule", params={"date": today.isoformat()}).json()[0]["client_id"]
        with psycopg.connect(practice_db) as conn:
            conn.execute(
                """
                insert into notes (
                  demo_session_id, client_id, session_number, session_date, format, body, status
                )
                values (%s, %s, 9, %s, 'SOAP', %s, 'draft')
                """,
                (session_id, client_id, today, Json({"subjective": "A draft still on the timeline."})),
            )
        timeline = client.get(f"/api/clients/{client_id}/timeline")
        assert timeline.status_code == 200
        body = timeline.json()
        assert body["client"]["alias"] == "Client T."
        notes = [entry for entry in body["entries"] if entry["kind"] == "note"]
        appointments = [entry for entry in body["entries"] if entry["kind"] == "appointment"]
        assert [entry["session_number"] for entry in notes] == [9, 6, 5, 4, 3]
        assert notes[0]["status"] == "draft"
        assert notes[1]["status"] == "signed"
        assert appointments[0]["session_number"] == 7
        assert body["entries"][0] == appointments[0]
        record_run(
            session_id,
            "prep",
            "ok",
            [{"tool": "get_client_history", "summary": "Read 4 signed notes for Client T.", "ms": 12}],
            40,
            dropped_items=2,
        )
        runs = client.get("/api/agent-runs").json()
        assert runs[0]["dropped_items"] == 2
        assert runs[0]["steps"][0]["tool"] == "get_client_history"
        assert runs[0]["steps"][0]["ms"] == 12

        tomorrow = client.get("/api/schedule", params={"date": (today + timedelta(days=1)).isoformat()}).json()
        client_r = next(row["client_id"] for row in tomorrow if row["alias"] == "Client R.")
        history = client.get(f"/api/clients/{client_r}/timeline").json()
        amended = next(
            entry
            for entry in history["entries"]
            if entry["kind"] == "note" and entry["amendments"]
        )
        assert "10-minute wind-down" in amended["amendments"][0]["body"]
        assert history["entries"][0]["kind"] == "appointment"
        assert history["entries"][0]["session_number"] == 5

    with TestClient(app) as other:
        other.post("/api/session")
        hidden = other.get(f"/api/clients/{client_id}/timeline")
        foreign_runs = other.get("/api/agent-runs").json()
    assert hidden.status_code == 404
    assert foreign_runs == []
