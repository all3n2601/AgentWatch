"""Read the records the run analyses need, inside the caller's scope, in bounded statements.

Both reads of one analysis run in one read-only REPEATABLE READ transaction, so the runs and
their steps come from the same snapshot. Every value is a bound parameter; the only text
joined into a statement is the scope's fixed predicate and fragments written here.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace

from psycopg import Connection

from agentwatch_worker.auth import Scope
from agentwatch_worker.live_store import LiveStore
from agentwatch_worker.run_analysis import (
    MAX_REASON_CHARACTERS,
    RunRecord,
    StepRecord,
    path_comparison,
    server_outcomes,
    slow_run_report,
)
from agentwatch_worker.store import RunStore

# Newest ended runs one analysis reads. The review copy's largest scope is 5,924 runs; this
# keeps a whole scope of that size and bounds a larger one (the report says it was cut).
MAX_ANALYSED_RUNS = 10_000
# Step rows one analysis reads (latest revision per step). Runs hold 1,000 steps at most, so
# without this a full run limit could read ten million rows; the review copy has 61,920.
MAX_ANALYSED_STEPS = 400_000
MAX_LISTED_SLOW_RUNS = 50
MAX_LISTED_SMALL_GROUPS = 20
MAX_LISTED_TASKS = 100
MAX_OTHER_PATHS = 10
ENDED_STATES = ["completed", "failed", "cancelled"]
OUTCOME_STATES = ["completed", "failed"]

RUNS_SQL = (
    "SELECT run.sequence,run.run_id,run.registration->>'task_id' AS task_id,run.state,"
    "run.created_at,COALESCE((SELECT jsonb_agg(jsonb_build_object('version',link.version,"
    "'action',version.action,'limits',version.limits) ORDER BY link.target,link.version) "
    "FROM live_run_policy_links link LEFT JOIN concurrency_policy_versions version "
    "ON version.target=link.target AND version.version=link.version "
    "WHERE link.run_id=run.run_id),'[]'::jsonb) AS policies "
    "FROM live_runs run WHERE {scope} AND run.state=ANY(%s){task} "
    "ORDER BY run.sequence DESC LIMIT %s"
)
# Ordered newest run first, so a cut at the row limit drops the oldest runs; the run cut
# mid-way is dropped whole by `read_runs`.
STEPS_SQL = (
    "SELECT DISTINCT ON (run.sequence,record.step_id) record.run_id,record.step_id,"
    "record.payload->>'step_type' AS step_type,record.payload->>'state' AS state,"
    "record.payload->>'parent_step_id' AS parent_step_id,record.payload->>'clock_id' AS clock_id,"
    "record.payload->>'service_id' AS service_id,"
    "(record.payload->>'submitted_tick_ns')::bigint AS submitted_tick_ns,"
    "(record.payload->>'started_tick_ns')::bigint AS started_tick_ns,"
    "(record.payload->>'finished_tick_ns')::bigint AS finished_tick_ns,"
    "left(record.payload->>'reason',%s) AS reason "
    "FROM live_records record JOIN live_runs run ON run.run_id=record.run_id "
    "WHERE record.run_id=ANY(%s) AND record.record_type='step_event' "
    "AND record.disposition='applied' "
    "ORDER BY run.sequence DESC,record.step_id,record.step_revision DESC LIMIT %s"
)
VLLM_QUEUE_METRICS = [
    "inference.vllm.request_queue.seconds_total.v1",
    "inference.vllm.request_queue.requests_total.v1",
]
# First and last measured reading of each vLLM queue counter per run, resource and clock, by
# tick on that clock; a run with readings on several resources or clocks gets no estimate.
VLLM_COUNTERS_SQL = (
    "SELECT run_id,payload->>'resource_id' AS resource_id,payload->>'clock_id' AS clock_id,"
    "payload->>'metric' AS metric,"
    "(array_agg((payload->>'value')::float8 ORDER BY (payload->>'tick_ns')::bigint))[1] AS first,"
    "(array_agg((payload->>'value')::float8 ORDER BY (payload->>'tick_ns')::bigint DESC))[1] "
    "AS last FROM live_records WHERE run_id=ANY(%s) AND record_type='resource_sample' "
    "AND payload->>'metric'=ANY(%s) AND payload->>'availability'='measured' "
    "GROUP BY 1,2,3,4"
)
TASKS_SQL = (
    "SELECT registration->>'task_id' AS task_id,"
    "count(*) FILTER (WHERE state='completed') AS passed,"
    "count(*) FILTER (WHERE state='failed') AS failed "
    "FROM live_runs WHERE {scope} AND state=ANY(%s) GROUP BY 1 "
    "ORDER BY (count(*) FILTER (WHERE state='completed')>0 "
    "AND count(*) FILTER (WHERE state='failed')>0) DESC,"
    "count(*) FILTER (WHERE state='failed') DESC,1 LIMIT %s"
)


def limit_setting(policies: Sequence[dict]) -> str | None:
    """Plain words for the concurrency limits linked while the run was open; None when no
    policy was linked (runs registered before policy tracking, or not coding-agent runs)."""
    if not policies:
        return None
    if len(policies) > 1:
        return "Limit changed while the run was open"
    policy = policies[0]
    if policy["version"] == 0:
        return "No limit set"
    if policy["action"] is None:
        return f"Policy version {policy['version']}"
    if policy["action"] == "disable":
        return "Limits turned off"
    limits = policy["limits"] or {}
    if not limits:
        return "No limit set"
    words = [
        f"{name.replace('_', ' ')} limited to {value}" for name, value in sorted(limits.items())
    ]
    text = ", ".join(words)
    return text[0].upper() + text[1:]


class RunAnalysisStore:
    def __init__(self, store: RunStore):
        self.live = LiveStore(store)

    def read_runs(
        self, conn: Connection, scope: Scope, states: list[str], task_id: str | None = None
    ) -> tuple[list[RunRecord], bool]:
        """The newest runs in `scope` with those states and their steps; True when cut short."""
        predicate, params = scope.predicate("run.enterprise_id")
        task_clause, task_params = (
            ("", ())
            if task_id is None
            else (
                " AND run.registration->>'task_id'=%s",
                (task_id,),
            )
        )
        rows = conn.execute(
            RUNS_SQL.format(scope=predicate, task=task_clause),
            (*params, states, *task_params, MAX_ANALYSED_RUNS + 1),
        ).fetchall()
        truncated = len(rows) > MAX_ANALYSED_RUNS
        rows = rows[:MAX_ANALYSED_RUNS]
        steps = conn.execute(
            STEPS_SQL,
            (MAX_REASON_CHARACTERS, [row["run_id"] for row in rows], MAX_ANALYSED_STEPS + 1),
        ).fetchall()
        if len(steps) > MAX_ANALYSED_STEPS:
            truncated = True
            # The run the cut fell in may be missing steps: drop it and every older run.
            sequence_of = {row["run_id"]: row["sequence"] for row in rows}
            cut = sequence_of[steps[MAX_ANALYSED_STEPS]["run_id"]]
            rows = [row for row in rows if row["sequence"] > cut]
            steps = [step for step in steps if sequence_of[step["run_id"]] > cut]
        by_run: dict = defaultdict(list)
        for step in steps:
            by_run[step["run_id"]].append(
                StepRecord(
                    step_id=step["step_id"],
                    step_type=step["step_type"],
                    state=step["state"],
                    parent_step_id=step["parent_step_id"],
                    clock_id=step["clock_id"],
                    service_id=step["service_id"],
                    submitted_tick_ns=step["submitted_tick_ns"],
                    started_tick_ns=step["started_tick_ns"],
                    finished_tick_ns=step["finished_tick_ns"],
                    reason=step["reason"],
                )
            )
        runs = [
            RunRecord(
                run_id=row["run_id"],
                task_id=row["task_id"],
                state=row["state"],
                created_at=row["created_at"],
                limit_setting=limit_setting(row["policies"]),
                steps=tuple(by_run.get(row["run_id"], ())),
            )
            for row in rows
        ]
        return runs, truncated

    @staticmethod
    def vllm_queue_counters(conn: Connection, run_ids: list) -> dict[object, tuple[float, float]]:
        """Per run, the increase of vLLM's queue seconds and requests over its readings."""
        readings: dict = defaultdict(dict)
        sources: dict = defaultdict(set)
        for row in conn.execute(VLLM_COUNTERS_SQL, (run_ids, VLLM_QUEUE_METRICS)).fetchall():
            sources[row["run_id"]].add((row["resource_id"], row["clock_id"]))
            readings[row["run_id"]][row["metric"]] = row["last"] - row["first"]
        seconds_metric, requests_metric = VLLM_QUEUE_METRICS
        return {
            run_id: (values[seconds_metric], values[requests_metric])
            for run_id, values in readings.items()
            if len(sources[run_id]) == 1 and len(values) == 2
        }

    def snapshot(self, conn: Connection) -> None:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")

    def slow_runs(self, scope: Scope) -> dict:
        with self.live.connect() as conn:
            self.snapshot(conn)
            runs, truncated = self.read_runs(conn, scope, ENDED_STATES)
            counters = self.vllm_queue_counters(conn, [run.run_id for run in runs])
        runs = [replace(run, vllm_queue_counters=counters.get(run.run_id)) for run in runs]
        return slow_run_report(
            runs,
            run_limit=MAX_ANALYSED_RUNS,
            truncated=truncated,
            listed_limit=MAX_LISTED_SLOW_RUNS,
            small_group_limit=MAX_LISTED_SMALL_GROUPS,
        )

    def paths(self, scope: Scope, task_id: str | None, server: str | None = None) -> dict:
        predicate, params = scope.predicate("enterprise_id")
        with self.live.connect() as conn:
            self.snapshot(conn)
            tasks = conn.execute(
                TASKS_SQL.format(scope=predicate), (*params, OUTCOME_STATES, MAX_LISTED_TASKS + 1)
            ).fetchall()
            runs, truncated = (
                self.read_runs(conn, scope, OUTCOME_STATES, task_id)
                if task_id is not None
                else ([], False)
            )
        comparison = (
            path_comparison(task_id, runs, MAX_OTHER_PATHS, server) if task_id is not None else None
        )
        return {
            "tasks": tasks[:MAX_LISTED_TASKS],
            "tasks_truncated": len(tasks) > MAX_LISTED_TASKS,
            "task_id": task_id,
            "model_server": server,
            "server_outcomes": server_outcomes(runs),
            "comparable": comparison is not None,
            "run_limit": MAX_ANALYSED_RUNS,
            "truncated": truncated,
            "comparison": comparison,
        }
