import threading
import time
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import live as live_bus
from app import llm
from app.live import subscriber_count
from app.main import app
from app.migrate import apply_migrations
from app.runs import Run
from app.seed import practice_today
from app.settings import settings

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


def _with_database(url: str, name: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{name}"))


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_live_test"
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


def test_extract_stores_the_step_before_the_model_returns(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_live_activity", True)
    monkeypatch.setattr(llm, "model_configured", lambda: True)
    seen: dict = {}

    def slow(_prompt, _data, _mime):
        with psycopg.connect(practice_db) as conn:
            row = conn.execute(
                "select status, steps from agent_runs order by created_at desc limit 1"
            ).fetchone()
        seen["status"] = row[0]
        seen["summary"] = row[1][0]["summary"]
        seen["step_status"] = row[1][0]["status"]
        return "A line."

    monkeypatch.setattr(llm, "extract_text", slow)
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("dot.png", PNG, "image/png")},
        )
    assert response.status_code == 200
    assert seen == {
        "status": "running",
        "summary": "Reading handwriting…",
        "step_status": "running",
    }
    with psycopg.connect(practice_db) as conn:
        row = conn.execute("select status, steps from agent_runs").fetchone()
    assert row[0] == "ok"
    assert row[1][0]["summary"] == "Read the handwritten note."
    assert row[1][0]["status"] == "ok"
    assert isinstance(row[1][0]["ms"], int)


def test_active_query_lists_a_run_until_it_finishes(practice_db):
    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]
        run = Run(session_id, "extract")
        with run.step("extract_written_note", "Reading handwriting…", done="Read the handwritten note."):
            listed = client.get("/api/agent-runs", params={"active": 1})
            assert listed.status_code == 200
            body = listed.json()
            assert [item["id"] for item in body] == [run.id]
            assert body[0]["status"] == "running"
            assert body[0]["steps"][0]["summary"] == "Reading handwriting…"
        run.finish("ok")
        assert client.get("/api/agent-runs", params={"active": 1}).json() == []
        finished = client.get("/api/agent-runs").json()[0]
        assert finished["status"] == "ok"
        assert finished["steps"][0]["summary"] == "Read the handwritten note."
        assert finished["steps"][0]["ms"] >= 0


def test_draft_emits_quote_and_citation_steps(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_live_activity", True)
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def fail(_prompt, _payload, _schema):
        raise llm.ModelError("timed out")

    monkeypatch.setattr(llm, "generate_json", fail)
    from app.fallbacks import FALLBACK_DIR
    import json

    written = dictation = None
    for path in FALLBACK_DIR.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if set(data) == {"text"}:
            written = data["text"]
        elif set(data) == {"transcript"}:
            dictation = data["transcript"]
    today = practice_today().isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        appointment_id = client.get("/api/schedule", params={"date": today}).json()[0]["appointment_id"]
        created = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "sources": {"written": written, "dictation": dictation}},
        )
    assert created.status_code == 200
    with psycopg.connect(practice_db) as conn:
        steps = conn.execute("select steps from agent_runs where id = %s", (created.json()["run_id"],)).fetchone()[0]
    summaries = [step["summary"] for step in steps]
    assert "Drafting from 2 sources…" not in summaries
    assert any(summary.startswith("Checked ") and "quotes against sources" in summary for summary in summaries)
    assert any(
        summary.startswith("Validated ") and (summary.endswith("citations.") or summary.endswith("citation."))
        for summary in summaries
    )


def test_stream_delivers_steps_and_a_heartbeat(practice_db, monkeypatch):
    monkeypatch.setattr(live_bus, "HEARTBEAT_SECONDS", 0.05)
    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]

        def produce():
            for _ in range(50):
                if subscriber_count(session_id):
                    break
                time.sleep(0.05)
            run = Run(session_id, "extract")
            with run.step("extract_written_note", "Reading handwriting…", done="Read the handwritten note."):
                pass
            run.finish("ok")

        threading.Thread(target=produce, daemon=True).start()
        with client.stream("GET", "/api/agent-runs/stream") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            buffer = ""
            deadline = time.time() + 5
            for chunk in response.iter_text():
                buffer += chunk
                if "run_finished" in buffer and "heartbeat" in buffer:
                    break
                if time.time() > deadline:
                    break
    assert "event: ready" in buffer
    assert "event: step_started" in buffer
    assert "Reading handwriting…" in buffer
    assert "event: step_finished" in buffer
    assert "Read the handwritten note." in buffer
    assert "event: run_finished" in buffer
    assert ": heartbeat" in buffer
