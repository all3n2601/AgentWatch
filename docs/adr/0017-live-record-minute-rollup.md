# 0017: Live record totals are kept per run and minute at ingestion

Date: December 3, 2026. Status: proposed in `feature/live-record-minute-rollup` (split from the
`feature/live-and-platform-analysis` branch on December 4, 2026); its reader, the Server load
analysis, is proposed in `feature/admin-customer-health-and-server-load-pages`. The table and its
operation are described in
[live ingestion](../live-ingestion.md#per-minute-record-totals-migration-0009).

The platform-admin Server load analysis shows how many reports the server stored per day, per
UTC hour and per minute, from whom, and their payload size. Computed from `live_records`, the
approved preview's analysis took 11.0 s on a copy with 1,835,811 records (2.2 GB), over the
worker's 5 s statement timeout, and grows with every record.

**Decision.** Migration `0009` adds `live_record_minutes`, keyed by run and UTC minute of
`received_at`, with step-event and resource-sample counts, their `pg_column_size` payload sums,
the number of accepted batches and the run's enterprise. Ingestion upserts the newly inserted
records of each accepted batch in the same transaction, so duplicates are never counted and a
rolled-back batch leaves no count. The migration backfills from existing records under a `SHARE`
lock on `live_records` (8.1 s on that copy). Server load reads only this table (0.07 s on that
copy, 6,289 rows).

**Alternatives.** An index on `live_records(received_at)` (14 MB, 0.4 s to build) made an hourly
count an index-only scan (152 ms against 1.6 s for the sequential scan), but payload sizes still
read every row's heap tuple (963 ms), index-only scans depend on the visibility map being current,
and the cost of every view stays proportional to the number of records. A periodic job that
rebuilds a summary would add a scheduler the worker does not have and show stale figures between
runs.

**Consequences.** Each accepted batch costs one extra upsert per run. An application version
without this change (a rolling deploy or a rollback) stores records without counting them;
`python -m agentwatch_worker.ingest_rollup verify` reports the difference and `rebuild` replaces
the table from `live_records`. Each row keeps the run's enterprise as it was when its records were
counted: no API moves a run to another enterprise, and a run moved by hand in SQL keeps its old
enterprise in the table until `rebuild`. Counting takes only the foreign key's key-share lock on
the run's `live_runs` row and never rewrites that row. The roll-up measures volume only; request
timings, rejections, CPU and memory are not collected, so it cannot show strain.
