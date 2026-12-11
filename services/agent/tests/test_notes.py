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
    name = "marginalia_notes_test"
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


def _model(monkeypatch, sections=None, note_format="SOAP"):
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def generate(_prompt, _payload, _schema):
        return {
            "format": note_format,
            "sections": sections
            or {
                "subjective": "Client T. reported panic when the agenda shifts.",
                "objective": "",
                "assessment": "[Practitioner to complete]",
                "plan": "The homework is not chosen here.",
                "extra": "drop me",
            },
            "homework": [{"text": "See the open question."}],
            "goals_touched": ["g1", "g9"],
            "practitioner_flags": [
                {"quote": "safety plan reviewed, no change", "source": "written"},
                {"quote": "invented safety rating", "source": "dictation"},
            ],
            "open_questions": [
                {
                    "kind": "conflict",
                    "question": "Your note says breathing exercises; your dictation says a thought diary. Which should go in the record?",
                    "written_quote": "breathing 2×/day",
                    "dictation_quote": "thought diary",
                },
                {
                    "kind": "reflective",
                    "question": "Note contains reflective material; include in record?",
                    "written_quote": "felt pulled to reassure again",
                    "dictation_quote": "",
                },
            ],
        }

    monkeypatch.setattr(llm, "generate_json", generate)


def _sources():
    return {
        "written": "hw: breathing 2×/day\nsafety plan reviewed, no change\nfelt pulled to reassure again — notice",
        "dictation": "Homework for this week is a thought diary.",
    }


def test_draft_is_stored_and_signing_waits_for_decisions(practice_db, monkeypatch):
    _model(monkeypatch)
    today = practice_today().isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        appointment_id = client.get("/api/schedule", params={"date": today}).json()[0]["appointment_id"]
        created = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "sources": _sources()},
        )
        assert created.status_code == 200
        note = created.json()
        assert note["status"] == "draft"
        assert note["format"] == "SOAP"
        assert note["written_text"].startswith("hw:")
        assert note["dictation_transcript"].endswith("thought diary.")
        assert note["goals_touched"] == ["g1"]
        assert note["practitioner_flags"] == [
            {"quote": "safety plan reviewed, no change", "source": "written"}
        ]
        assert note["body"]["objective"] == "[Practitioner to complete]"
        assert "extra" not in note["body"]
        assert note["dropped_items"] == 3
        assert [item["kind"] for item in note["open_questions"]] == ["conflict", "reflective"]
        assert note["open_questions"][0]["written_quote"] == "breathing 2×/day"
        assert note["open_questions"][0]["dictation_quote"] == "thought diary"

        blocked = client.post(f"/api/notes/{note['id']}/sign")
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "unresolved"

        partial = client.patch(
            f"/api/notes/{note['id']}",
            json={
                "decisions": [
                    {
                        "id": "q1",
                        "resolution": "chose_written",
                        "final_text": "breathing 2×/day",
                    }
                ]
            },
        )
        assert partial.status_code == 200
        still_blocked = client.post(f"/api/notes/{note['id']}/sign")
        assert still_blocked.status_code == 409

        ready = client.patch(
            f"/api/notes/{note['id']}",
            json={
                "body": {
                    "subjective": "Client T. reported panic when the agenda shifts.",
                    "objective": "The practitioner will complete this.",
                    "assessment": "[Practitioner to complete]",
                    "plan": "Homework: breathing 2×/day.",
                },
                "decisions": [
                    {"id": "q1", "resolution": "chose_written", "final_text": "breathing 2×/day"},
                    {"id": "q2", "resolution": "left_out", "final_text": ""},
                ],
            },
        )
        assert ready.status_code == 200
        assert ready.json()["body"]["plan"] == "Homework: breathing 2×/day."
        signed = client.post(f"/api/notes/{note['id']}/sign")
        assert signed.status_code == 200
        assert signed.json()["status"] == "signed"
        assert signed.json()["signed_at"]

        locked = client.patch(
            f"/api/notes/{note['id']}",
            json={"body": {"subjective": "changed", "objective": "x", "assessment": "x", "plan": "x"}},
        )
        assert locked.status_code == 409
        assert locked.json()["error"]["code"] == "signed"

        amendment = client.post(
            f"/api/notes/{note['id']}/amendments",
            json={"body": "Homework recorded as breathing exercises twice a day.", "reason": "Wording clarified after signing."},
        )
        assert amendment.status_code == 200
        fetched = client.get(f"/api/notes/{note['id']}")
        assert fetched.json()["amendments"][0]["reason"] == "Wording clarified after signing."

    with TestClient(app) as other:
        other.post("/api/session")
        hidden = other.get(f"/api/notes/{note['id']}")
    assert hidden.status_code == 404


def test_signed_notes_and_amendments_are_append_only(practice_db, monkeypatch):
    _model(monkeypatch)
    today = practice_today().isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        appointment_id = client.get("/api/schedule", params={"date": today}).json()[0]["appointment_id"]
        note = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "format": "DAP", "sources": _sources()},
        ).json()
        client.patch(
            f"/api/notes/{note['id']}",
            json={
                "decisions": [
                    {"id": "q1", "resolution": "edited", "final_text": "breathing exercises twice a day"},
                    {"id": "q2", "resolution": "left_out", "final_text": ""},
                ]
            },
        )
        signed = client.post(f"/api/notes/{note['id']}/sign")
        assert signed.status_code == 200
        assert signed.json()["format"] == "DAP"
        amendment = client.post(
            f"/api/notes/{note['id']}/amendments",
            json={"body": "Corrected a detail.", "reason": "Misheard."},
        ).json()

    with psycopg.connect(practice_db) as conn:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("update notes set body = '{}'::jsonb where id = %s", (note["id"],))
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("delete from notes where id = %s", (note["id"],))
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("update amendments set body = 'changed' where id = %s", (amendment["id"],))
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("delete from amendments where id = %s", (amendment["id"],))
        conn.rollback()

        draft_id = conn.execute(
            """
            insert into notes (
              demo_session_id, client_id, session_number, session_date, format, body, status
            )
            select demo_session_id, client_id, session_number, session_date, format, body, 'draft'
            from notes where id = %s
            returning id::text
            """,
            (note["id"],),
        ).fetchone()[0]
        conn.execute(
            "update notes set status = 'signed', signed_at = now() where id = %s",
            (draft_id,),
        )
        conn.commit()

    with psycopg.connect(practice_db) as conn:
        with conn.transaction():
            conn.execute("select set_config('app.allow_purge', 'on', true)")
            conn.execute(
                "delete from demo_sessions where id = (select demo_session_id from notes where id = %s)",
                (note["id"],),
            )
        left = conn.execute("select count(*) from notes").fetchone()[0]
    assert left == 0
