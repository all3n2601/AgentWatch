"""Read-only platform-admin analyses: customer health (C1) and server load (P1).

Each analysis is read in one REPEATABLE READ, READ ONLY transaction, so its figures come from
one snapshot and `as_of` (PostgreSQL now() of that transaction) is the instant the rules and
windows are judged at. Statements are bounded like the live routes (LiveStore.bound_waits).

Server load reads only live_record_minutes (migration 0009, kept by ingestion); it never scans
live_records. Every timestamp it reports is the server's received_at, in UTC. It measures
volume, not server strain: the worker records no request timings, rejections, CPU or memory.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from psycopg import Connection, errors

from agentwatch_worker import customer_health as health
from agentwatch_worker.live_store import LiveStore
from agentwatch_worker.store import RunStore

FINISHED_STATES = ("completed", "failed")
TERMINAL_STATES = ("completed", "failed", "cancelled")

# Server load bounds.
MIN_WINDOW_DAYS = 1
MAX_WINDOW_DAYS = 366
DEFAULT_WINDOW_DAYS = 90
BUSIEST_MINUTES = 6
TASKS_PER_BUSY_MINUTE = 3
# Sampling-interval groups shown, largest first; the rest are summed into the last bar.
MAX_WEIGHT_GROUPS = 8
# Weekly payload series for the storage chart; older weeks are summed into `earlier_bytes`.
MAX_STORAGE_WEEKS = 52
# The projection repeats the pace of up to this many complete weeks before the current one.
PROJECTION_PACE_WEEKS = 4
PROJECTION_HORIZON_WEEKS = 4

WEEK_SECONDS = health.WEEK_DAYS * 86_400

# --- customer health -------------------------------------------------------------------------

ENTERPRISES_SQL = (
    "SELECT enterprise_id, name, slug, status, created_at FROM enterprises "
    "ORDER BY created_at, enterprise_id"
)
INVITES_SQL = """
SELECT enterprise_id,
       min(created_at) AS first_invited_at,
       min(accepted_at) AS first_accepted_at,
       count(*) FILTER (WHERE accepted_at IS NULL AND expires_at > now()) AS open_invites,
       min(created_at) FILTER (WHERE accepted_at IS NULL AND expires_at > now())
           AS oldest_open_invite_at
FROM invites
WHERE purpose = 'invite' AND enterprise_id IS NOT NULL
GROUP BY enterprise_id
"""
# A sign-in is a session's creation (sign-in, accepting an invite or resetting a password).
PEOPLE_SQL = """
SELECT u.enterprise_id,
       count(*) FILTER (WHERE u.status = 'active') AS active_people,
       count(*) FILTER (WHERE u.status = 'deactivated') AS deactivated_people,
       count(*) FILTER (WHERE u.status = 'active' AND s.last_sign_in_at > now() - %(week)s)
           AS signed_in_this_week,
       max(s.last_sign_in_at) FILTER (WHERE u.status = 'active') AS last_sign_in_at
FROM users u
LEFT JOIN (SELECT user_id, max(created_at) AS last_sign_in_at FROM sessions GROUP BY user_id) s
    USING (user_id)
WHERE u.enterprise_id IS NOT NULL
GROUP BY u.enterprise_id
"""
KEYS_SQL = """
SELECT enterprise_id,
       min(created_at) AS first_key_at,
       count(*) FILTER (WHERE revoked_at IS NULL) AS active_keys,
       count(*) FILTER (WHERE revoked_at IS NOT NULL) AS revoked_keys,
       count(*) FILTER (WHERE revoked_at IS NULL AND last_used_at > now() - %(week)s)
           AS keys_used_this_week,
       min(created_at) FILTER (WHERE revoked_at IS NULL) AS first_active_key_at,
       max(last_used_at) FILTER (WHERE revoked_at IS NULL) AS last_key_use_at
FROM api_keys
GROUP BY enterprise_id
"""
# A working key is "orphaned" when its creator is deactivated, else "unused" when it was never
# used UNUSED_KEY_DAYS after it was made. Oldest first, at most MAX_FLAGGED_KEYS of each.
FLAGGED_KEYS_SQL = """
WITH flagged AS (
    SELECT k.enterprise_id, k.key_id, k.name, k.created_at, k.last_used_at,
           CASE WHEN u.status = 'deactivated' THEN 'orphaned' ELSE 'unused' END AS kind
    FROM api_keys k
    LEFT JOIN users u ON u.user_id = k.created_by
    WHERE k.revoked_at IS NULL
      AND (u.status = 'deactivated'
           OR (k.last_used_at IS NULL AND k.created_at < now() - %(unused)s))
), ranked AS (
    SELECT *, row_number() OVER (PARTITION BY enterprise_id, kind ORDER BY created_at, key_id) AS n,
           count(*) OVER (PARTITION BY enterprise_id, kind) AS total
    FROM flagged
)
SELECT enterprise_id, name, created_at, last_used_at, kind, total
FROM ranked WHERE n <= %(limit)s
ORDER BY enterprise_id, kind, n
"""
# weeks_ago k holds runs created in [now - (k+1) weeks, now - k weeks); GREATEST clamps a row
# stamped a moment after this transaction began into this week.
RUN_WEEKS_SQL = """
SELECT enterprise_id,
       GREATEST(0, floor(extract(epoch FROM now() - created_at) / %(week_seconds)s))::int
           AS weeks_ago,
       count(*) AS runs,
       count(*) FILTER (WHERE state IN ('completed', 'failed')) AS finished,
       count(*) FILTER (WHERE state = 'failed') AS failed
FROM live_runs
WHERE created_at > now() - %(span)s
GROUP BY 1, 2
"""
RUN_TOTALS_SQL = """
SELECT enterprise_id,
       count(*) AS total,
       count(*) FILTER (WHERE created_at <= now() - %(week)s) AS before_this_week,
       min(created_at) AS first_run_at,
       max(created_at) AS last_run_at
FROM live_runs
GROUP BY enterprise_id
"""
# Run time on the producer's own monotonic clock: first step submitted to last step finished,
# from applied step events of one clock domain. A run whose steps use several clocks has no
# comparable duration and is left out. Bounded to the newest RUN_TIME_MAX_RUNS completed runs
# of each owner this week: per owner, not overall, so a busy company cannot leave a quieter
# one's typical run time unmeasured. Its cost therefore grows with the number of owners, so it
# is the one statement read under RUN_TIME_STATEMENT_TIMEOUT and allowed to come back empty.
RUN_TIME_SQL = """
WITH recent AS (
    SELECT run_id, enterprise_id,
           row_number() OVER (PARTITION BY enterprise_id ORDER BY created_at DESC, run_id) AS n
    FROM live_runs
    WHERE state = 'completed' AND created_at > now() - %(week)s
), timed AS (
    SELECT r.run_id, r.enterprise_id,
           CASE WHEN count(DISTINCT l.payload->>'clock_id') = 1 THEN
               (max((l.payload->>'finished_tick_ns')::numeric)
                - min((l.payload->>'submitted_tick_ns')::numeric)) / 1e9
           END AS seconds
    FROM recent r
    JOIN live_records l ON l.run_id = r.run_id
    WHERE r.n <= %(limit)s AND l.record_type = 'step_event' AND l.disposition = 'applied'
    GROUP BY r.run_id, r.enterprise_id
)
SELECT enterprise_id,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) AS typical_run_seconds,
       count(seconds) AS timed_runs
FROM timed
WHERE seconds >= 0
GROUP BY enterprise_id
"""

# The typical run time is the only Customer health figure read from live_records. It is read
# last, in a savepoint, with this shorter timeout: when it runs out, the answer keeps every other
# figure and says run times are unavailable (`run_times_available`) instead of failing with 503,
# and this statement alone cannot use up the web's 8 s identity API timeout.
RUN_TIME_STATEMENT_TIMEOUT = "2s"

# --- server load -----------------------------------------------------------------------------

LOAD_TOTALS_SQL = """
SELECT coalesce(sum(step_events), 0) AS step_events,
       coalesce(sum(resource_samples), 0) AS resource_samples,
       coalesce(sum(step_payload_bytes), 0) AS step_payload_bytes,
       coalesce(sum(sample_payload_bytes), 0) AS sample_payload_bytes,
       coalesce(sum(batches), 0) AS batches,
       count(DISTINCT run_id) AS runs_with_records,
       min(minute) AS first_minute,
       max(minute) AS last_minute
FROM live_record_minutes WHERE minute >= %(start)s
"""
LOAD_DAYS_SQL = """
SELECT (minute AT TIME ZONE 'UTC')::date AS day,
       sum(step_events) AS step_events, sum(resource_samples) AS resource_samples,
       count(DISTINCT run_id) AS runs
FROM live_record_minutes WHERE minute >= %(start)s
GROUP BY 1 ORDER BY 1
"""
LOAD_HOURS_SQL = """
SELECT (minute AT TIME ZONE 'UTC')::date AS day,
       extract(hour FROM minute AT TIME ZONE 'UTC')::int AS hour,
       sum(step_events) AS step_events, sum(resource_samples) AS resource_samples
FROM live_record_minutes WHERE minute >= %(start)s
GROUP BY 1, 2 ORDER BY 1, 2
"""
LOAD_MINUTE_STATS_SQL = """
WITH per_minute AS (
    SELECT minute, sum(step_events + resource_samples) AS records
    FROM live_record_minutes WHERE minute >= %(start)s GROUP BY minute
)
SELECT count(*) AS active_minutes,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY records) AS typical_minute_records
FROM per_minute
"""
LOAD_BUSIEST_SQL = """
SELECT minute,
       sum(step_events + resource_samples) AS records,
       sum(batches) AS batches,
       count(DISTINCT run_id) AS runs
FROM live_record_minutes WHERE minute >= %(start)s
GROUP BY minute ORDER BY records DESC, minute LIMIT %(limit)s
"""
LOAD_BUSIEST_TASKS_SQL = """
WITH tasks AS (
    SELECT m.minute, r.registration->>'task_id' AS task_id,
           count(DISTINCT m.run_id) AS runs,
           sum(m.step_events + m.resource_samples) AS records
    FROM live_record_minutes m JOIN live_runs r USING (run_id)
    WHERE m.minute = ANY(%(minutes)s)
    GROUP BY 1, 2
), ranked AS (
    SELECT *, row_number() OVER (PARTITION BY minute ORDER BY records DESC, task_id) AS n,
           count(*) OVER (PARTITION BY minute) AS task_count
    FROM tasks
)
SELECT minute, task_id, runs, records, task_count FROM ranked WHERE n <= %(limit)s
ORDER BY minute, n
"""
LOAD_SENDERS_SQL = """
WITH sent AS (
    SELECT enterprise_id, count(DISTINCT run_id) AS runs_with_records,
           sum(step_events + resource_samples) AS records,
           sum(step_payload_bytes + sample_payload_bytes) AS payload_bytes
    FROM live_record_minutes WHERE minute >= %(start)s
    GROUP BY enterprise_id
), registered AS (
    SELECT enterprise_id, count(*) AS runs_registered FROM live_runs GROUP BY enterprise_id
), owners AS (
    SELECT enterprise_id, name FROM enterprises
    UNION ALL
    SELECT NULL, NULL
)
SELECT o.enterprise_id, o.name,
       coalesce(g.runs_registered, 0) AS runs_registered,
       coalesce(s.runs_with_records, 0) AS runs_with_records,
       coalesce(s.records, 0) AS records,
       coalesce(s.payload_bytes, 0) AS payload_bytes
FROM owners o
LEFT JOIN sent s ON s.enterprise_id IS NOT DISTINCT FROM o.enterprise_id
LEFT JOIN registered g ON g.enterprise_id IS NOT DISTINCT FROM o.enterprise_id
ORDER BY records DESC, o.name NULLS FIRST
"""
# Weight per finished run (terminal state), grouped by the sampling interval its registration
# declared; NULL when it declared none. Medians over runs with records in the window, each
# weighed whole: a run that began before the window counts every record it stored, not only
# the part inside the window, which would make it look lighter than it was.
LOAD_WEIGHT_SQL = """
WITH in_window AS (
    SELECT DISTINCT run_id FROM live_record_minutes WHERE minute >= %(start)s
), per_run AS (
    SELECT m.run_id,
           -- As a number, so 1 and 1.0 (equal intervals, written differently) are one group.
           (r.registration->>'sampling_interval_seconds')::numeric AS interval_seconds,
           sum(m.step_events) AS step_events, sum(m.resource_samples) AS resource_samples,
           sum(m.step_payload_bytes) AS step_payload_bytes,
           sum(m.sample_payload_bytes) AS sample_payload_bytes
    FROM in_window w
    JOIN live_record_minutes m USING (run_id)
    JOIN live_runs r USING (run_id)
    WHERE r.state IN ('completed', 'failed', 'cancelled')
    GROUP BY 1, 2
)
SELECT interval_seconds, count(*) AS runs,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY step_events) AS median_step_events,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY resource_samples) AS median_resource_samples,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY step_payload_bytes)
           AS median_step_payload_bytes,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY sample_payload_bytes)
           AS median_sample_payload_bytes
FROM per_run
GROUP BY 1 ORDER BY runs DESC, interval_seconds NULLS FIRST
LIMIT %(limit)s
"""
# Storage is all-time, not windowed: what the table holds now.
LOAD_WEEKS_SQL = """
SELECT (date_trunc('week', minute, 'UTC') AT TIME ZONE 'UTC')::date AS week_start,
       sum(step_events + resource_samples) AS records,
       sum(step_payload_bytes + sample_payload_bytes) AS payload_bytes
FROM live_record_minutes
GROUP BY 1 ORDER BY 1
"""
LOAD_DISK_SQL = """
SELECT pg_total_relation_size('live_records') AS records_table_bytes,
       pg_relation_size('live_records') AS records_heap_bytes,
       pg_indexes_size('live_records') AS records_index_bytes,
       pg_total_relation_size('live_record_minutes') AS minutes_table_bytes,
       (SELECT count(*) FROM live_runs) AS runs_registered,
       now() AS as_of
"""


def as_int(value: Any) -> int:
    return int(value or 0)


def as_float(value: Any) -> float | None:
    return None if value is None else float(value)


class AdminAnalysisStore:
    def __init__(self, store: RunStore):
        self.store = store

    @contextmanager
    def snapshot(self) -> Iterator[Connection]:
        """A bounded, read-only, single-snapshot transaction, on UTC.

        The session time zone is UTC so that `now() - interval '7 days'` and the window start
        are whole UTC days (in a zone with daylight saving a calendar day across a change is
        23 or 25 hours) and every timestamp is returned with a +00:00 offset.
        """
        with self.store.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.execute("SET LOCAL TimeZone = 'UTC'")
            LiveStore.bound_waits(conn)
            yield conn

    # --- C1 ------------------------------------------------------------------------------------

    def customer_health(self) -> dict[str, Any]:
        week = timedelta(days=health.WEEK_DAYS)
        with self.snapshot() as conn:
            as_of: datetime = conn.execute("SELECT now() AS as_of").fetchone()["as_of"]
            enterprises = conn.execute(ENTERPRISES_SQL).fetchall()
            invites = by_owner(conn.execute(INVITES_SQL).fetchall())
            people = by_owner(conn.execute(PEOPLE_SQL, {"week": week}).fetchall())
            keys = by_owner(conn.execute(KEYS_SQL, {"week": week}).fetchall())
            flagged = conn.execute(
                FLAGGED_KEYS_SQL,
                {
                    "unused": timedelta(days=health.UNUSED_KEY_DAYS),
                    "limit": health.MAX_FLAGGED_KEYS,
                },
            ).fetchall()
            run_weeks = conn.execute(
                RUN_WEEKS_SQL,
                {
                    "week_seconds": WEEK_SECONDS,
                    "span": timedelta(days=health.WEEK_DAYS * (health.USUAL_WEEKS + 1)),
                },
            ).fetchall()
            run_totals = by_owner(conn.execute(RUN_TOTALS_SQL, {"week": week}).fetchall())
            run_times = read_run_times(conn, week)
        weeks = week_counts(run_weeks)
        flagged_by_owner: dict[UUID, dict[str, list[dict]]] = defaultdict(
            lambda: {"orphaned": [], "unused": []}
        )
        for row in flagged:
            flagged_by_owner[row["enterprise_id"]][row["kind"]].append(row)

        def run_facts(owner: UUID | None) -> health.RunFacts:
            totals, timing = run_totals.get(owner, {}), (run_times or {}).get(owner, {})
            return health.RunFacts(
                weeks=weeks.get(owner, empty_weeks()),
                total=as_int(totals.get("total")),
                before_this_week=as_int(totals.get("before_this_week")),
                first_run_at=totals.get("first_run_at"),
                last_run_at=totals.get("last_run_at"),
                typical_run_seconds=as_float(timing.get("typical_run_seconds")),
                timed_runs=as_int(timing.get("timed_runs")),
            )

        rows = []
        for enterprise in enterprises:
            owner = enterprise["enterprise_id"]
            invite, person, key = invites.get(owner, {}), people.get(owner, {}), keys.get(owner, {})
            flags = flagged_by_owner.get(owner, {"orphaned": [], "unused": []})
            facts = health.EnterpriseFacts(
                status=enterprise["status"],
                created_at=enterprise["created_at"],
                first_invited_at=invite.get("first_invited_at"),
                first_accepted_at=invite.get("first_accepted_at"),
                open_invites=as_int(invite.get("open_invites")),
                oldest_open_invite_at=invite.get("oldest_open_invite_at"),
                active_people=as_int(person.get("active_people")),
                deactivated_people=as_int(person.get("deactivated_people")),
                signed_in_this_week=as_int(person.get("signed_in_this_week")),
                last_sign_in_at=person.get("last_sign_in_at"),
                active_keys=as_int(key.get("active_keys")),
                revoked_keys=as_int(key.get("revoked_keys")),
                keys_used_this_week=as_int(key.get("keys_used_this_week")),
                first_active_key_at=key.get("first_active_key_at"),
                last_key_use_at=key.get("last_key_use_at"),
                runs=run_facts(owner),
                orphaned_keys=flagged_keys(flags["orphaned"]),
                orphaned_key_count=flag_total(flags["orphaned"]),
                unused_keys=flagged_keys(flags["unused"]),
                unused_key_count=flag_total(flags["unused"]),
            )
            rows.append(
                {
                    **enterprise,
                    "journey": {
                        "created_at": enterprise["created_at"],
                        "first_invited_at": facts.first_invited_at,
                        "first_accepted_at": facts.first_accepted_at,
                        "first_key_at": key.get("first_key_at"),
                        "first_run_at": facts.runs.first_run_at,
                        "runs_every_week": facts.runs.weeks[0].runs > 0
                        and facts.runs.weeks[1].runs > 0,
                    },
                    "people": {
                        "active": facts.active_people,
                        "deactivated": facts.deactivated_people,
                        "signed_in_this_week": facts.signed_in_this_week,
                        "last_sign_in_at": facts.last_sign_in_at,
                    },
                    "invites": {
                        "open": facts.open_invites,
                        "oldest_open_at": facts.oldest_open_invite_at,
                    },
                    "keys": {
                        "active": facts.active_keys,
                        "revoked": facts.revoked_keys,
                        "used_this_week": facts.keys_used_this_week,
                        "first_active_at": facts.first_active_key_at,
                        "last_used_at": facts.last_key_use_at,
                    },
                    "activity": activity_out(facts.runs),
                    "judgement": judgement_out(health.judge_enterprise(facts, as_of)),
                }
            )
        unassigned = run_facts(None)
        return {
            "as_of": as_of,
            "run_times_available": run_times is not None,
            "thresholds": health.thresholds(),
            "enterprises": rows,
            "unassigned": {
                "activity": activity_out(unassigned),
                "judgement": judgement_out(health.judge_activity(unassigned)),
            },
        }

    # --- P1 ------------------------------------------------------------------------------------

    def server_load(self, days: int) -> dict[str, Any]:
        if not MIN_WINDOW_DAYS <= days <= MAX_WINDOW_DAYS:
            raise ValueError(f"days must be {MIN_WINDOW_DAYS} to {MAX_WINDOW_DAYS}")
        with self.snapshot() as conn:
            disk = conn.execute(LOAD_DISK_SQL).fetchone()
            as_of: datetime = disk["as_of"]
            # Whole UTC days: today and the days - 1 before it.
            start = conn.execute(
                "SELECT date_trunc('day', now(), 'UTC') - %s AS start",
                (timedelta(days=days - 1),),
            ).fetchone()["start"]
            window = {"start": start}
            totals = conn.execute(LOAD_TOTALS_SQL, window).fetchone()
            day_rows = conn.execute(LOAD_DAYS_SQL, window).fetchall()
            hour_rows = conn.execute(LOAD_HOURS_SQL, window).fetchall()
            minute_stats = conn.execute(LOAD_MINUTE_STATS_SQL, window).fetchone()
            busiest = conn.execute(
                LOAD_BUSIEST_SQL, {**window, "limit": BUSIEST_MINUTES}
            ).fetchall()
            tasks = conn.execute(
                LOAD_BUSIEST_TASKS_SQL,
                {"minutes": [row["minute"] for row in busiest], "limit": TASKS_PER_BUSY_MINUTE},
            ).fetchall()
            senders = conn.execute(LOAD_SENDERS_SQL, window).fetchall()
            weight = conn.execute(
                LOAD_WEIGHT_SQL, {**window, "limit": MAX_WEIGHT_GROUPS}
            ).fetchall()
            weeks = conn.execute(LOAD_WEEKS_SQL).fetchall()
        tasks_by_minute: dict[datetime, list[dict]] = defaultdict(list)
        for row in tasks:
            tasks_by_minute[row["minute"]].append(row)
        storage = storage_out(weeks, as_of)
        return {
            "as_of": as_of,
            "window": {"days": days, "start": start},
            "totals": {
                **{
                    key: as_int(totals[key])
                    for key in (
                        "step_events",
                        "resource_samples",
                        "step_payload_bytes",
                        "sample_payload_bytes",
                        "batches",
                        "runs_with_records",
                    )
                },
                "records": as_int(totals["step_events"]) + as_int(totals["resource_samples"]),
                "first_minute": totals["first_minute"],
                "last_minute": totals["last_minute"],
                "active_minutes": as_int(minute_stats["active_minutes"]),
                "typical_minute_records": as_float(minute_stats["typical_minute_records"]),
                "runs_registered": as_int(disk["runs_registered"]),
            },
            "days": [
                {
                    "day": row["day"],
                    "step_events": as_int(row["step_events"]),
                    "resource_samples": as_int(row["resource_samples"]),
                    "runs": as_int(row["runs"]),
                }
                for row in day_rows
            ],
            "hours": [
                {
                    "day": row["day"],
                    "hour": row["hour"],
                    "step_events": as_int(row["step_events"]),
                    "resource_samples": as_int(row["resource_samples"]),
                }
                for row in hour_rows
            ],
            "busiest_minutes": [
                {
                    "minute": row["minute"],
                    "records": as_int(row["records"]),
                    "batches": as_int(row["batches"]),
                    "runs": as_int(row["runs"]),
                    "tasks": [
                        {
                            "task_id": task["task_id"],
                            "runs": as_int(task["runs"]),
                            "records": as_int(task["records"]),
                        }
                        for task in tasks_by_minute[row["minute"]]
                    ],
                    "task_count": as_int(
                        tasks_by_minute[row["minute"]][0]["task_count"]
                        if tasks_by_minute[row["minute"]]
                        else 0
                    ),
                }
                for row in busiest
            ],
            "senders": [
                {
                    "enterprise_id": row["enterprise_id"],
                    "name": row["name"],
                    "runs_registered": as_int(row["runs_registered"]),
                    "runs_with_records": as_int(row["runs_with_records"]),
                    "records": as_int(row["records"]),
                    "payload_bytes": as_int(row["payload_bytes"]),
                }
                for row in senders
            ],
            "weight": [
                {
                    "sampling_interval_seconds": as_float(row["interval_seconds"]),
                    "runs": as_int(row["runs"]),
                    "median_step_events": float(row["median_step_events"]),
                    "median_resource_samples": float(row["median_resource_samples"]),
                    "median_step_payload_bytes": float(row["median_step_payload_bytes"]),
                    "median_sample_payload_bytes": float(row["median_sample_payload_bytes"]),
                }
                for row in weight
            ],
            "storage": {
                **storage,
                "records_table_bytes": as_int(disk["records_table_bytes"]),
                "records_heap_bytes": as_int(disk["records_heap_bytes"]),
                "records_index_bytes": as_int(disk["records_index_bytes"]),
                "minutes_table_bytes": as_int(disk["minutes_table_bytes"]),
            },
        }


def read_run_times(conn: Connection, week: timedelta) -> dict[UUID | None, dict] | None:
    """Typical run time per owner, or None when RUN_TIME_SQL ran out of time.

    Must be the snapshot's last statement: the shorter timeout stays set until it ends. The
    savepoint keeps the snapshot usable after a cancelled statement.
    """
    try:
        with conn.transaction():
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true)", (RUN_TIME_STATEMENT_TIMEOUT,)
            )
            rows = conn.execute(
                RUN_TIME_SQL, {"week": week, "limit": health.RUN_TIME_MAX_RUNS}
            ).fetchall()
    except errors.QueryCanceled:
        return None
    return by_owner(rows)


def by_owner(rows: list[dict]) -> dict[UUID | None, dict]:
    return {row["enterprise_id"]: row for row in rows}


def empty_weeks() -> tuple[health.WeekCounts, ...]:
    return tuple(health.WeekCounts() for _ in range(health.USUAL_WEEKS + 1))


def week_counts(rows: list[dict]) -> dict[UUID | None, tuple[health.WeekCounts, ...]]:
    found: dict[UUID | None, list[health.WeekCounts]] = defaultdict(lambda: list(empty_weeks()))
    for row in rows:
        if row["weeks_ago"] <= health.USUAL_WEEKS:
            found[row["enterprise_id"]][row["weeks_ago"]] = health.WeekCounts(
                runs=row["runs"], finished=row["finished"], failed=row["failed"]
            )
    return {owner: tuple(weeks) for owner, weeks in found.items()}


def flagged_keys(rows: list[dict]) -> tuple[health.FlaggedKey, ...]:
    return tuple(
        health.FlaggedKey(row["name"], row["created_at"], row["last_used_at"]) for row in rows
    )


def flag_total(rows: list[dict]) -> int:
    return as_int(rows[0]["total"]) if rows else 0


def activity_out(runs: health.RunFacts) -> dict[str, Any]:
    activity = health.activity_of(runs)
    return {
        "weeks": [
            {"runs": week.runs, "finished": week.finished, "failed": week.failed}
            for week in runs.weeks
        ],
        "total_runs": runs.total,
        "runs_before_this_week": runs.before_this_week,
        "first_run_at": runs.first_run_at,
        "last_run_at": runs.last_run_at,
        "failed_share": as_float(activity.failed_share),
        "usual_failed_share": as_float(activity.usual_failed_share),
        "usual_finished_runs": activity.usual_finished_runs,
        "typical_run_seconds": runs.typical_run_seconds,
        "timed_runs": runs.timed_runs,
    }


def judgement_out(judgement: health.Judgement) -> dict[str, Any]:
    return {
        "rule": judgement.rule,
        "code": judgement.code,
        "tone": judgement.tone,
        "flags": [
            {"code": flag.code, "key_name": flag.key_name, "since": flag.since}
            for flag in judgement.flags
        ],
        "more_flagged_keys": judgement.more_flagged_keys,
    }


def storage_out(weeks: list[dict], as_of: datetime) -> dict[str, Any]:
    """Weekly stored payload (zero-filled), its total and a bounded 4-week estimate."""
    if not weeks:
        return {
            "payload_bytes": 0,
            "earlier_payload_bytes": 0,
            "weeks": [],
            "projection": None,
        }
    measured = {row["week_start"]: as_int(row["payload_bytes"]) for row in weeks}
    records = {row["week_start"]: as_int(row["records"]) for row in weeks}
    today = as_of.astimezone(UTC).date()
    current_week = today - timedelta(days=today.weekday())
    first: date = weeks[0]["week_start"]
    last = max(weeks[-1]["week_start"], current_week)
    series = []
    week = first
    while week <= last:
        series.append(
            {
                "week_start": week,
                "records": records.get(week, 0),
                "payload_bytes": measured.get(week, 0),
            }
        )
        week += timedelta(days=7)
    total = sum(measured.values())
    shown = series[-MAX_STORAGE_WEEKS:]
    earlier = sum(item["payload_bytes"] for item in series[:-MAX_STORAGE_WEEKS])
    complete = [item for item in series if item["week_start"] < current_week]
    pace = complete[-PROJECTION_PACE_WEEKS:]
    projection = None
    if pace:
        paces = [item["payload_bytes"] for item in pace]
        projection = {
            "method": "repeats_recent_weekly_pace",
            "pace_weeks": len(pace),
            "pace_from": pace[0]["week_start"],
            "horizon_weeks": PROJECTION_HORIZON_WEEKS,
            "low_weekly_bytes": min(paces),
            "typical_weekly_bytes": sum(paces) / len(paces),
            "high_weekly_bytes": max(paces),
        }
    return {
        "payload_bytes": total,
        "earlier_payload_bytes": earlier,
        "weeks": shown,
        "projection": projection,
    }
