from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.settings import settings

ROOT = Path(__file__).resolve().parents[3]
SAMPLE_NOTE = ROOT / "apps" / "web" / "public" / "samples" / "sample-note.jpg"
SAMPLE_AUDIO = ROOT / "apps" / "web" / "public" / "samples" / "sample-dictation.webm"

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


def _disable_model(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_model", "unset")


def test_extract_prompt_marks_unreadable_spans():
    prompt = (Path(__file__).resolve().parents[1] / "app" / "prompts" / "extract_written_note.txt").read_text(
        encoding="utf-8"
    )
    assert "[illegible]" in prompt
    assert "Do not guess" in prompt


def test_extract_rejects_a_text_file():
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("notes.txt", b"hello", "text/plain")},
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unsupported_type"


def test_unknown_photo_is_not_a_saved_example(monkeypatch):
    _disable_model(monkeypatch)
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("dot.png", PNG, "image/png")},
        )
    body = response.json()
    assert response.status_code == 503
    assert body["error"]["code"] == "model_unconfigured"
    assert "from_fallback" not in body


def test_sample_note_uses_saved_example_when_model_is_missing(monkeypatch):
    _disable_model(monkeypatch)
    payload = SAMPLE_NOTE.read_bytes()
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/extract",
            files={"image": ("sample-note.jpg", payload, "image/jpeg")},
        )
    body = response.json()
    assert response.status_code == 200
    assert body["from_fallback"] is True
    assert "breathing 2×/day" in body["text"]
    assert "[illegible]" not in body["text"] or "SP rev'd" in body["text"]
    assert "mg_session" in response.cookies


def test_sample_dictation_uses_saved_example_when_model_is_missing(monkeypatch):
    _disable_model(monkeypatch)
    payload = SAMPLE_AUDIO.read_bytes()
    with TestClient(app) as client:
        response = client.post(
            "/api/capture/transcribe",
            files={"audio": ("sample-dictation.webm", payload, "audio/webm")},
        )
    body = response.json()
    assert response.status_code == 200
    assert body["from_fallback"] is True
    assert "thought diary" in body["transcript"]
