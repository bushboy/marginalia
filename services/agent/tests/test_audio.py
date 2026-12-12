from datetime import datetime, timedelta
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import audio_cache, tts
from app.main import app
from app.migrate import apply_migrations
from app.prep import _store_brief
from app.seed import PRACTICE_TZ, practice_today
from app.settings import settings
from app.tools.brief_script import build_script, word_count

QUOTE = "safety plan reviewed, no change"


def _with_database(url: str, name: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{name}"))


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_audio_test"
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
    audio_cache.clear()
    try:
        yield test_url
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(
                "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
                (name,),
            )
            conn.execute(f'drop database if exists "{name}"')


def _starts() -> datetime:
    tomorrow = practice_today() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, 9, 0, tzinfo=PRACTICE_TZ)


def _brief() -> dict:
    return {
        "summary": {
            "text": "Sleep is still the thread. Extra sentence that must stay out of the reading.",
            "source_note_ids": ["n1"],
        },
        "themes": [{"text": "Mornings are the hard part.", "source_note_ids": ["n1"]}],
        "goals_progress": [
            {
                "goal_id": "g1",
                "status": "unclear",
                "text": "Sleep is still the thread.",
                "source_note_ids": ["n1"],
            }
        ],
        "homework_followup": [{"text": "Follow up the wind-down.", "assigned_in_note_id": "n1"}],
        "practitioner_flags": [{"quote": QUOTE, "source_note_id": "n1", "date": "2026-12-01"}],
        "open_threads": [{"text": "A full paper is still ahead.", "source_note_ids": ["n1"]}],
        "suggested_focus": [
            {"text": "First focus stays.", "source_note_ids": ["n1"]},
            {"text": "Second focus stays.", "source_note_ids": ["n1"]},
            {"text": "THIRD-FOCUS-HIDDEN.", "source_note_ids": ["n1"]},
        ],
        "data_gaps": ["Whether the wind-down happened.", "Whether mornings were named."],
    }


def test_pcm_is_written_as_mp3():
    pcm = b"\x00\x00" * 2400
    mp3 = tts._to_mp3((pcm, "audio/L16;codec=pcm;rate=24000"))
    assert mp3.startswith(b"ID3") or mp3[0] == 0xFF
    assert tts.mp3_seconds(mp3, 1) >= 1


def test_script_uses_only_the_validated_brief():
    script = build_script(_brief(), alias="Client R.", session_number=5, starts_at=_starts())
    assert 120 <= word_count(script) <= 200
    assert "Preparing for Client R., session 5, tomorrow at 9." in script
    assert "Sleep is still the thread." in script
    assert "Extra sentence that must stay out" not in script
    assert "That goal is unclear." in script
    assert "Follow up the wind-down." in script
    assert "First focus stays." in script
    assert "Second focus stays." in script
    assert "THIRD-FOCUS-HIDDEN" not in script
    assert QUOTE not in script
    assert "There is one practitioner flag. Please review it on screen." in script
    assert "Two things aren't covered in the notes; see screen." in script


def test_an_initial_does_not_end_the_sentence():
    brief = _brief()
    brief["summary"]["text"] = "Client M. has been working on leaving the flat. The rest stays out."
    script = build_script(brief, alias="Client M.", session_number=6, starts_at=_starts())
    assert "leaving the flat." in script
    assert "The rest stays out." not in script


def test_a_short_brief_still_lands_in_range():
    brief = {
        "summary": {"text": "A short summary.", "source_note_ids": []},
        "themes": [],
        "goals_progress": [],
        "homework_followup": [],
        "practitioner_flags": [],
        "open_threads": [],
        "suggested_focus": [],
        "data_gaps": [],
    }
    script = build_script(brief, alias="Client L.", session_number=4, starts_at=_starts())
    assert 120 <= word_count(script) <= 200
    assert "A short summary." in script
    assert "practitioner flag" not in script


def test_a_long_brief_is_cut_at_two_hundred_words():
    brief = _brief()
    brief["goals_progress"] = [
        {
            "goal_id": f"g{index}",
            "status": "progressing",
            "text": " ".join(["word"] * 30) + ".",
            "source_note_ids": ["n1"],
        }
        for index in range(8)
    ]
    script = build_script(brief, alias="Client M.", session_number=6, starts_at=_starts())
    assert word_count(script) <= 200
    assert word_count(script) >= 120


def _insert_brief(url: str, session_id: str, appointment_id: str) -> str:
    with psycopg.connect(url) as conn:
        row = conn.execute(
            """
            insert into prep_briefs (
              demo_session_id, appointment_id, body, dropped_items, model
            )
            values (%s, %s, %s, 0, 'test')
            returning id::text
            """,
            (session_id, appointment_id, psycopg.types.json.Json(_brief())),
        ).fetchone()
    return row[0]


def _appointment(client: TestClient) -> tuple[str, str]:
    client.post("/api/session")
    today = practice_today().isoformat()
    row = client.get("/api/schedule", params={"date": today}).json()[0]
    return client.cookies["mg_session"], row["appointment_id"]


def test_audio_is_hidden_when_the_flag_is_off(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_audio_brief", False)
    with TestClient(app) as client:
        response = client.post("/api/prep-briefs/00000000-0000-0000-0000-000000000000/audio")
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Audio is not available."


def test_browser_voice_when_speech_is_not_configured(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_audio_brief", True)
    monkeypatch.setattr(tts, "speech_configured", lambda: False)
    with TestClient(app) as client:
        session_id, appointment_id = _appointment(client)
        brief_id = _insert_brief(practice_db, session_id, appointment_id)
        created = client.post(f"/api/prep-briefs/{brief_id}/audio")
        cold = client.get(f"/api/prep-briefs/{brief_id}/audio.mp3")
    assert created.status_code == 200
    body = created.json()
    assert body["audio_url"] is None
    assert "There is one practitioner flag. Please review it on screen." in body["script"]
    assert cold.status_code == 404
    with psycopg.connect(practice_db) as conn:
        calls = conn.execute(
            "select model_calls from demo_sessions where id = %s",
            (session_id,),
        ).fetchone()[0]
        steps = conn.execute(
            "select steps from agent_runs where demo_session_id = %s",
            (session_id,),
        ).fetchone()[0]
    assert calls == 0
    summaries = [step["summary"] for step in steps]
    assert any(summary.startswith("Built a ") and "word script from the validated brief" in summary for summary in summaries)
    assert "The speech service was unavailable." in summaries


def test_cached_audio_is_not_generated_twice(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_audio_brief", True)
    monkeypatch.setattr(tts, "speech_configured", lambda: True)
    calls = {"n": 0}

    def fake_speech(_text, _voice):
        calls["n"] += 1
        return b"ID3fake-mp3"

    monkeypatch.setattr(tts, "synthesize", fake_speech)
    monkeypatch.setattr(tts, "mp3_seconds", lambda _data, _words: 72)
    with TestClient(app) as client:
        session_id, appointment_id = _appointment(client)
        brief_id = _insert_brief(practice_db, session_id, appointment_id)
        cold = client.get(f"/api/prep-briefs/{brief_id}/audio.mp3")
        assert cold.status_code == 404
        first = client.post(f"/api/prep-briefs/{brief_id}/audio")
        second = client.post(f"/api/prep-briefs/{brief_id}/audio")
        audio = client.get(f"/api/prep-briefs/{brief_id}/audio.mp3")
        other = TestClient(app)
        other.post("/api/session")
        hidden = other.get(f"/api/prep-briefs/{brief_id}/audio.mp3")
    assert first.status_code == 200
    assert first.json()["audio_url"] == f"/api/prep-briefs/{brief_id}/audio.mp3"
    assert second.status_code == 200
    assert calls["n"] == 1
    assert audio.status_code == 200
    assert audio.content == b"ID3fake-mp3"
    assert audio.headers["content-type"].startswith("audio/mpeg")
    assert hidden.status_code == 404
    with psycopg.connect(practice_db) as conn:
        calls_used = conn.execute(
            "select model_calls from demo_sessions where id = %s",
            (session_id,),
        ).fetchone()[0]
        summary = conn.execute(
            "select steps from agent_runs where demo_session_id = %s and kind = 'audio'",
            (session_id,),
        ).fetchone()[0][1]["summary"]
    assert calls_used == 1
    assert summary == "Generated audio (1 min 12 s)"


def test_rate_limit_does_not_call_speech(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_audio_brief", True)
    monkeypatch.setattr(settings, "max_model_calls_per_session", 0)
    monkeypatch.setattr(tts, "speech_configured", lambda: True)
    def fail(*_args):
        raise AssertionError("speech ran")

    monkeypatch.setattr(tts, "synthesize", fail)
    with TestClient(app) as client:
        session_id, appointment_id = _appointment(client)
        brief_id = _insert_brief(practice_db, session_id, appointment_id)
        blocked = client.post(f"/api/prep-briefs/{brief_id}/audio")
    assert blocked.status_code == 429
    assert "fresh browser window" in blocked.json()["error"]["message"]


def test_a_new_brief_drops_the_previous_audio(practice_db):
    with TestClient(app) as client:
        session_id, appointment_id = _appointment(client)
    brief_id = _insert_brief(practice_db, session_id, appointment_id)
    audio_cache.put(brief_id, b"old")
    _store_brief(session_id, appointment_id, _brief(), 0)
    assert audio_cache.get(brief_id) is None
