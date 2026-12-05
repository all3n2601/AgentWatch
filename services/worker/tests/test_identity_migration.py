import json
import os
from importlib.resources import files
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.errors import CheckViolation, UniqueViolation


def migration_text(prefix: str) -> str:
    matches = [
        item
        for item in files("agentwatch_worker").joinpath("migrations").iterdir()
        if item.name.startswith(prefix) and item.name.endswith(".sql")
    ]
    assert len(matches) == 1
    return matches[0].read_text()


def new_enterprise(conn, slug: str):
    enterprise_id = uuid4()
    conn.execute(
        "INSERT INTO enterprises(enterprise_id, name, slug) VALUES (%s,%s,%s)",
        (enterprise_id, slug, slug),
    )
    return enterprise_id


def insert_live_run(conn, enterprise_id, request_id):
    conn.execute(
        "INSERT INTO live_runs(run_id, request_id, registration, enterprise_id) "
        "VALUES (%s,%s,%s::jsonb,%s)",
        (uuid4(), request_id, json.dumps({}), enterprise_id),
    )


def test_upgrade_from_0006_keeps_existing_runs():
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL migration tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with psycopg.connect(
            make_conninfo(dsn, options=f"-csearch_path={schema}"), autocommit=True
        ) as conn:
            for prefix in ("0001", "0002", "0003", "0004", "0005", "0006"):
                conn.execute(migration_text(prefix), prepare=False)
            live_run_id, request_id, run_id = uuid4(), uuid4(), uuid4()
            conn.execute(
                "INSERT INTO live_runs(run_id, request_id, registration) VALUES (%s,%s,%s::jsonb)",
                (live_run_id, request_id, json.dumps({"legacy": True})),
            )
            conn.execute(
                "INSERT INTO runs(run_id, kind, result) VALUES (%s,'cpu',%s::jsonb)",
                (run_id, json.dumps({"legacy": True})),
            )
            record_id, change_id = uuid4(), uuid4()
            conn.execute(
                "INSERT INTO live_records(record_id, run_id, record_type, payload, disposition) "
                "VALUES (%s,%s,'step_event',%s::jsonb,'applied')",
                (record_id, live_run_id, json.dumps({"legacy": "record"})),
            )
            conn.execute(
                "INSERT INTO live_run_changes(change_id, run_id, payload, revision) "
                "VALUES (%s,%s,%s::jsonb,1)",
                (change_id, live_run_id, json.dumps({"legacy": "change"})),
            )

            conn.execute(migration_text("0007"), prepare=False)

            record = conn.execute(
                "SELECT run_id, record_type, payload, disposition FROM live_records "
                "WHERE record_id=%s",
                (record_id,),
            ).fetchall()
            change = conn.execute(
                "SELECT run_id, payload, revision FROM live_run_changes WHERE change_id=%s",
                (change_id,),
            ).fetchall()
            assert record == [(live_run_id, "step_event", {"legacy": "record"}, "applied")]
            assert change == [(live_run_id, {"legacy": "change"}, 1)]
            keys = dict(
                conn.execute(
                    "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE contype='p' AND conrelid IN "
                    "('live_records'::regclass, 'live_run_changes'::regclass)"
                ).fetchall()
            )
            assert keys == {
                "live_records": "PRIMARY KEY (run_id, record_id)",
                "live_run_changes": "PRIMARY KEY (run_id, change_id)",
            }

            live = conn.execute(
                "SELECT request_id, enterprise_id FROM live_runs WHERE run_id=%s", (live_run_id,)
            ).fetchone()
            run = conn.execute(
                "SELECT kind, enterprise_id FROM runs WHERE run_id=%s", (run_id,)
            ).fetchone()
            assert live == (request_id, None)
            assert run == ("cpu", None)
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_request_id_unique_per_enterprise(client):
    store = client.app.state.store
    with store.connect() as conn:
        first = new_enterprise(conn, "acme-" + uuid4().hex[:8])
        second = new_enterprise(conn, "globex-" + uuid4().hex[:8])
        shared = uuid4()
        insert_live_run(conn, first, shared)
        insert_live_run(conn, second, shared)
        insert_live_run(conn, None, shared)

    for enterprise_id in (first, second, None):
        with store.connect() as conn, pytest.raises(UniqueViolation):
            insert_live_run(conn, enterprise_id, shared)

    legacy = uuid4()
    with store.connect() as conn:
        insert_live_run(conn, None, legacy)
    with store.connect() as conn, pytest.raises(UniqueViolation):
        insert_live_run(conn, None, legacy)


def insert_user(conn, email, role, enterprise_id):
    conn.execute(
        "INSERT INTO users(user_id, email, password_hash, role, enterprise_id) "
        "VALUES (%s,%s,'hash',%s,%s)",
        (uuid4(), email, role, enterprise_id),
    )


def test_user_role_enterprise_check(client):
    store = client.app.state.store
    with store.connect() as conn:
        enterprise_id = new_enterprise(conn, "acme-" + uuid4().hex[:8])

    with store.connect() as conn, pytest.raises(CheckViolation):
        insert_user(conn, "admin@x.com", "platform_admin", enterprise_id)
    with store.connect() as conn, pytest.raises(CheckViolation):
        insert_user(conn, "member@x.com", "enterprise_member", None)

    email = f"Alice-{uuid4().hex[:8]}@x.com"
    with store.connect() as conn:
        insert_user(conn, email, "enterprise_member", enterprise_id)
    with store.connect() as conn, pytest.raises(UniqueViolation):
        insert_user(conn, email.lower(), "enterprise_member", enterprise_id)


def test_supporting_indexes_exist(client):
    with client.app.state.store.connect() as conn:
        rows = conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()"
        ).fetchall()
    definitions = {row["indexname"]: row["indexdef"] for row in rows}
    failures = definitions["audit_events_login_failures"]
    assert "(target, at)" in failures
    assert "login.failed" in failures
    for name in ("sessions_user", "users_enterprise", "api_keys_enterprise", "runs_enterprise"):
        assert name in definitions
