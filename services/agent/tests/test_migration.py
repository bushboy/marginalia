from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.migrate import apply_migrations
from app.settings import settings


def _with_database(url: str, name: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{name}"))


def _admin_url(url: str) -> str:
    return _with_database(url, "postgres")


@pytest.fixture()
def test_database_url():
    admin = _admin_url(settings.database_url)
    name = "marginalia_migrate_test"
    test_url = _with_database(settings.database_url, name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
            (name,),
        )
        conn.execute(f'drop database if exists "{name}"')
        conn.execute(f'create database "{name}"')
    try:
        yield test_url
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(
                "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s",
                (name,),
            )
            conn.execute(f'drop database if exists "{name}"')


def test_migration_applies_and_is_idempotent(test_database_url: str):
    first = apply_migrations(test_database_url)
    second = apply_migrations(test_database_url)
    assert first == [
        "001_init.sql",
        "002_agent_run_status.sql",
        "003_demo_handoffs.sql",
        "004_mcp_tokens.sql",
    ]
    assert second == []

    with psycopg.connect(test_database_url) as conn:
        triggers = conn.execute(
            """
            select tgname from pg_trigger
            where tgname in ('notes_append_only', 'amendments_append_only')
              and not tgisinternal
            """
        ).fetchall()
        assert {row[0] for row in triggers} == {
            "notes_append_only",
            "amendments_append_only",
        }
        tables = conn.execute(
            """
            select tablename from pg_tables where schemaname = 'public'
            """
        ).fetchall()
        names = {row[0] for row in tables}
        assert {
            "demo_sessions",
            "clients",
            "appointments",
            "notes",
            "amendments",
            "prep_briefs",
            "agent_runs",
            "demo_handoffs",
            "mcp_tokens",
            "schema_migrations",
        } <= names


def test_health_reports_model():
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["model"] == settings.llm_model
