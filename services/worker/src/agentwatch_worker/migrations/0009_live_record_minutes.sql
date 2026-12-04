-- Per-run, per-minute totals of stored live records for the admin Server load view, which
-- would otherwise scan every live_records row (about 11 s on a 1.8 million row copy; there is
-- no received_at index). LiveStore.ingest updates the row of its run and minute in the same
-- transaction that inserts the records, so a rolled-back batch leaves no count and a retried
-- or duplicate record (not inserted again) is not counted twice. Additive: no existing row is
-- changed or deleted.
--
-- minute: received_at truncated to the minute in UTC. received_at is PostgreSQL now() at the
--   start of the accepting transaction, so one accepted batch falls in exactly one minute.
-- enterprise_id: the run's enterprise when its records were counted (NULL for unassigned runs).
--   No API moves a run to another enterprise; a run moved by hand in SQL keeps its old
--   enterprise here until `python -m agentwatch_worker.ingest_rollup rebuild`.
-- *_payload_bytes: sum of pg_column_size(payload), the stored JSONB size. An approximation of
--   disk use: it excludes row headers, other columns, indexes and free space.
-- batches: accepting transactions that added at least one record (distinct received_at).
CREATE TABLE live_record_minutes (
    run_id UUID NOT NULL REFERENCES live_runs(run_id),
    minute TIMESTAMPTZ NOT NULL,
    enterprise_id UUID REFERENCES enterprises(enterprise_id),
    step_events INTEGER NOT NULL CHECK (step_events >= 0),
    resource_samples INTEGER NOT NULL CHECK (resource_samples >= 0),
    step_payload_bytes BIGINT NOT NULL CHECK (step_payload_bytes >= 0),
    sample_payload_bytes BIGINT NOT NULL CHECK (sample_payload_bytes >= 0),
    batches INTEGER NOT NULL CHECK (batches > 0),
    PRIMARY KEY (run_id, minute)
);
CREATE INDEX live_record_minutes_minute ON live_record_minutes (minute);

-- Hold off record inserts from any worker still running until this transaction commits, so
-- the backfill below sees every committed record and none arrives uncounted in between.
-- Ingestion waits at most its 3 s lock_timeout and answers 503; producers retry idempotently.
LOCK TABLE live_records IN SHARE MODE;

-- Backfill from every existing record. ingest_rollup.REBUILD_SQL repeats this statement for
-- recovery (python -m agentwatch_worker.ingest_rollup rebuild); keep the two identical.
INSERT INTO live_record_minutes (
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
GROUP BY l.run_id, date_trunc('minute', l.received_at, 'UTC'), r.enterprise_id;
