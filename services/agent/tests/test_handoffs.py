import hashlib
from urllib.parse import parse_qs, urlparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.migrate import apply_migrations
from app.seed import practice_today
from app.settings import settings
from tests.test_session import _with_database


@pytest.fixture()
def practice_db(monkeypatch):
    admin = _with_database(settings.database_url, "postgres")
    name = "marginalia_handoff_test"
    test_url = _with_database(settings.database_url, name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
            (name,),
        )
        conn.execute(f'drop database if exists "{name}"')
        conn.execute(f'create database "{name}"')
    monkeypatch.setattr(settings, "database_url", test_url)
    monkeypatch.setattr(settings, "feature_qr_handoff", True)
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


def _token(url: str) -> str:
    return parse_qs(urlparse(url).query)["t"][0]


def _appointment(client: TestClient) -> tuple[str, str]:
    opened = client.post("/api/session")
    assert opened.status_code == 200
    session_id = opened.json()["session_id"]
    today = practice_today().isoformat()
    rows = client.get("/api/schedule", params={"date": today}).json()
    return session_id, rows[0]["appointment_id"]


def test_phone_capture_stays_off_until_the_flag_is_on(practice_db, monkeypatch):
    monkeypatch.setattr(settings, "feature_qr_handoff", False)
    with TestClient(app) as client:
        _session_id, appointment_id = _appointment(client)
        created = client.post("/api/handoffs", json={"appointment_id": appointment_id})
    assert created.status_code == 404
    assert created.json()["error"]["message"] == "Phone capture is not available."


def test_upload_shares_the_sandbox_and_a_second_use_is_refused(practice_db, monkeypatch):
    monkeypatch.setattr(
        "app.handoffs.llm.extract_text",
        lambda *_args, **_kwargs: "Client T. wrote one line about the meeting.",
    )
    with TestClient(app) as desktop:
        session_id, appointment_id = _appointment(desktop)
        created = desktop.post("/api/handoffs", json={"appointment_id": appointment_id})
        assert created.status_code == 200
        url = created.json()["url"]
        assert url.startswith("https://demo.delegant.co.za/m/capture?t=")
        token = _token(url)
        waiting = desktop.get("/api/handoffs/status", params={"appointment_id": appointment_id})
        with TestClient(app) as phone:
            uploaded = phone.post(
                f"/api/handoffs/{token}/image",
                files={"image": ("note.jpg", b"not-a-real-photo", "image/jpeg")},
            )
            second = phone.post(
                f"/api/handoffs/{token}/image",
                files={"image": ("note.jpg", b"not-a-real-photo", "image/jpeg")},
            )
            assert "mg_session" not in uploaded.cookies
        arrived = desktop.get("/api/handoffs/status", params={"appointment_id": appointment_id})

    assert waiting.json()["received"] is False
    assert uploaded.status_code == 200
    assert uploaded.json()["text"] == "Client T. wrote one line about the meeting."
    assert second.status_code == 404
    assert second.json()["error"]["message"] == "Start again on your computer."
    assert arrived.json()["received"] is True
    assert arrived.json()["text"] == "Client T. wrote one line about the meeting."

    with psycopg.connect(practice_db) as conn:
        rows = conn.execute(
            """
            select token_hash, demo_session_id::text, capture_text, used_at is not null
            from demo_handoffs
            """
        ).fetchall()
        calls = conn.execute(
            "select model_calls from demo_sessions where id = %s",
            (session_id,),
        ).fetchone()
    assert len(rows) == 1
    assert token not in rows[0][0]
    assert len(rows[0][0]) == 64
    assert rows[0][1] == session_id
    assert rows[0][2] == "Client T. wrote one line about the meeting."
    assert rows[0][3] is True
    assert calls[0] == 1

    with TestClient(app) as other:
        other.post("/api/session")
        foreign = other.get("/api/handoffs/status", params={"appointment_id": appointment_id})
    assert foreign.status_code == 404
    assert foreign.json()["error"]["message"] == "That session is not in this practice."


def test_redeem_sets_the_same_sandbox_and_is_single_use(practice_db):
    with TestClient(app) as desktop:
        session_id, appointment_id = _appointment(desktop)
        created = desktop.post("/api/handoffs", json={"appointment_id": appointment_id})
        token = _token(created.json()["url"])
    with TestClient(app) as phone:
        redeemed = phone.post(f"/api/handoffs/{token}/redeem")
        second = phone.post(f"/api/handoffs/{token}/redeem")
    assert redeemed.status_code == 200
    assert redeemed.cookies["mg_session"] == session_id
    assert second.status_code == 404
    assert second.json()["error"]["message"] == "Start again on your computer."


def test_an_expired_or_replaced_code_asks_for_a_new_one(practice_db, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("the model ran")

    monkeypatch.setattr("app.handoffs.llm.extract_text", boom)
    with TestClient(app) as desktop:
        _session_id, appointment_id = _appointment(desktop)
        created = desktop.post("/api/handoffs", json={"appointment_id": appointment_id})
        token = _token(created.json()["url"])
        with psycopg.connect(practice_db) as conn:
            conn.execute(
                "update demo_handoffs set expires_at = now() - interval '1 minute' where token_hash = %s",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )
        expired = desktop.post(
            f"/api/handoffs/{token}/image",
            files={"image": ("note.jpg", b"photo", "image/jpeg")},
        )
        replacement = desktop.post(
            "/api/handoffs",
            json={"appointment_id": appointment_id, "replace_token": token},
        )
        fresh = _token(replacement.json()["url"])
        replaced = desktop.post(
            "/api/handoffs",
            json={"appointment_id": appointment_id, "replace_token": fresh},
        )
        stale = desktop.post(
            f"/api/handoffs/{fresh}/image",
            files={"image": ("note.jpg", b"photo", "image/jpeg")},
        )
    assert expired.status_code == 404
    assert expired.json()["error"]["message"] == "Start again on your computer."
    assert replaced.status_code == 200
    assert stale.status_code == 404
    assert stale.json()["error"]["message"] == "Start again on your computer."
    assert _token(replaced.json()["url"]) != fresh
