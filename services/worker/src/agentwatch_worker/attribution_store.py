"""Append-only step attributions of one live run, keyed by the configuration that served them.

A row holds one terminal step's attribution record (`build_attribution`) for one feature version
and one serving key: the rules version plus the served model's state, reason and identity. A new
rules file or model pair therefore appends rows beside the old ones instead of rewriting them.
A stored record is never rewritten. When a later pass would compute a different feature row
for the same step (a late sample inside its window, or a counter reading that bounds the step
arriving after it was scored), only `evidence_changed` is set. A row
written before its run closed is audited once after the close (`evidence_audited`): by the
pass that follows the close or, if that pass failed, by the next read.

The feature version is the served pair's (step-features-v2 for an 18-input pair, step-features-v3
for a 20-input one, ADR 0022, step-features-v5 for a 57-input one, ADR 0025), or step-features-v2
when no pair is served. The rules read no v3 or v5 input, and the rules-only serving key does not
name a feature version: v2 keeps the rows stored before v3 current, so they are not recomputed
and duplicated, and a step whose only fault is invalid model server or step timing evidence
still gets its rules verdict. A pair change that changes the
feature version appends rows under the new version; rows of the old one stay.

Both stored timestamps come from the database clock: `step_terminal_received_at` is when the
step's terminal event was received, `committed_at` when the attribution row was written.
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import partial
from uuid import UUID

from agentwatch_attribution.hashing import canonical_sha256
from agentwatch_attribution.rules import Rules
from agentwatch_features import FEATURE_VERSION_V2, FeatureRowV2
from agentwatch_sdk.live import TERMINAL_STATES
from psycopg import Connection
from psycopg.types.json import Jsonb

from agentwatch_worker.attribution import (
    PredictionDeferredError,
    build_attribution,
    predict_batch,
)
from agentwatch_worker.attribution_model import ModelService
from agentwatch_worker.auth import Scope
from agentwatch_worker.live_features import live_feature_rows
from agentwatch_worker.live_store import LiveStore, MissingRunError
from agentwatch_worker.store import RunStore

logger = logging.getLogger(__name__)
STEP_TERMINAL_STATES = sorted(TERMINAL_STATES)
SCORED_STEP_STATE = "completed"
# First key of the two-integer advisory lock serializing one run's inserts. The two-integer key
# space is separate from the single-bigint one the migration (730501), run-creation (730502) and
# policy (730503) locks use; the number is distinct so a grep finds one lock per number.
ATTRIBUTION_INSERT_LOCK_NAMESPACE = 730504
# Records reach the dashboard as strict JSON; a non-finite number must fail, not be stored.
strict_dumps = partial(json.dumps, allow_nan=False)


@dataclass(frozen=True)
class StepState:
    """A step's latest applied revision: its state and when that revision was received."""

    state: str
    received_at: datetime


@dataclass(frozen=True)
class StoredRow:
    """What a stored attribution row says about the evidence it was computed from."""

    sample_ids: frozenset[str]
    # The step-features-v2 bracketing counter readings (empty in a row stored without them).
    counter_sample_ids: frozenset[str]
    evidence_audited: bool
    # The step-features-v3 model server readings (empty in a v2 row or a row without them).
    model_server_sample_ids: frozenset[str] = frozenset()
    # The step-features-v5 GPU and host PSI readings and the earlier steps its history read
    # (empty in a v2 or v3 row).
    context_sample_ids: frozenset[str] = frozenset()
    history_step_ids: frozenset[str] = frozenset()

    def same_evidence(self, row: FeatureRowV2) -> bool:
        """Whether the row was computed from the same window samples, counter brackets, model
        server readings, context readings and earlier steps."""
        model_server = getattr(row, "model_server_sample_ids", [])
        context = getattr(row, "context_sample_ids", [])
        history = getattr(row, "history_step_ids", [])
        return (
            {str(sample) for sample in row.source_sample_ids} == self.sample_ids
            and {str(sample) for sample in row.counter_sample_ids} == self.counter_sample_ids
            and {str(sample) for sample in model_server} == self.model_server_sample_ids
            and {str(sample) for sample in context} == self.context_sample_ids
            and set(history) == self.history_step_ids
        )


class AttributionStore:
    def __init__(self, store: RunStore, rules: Rules, model: ModelService) -> None:
        self.store = store
        self.live = LiveStore(store)
        self.rules = rules
        self.model = model
        # The served pair's feature version; step-features-v2 when none is served (see above).
        self.feature_version = (
            model.served.feature_version if model.served is not None else FEATURE_VERSION_V2
        )
        identity = model.status.identity
        # Through JSON so tuples (class_order) are lists, as they are when read back.
        self.identity: dict[str, object] | None = (
            None if identity is None else json.loads(strict_dumps(asdict(identity)))
        )
        self.serving_key = canonical_sha256(
            {
                "rules": rules.version,
                "model": {
                    "state": model.status.state,
                    "reason": model.status.reason,
                    "identity": self.identity,
                },
            }
        )

    def model_status(self) -> dict[str, object]:
        """The serving model's status, as every attribution response reports it.

        `serving_key` is the key this store writes: rows carrying another key were served by a
        superseded rules version or model pair. `feature_version` is the definition rows written
        now are computed with.
        """
        identity = self.model.status.identity
        return {
            "state": self.model.status.state,
            "reason": self.model.status.reason,
            "identity": None if self.identity is None else dict(self.identity),
            "not_promoted": None if identity is None else identity.blocks_promotion,
            "serving_key": self.serving_key,
            "feature_version": self.feature_version,
        }

    def attribute_run(self, run_id: UUID) -> int:
        """Store a row for every terminal step lacking one for this serving key; return how many.

        Features are computed only for the steps that need work: those lacking a row and, once
        the run is closed, those whose stored row is not yet audited, so a late sample inside a
        stored step's window is noticed. Every pass on a closed run audits what is left, so a
        failed pass is retried by the next one. While the run is open a pass costs only the
        pending steps. A step is also left pending, while the run is open, until every usable
        counter stream on its clock has a reading at or after its finish, or that stream's own
        source has a reading `CLOSING_READING_WAIT_INTERVALS` declared sampling intervals past
        the finish (`open_bracket_step_ids`). A clock without usable counter streams never
        waits; a run without a declared interval, or a source that stops entirely, waits until
        the run closes. A step stored after the wait keeps whatever brackets closed. Under
        step-features-v3 and -v5 the feature package also holds back a model call whose end
        model server reading, or a step whose context window or earlier history, may still
        change (`FeatureRowsV3`, `FeatureRowsV5`). The feature read takes no lock on the run row
        (`live_feature_rows(lock=False)`), so neither a long pass nor a poll delays ingest.

        All pending rows are scored in one model call, outside any transaction. They are then
        inserted on one connection, each in its own short transaction: the insert's foreign-key
        check holds FOR KEY SHARE on the run row, which blocks `LiveStore.lock` (ingest, state
        changes, snapshots) only until that single insert commits. Concurrent passes on one run
        insert one at a time, so their rows commit in sequence order (see `insert`), and the
        unique key leaves one row per step. A step whose evidence is invalid, or whose record
        cannot be built, stored or scored for a reason that may not repeat, is logged and left
        pending; the steps after it are still attributed. Evidence shared by every step (the
        run's samples) that fails validation fails the whole pass. A failure of the feature read
        or of storage propagates; rows already committed stay.
        """
        interval = self.declared_interval_seconds(run_id)
        with self.session() as conn:
            with self.transaction(conn):
                closed = self.run_is_closed(conn, run_id)
                steps = self.terminal_steps(conn, run_id)
                stored = self.stored_rows(conn, run_id)
            pending = [step_id for step_id in steps if step_id not in stored]
            unaudited = [
                step_id
                for step_id, row in stored.items()
                if closed and step_id in steps and not row.evidence_audited
            ]
            wanted = sorted({*pending, *unaudited})
            if not wanted:
                return 0
            features = live_feature_rows(
                self.store,
                run_id,
                interval,
                step_ids=wanted,
                lock=False,
                isolate_invalid_steps=True,
                feature_version=self.feature_version,
            )
            if features.invalid_step_ids:
                logger.warning(
                    "Attribution skipped %d step(s) with invalid evidence; they stay pending",
                    len(features.invalid_step_ids),
                )
            new_rows, changed, unchanged = [], [], []
            # Until the run closes, a step whose counter brackets may still close stays pending:
            # its counter inputs would be null only because the reading after its finish has not
            # arrived, where the training rows, read from whole journals, had them. The wait is
            # bounded in sampling intervals of the counter's own source when the run declares an
            # interval and that source keeps reporting; otherwise only the run's close ends it.
            waiting = set() if closed else set(features.open_bracket_step_ids)
            for row in features.rows:
                known = stored.get(row.step_id)
                if known is None:
                    if row.step_id not in waiting:
                        new_rows.append(row)
                elif row.step_id in unaudited:
                    (unchanged if known.same_evidence(row) else changed).append(row.step_id)
            if changed or unchanged:
                with self.transaction(conn):
                    self.mark_audited(conn, run_id, changed, unchanged)
            return self.store_new_rows(conn, run_id, new_rows, steps, audited=closed)

    def store_new_rows(
        self,
        conn: Connection,
        run_id: UUID,
        rows: list[FeatureRowV2],
        steps: dict[str, StepState],
        *,
        audited: bool,
    ) -> int:
        """Score and insert the rows; `audited` marks them as computed from a closed run."""
        scored = (
            {}
            if self.model.served is None
            else predict_batch(
                self.model.served,
                [row for row in rows if steps[row.step_id].state == SCORED_STEP_STATE],
            )
        )
        inserted = 0
        for row in rows:
            step = steps[row.step_id]
            try:
                record = build_attribution(
                    row,
                    step.state,
                    self.rules,
                    self.model.status,
                    self.model.served,
                    scored.get(row.step_id),
                )
                with self.transaction(conn):
                    inserted += self.insert(conn, run_id, row, record, step.received_at, audited)
            except (ValueError, PredictionDeferredError) as error:
                logger.warning(
                    "Attribution skipped one step; it stays pending: type=%s", type(error).__name__
                )
        return inserted

    def has_attribution_work(self, run_id: UUID) -> bool:
        """Whether a pass has something to do: a terminal applied step lacking a row for this
        serving key, or a closed run with a stored row of this key not yet audited. No feature
        work happens here."""
        with self.live.connect() as conn:
            self.require_run(conn, run_id)
            row = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM ("
                "SELECT DISTINCT ON (step_id) step_id,payload->>'state' AS state "
                "FROM live_records WHERE run_id=%s AND record_type='step_event' "
                "AND disposition='applied' ORDER BY step_id,step_revision DESC) step "
                "WHERE step.state=ANY(%s) AND NOT EXISTS ("
                "SELECT 1 FROM live_step_attributions a WHERE a.run_id=%s "
                "AND a.step_id=step.step_id AND a.feature_version=%s AND a.serving_key=%s)"
                ") OR (EXISTS (SELECT 1 FROM live_runs WHERE run_id=%s AND state=ANY(%s)) "
                "AND EXISTS (SELECT 1 FROM live_step_attributions a WHERE a.run_id=%s "
                "AND a.feature_version=%s AND a.serving_key=%s AND NOT a.evidence_audited)"
                ") AS work",
                (
                    run_id,
                    STEP_TERMINAL_STATES,
                    run_id,
                    self.feature_version,
                    self.serving_key,
                    run_id,
                    STEP_TERMINAL_STATES,
                    run_id,
                    self.feature_version,
                    self.serving_key,
                ),
            ).fetchone()
        return bool(row["work"])

    def page(self, run_id: UUID, after: int, limit: int, scope: Scope) -> dict:
        """Stored rows of the selected run after the `after` cursor, oldest first.

        A run outside `scope` is reported as missing, exactly like an unknown run.

        Rows of every serving key are returned; each carries its own. `next_cursor` is set only
        when more rows exist.
        """
        if after < 0 or limit < 1:
            raise ValueError("after must be non-negative and limit at least 1")
        self.live.require_in_scope(run_id, scope)
        with self.live.connect() as conn:
            self.require_run(conn, run_id)
            rows = conn.execute(
                "SELECT sequence,serving_key,committed_at,step_terminal_received_at,"
                "evidence_changed,record FROM live_step_attributions "
                "WHERE run_id=%s AND sequence>%s ORDER BY sequence LIMIT %s",
                (run_id, after, limit + 1),
            ).fetchall()
        return {
            "run_id": str(run_id),
            "model": self.model_status(),
            "attributions": rows[:limit],
            "next_cursor": rows[limit - 1]["sequence"] if len(rows) > limit else None,
        }

    def declared_interval_seconds(self, run_id: UUID) -> float | None:
        """The registration's sampling interval, or None when the run was registered without it."""
        with self.live.connect() as conn:
            row = conn.execute(
                "SELECT registration->'sampling_interval_seconds' AS interval "
                "FROM live_runs WHERE run_id=%s",
                (run_id,),
            ).fetchone()
        if row is None:
            raise MissingRunError("Live run not found")
        interval = row["interval"]
        if interval is None:
            return None
        if isinstance(interval, bool) or not isinstance(interval, int | float):
            raise TypeError(f"Stored sampling_interval_seconds is not a number: {interval!r}")
        return float(interval)

    @staticmethod
    def require_run(conn: Connection, run_id: UUID) -> None:
        if conn.execute("SELECT 1 FROM live_runs WHERE run_id=%s", (run_id,)).fetchone() is None:
            raise MissingRunError("Live run not found")

    @contextmanager
    def session(self) -> Iterator[Connection]:
        """One connection for a whole pass; its transactions are explicit (`transaction`)."""
        with self.store.connect() as conn:
            conn.autocommit = True
            yield conn

    @staticmethod
    @contextmanager
    def transaction(conn: Connection) -> Iterator[Connection]:
        """A transaction with the live store's statement and lock timeouts."""
        with conn.transaction():
            LiveStore.bound_waits(conn)
            yield conn

    @staticmethod
    def run_is_closed(conn: Connection, run_id: UUID) -> bool:
        row = conn.execute("SELECT state FROM live_runs WHERE run_id=%s", (run_id,)).fetchone()
        if row is None:
            raise MissingRunError("Live run not found")
        return row["state"] in TERMINAL_STATES

    @staticmethod
    def terminal_steps(conn: Connection, run_id: UUID) -> dict[str, StepState]:
        """Each terminal step's latest applied revision: its state and when it was received."""
        rows = conn.execute(
            "SELECT DISTINCT ON (step_id) step_id,payload->>'state' AS state,received_at "
            "FROM live_records WHERE run_id=%s AND record_type='step_event' "
            "AND disposition='applied' ORDER BY step_id,step_revision DESC",
            (run_id,),
        ).fetchall()
        return {
            row["step_id"]: StepState(row["state"], row["received_at"])
            for row in rows
            if row["state"] in TERMINAL_STATES
        }

    def stored_rows(self, conn: Connection, run_id: UUID) -> dict[str, StoredRow]:
        """The stored rows of this serving key and feature version, by step."""
        rows = conn.execute(
            "SELECT step_id,evidence_audited,"
            "record->'feature_row'->'source_sample_ids' AS samples,"
            "COALESCE(record->'feature_row'->'counter_sample_ids','[]'::jsonb) AS counters,"
            "COALESCE(record->'feature_row'->'model_server_sample_ids','[]'::jsonb) AS servers,"
            "COALESCE(record->'feature_row'->'context_sample_ids','[]'::jsonb) AS context,"
            "COALESCE(record->'feature_row'->'history_step_ids','[]'::jsonb) AS history "
            "FROM live_step_attributions WHERE run_id=%s AND serving_key=%s AND feature_version=%s",
            (run_id, self.serving_key, self.feature_version),
        ).fetchall()
        return {
            row["step_id"]: StoredRow(
                frozenset(row["samples"]),
                frozenset(row["counters"]),
                row["evidence_audited"],
                frozenset(row["servers"]),
                frozenset(row["context"]),
                frozenset(row["history"]),
            )
            for row in rows
        }

    def mark_audited(
        self, conn: Connection, run_id: UUID, changed: list[str], unchanged: list[str]
    ) -> None:
        """Mark the steps audited in one statement; `changed` ones also get `evidence_changed`.

        Both stay true once set, so an audited row is never read again by a pass.
        """
        conn.execute(
            "UPDATE live_step_attributions SET evidence_audited=true,"
            "evidence_changed=evidence_changed OR step_id=ANY(%s) WHERE run_id=%s "
            "AND step_id=ANY(%s) AND feature_version=%s AND serving_key=%s",
            (changed, run_id, [*changed, *unchanged], self.feature_version, self.serving_key),
        )

    def insert(
        self,
        conn: Connection,
        run_id: UUID,
        row: FeatureRowV2,
        record: dict[str, object],
        step_terminal_received_at: datetime,
        audited: bool,
    ) -> int:
        """1 if this pass wrote the row, 0 if a concurrent pass already had.

        Invariant: a run's rows commit in `sequence` order, so a poller that has read sequence n
        never later finds a smaller one. `sequence` is assigned at INSERT but visible only at
        COMMIT, so without it two passes on one run could commit out of order and a poller that
        advanced past the later row would skip the earlier one for good. The transaction first
        takes an advisory lock keyed on the run id, held until it commits, so the next insert
        for the run draws its sequence only after this one is visible. It never locks the
        `live_runs` row: ingest, state changes and polls are not delayed by it. Other runs use
        other keys; a hash collision only serializes two runs' inserts.
        """
        conn.execute(
            "SELECT pg_advisory_xact_lock(%s, hashtext(%s))",
            (ATTRIBUTION_INSERT_LOCK_NAMESPACE, str(run_id)),
        )
        inserted = conn.execute(
            "INSERT INTO live_step_attributions(run_id,step_id,feature_version,serving_key,"
            "record,step_terminal_received_at,evidence_audited) VALUES (%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (run_id,step_id,feature_version,serving_key) DO NOTHING "
            "RETURNING sequence",
            (
                run_id,
                row.step_id,
                row.feature_version,
                self.serving_key,
                Jsonb(record, dumps=strict_dumps),
                step_terminal_received_at,
                audited,
            ),
        ).fetchone()
        return 0 if inserted is None else 1
