import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import fallbacks, llm
from app.fallbacks import FALLBACK_DIR
from app.main import app
from app.migrate import apply_migrations
from app.seed import practice_today
from app.settings import settings

ROOT = Path(__file__).resolve().parents[3]
SAMPLE_NOTE = ROOT / "apps" / "web" / "public" / "samples" / "sample-note.jpg"
SAMPLE_AUDIO = ROOT / "apps" / "web" / "public" / "samples" / "sample-dictation.webm"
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
    name = "marginalia_limits_test"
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


def _sample_sources() -> dict[str, str]:
    written = dictation = None
    for path in FALLBACK_DIR.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if set(data) == {"text"}:
            written = data["text"]
        elif set(data) == {"transcript"}:
            dictation = data["transcript"]
    assert written and dictation
    return {"written": written, "dictation": dictation}


def _calls(url: str, session_id: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "select model_calls from demo_sessions where id = %s",
            (session_id,),
        ).fetchone()
    return row[0]


def _run_statuses(url: str, session_id: str) -> list[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            """
            select status from agent_runs
            where demo_session_id = %s
            order by created_at
            """,
            (session_id,),
        ).fetchall()
    return [row[0] for row in rows]


def _draft_count(url: str) -> int:
    with psycopg.connect(url) as conn:
        return conn.execute("select count(*) from notes where status = 'draft'").fetchone()[0]


def test_fallback_files_are_keyed_by_the_sample_bytes():
    sources = _sample_sources()
    image = fallbacks.lookup(SAMPLE_NOTE.read_bytes())
    audio = fallbacks.lookup(SAMPLE_AUDIO.read_bytes())
    assert image is not None and image["text"] == sources["written"]
    assert audio is not None and audio["transcript"] == sources["dictation"]
    assert fallbacks.lookup(PNG) is None
    saved = fallbacks.lookup_texts(sources["written"], sources["dictation"])
    assert saved is not None
    assert [item["kind"] for item in saved["open_questions"]] == [
        "conflict",
        "reflective",
        "abbreviation",
    ]
    digest = hashlib.sha256(fallbacks.texts_bytes(sources["written"], sources["dictation"])).hexdigest()
    assert (FALLBACK_DIR / f"{digest}.json").is_file()
    assert fallbacks.lookup_texts(sources["written"] + " ", sources["dictation"]) is None


def test_known_sample_uses_fallback_only_after_the_live_call_fails(practice_db, monkeypatch):
    monkeypatch.setattr(llm, "model_configured", lambda: True)
    calls = {"n": 0}

    def fail(_prompt, _data, _mime):
        calls["n"] += 1
        raise llm.ModelError("timed out")

    monkeypatch.setattr(llm, "extract_text", fail)
    payload = SAMPLE_NOTE.read_bytes()
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("sample-note.jpg", payload, "image/jpeg")},
        )
        body = response.json()
        assert response.status_code == 200
        assert body["from_fallback"] is True
        assert "hw: breathing 2×/day" in body["text"]
        assert calls["n"] == 1
        session_id = response.cookies["mg_session"]
        assert _calls(practice_db, session_id) == 1
        assert _run_statuses(practice_db, session_id) == ["fallback"]

        live = client.post(
            "/api/capture/extract",
            files={"image": ("sample-note.jpg", payload, "image/jpeg")},
        )
    monkeypatch.setattr(llm, "extract_text", lambda *_args: "Live reading of the page.")
    with TestClient(app) as client:
        succeeded = client.post(
            "/api/capture/extract",
            files={"image": ("sample-note.jpg", payload, "image/jpeg")},
        )
    assert live.status_code == 200
    assert live.json()["from_fallback"] is True
    assert succeeded.status_code == 200
    assert succeeded.json()["from_fallback"] is False
    assert succeeded.json()["text"] == "Live reading of the page."


def test_unknown_input_does_not_hit_a_fallback(practice_db, monkeypatch):
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def fail(_prompt, _data, _mime):
        raise llm.ModelError("timed out")

    monkeypatch.setattr(llm, "extract_text", fail)
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("dot.png", PNG, "image/png")},
        )
    body = response.json()
    assert response.status_code == 503
    assert body["error"]["code"] == "model_unavailable"
    assert "from_fallback" not in body
    assert "breathing" not in response.text
    assert _run_statuses(practice_db, response.cookies["mg_session"]) == ["error"]


def test_rate_limit_stops_model_calls_and_spares_reads(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "max_model_calls_per_session", 1)
    monkeypatch.setattr(llm, "model_configured", lambda: True)
    calls = {"n": 0}

    def read(_prompt, _data, _mime):
        calls["n"] += 1
        return "A typed line."

    monkeypatch.setattr(llm, "extract_text", read)
    with TestClient(app) as client:
        first = client.post(
            "/api/capture/extract",
            files={"image": ("dot.png", PNG, "image/png")},
        )
        assert first.status_code == 200
        assert first.json()["from_fallback"] is False
        blocked = client.post(
            "/api/capture/extract",
            files={"image": ("sample-note.jpg", SAMPLE_NOTE.read_bytes(), "image/jpeg")},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "rate_limited"
        assert "fresh browser window" in blocked.json()["error"]["message"]
        assert "from_fallback" not in blocked.json()
        assert calls["n"] == 1
        session_id = first.cookies["mg_session"]
        today = practice_today().isoformat()
        schedule = client.get("/api/schedule", params={"date": today})
        assert schedule.status_code == 200
        client_id = schedule.json()[0]["client_id"]
        history = client.get(f"/api/clients/{client_id}")
        timeline = client.get(f"/api/clients/{client_id}/timeline")
        assert history.status_code == 200
        assert timeline.status_code == 200
        assert _calls(practice_db, session_id) == 1
        assert _run_statuses(practice_db, session_id) == ["ok", "rate_limited"]


def test_exact_sample_texts_fall_back_when_the_draft_call_fails(practice_db, monkeypatch):
    monkeypatch.setattr(llm, "model_configured", lambda: True)

    def fail(_prompt, _payload, _schema):
        raise llm.ModelError("timed out")

    monkeypatch.setattr(llm, "generate_json", fail)
    sources = _sample_sources()
    today = practice_today().isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        appointment_id = client.get("/api/schedule", params={"date": today}).json()[0]["appointment_id"]
        created = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "sources": sources},
        )
        assert created.status_code == 200
        note = created.json()
        assert note["from_fallback"] is True
        assert note["dropped_items"] == 0
        assert note["goals_touched"] == ["g1"]
        assert note["practitioner_flags"] == [
            {"quote": "safety plan reviewed, no change", "source": "written"}
        ]
        assert [item["kind"] for item in note["open_questions"]] == [
            "conflict",
            "reflective",
            "abbreviation",
        ]
        assert "breathing" in note["open_questions"][0]["written_quote"]
        assert "thought diary" in note["open_questions"][0]["dictation_quote"]
        session_id = created.cookies["mg_session"]
        assert _calls(practice_db, session_id) == 1
        assert _run_statuses(practice_db, session_id) == ["fallback"]

        edited = dict(sources)
        edited["written"] = sources["written"] + "\nAdded after confirmation."
        rejected = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "sources": edited},
        )
    assert rejected.status_code == 503
    assert rejected.json()["error"]["code"] == "model_unavailable"
    assert _draft_count(practice_db) == 1
    assert _calls(practice_db, session_id) == 2


def test_sample_texts_fall_back_without_a_configured_model(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_model", "unset")
    sources = _sample_sources()
    today = practice_today().isoformat()
    with TestClient(app) as client:
        client.post("/api/session")
        appointment_id = client.get("/api/schedule", params={"date": today}).json()[0]["appointment_id"]
        created = client.post(
            "/api/notes/draft",
            json={"appointment_id": appointment_id, "sources": sources},
        )
        session_id = client.cookies["mg_session"]
    assert created.status_code == 200
    assert created.json()["from_fallback"] is True
    assert _calls(practice_db, session_id) == 0
