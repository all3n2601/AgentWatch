# 0018: Run analyses are reused until the runs they read change

Date: December 3, 2026 (revised December 4, 2026). Status: proposed in the
`feature/live-run-analysis-page` branch (written on `feature/run-slowdown-and-path-analysis` and
first reviewed in #121; 0017, the per-minute record roll-up, is a separate change). The analyses
are described in [live ingestion](../live-ingestion.md#run-analyses); scopes come from [ADR
0016](0016-worker-owns-identity-and-tenancy.md).

`GET /v1/live/analysis/slow-runs` and `GET /v1/live/analysis/paths` read every ended run of the
caller's scope with its step events and vLLM counters. On the review copy (5,928 runs, 1.8M
records) a slow-run report costs about a second of database work, and the web Analysis page
asks for both reports on every view, although the runs rarely change between views.

**Decision.** The worker keeps the newest report per (endpoint, resolved read scope, query
parameters) in memory and serves it again only while the scope's change marker is unchanged.

- **Key.** The scope is the one `read_scope` resolved, never the requested `?enterprise=`, so a
  member, its enterprise's SDK key and an admin choosing that enterprise share one report, and
  no other scope can reach it. The reports hold nothing that depends on the principal.
- **Change marker.** One statement over the scope's ended runs: their count, newest sequence, a
  sum of `hashtextextended(run_id, xmin)`, and the number of their policy links. It is read
  first inside the report's own repeatable-read snapshot, so the stored marker describes
  exactly the data the report was calculated from, and again (in its own transaction) before a
  stored report is served. The query is in `run_analysis_store.py` (`CHANGE_MARKER_SQL`).
- **Why that marker.** The analyses read only ended runs, their applied step events and
  resource samples, and their policy links and versions. Every write that changes those
  rewrites an ended run's `live_runs` row in the same transaction: a state change and a batch
  that adds records (`ingest` sets `updated_at`; pending step events are applied only in such a
  batch). No API moves a run between enterprises; a run moved by hand in SQL is an `UPDATE` of
  its `live_runs` row, so it is covered the same way. A rewritten row gets a new `xmin`, so the
  hash sum changes; a run entering or leaving the scope changes the count. A row in another
  table that references a run by foreign key only takes a key-share lock on the run's row,
  which leaves its `xmin` alone, so such tables change nothing. Policy links are separate
  rows and can be added to a run whose end commits at the same moment, so they are counted.
  Policy versions are never updated. Records for running runs, pending or expired records and
  step attributions are not read by the analyses and do not change the marker.
- **Failures.** A failed marker read fails the request as before (503 or 500); a stale report
  is never served instead. A failed calculation is not stored. Identical requests that miss at
  the same time share one calculation, and its error if it fails.
- **Never stale.** Every report a request receives was either calculated after the request
  arrived or checked against a marker read after it arrived. A request that waited for another
  request's calculation checks that report's marker again before using it, because the other
  calculation's snapshot may predate the waiting request (a run that ended in between); when it
  differs, the waiting request calculates anew (2026-12-04, review of #121).
- **Bounds.** At most 128 reports per process, least recently used dropped first (about 22 MB
  at the review copy's largest report size).
- **Visibility.** Both reports gain an optional `computed_at`: the database time the report's
  data was read, which a reused report keeps.

**Measured.** `EXPLAIN ANALYZE` of the marker on `agentwatch_enterprise_review` (read-only,
2026-12-03, six runs each): every enterprise's runs 3.0 to 5.0 ms, the unassigned scope (5,928
runs) 4.1 to 6.1 ms, the one-run enterprise 0.4 to 0.5 ms. Through a worker on that database,
the unassigned slow-run report took 0.95 s first and 21 to 45 ms when reused (most of it the
new database connection and authentication of each request).

**Alternatives.** A time-based reuse (for example the web's 5 s) serves reports that are wrong
for that long and still recalculates on most views. A global marker (the newest record
sequence) is one index lookup, but any enterprise's activity would invalidate every other
enterprise's reports, and timing would reveal that activity. Explicit version counters bumped
by triggers or by every write path need a migration and add contention on ingestion; the row
version already exists and covers writes made outside the worker's code. Using only
`updated_at` and `revision` would miss a reassignment or repair written directly in SQL.
Storing reports in PostgreSQL would share them between processes but adds a table and its
cleanup for a report that costs about a second to recalculate.

**Consequences.** Each worker process (and each restart) calculates a report once and then
reuses it; several processes do not share reports. The marker reads every ended run of the
scope, so it grows with the scope (about 5 ms for the 5,928 runs here) while the report itself is
bounded to the newest 10,000 runs. Freezing rows (VACUUM) keeps the `xmin` they report
(checked on PostgreSQL 17), so it does not invalidate reports. A future write path that changes what the analyses read without rewriting the
run's row must count in the marker, and `test_run_analysis_cache.py` must cover it.
