"""Per-run, per-minute totals of stored live records (table live_record_minutes, migration 0009).

LiveStore.ingest calls `count_inserted` in the transaction that inserts a batch's records, so
the totals commit or roll back with the records themselves. The table is kept for the
platform-admin Server load view, which reads only it and never scans live_records. Writing a
row takes only a key-share lock on its live_runs row (the foreign key) and never rewrites it.

Recovery, when the totals are suspected to have drifted (for example a worker older than
migration 0009 kept ingesting after the upgrade, or a run was moved to another enterprise by
hand in SQL; no API moves a run):

    uv run --package agentwatch-worker python -m agentwatch_worker.ingest_rollup verify
    uv run --package agentwatch-worker python -m agentwatch_worker.ingest_rollup rebuild

`verify` is read-only and exits 1 when the table differs from a fresh count of live_records.
`rebuild` replaces the table's contents in one transaction while holding off record inserts.
Both read DATABASE_URL and scan live_records once.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from uuid import UUID

import psycopg
from psycopg import Connection

from agentwatch_worker.store import RunStore, database_url

# One accepted batch shares one received_at (now() of its transaction), so this inserts or
# updates exactly one row. Only records this transaction inserted are passed in: a retried or
# duplicate record was skipped by the caller and is never counted again.
COUNT_INSERTED_SQL = """
INSERT INTO live_record_minutes AS m (
    run_id, minute, enterprise_id, step_events, resource_samples,
    step_payload_bytes, sample_payload_bytes, batches
)
SELECT
    l.run_id,
    date_trunc('minute', l.received_at, 'UTC'),
    r.enterprise_id,
    count(*) FILTER (WHERE l.record_type = 'step_event'),
    count(*) FILTER (WHERE l.record_type = 'resource_sample'),
    coalesce(sum(pg_column_size(l.payload)) FILTER (WHERE l.record_type = 'step_event'), 0),
    coalesce(sum(pg_column_size(l.payload)) FILTER (WHERE l.record_type = 'resource_sample'), 0),
    count(DISTINCT l.received_at)
FROM live_records l
JOIN live_runs r USING (run_id)
WHERE l.run_id = %s AND l.record_id = ANY(%s)
GROUP BY l.run_id, date_trunc('minute', l.received_at, 'UTC'), r.enterprise_id
ON CONFLICT (run_id, minute) DO UPDATE SET
    step_events = m.step_events + EXCLUDED.step_events,
    resource_samples = m.resource_samples + EXCLUDED.resource_samples,
    step_payload_bytes = m.step_payload_bytes + EXCLUDED.step_payload_bytes,
    sample_payload_bytes = m.sample_payload_bytes + EXCLUDED.sample_payload_bytes,
    batches = m.batches + EXCLUDED.batches
"""

# The fresh count of every stored record, grouped like the table. Must match the backfill in
# migrations/0009_live_record_minutes.sql.
FRESH_COUNT_SQL = """
SELECT
    l.run_id,
    date_trunc('minute', l.received_at, 'UTC') AS minute,
    r.enterprise_id,
    count(*) FILTER (WHERE l.record_type = 'step_event') AS step_events,
    count(*) FILTER (WHERE l.record_type = 'resource_sample') AS resource_samples,
    coalesce(sum(pg_column_size(l.payload)) FILTER (WHERE l.record_type = 'step_event'), 0)
        AS step_payload_bytes,
    coalesce(sum(pg_column_size(l.payload)) FILTER (WHERE l.record_type = 'resource_sample'), 0)
        AS sample_payload_bytes,
    count(DISTINCT l.received_at) AS batches
FROM live_records l
JOIN live_runs r USING (run_id)
GROUP BY l.run_id, date_trunc('minute', l.received_at, 'UTC'), r.enterprise_id
"""

REBUILD_SQL = (
    "INSERT INTO live_record_minutes (run_id, minute, enterprise_id, step_events, "
    "resource_samples, step_payload_bytes, sample_payload_bytes, batches) " + FRESH_COUNT_SQL
)

COLUMNS = (
    "run_id",
    "minute",
    "enterprise_id",
    "step_events",
    "resource_samples",
    "step_payload_bytes",
    "sample_payload_bytes",
    "batches",
)
# Rows present on one side only, or with different totals: fresh count EXCEPT table, and the
# reverse. Each side is bounded so a badly drifted table cannot flood the operator's terminal.
DIFFERENCE_LIMIT = 20
VERIFY_SQL = f"""
WITH fresh AS ({FRESH_COUNT_SQL}),
stored AS (SELECT {", ".join(COLUMNS)} FROM live_record_minutes),
missing AS (SELECT * FROM fresh EXCEPT SELECT * FROM stored),
extra AS (SELECT * FROM stored EXCEPT SELECT * FROM fresh)
(SELECT 'missing_or_different' AS kind, * FROM missing LIMIT {DIFFERENCE_LIMIT})
UNION ALL
(SELECT 'unexpected_or_different' AS kind, * FROM extra LIMIT {DIFFERENCE_LIMIT})
"""


def count_inserted(conn: Connection, run_id: UUID, record_ids: Sequence[UUID]) -> None:
    """Add the records this transaction inserted for `run_id` to their minute's totals."""
    if record_ids:
        conn.execute(COUNT_INSERTED_SQL, (run_id, list(record_ids)))


def differences(conn: Connection) -> list[dict]:
    """Rows where the table disagrees with a fresh count of live_records; empty when consistent."""
    return conn.execute(VERIFY_SQL).fetchall()


def rebuild(conn: Connection) -> int:
    """Replace the table with a fresh count; returns the number of rows written."""
    conn.execute("LOCK TABLE live_records IN SHARE MODE")
    conn.execute("DELETE FROM live_record_minutes")
    return conn.execute(REBUILD_SQL).rowcount


def main(argv: Sequence[str], environ: Mapping[str, str]) -> int:
    if len(argv) != 1 or argv[0] not in ("verify", "rebuild"):
        print("usage: python -m agentwatch_worker.ingest_rollup verify|rebuild", file=sys.stderr)
        return 2
    store = RunStore(database_url(environ))
    try:
        store.migrate()
        with store.connect() as conn:
            if argv[0] == "rebuild":
                print(f"Rebuilt live_record_minutes: {rebuild(conn)} rows")
                return 0
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            found = differences(conn)
    except psycopg.OperationalError:
        print("Database unavailable", file=sys.stderr)
        return 1
    except psycopg.Error:
        # Fixed text only: psycopg messages for a malformed DSN embed the connection string.
        print("Database error", file=sys.stderr)
        return 1
    if not found:
        print("live_record_minutes matches live_records")
        return 0
    print(
        f"live_record_minutes differs from live_records ({len(found)} rows shown, at most "
        f"{DIFFERENCE_LIMIT} per side); run `rebuild`",
        file=sys.stderr,
    )
    for row in found:
        print(
            f"{row['kind']}: run {row['run_id']} minute {row['minute'].isoformat()}",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
