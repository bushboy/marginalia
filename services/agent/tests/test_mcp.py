import json
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Json

from app import llm
from app.main import app
from app.migrate import apply_migrations
from app.seed import practice_today
from app.settings import settings
from tests.test_session import _with_database

ACCEPT = "application/json, text/event-stream"
DRAFT_PHRASE = "DRAFT-ONLY-PHRASE should never leave the practice."
BODY_PHRASE = "racing heart"


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_mcp_test"
    test_url = _with_database(settings.database_url, name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
            (name,),
        )
        conn.execute(f'drop database if exists "{name}"')
        conn.execute(f'create database "{name}"')
    monkeypatch.setattr(settings, "database_url", test_url)
    monkeypatch.setattr(settings, "feature_mcp", True)
    monkeypatch.setattr(settings, "public_url", "https://demo.delegant.co.za")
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


def _rpc(client: TestClient, method: str, params: dict | None = None, token: str | None = None, req_id: int = 1):
    headers = {"Accept": ACCEPT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
        headers=headers,
    )


def _payload(response):
    assert response.status_code == 200, response.text
    body = response.json()
    result = body["result"]
    assert result.get("isError") is not True, result
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    return json.loads(result["content"][0]["text"])


def _open(client: TestClient) -> tuple[str, str]:
    opened = client.post("/api/session")
    assert opened.status_code == 200
    issued = client.post("/api/mcp/tokens")
    assert issued.status_code == 200
    body = issued.json()
    return opened.json()["session_id"], body["token"]


def _calls(url: str, session_id: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "select model_calls from demo_sessions where id = %s",
            (session_id,),
        ).fetchone()
    return int(row[0])


def test_mcp_stays_off_until_the_flag_is_on(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_mcp", False)
    with TestClient(app) as client:
        created = client.post("/api/mcp/tokens")
        refused = _rpc(client, "tools/list")
    assert created.status_code == 404
    assert created.json()["error"]["message"] == "This connection is switched off."
    assert refused.status_code == 404
    assert refused.json()["error"]["message"] == "This connection is switched off."


def test_tokens_are_hashed_capped_and_revoked(practice_db):
    with TestClient(app) as client:
        session_id, first = _open(client)
        second = client.post("/api/mcp/tokens").json()["token"]
        third = client.post("/api/mcp/tokens").json()["token"]
        fourth = client.post("/api/mcp/tokens")
        listed = client.get("/api/mcp/tokens").json()["tokens"]
        listed_text = json.dumps(listed)
        revoked = client.post(f"/api/mcp/tokens/{listed[0]['id']}/revoke")
        again = client.post("/api/mcp/tokens")
        after = client.get("/api/mcp/tokens").json()["tokens"]
        dead = _rpc(client, "tools/list", token=first)
        missing = _rpc(client, "tools/list")
        client.cookies.clear()
        other_session, other_token = _open(client)
    assert fourth.status_code == 409
    assert fourth.json()["error"]["message"] == (
        "This practice already has three assistant tokens. Revoke one to create another."
    )
    assert first not in listed_text
    assert second not in listed_text
    assert third not in listed_text
    assert revoked.status_code == 200
    assert again.status_code == 200
    assert len(after) == 3
    assert dead.status_code == 401
    assert dead.json()["error"]["message"] == "This token is not valid."
    assert missing.status_code == 401
    with psycopg.connect(practice_db) as conn:
        rows = conn.execute(
            "select token_hash, revoked_at from mcp_tokens where demo_session_id = %s",
            (session_id,),
        ).fetchall()
        stored = " ".join(row[0] for row in rows)
    assert first not in stored
    assert all(len(row[0]) == 64 for row in rows)
    assert any(row[1] is not None for row in rows)
    assert other_session != session_id
    assert other_token != first


def test_tools_stay_inside_the_sandbox_and_skip_drafts(practice_db, monkeypatch):
    monkeypatch.setattr(llm, "generate_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("model")))
    with TestClient(app) as client:
        session_id, token = _open(client)
        listed = _rpc(client, "tools/list", token=token)
        assert listed.status_code == 200, listed.text
        described = listed.json()["result"]
        with psycopg.connect(practice_db) as conn:
            client_id = conn.execute(
                "select id::text from clients where demo_session_id = %s and alias = %s",
                (session_id, "Client R."),
            ).fetchone()[0]
            note = conn.execute(
                """
                select id::text, session_number, session_date::text
                from notes
                where demo_session_id = %s and client_id = %s and status = 'signed'
                order by session_number desc
                limit 1
                """,
                (session_id, client_id),
            ).fetchone()
            appointment_id = conn.execute(
                """
                select a.id::text
                from appointments a
                join clients c on c.id = a.client_id
                where a.demo_session_id = %s and c.alias = %s
                order by a.starts_at desc
                limit 1
                """,
                (session_id, "Client R."),
            ).fetchone()[0]
            conn.execute(
                """
                insert into notes (
                  demo_session_id, client_id, session_number, session_date, format, body,
                  written_text, dictation_transcript, status
                )
                values (%s, %s, 99, %s, 'SOAP', %s, %s, %s, 'draft')
                """,
                (
                    session_id,
                    client_id,
                    practice_today(),
                    Json({"subjective": DRAFT_PHRASE}),
                    DRAFT_PHRASE,
                    "DICTATION-ONLY-PHRASE",
                ),
            )
            conn.execute(
                """
                insert into prep_briefs (demo_session_id, appointment_id, body, dropped_items, model)
                values (%s, %s, %s, 0, 'test')
                """,
                (
                    session_id,
                    appointment_id,
                    Json(
                        {
                            "summary": {"text": "A stored brief.", "source_note_ids": [note[0]]},
                            "themes": [],
                            "goals_progress": [],
                            "homework_followup": [],
                            "practitioner_flags": [],
                            "open_threads": [],
                            "suggested_focus": [],
                            "data_gaps": [],
                        }
                    ),
                ),
            )
        tomorrow = _payload(_rpc(client, "tools/call", {"name": "list_upcoming_sessions", "arguments": {}}, token))
        summary = _payload(
            _rpc(
                client,
                "tools/call",
                {"name": "get_client_summary", "arguments": {"client_alias": "Client R."}},
                token,
            )
        )
        brief = _payload(
            _rpc(
                client,
                "tools/call",
                {"name": "get_prep_brief", "arguments": {"appointment_id": appointment_id}},
                token,
            )
        )
        runs = client.get("/api/agent-runs").json()
        client.cookies.clear()
        _other_session, other_token = _open(client)
        hidden = _payload(
            _rpc(
                client,
                "tools/call",
                {"name": "get_prep_brief", "arguments": {"appointment_id": appointment_id}},
                other_token,
            )
        )
    names = [tool["name"] for tool in described["tools"]]
    descriptions = " ".join(tool["description"] for tool in described["tools"])
    assert names == ["list_upcoming_sessions", "get_client_summary", "get_prep_brief"]
    assert "Does not diagnose or assess risk." in descriptions
    expected_day = (practice_today() + timedelta(days=1)).isoformat()
    assert tomorrow["date"] == expected_day
    assert [row["alias"] for row in tomorrow["sessions"]] == ["Client R.", "Client L.", "Client M."]
    assert tomorrow["sessions"][0]["time"] == "09:00"
    assert tomorrow["sessions"][0]["session_number"] == 5
    dumped_list = json.dumps(tomorrow)
    assert "written_text" not in dumped_list
    assert BODY_PHRASE not in dumped_list
    assert [row["session_number"] for row in summary["signed_notes"]] == [2, 3, 4]
    assert summary["signed_notes"][-1]["homework"] == [
        "Answer one full practice question under a timer without leaving the room."
    ]
    dumped_summary = json.dumps(summary)
    assert "written_text" not in dumped_summary
    assert "dictation_transcript" not in dumped_summary
    assert DRAFT_PHRASE not in dumped_summary
    assert BODY_PHRASE not in dumped_summary
    assert "body" not in dumped_summary
    dumped_brief = json.dumps(brief)
    assert note[0] not in dumped_brief
    assert brief["brief"]["summary"]["citations"][0].startswith(f"Session {note[1]} ·")
    assert DRAFT_PHRASE not in dumped_brief
    assert _calls(practice_db, session_id) == 0
    assert hidden == {"error": "That session is not in this practice."}
    prep_runs = [run for run in runs if run["kind"] == "mcp" and run["steps"] and run["steps"][0]["summary"].startswith("Called via MCP: get_prep_brief")]
    assert prep_runs
    assert prep_runs[-1]["steps"][0]["summary"] == "Called via MCP: get_prep_brief"


def test_get_prep_brief_creates_through_the_validator(practice_db, monkeypatch):
    captured = []
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def generate(_prompt, payload, _schema):
        captured.append(payload)
        amended = next(note for note in payload["notes"] if note["amendments"])
        first = payload["notes"][0]["id"]
        return {
            "summary": {"text": "The amended homework is a short wind-down.", "source_note_ids": [amended["id"], "fake-note"]},
            "themes": [{"text": "This theme cites nothing real.", "source_note_ids": ["fake-note"]}],
            "goals_progress": [
                {"goal_id": "g1", "status": "unclear", "text": "Sleep is still the thread.", "source_note_ids": [first]},
                {"goal_id": "g9", "status": "progressing", "text": "Not a goal for this client.", "source_note_ids": [first]},
            ],
            "homework_followup": [
                {"text": "Follow up the 10-minute wind-down.", "assigned_in_note_id": amended["id"]},
                {"text": "Invented task.", "assigned_in_note_id": "fake-note"},
            ],
            "practitioner_flags": [{"quote": "10-minute wind-down", "source_note_id": amended["id"], "date": amended["date"]}],
            "open_threads": [{"text": "A full paper is still ahead.", "source_note_ids": [first]}],
            "suggested_focus": [],
            "data_gaps": ["No note records whether a wind-down happened."],
        }

    monkeypatch.setattr(llm, "generate_json", generate)
    with TestClient(app) as client:
        session_id, token = _open(client)
        schedule = _payload(
            _rpc(
                client,
                "tools/call",
                {"name": "list_upcoming_sessions", "arguments": {}},
                token,
            )
        )
        appointment_id = schedule["sessions"][0]["appointment_id"]
        brief = _payload(
            _rpc(client, "tools/call", {"name": "get_prep_brief", "arguments": {"appointment_id": appointment_id}}, token)
        )
        second = _payload(
            _rpc(client, "tools/call", {"name": "get_prep_brief", "arguments": {"appointment_id": appointment_id}}, token)
        )
    assert len(captured) == 1
    assert _calls(practice_db, session_id) == 1
    dumped = json.dumps(brief)
    assert "fake-note" not in dumped
    assert "Invented task" not in dumped
    assert "10-minute wind-down" in dumped
    assert "Session " in dumped
    assert "written_text" not in dumped
    assert second["brief"]["summary"]["text"] == brief["brief"]["summary"]["text"]


def test_wellknown_catalog_matches_the_published_shape(practice_db):
    with TestClient(app) as client:
        catalog = client.get("/.well-known/ard.json")
        card = client.get("/.well-known/mcp/server.json")
    assert catalog.status_code == 200
    body = catalog.json()
    assert body["specVersion"] == "0.91"
    entry = body["entries"][0]
    assert entry["type"] == "application/mcp-server-card+json"
    assert entry["url"] == "https://demo.delegant.co.za/.well-known/mcp/server.json"
    assert entry["metadata"]["transport"] == "streamable-http"
    assert entry["metadata"]["endpoint"] == "https://demo.delegant.co.za/mcp"
    served = card.json()
    assert served["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    assert served["name"] == "za.co.delegant/marginalia"
    assert served["remotes"] == [{"type": "streamable-http", "url": "https://demo.delegant.co.za/mcp"}]
    assert len(served["description"]) <= 100
