"""Worker startup: auth settings are checked before migrating, and open mode is guarded.

Each test starts the app against its own empty PostgreSQL schema. The enterprise row is a
synthetic fixture, never recorded-run evidence.
"""

import logging
import os
from uuid import uuid4

import psycopg
import pytest
from agentwatch_worker.app import app
from agentwatch_worker.auth import (
    ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE,
    AUTH_MODE_VARIABLE,
    SERVICE_TOKEN_VARIABLE,
)
from agentwatch_worker.store import RunStore
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

AUTH_LOGGER = "agentwatch_worker.auth"
OPEN_WARNING = "AGENTWATCH_AUTH_MODE=open"


@pytest.fixture
def empty_schema(monkeypatch):
    """Point DATABASE_URL at a new empty schema and yield its connection string."""
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL startup tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(dsn, options=f"-csearch_path={schema}")
    monkeypatch.setenv("DATABASE_URL", scoped)
    for variable in (
        AUTH_MODE_VARIABLE,
        SERVICE_TOKEN_VARIABLE,
        ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE,
    ):
        monkeypatch.delenv(variable, raising=False)
    try:
        yield scoped
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def tables(dsn: str) -> list[str]:
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema() ORDER BY table_name"
        ).fetchall()
    return [row[0] for row in rows]


def seed_enterprise(dsn: str) -> None:
    RunStore(dsn).migrate()
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "INSERT INTO enterprises(enterprise_id, name, slug) VALUES (%s, 'Acme', 'acme')",
            (uuid4(),),
        )


def start(monkeypatch, **environ: str) -> None:
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200


@pytest.mark.parametrize(
    "environ",
    [
        {AUTH_MODE_VARIABLE: "opne"},
        {SERVICE_TOKEN_VARIABLE: "s" * 15},
        {SERVICE_TOKEN_VARIABLE: "s" * 20 + "\udcff"},
        {AUTH_MODE_VARIABLE: "open", ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE: "yes"},
    ],
)
def test_invalid_auth_settings_stop_startup_before_migrating(empty_schema, monkeypatch, environ):
    with pytest.raises(ValueError, match="AGENTWATCH_"):
        start(monkeypatch, **environ)
    # Migration 0007 cannot be undone in place, so a typo must not reach it.
    assert tables(empty_schema) == []


def test_open_mode_without_enterprises_starts_and_warns(empty_schema, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger=AUTH_LOGGER):
        start(monkeypatch, **{AUTH_MODE_VARIABLE: "open"})
    warnings = [r for r in caplog.records if r.name == AUTH_LOGGER and r.levelno == logging.WARNING]
    assert [OPEN_WARNING in r.getMessage() for r in warnings] == [True]


def test_open_mode_refuses_to_start_beside_enterprise_data(empty_schema, monkeypatch):
    seed_enterprise(empty_schema)
    with pytest.raises(RuntimeError, match=ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE):
        start(monkeypatch, **{AUTH_MODE_VARIABLE: "open"})


def test_override_allows_open_mode_beside_enterprise_data_and_warns(
    empty_schema, monkeypatch, caplog
):
    seed_enterprise(empty_schema)
    with caplog.at_level(logging.WARNING, logger=AUTH_LOGGER):
        start(
            monkeypatch, **{AUTH_MODE_VARIABLE: "open", ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE: "1"}
        )
    messages = [r.getMessage() for r in caplog.records if r.name == AUTH_LOGGER]
    assert any(OPEN_WARNING in message for message in messages)
    assert any(ALLOW_OPEN_WITH_ENTERPRISES_VARIABLE in message for message in messages)


def test_required_mode_starts_beside_enterprise_data_without_open_warnings(
    empty_schema, monkeypatch, caplog
):
    seed_enterprise(empty_schema)
    service_token = "t" * 24
    with caplog.at_level(logging.WARNING, logger=AUTH_LOGGER):
        start(monkeypatch, **{SERVICE_TOKEN_VARIABLE: service_token})
    assert [r for r in caplog.records if r.name == AUTH_LOGGER] == []
    assert service_token not in caplog.text
