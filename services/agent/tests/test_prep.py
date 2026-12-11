from datetime import timedelta
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import llm
from app.main import app
from app.migrate import apply_migrations
from app.seed import practice_today
from app.settings import settings


def _with_database(url: str, name: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{name}"))


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_prep_test"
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


def _stub(monkeypatch, captured: list):
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def generate(_prompt, payload, _schema):
        if "sources" in payload:
            return {
                "format": "SOAP",
                "sections": {
                    "subjective": "A draft that must stay out of the history.",
                    "objective": "",
                    "assessment": "",
                    "plan": "",
                },
                "homework": [],
                "goals_touched": [],
                "practitioner_flags": [],
                "open_questions": [],
            }
        captured.append(payload)
        amended = next(note for note in payload["notes"] if note["amendments"])
        first = payload["notes"][0]["id"]
        return {
            "summary": {
                "text": "The amended homework is a short wind-down.",
                "source_note_ids": [amended["id"], "fake-note"],
            },
            "themes": [{"text": "This theme cites nothing real.", "source_note_ids": ["fake-note"]}],
            "goals_progress": [
                {
                    "goal_id": "g1",
                    "status": "unclear",
                    "text": "Sleep is still the thread.",
                    "source_note_ids": [first],
                },
                {
                    "goal_id": "g9",
                    "status": "progressing",
                    "text": "Not a goal for this client.",
                    "source_note_ids": [first],
                },
            ],
            "homework_followup": [
                {"text": "Follow up the 10-minute wind-down.", "assigned_in_note_id": amended["id"]},
                {"text": "Invented task.", "assigned_in_note_id": "fake-note"},
            ],
            "practitioner_flags": [
                {
                    "quote": "10-minute wind-down",
                    "source_note_id": amended["id"],
                    "date": amended["date"],
                }
            ],
            "open_threads": [{"text": "A full paper is still ahead.", "source_note_ids": [first]}],
            "suggested_focus": [],
            "data_gaps": ["No note records whether a wind-down happened."],
        }

    monkeypatch.setattr(llm, "generate_json", generate)


def test_prep_uses_signed_history_and_stores_the_drops(practice_db, monkeypatch):
    captured: list = []
    _stub(monkeypatch, captured)
    today = practice_today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        today_row = client.get("/api/schedule", params={"date": today.isoformat()}).json()[0]
        drafted = client.post(
            "/api/notes/draft",
            json={
                "appointment_id": today_row["appointment_id"],
                "sources": {"written": "A private jotting.", "dictation": "A private recap."},
            },
        )
        assert drafted.status_code == 200
        tomorrow_rows = client.get("/api/schedule", params={"date": tomorrow}).json()
        client_r = next(row for row in tomorrow_rows if row["alias"].startswith("Client R"))

        missing = client.get(f"/api/appointments/{client_r['appointment_id']}/prep-brief")
        assert missing.status_code == 404

        created = client.post(f"/api/appointments/{client_r['appointment_id']}/prep-brief")
        assert created.status_code == 200
        body = created.json()
        assert body["dropped_items"] == 4
        assert body["brief"]["summary"]["text"].startswith("The amended homework")
        assert "fake-note" not in body["brief"]["summary"]["source_note_ids"]
        assert body["brief"]["themes"] == []
        assert [item["goal_id"] for item in body["brief"]["goals_progress"]] == ["g1"]
        assert body["brief"]["practitioner_flags"][0]["quote"] == "10-minute wind-down"
        assert body["brief"]["data_gaps"] == ["No note records whether a wind-down happened."]
        assert body["run_id"]

        history = captured[0]
        numbers = [note["session_number"] for note in history["notes"]]
        assert numbers == sorted(numbers)
        assert drafted.json()["id"] not in {note["id"] for note in history["notes"]}
        amended = next(note for note in history["notes"] if note["amendments"])
        assert "10-minute wind-down" in amended["amendments"][0]["body"]
        assert "25 minutes" in amended["body"]["plan"]

        again = client.get(f"/api/appointments/{client_r['appointment_id']}/prep-brief")
        assert again.status_code == 200
        assert again.json()["id"] == body["id"]
        assert again.json()["run_id"] is None

        regenerated = client.post(f"/api/appointments/{client_r['appointment_id']}/prep-brief")
        assert regenerated.status_code == 200
        assert regenerated.json()["id"] != body["id"]

        other = TestClient(app)
        other.post("/api/session")
        hidden = other.get(f"/api/appointments/{client_r['appointment_id']}/prep-brief")
        assert hidden.status_code == 404

    with psycopg.connect(practice_db) as conn:
        run = conn.execute(
            "select kind, status, steps, dropped_items from agent_runs where id = %s",
            (body["run_id"],),
        ).fetchone()
        stored = conn.execute(
            "select dropped_items from prep_briefs where id = %s",
            (body["id"],),
        ).fetchone()
    assert run[0] == "prep"
    assert run[1] == "ok"
    assert [step["tool"] for step in run[2]] == [
        "get_schedule",
        "get_client_history",
        "build_prep_brief",
        "validate_prep_brief",
    ]
    assert all(isinstance(step["ms"], int) for step in run[2])
    assert run[2][1]["summary"] == "Read 4 signed notes for Client R."
    assert "removed 4" in run[2][3]["summary"]
    assert run[3] == 4
    assert stored[0] == 4
