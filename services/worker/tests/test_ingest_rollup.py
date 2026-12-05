"""live_record_minutes: kept by ingestion, backfilled by migration 0009, verified and rebuilt.

Isolated PostgreSQL schemas (AGENTWATCH_TEST_DATABASE_URL); every record is synthetic.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from agentwatch_worker import ingest_rollup
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from test_identity_migration import migration_text
from test_live_api import event, post, sample


def totals(conn):
    return conn.execute(
        "SELECT count(*) AS rows, coalesce(sum(step_events), 0) AS steps, "
        "coalesce(sum(resource_samples), 0) AS samples, coalesce(sum(batches), 0) AS batches, "
        "coalesce(sum(step_payload_bytes + sample_payload_bytes), 0) AS bytes "
        "FROM live_record_minutes"
    ).fetchone()


def stored(conn):
    return conn.execute(
        "SELECT count(*) FILTER (WHERE record_type='step_event') AS steps, "
        "count(*) FILTER (WHERE record_type='resource_sample') AS samples, "
        "coalesce(sum(pg_column_size(payload)), 0) AS bytes FROM live_records"
    ).fetchone()


def store_of(client):
    return client.app.state.store


def test_ingestion_counts_each_stored_record_once_per_minute(client, live):
    first = post(client, live, event(live), sample(live, tick_ns=1), sample(live, tick_ns=2))
    assert first.status_code == 200, first.text
    second = post(client, live, event(live, 1, "running"), sample(live, tick_ns=3))
    assert second.status_code == 200, second.text
    with store_of(client).connect() as conn:
        counted, actual = totals(conn), stored(conn)
        assert (counted["steps"], counted["samples"]) == (actual["steps"], actual["samples"])
        assert (counted["steps"], counted["samples"]) == (2, 3)
        assert counted["bytes"] == actual["bytes"] > 0
        # Two accepting transactions, both normally inside one minute (or one per minute).
        assert counted["batches"] == 2
        row = conn.execute(
            "SELECT run_id, minute, enterprise_id FROM live_record_minutes"
        ).fetchone()
        assert str(row["run_id"]) == live and row["enterprise_id"] is None
        assert row["minute"].second == 0 and row["minute"].microsecond == 0
        assert ingest_rollup.differences(conn) == []


def test_a_retried_batch_and_duplicate_records_are_not_counted_again(client, live):
    batch = [event(live), sample(live, tick_ns=1)]
    assert post(client, live, *batch).status_code == 200
    with store_of(client).connect() as conn:
        before = totals(conn)
    retried = post(client, live, *batch)
    assert retried.status_code == 200 and retried.json()["added"] == 0
    # A batch mixing an already stored record with a new one counts only the new one.
    mixed = post(client, live, batch[1], sample(live, tick_ns=2))
    assert mixed.status_code == 200 and mixed.json()["added"] == 1
    with store_of(client).connect() as conn:
        after = totals(conn)
        assert after["steps"] == before["steps"] == 1
        assert after["samples"] == 2
        # The fully duplicated retry stored nothing, so it is not a batch; the mixed one is.
        assert after["batches"] == before["batches"] + 1
        assert ingest_rollup.differences(conn) == []


def test_a_rejected_batch_rolls_back_its_counts_with_its_records(client, live):
    assert post(client, live, sample(live, tick_ns=1)).status_code == 200
    with store_of(client).connect() as conn:
        before = totals(conn)
    reused = sample(live, tick_ns=1)
    # A new record first, then a second reading with the identity of the stored one: 409.
    conflict = post(client, live, sample(live, tick_ns=5), reused)
    assert conflict.status_code == 409
    # A valid record followed by one of an unregistered clock: 422 after the first insert.
    invalid = post(client, live, sample(live, tick_ns=6), sample(live, clock_id="other-clock"))
    assert invalid.status_code == 422
    with store_of(client).connect() as conn:
        assert totals(conn) == before
        assert stored(conn)["samples"] == 1
        assert ingest_rollup.differences(conn) == []


def test_an_enterprise_run_is_counted_under_its_enterprise(auth_client, tenants, registration):
    headers = {"Authorization": f"Bearer {tenants.first.key_token}"}
    created = auth_client.post("/v1/live/runs", json=registration, headers=headers)
    run_id = created.json()["run_id"]
    response = auth_client.post(
        f"/v1/live/runs/{run_id}/records",
        json={"records": [sample(run_id)]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    with store_of(auth_client).connect() as conn:
        row = conn.execute("SELECT enterprise_id FROM live_record_minutes").fetchone()
    assert row["enterprise_id"] == tenants.first.enterprise_id


def test_verify_reports_drift_and_rebuild_repairs_it(client, live, monkeypatch):
    assert post(client, live, event(live), sample(live)).status_code == 200
    dsn = store_of(client).dsn
    with store_of(client).connect() as conn:
        conn.execute("UPDATE live_record_minutes SET resource_samples = resource_samples + 1")
    environ = {"DATABASE_URL": dsn}
    assert ingest_rollup.main(["verify"], environ) == 1
    assert ingest_rollup.main(["rebuild"], environ) == 0
    assert ingest_rollup.main(["verify"], environ) == 0
    with store_of(client).connect() as conn:
        assert totals(conn)["samples"] == 1
    assert ingest_rollup.main([], environ) == 2
    assert ingest_rollup.main(["drop"], environ) == 2


def run_row_version(conn, run_id):
    """The live_runs row's xmin, which changes whenever the row is rewritten."""
    return conn.execute(
        "SELECT xmin::text AS v FROM live_runs WHERE run_id=%s", (run_id,)
    ).fetchone()["v"]


def test_counting_and_rebuild_never_rewrite_the_run_row(client, live):
    # The run analyses' change marker (ADR 0018) reads live_runs.xmin; the roll-up's foreign key
    # takes only a key-share lock, so counting and rebuilding leave the run row as it was.
    assert post(client, live, event(live), sample(live, tick_ns=1)).status_code == 200
    with store_of(client).connect() as conn:
        before = run_row_version(conn, live)
        ids = [
            row["record_id"]
            for row in conn.execute(
                "SELECT record_id FROM live_records WHERE run_id=%s", (live,)
            ).fetchall()
        ]
    # Counted again and committed (a double count on purpose), then rebuilt to repair it.
    with store_of(client).connect() as conn:
        ingest_rollup.count_inserted(conn, live, ids)
    with store_of(client).connect() as conn:
        assert run_row_version(conn, live) == before
        assert ingest_rollup.differences(conn) != []
    assert ingest_rollup.main(["rebuild"], {"DATABASE_URL": store_of(client).dsn}) == 0
    with store_of(client).connect() as conn:
        assert run_row_version(conn, live) == before
        assert ingest_rollup.differences(conn) == []


def test_a_run_moved_by_hand_keeps_its_old_enterprise_until_rebuild(
    auth_client, tenants, registration
):
    headers = {"Authorization": f"Bearer {tenants.first.key_token}"}
    run_id = auth_client.post("/v1/live/runs", json=registration, headers=headers).json()["run_id"]
    response = auth_client.post(
        f"/v1/live/runs/{run_id}/records", json={"records": [sample(run_id)]}, headers=headers
    )
    assert response.status_code == 200, response.text
    store = store_of(auth_client)
    with store.connect() as conn:
        # No API moves a run between enterprises; this is the by-hand SQL case.
        conn.execute(
            "UPDATE live_runs SET enterprise_id=%s WHERE run_id=%s",
            (tenants.second.enterprise_id, run_id),
        )
    environ = {"DATABASE_URL": store.dsn}
    with store.connect() as conn:
        row = conn.execute("SELECT enterprise_id FROM live_record_minutes").fetchone()
    assert row["enterprise_id"] == tenants.first.enterprise_id
    assert ingest_rollup.main(["verify"], environ) == 1
    assert ingest_rollup.main(["rebuild"], environ) == 0
    with store.connect() as conn:
        row = conn.execute("SELECT enterprise_id FROM live_record_minutes").fetchone()
    assert row["enterprise_id"] == tenants.second.enterprise_id
    assert ingest_rollup.main(["verify"], environ) == 0


@pytest.fixture
def bare_schema():
    """A schema migrated to 0008 only, for the upgrade test."""
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL migration tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield make_conninfo(dsn, options=f"-csearch_path={schema}")
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_upgrade_backfills_existing_records_exactly(bare_schema):
    with psycopg.connect(bare_schema, autocommit=True, row_factory=dict_row) as conn:
        for prefix in ("0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008"):
            conn.execute(migration_text(prefix), prepare=False)
        enterprise_id = uuid4()
        conn.execute(
            "INSERT INTO enterprises(enterprise_id, name, slug) VALUES (%s,'Old Co','old-co')",
            (enterprise_id,),
        )
        owned, unassigned = uuid4(), uuid4()
        for run_id, owner in ((owned, enterprise_id), (unassigned, None)):
            conn.execute(
                "INSERT INTO live_runs(run_id, request_id, registration, enterprise_id) "
                "VALUES (%s,%s,'{}'::jsonb,%s)",
                (run_id, uuid4(), owner),
            )
        minute = datetime(2026, 11, 11, 21, 20, tzinfo=UTC)
        # Two batches in one minute for `owned` (one with two records), one a minute later,
        # and one record for the unassigned run.
        arrivals = [
            (owned, "step_event", minute + timedelta(seconds=1)),
            (owned, "resource_sample", minute + timedelta(seconds=1)),
            (owned, "resource_sample", minute + timedelta(seconds=59, microseconds=999_999)),
            (owned, "resource_sample", minute + timedelta(minutes=1)),
            (unassigned, "step_event", minute + timedelta(seconds=30)),
        ]
        for run_id, record_type, received_at in arrivals:
            conn.execute(
                "INSERT INTO live_records(record_id, run_id, record_type, payload, disposition, "
                "received_at) VALUES (%s,%s,%s,%s::jsonb,'applied',%s)",
                (uuid4(), run_id, record_type, json.dumps({"n": str(uuid4())}), received_at),
            )

        conn.execute(migration_text("0009"), prepare=False)

        rows = conn.execute(
            "SELECT run_id, minute, enterprise_id, step_events, resource_samples, batches "
            "FROM live_record_minutes ORDER BY run_id = %s DESC, minute",
            (owned,),
        ).fetchall()
        assert [
            (r["minute"], r["enterprise_id"], r["step_events"], r["resource_samples"], r["batches"])
            for r in rows
        ] == [
            (minute, enterprise_id, 1, 2, 2),
            (minute + timedelta(minutes=1), enterprise_id, 0, 1, 1),
            (minute, None, 1, 0, 1),
        ]
        # The migration's backfill and the recovery command's fresh count agree exactly.
        assert ingest_rollup.differences(conn) == []
