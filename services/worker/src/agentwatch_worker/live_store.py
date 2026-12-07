"""Bounded transactional live lifecycle; polling observes only validated step prefixes."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID, uuid4

from agentwatch_sdk.live import (
    TERMINAL_STATES,
    LiveBatch,
    ResourceSample,
    RunChange,
    RunCreate,
    StepEvent,
    StepEventSnapshot,
    step_timings,
    validate_step_identity,
    validate_transition,
)
from psycopg import Connection
from psycopg.types.json import Jsonb

from agentwatch_worker.auth import Scope
from agentwatch_worker.ingest_rollup import count_inserted
from agentwatch_worker.live_run_filter import NO_FILTER, RunFilter
from agentwatch_worker.store import ConflictError, RunStore

MAX_RECORDS = 100_000
MAX_STEPS = 1000
MAX_PENDING = 256
GAP_EXPIRY_SECONDS = 300
# Default for `LiveStore.lock` only, so internal callers stay unscoped; public methods take no default.
UNSCOPED = Scope("all")
# Stands in for a NULL enterprise_id in live_runs_request_per_enterprise (migration 0007);
# it must equal the sentinel there, and no real enterprise may use it.
NIL_ENTERPRISE_ID = UUID(int=0)
# The COALESCE expression must match the live_runs_request_per_enterprise index so the lookup
# does not scan the table while `create` holds the global creation lock.
REGISTRATION_LOOKUP_SQL = (
    "SELECT run_id,registration=%s AS identical FROM live_runs "
    "WHERE COALESCE(enterprise_id, %s::uuid) = COALESCE(%s::uuid, %s::uuid) "
    "AND request_id=%s"
)


class MissingRunError(Exception):
    pass


class LiveStore:
    def __init__(self, store: RunStore):
        self.store = store

    @contextmanager
    def connect(self) -> Iterator[Connection]:
        with self.store.connect() as conn:
            self.bound_waits(conn)
            yield conn

    @staticmethod
    def bound_waits(conn: Connection) -> None:
        """Bound the open transaction's statement and lock waits."""
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute("SET LOCAL lock_timeout = '3s'")

    @staticmethod
    def lock(conn: Connection, run_id: UUID, scope: Scope = UNSCOPED) -> dict:
        """Lock one run row; a run outside `scope` is reported exactly like a missing run.

        The unscoped default exists only for internal callers that run after a scoped write
        authorized the run id or offline (`live_features`); every public method requires a scope.
        """
        predicate, params = scope.predicate("enterprise_id")
        row = conn.execute(
            "SELECT sequence,run_id,request_id,registration,state,revision,reason,cleanup_requested,"
            f"unfinished_steps,created_at,updated_at FROM live_runs WHERE run_id=%s AND {predicate} "
            "FOR UPDATE",
            (run_id, *params),
        ).fetchone()
        if row is None:
            raise MissingRunError("Live run not found")
        return row

    def require_in_scope(self, run_id: UUID, scope: Scope) -> None:
        """Raise MissingRunError unless `run_id` exists inside `scope`; takes no row lock."""
        predicate, params = scope.predicate("enterprise_id")
        with self.connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM live_runs WHERE run_id=%s AND {predicate}", (run_id, *params)
            ).fetchone()
        if row is None:
            raise MissingRunError("Live run not found")

    def state_counts(self, *, scope: Scope) -> dict:
        """Count every run in `scope` by stored state, with its first and last creation time.

        One statement, so the counts and dates come from one snapshot and always sum to `total`.
        """
        predicate, params = scope.predicate("enterprise_id")
        with self.connect() as conn:
            return conn.execute(
                "SELECT count(*) AS total,"
                "count(*) FILTER (WHERE state='queued') AS queued,"
                "count(*) FILTER (WHERE state='running') AS running,"
                "count(*) FILTER (WHERE state='completed') AS completed,"
                "count(*) FILTER (WHERE state='failed') AS failed,"
                "count(*) FILTER (WHERE state='cancelled') AS cancelled,"
                "min(created_at) AS first_created_at,max(created_at) AS last_created_at "
                f"FROM live_runs WHERE {predicate}",
                params,
            ).fetchone()

    def closed_runs_since(self, window: timedelta, limit: int) -> list[UUID]:
        """Up to `limit` runs closed within the last `window`, newest closed first.

        A run is closed when its state is terminal. `updated_at` is the only close timestamp: it
        is set when the state change commits, and an ingest that adds records bumps it too, so a
        run that took records after closing counts as closed at that later time. The cutoff
        `now - window` is computed by the database clock in the same statement, the clock that
        wrote `updated_at`, never by the caller's clock. Runs of every enterprise are listed: the
        caller is platform-only.
        """
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT run_id FROM live_runs WHERE state=ANY(%s) "
                "AND updated_at >= clock_timestamp() - %s "
                "ORDER BY updated_at DESC,sequence DESC LIMIT %s",
                (sorted(TERMINAL_STATES), window, limit),
            ).fetchall()
        return [row["run_id"] for row in rows]

    @staticmethod
    def expire(conn: Connection, run_id: UUID) -> None:
        # Expiry is durable evidence and is evaluated on reads/writes, never silently deleted.
        conn.execute(
            "UPDATE live_records SET disposition='expired' WHERE run_id=%s "
            "AND disposition='pending' AND received_at < now() - %s * interval '1 second'",
            (run_id, GAP_EXPIRY_SECONDS),
        )

    def create(self, registration: RunCreate, enterprise_id: UUID | None) -> dict:
        # RunCreate omits an undeclared sampling_interval_seconds, so the stored and compared
        # payload of such a registration matches rows stored before that field existed.
        payload = registration.model_dump(mode="json")
        with self.connect() as conn:
            # Serialize creation retries before assigning the server-owned run UUID.
            conn.execute("SELECT pg_advisory_xact_lock(730502)")
            row = conn.execute(
                REGISTRATION_LOOKUP_SQL,
                (
                    Jsonb(payload),
                    NIL_ENTERPRISE_ID,
                    enterprise_id,
                    NIL_ENTERPRISE_ID,
                    registration.request_id,
                ),
            ).fetchone()
            if row:
                if not row["identical"]:
                    raise ConflictError("Run creation request reused with different registration")
                return {"run_id": str(row["run_id"]), "created": False}
            run_id = uuid4()
            conn.execute(
                "INSERT INTO live_runs(run_id,request_id,registration,enterprise_id) "
                "VALUES (%s,%s,%s,%s)",
                (run_id, registration.request_id, Jsonb(payload), enterprise_id),
            )
            # Imported locally: policy_store imports MissingRunError from this module.
            from agentwatch_worker.policy_store import PolicyStore

            # Same transaction, after 730502; link_new_run takes 730503 (order 730502 -> 730503).
            PolicyStore.link_new_run(conn, run_id, payload)
        return {"run_id": str(run_id), "created": True}

    @staticmethod
    def validate_registration(row: dict, record: StepEvent | ResourceSample) -> None:
        registration = row["registration"]
        if str(record.run_id) != str(row["run_id"]) or record.task_id != registration["task_id"]:
            raise ConflictError("Record run/task identity mismatch")
        if record.clock_id not in registration["clock_ids"]:
            raise ValueError("Clock domain is not registered for this run")
        resources = {r["resource_id"]: r for r in registration["resources"]}
        services = {r["service_id"] for r in registration["resources"]}
        if record.service_id is not None and record.service_id not in services:
            raise ValueError("Service is not registered for this run")
        if record.resource_id is not None:
            resource = resources.get(record.resource_id)
            if resource is None or (
                record.service_id is not None and resource["service_id"] != record.service_id
            ):
                raise ValueError("Resource/service identity is not registered for this run")
            if (
                isinstance(record, ResourceSample)
                and resource["resource_class"] != record.resource_class
            ):
                raise ValueError("Sample resource class mismatch")

    @staticmethod
    def steps(conn: Connection, run_id: UUID) -> dict[str, StepEventSnapshot]:
        rows = conn.execute(
            "SELECT DISTINCT ON (step_id) step_id,payload FROM live_records "
            "WHERE run_id=%s AND record_type='step_event' AND disposition='applied' "
            "ORDER BY step_id,step_revision DESC",
            (run_id,),
        ).fetchall()
        return {r["step_id"]: StepEventSnapshot.model_validate(r["payload"]) for r in rows}

    @staticmethod
    def check_parents(conn: Connection, run_id: UUID) -> None:
        rows = conn.execute(
            "SELECT DISTINCT ON (step_id) step_id,payload->>'parent_step_id' AS parent "
            "FROM live_records WHERE run_id=%s AND record_type='step_event' "
            "ORDER BY step_id,step_revision",
            (run_id,),
        ).fetchall()
        parents = {r["step_id"]: r["parent"] for r in rows}
        if len(parents) > MAX_STEPS:
            raise ValueError("Run step limit exceeded")
        for step in parents:
            seen = set()
            current = step
            while current is not None:
                if current not in parents:
                    raise ValueError("Parent step must exist in the same run/batch")
                if current in seen:
                    raise ValueError("Step parent cycle")
                seen.add(current)
                current = parents[current]

    @staticmethod
    def apply_prefix(conn: Connection, run_id: UUID, step_id: str) -> None:
        rows = conn.execute(
            "SELECT record_id,payload,disposition FROM live_records "
            "WHERE run_id=%s AND step_id=%s ORDER BY step_revision",
            (run_id, step_id),
        ).fetchall()
        previous = None
        reference = None
        adjacent = None
        for row in rows:
            event = StepEventSnapshot.model_validate(row["payload"])
            try:
                if reference is not None:
                    validate_step_identity(reference, event)
                # Gaps must not hide contradictions already knowable between neighbours.
                if adjacent is not None and event.sequence == adjacent.sequence + 1:
                    validate_transition(adjacent, event)
            except ValueError as error:
                raise ConflictError(f"Step {step_id} evidence conflicts: {error}") from error
            if reference is None or event.started_tick_ns is not None:
                reference = event
            adjacent = event
        for row in rows:
            event = StepEventSnapshot.model_validate(row["payload"])
            expected = 0 if previous is None else previous.sequence + 1
            if event.sequence != expected or row["disposition"] == "expired":
                break
            validate_transition(previous, event)
            conn.execute(
                "UPDATE live_records SET disposition='applied' WHERE run_id=%s AND record_id=%s",
                (run_id, row["record_id"]),
            )
            previous = event

    def ingest(self, run_id: UUID, batch: LiveBatch, scope: Scope) -> dict:
        with self.connect() as conn:
            row = self.lock(conn, run_id, scope)
            self.expire(conn, run_id)
            known_steps = {
                r["step_id"]
                for r in conn.execute(
                    "SELECT DISTINCT step_id FROM live_records WHERE run_id=%s "
                    "AND record_type='step_event'",
                    (run_id,),
                ).fetchall()
            }
            added = 0
            applied_steps = self.steps(conn, run_id)
            ids = []
            inserted_ids = []
            touched_steps = set()
            for record_index, record in enumerate(batch.records):
                try:
                    self.validate_registration(row, record)
                except ValueError as error:
                    raise ValueError(f"records[{record_index}]: {error}") from error
                payload = record.model_dump(mode="json")
                is_step = isinstance(record, StepEvent)
                record_id = record.event_id if is_step else record.sample_id
                existing = conn.execute(
                    "SELECT payload=%s AS identical FROM live_records WHERE run_id=%s AND record_id=%s",
                    (Jsonb(payload), run_id, record_id),
                ).fetchone()
                if existing:
                    if not existing["identical"]:
                        raise ConflictError("Record UUID reused with different evidence")
                    ids.append(record_id)
                    continue
                if is_step and (
                    row["state"] == "completed"
                    or (
                        record.step_id in applied_steps
                        and applied_steps[record.step_id].state in TERMINAL_STATES
                    )
                ):
                    raise ConflictError("Cannot revise completed step/run history")
                if (
                    is_step
                    and row["state"] in TERMINAL_STATES
                    and record.step_id not in known_steps
                ):
                    raise ConflictError("Cannot add a new step to a closed run")
                sample_key = (
                    None
                    if is_step
                    else [
                        record.resource_id,
                        record.service_id,
                        record.clock_id,
                        record.metric,
                        record.tick_ns,
                    ]
                )
                inserted = conn.execute(
                    "INSERT INTO live_records(record_id,run_id,record_type,step_id,step_revision,"
                    "sample_key,payload,disposition) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT DO NOTHING RETURNING record_id",
                    (
                        record_id,
                        run_id,
                        record.record_type,
                        record.step_id if is_step else None,
                        record.sequence if is_step else None,
                        Jsonb(sample_key) if sample_key is not None else None,
                        Jsonb(payload),
                        "pending" if is_step else "applied",
                    ),
                ).fetchone()
                if not inserted:
                    raise ConflictError("Record identity/revision/reading already exists")
                ids.append(record_id)
                inserted_ids.append(record_id)
                added += 1
                if is_step:
                    touched_steps.add(record.step_id)
            self.check_parents(conn, run_id)
            for step_id in touched_steps:
                self.apply_prefix(conn, run_id, step_id)
            counts = conn.execute(
                "SELECT count(*) AS total,count(*) FILTER (WHERE disposition='pending') AS pending "
                "FROM live_records WHERE run_id=%s",
                (run_id,),
            ).fetchone()
            if counts["total"] > MAX_RECORDS or counts["pending"] > MAX_PENDING:
                raise ValueError("Run record/pending-buffer limit exceeded")
            if added:
                conn.execute("UPDATE live_runs SET updated_at=now() WHERE run_id=%s", (run_id,))
                # Same transaction as the inserts: a batch that fails anywhere above or below
                # leaves no count behind, and skipped duplicates were never added.
                count_inserted(conn, run_id, inserted_ids)
            acknowledgements = conn.execute(
                "SELECT record_id,disposition FROM live_records WHERE run_id=%s AND record_id=ANY(%s)",
                (run_id, ids),
            ).fetchall()
            gaps = self.gaps(conn, run_id)
        return {
            "run_id": str(run_id),
            "added": added,
            "acknowledgements": acknowledgements,
            "gaps": gaps,
        }

    @staticmethod
    def gaps(conn: Connection, run_id: UUID) -> list[dict]:
        rows = conn.execute(
            "SELECT step_id,min(step_revision) AS first_pending,"
            "bool_or(disposition='expired') AS expired FROM live_records "
            "WHERE run_id=%s AND disposition IN ('pending','expired') "
            "GROUP BY step_id ORDER BY step_id",
            (run_id,),
        ).fetchall()
        states = LiveStore.steps(conn, run_id)
        return [
            {
                "step_id": r["step_id"],
                "missing_sequence": (
                    states[r["step_id"]].sequence + 1 if r["step_id"] in states else 0
                ),
                "first_pending_sequence": r["first_pending"],
                "expired": r["expired"],
            }
            for r in rows
        ]

    def change(self, run_id: UUID, change: RunChange, scope: Scope) -> dict:
        payload = change.model_dump(mode="json")
        with self.connect() as conn:
            row = self.lock(conn, run_id, scope)
            self.expire(conn, run_id)
            existing = conn.execute(
                "SELECT payload=%s AS identical,revision FROM live_run_changes "
                "WHERE run_id=%s AND change_id=%s",
                (Jsonb(payload), run_id, change.change_id),
            ).fetchone()
            if existing:
                if not existing["identical"]:
                    raise ConflictError("Run change UUID reused with different content")
                return {"run_id": str(run_id), "revision": existing["revision"], "changed": False}
            if row["revision"] != change.expected_revision:
                raise ConflictError("Run revision conflict; refresh the selected run")
            allowed = {"queued": {"running", "failed", "cancelled"}, "running": TERMINAL_STATES}
            if change.state not in allowed.get(row["state"], set()):
                raise ConflictError("Invalid run transition")
            steps = self.steps(conn, run_id)
            gaps = self.gaps(conn, run_id)
            unfinished = sorted(
                {s for s, e in steps.items() if e.state not in TERMINAL_STATES}
                | {g["step_id"] for g in gaps}
            )
            if change.state == "completed" and unfinished:
                raise ConflictError("Cannot complete a run with unfinished steps or event gaps")
            revision = row["revision"] + 1
            inserted = conn.execute(
                "INSERT INTO live_run_changes(change_id,run_id,payload,revision) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT DO NOTHING RETURNING change_id",
                (change.change_id, run_id, Jsonb(payload), revision),
            ).fetchone()
            if inserted is None:
                raise ConflictError("Run change UUID/revision already exists")
            conn.execute(
                "UPDATE live_runs SET state=%s,revision=%s,reason=%s,cleanup_requested=%s,"
                "unfinished_steps=%s,updated_at=now() WHERE run_id=%s",
                (
                    change.state,
                    revision,
                    change.reason,
                    change.state == "cancelled",
                    Jsonb(unfinished if change.state in TERMINAL_STATES else []),
                    run_id,
                ),
            )
        return {"run_id": str(run_id), "revision": revision, "changed": True}

    def get(self, run_id: UUID, after: int = 0, limit: int = 256, *, scope: Scope) -> dict:
        with self.connect() as conn:
            row = self.lock(conn, run_id, scope)
            self.expire(conn, run_id)
            rows = conn.execute(
                "SELECT sequence,record_id,payload,disposition,received_at FROM live_records "
                "WHERE run_id=%s AND sequence>%s ORDER BY sequence LIMIT %s",
                (run_id, after, limit + 1),
            ).fetchall()
            changes = conn.execute(
                "SELECT payload,revision FROM live_run_changes WHERE run_id=%s ORDER BY revision",
                (run_id,),
            ).fetchall()
            states = self.steps(conn, run_id)
            return {
                **row,
                "cleanup_confirmed": None,
                "steps": [
                    {"event": e.model_dump(mode="json"), "timings": step_timings(e)}
                    for _, e in sorted(states.items())
                ],
                "changes": changes,
                "gaps": self.gaps(conn, run_id),
                "records": rows[:limit],
                "next_cursor": rows[limit - 1]["sequence"] if len(rows) > limit else None,
            }

    def list_runs(
        self,
        before: int | None,
        limit: int,
        *,
        scope: Scope,
        run_filter: RunFilter = NO_FILTER,
        include_counts: bool = False,
    ) -> dict:
        """One page of runs in `scope` matching `run_filter`, newest first by `sequence`.

        `before` is the previous page's `next_cursor`; because `sequence` never changes, paging
        with the same filter neither repeats nor skips a run, except one whose state changed
        between pages (it is listed by its state at the time each page is read). With
        `include_counts`, `counts` gives the scope's total and the filter's matches across the
        whole history, read in the same snapshot as the page.
        """
        # The scope is in the SQL, so next_cursor is taken only from rows the caller may see.
        predicate, params = scope.predicate("enterprise_id")
        matching, filter_params = run_filter.predicate()
        with self.connect() as conn:
            if include_counts:
                # One snapshot for the page and its counts, so they never disagree.
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            rows = conn.execute(
                "SELECT run_id,registration,state,revision,cleanup_requested,created_at,updated_at,"
                f"sequence FROM live_runs WHERE {predicate} AND {matching} "
                "AND (%s::bigint IS NULL OR sequence<%s) ORDER BY sequence DESC LIMIT %s",
                (*params, *filter_params, before, before, limit + 1),
            ).fetchall()
            counts = (
                conn.execute(
                    f"SELECT count(*) AS total, count(*) FILTER (WHERE {matching}) AS matched "
                    f"FROM live_runs WHERE {predicate}",
                    (*filter_params, *params),
                ).fetchone()
                if include_counts
                else None
            )
        return {
            "runs": rows[:limit],
            "next_cursor": rows[limit - 1]["sequence"] if len(rows) > limit else None,
            "counts": counts,
        }
