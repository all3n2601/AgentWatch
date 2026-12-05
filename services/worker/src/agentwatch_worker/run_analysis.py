"""Run analyses over stored live step events: unusually slow runs (M11) and step paths (M8).

Pure functions over already-read records, so every rule is testable without a database.

Clock rule: a duration is a difference of ticks of one run on one clock. A run whose steps were
recorded on several clocks is never timed or ordered; runs are only ever compared through such
per-run durations, never by subtracting one run's ticks from another's.
"""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Literal
from uuid import UUID

NANOSECONDS_PER_SECOND = 1_000_000_000

# The declared slow-run rule (M11). A run is unusually slow when its time is above the 95th
# percentile of its group's completed runs and more than twice their median, and the group has
# at least 20 timed completed runs; smaller groups are reported as too small to judge, never as
# having outliers. Completed and failed runs are judged against that baseline. Only completed
# runs set it, so quick failures cannot lower it; cancelled runs are not read (as in the
# paths report).
SLOW_RUN_PERCENTILE = 0.95
SLOW_RUN_MEDIAN_MULTIPLE = 2.0
MIN_GROUP_RUNS = 20
SLOW_RUN_STATES = ("completed", "failed")
BASELINE_STATE = "completed"

TIME_PARTS = ("queue", "model", "tools", "retrieval", "other")
EXECUTION_PART = {"model_call": "model", "tool": "tools", "retrieval": "retrieval"}
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})
OUTCOME_OF_STATE = {"completed": "passed", "failed": "failed"}
MAX_REASON_CHARACTERS = 200
# Stands for a model server or limit setting the runs did not record, in path counts.
NOT_RECORDED = "not recorded"

TOOL_STEP = re.compile(r"^tool-\d+-(.+)$")
TRAILING_NUMBER = re.compile(r"-\d+$")

UntimedReason = Literal[
    "no_single_top_step", "missing_ticks", "several_clocks", "overlapping_steps"
]
UNTIMED_REASONS: tuple[UntimedReason, ...] = (
    "no_single_top_step",
    "missing_ticks",
    "several_clocks",
    "overlapping_steps",
)


@dataclass(frozen=True)
class StepRecord:
    """The latest applied revision of one step event."""

    step_id: str
    step_type: str
    state: str
    parent_step_id: str | None
    clock_id: str
    service_id: str | None
    submitted_tick_ns: int
    started_tick_ns: int | None
    finished_tick_ns: int | None
    reason: str | None = None


@dataclass(frozen=True)
class RunRecord:
    run_id: UUID
    task_id: str
    state: str
    created_at: datetime
    limit_setting: str | None
    steps: tuple[StepRecord, ...]
    # The vLLM server's queue counters over the run's samples: (increase of queue seconds,
    # increase of requests), or None when the run has no usable pair. Server-wide, not per run.
    vllm_queue_counters: tuple[float, float] | None = None


@dataclass(frozen=True)
class RunTiming:
    run_ns: int
    parts_ns: dict[str, int]
    # Direct children of the top-level step: step id -> (step type, queue plus execution ns).
    steps_ns: dict[str, tuple[str, int]]
    # Model calls that started; an estimate of their wait inside the model server scales by it.
    model_calls: int


def seconds(nanoseconds: float) -> float:
    return nanoseconds / NANOSECONDS_PER_SECOND


def percentile(values: Sequence[float], fraction: float) -> float:
    """Linear interpolation between closest ranks, as PostgreSQL `percentile_cont`."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of no values")
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def model_server(steps: Iterable[StepRecord]) -> str | None:
    """The services the run's model calls were sent to, or None when none is recorded."""
    services = sorted({s.service_id for s in steps if s.step_type == "model_call" and s.service_id})
    return "+".join(services) or None


def run_timing(steps: Sequence[StepRecord]) -> RunTiming | UntimedReason:
    """Split one run's time into parts, from its own ticks, or say why it cannot be timed.

    The run's time is its top-level step's execution (finish minus start). Each direct child
    contributes its queue (start minus submission, waiting for a runner slot) and, by step type,
    its execution; `other` is the rest of the run's time ("other" steps, steps that never
    started, and time between steps). The parts therefore add up to the run's time exactly.
    """
    roots = [s for s in steps if s.parent_step_id is None]
    if len(roots) != 1 or roots[0].started_tick_ns is None or roots[0].finished_tick_ns is None:
        return "no_single_top_step"
    root = roots[0]
    if any(s.clock_id != root.clock_id for s in steps):
        return "several_clocks"
    children = [s for s in steps if s.parent_step_id == root.step_id]
    if any(s.state not in TERMINAL_STATES or s.finished_tick_ns is None for s in children):
        return "missing_ticks"
    run_ns = root.finished_tick_ns - root.started_tick_ns
    parts = dict.fromkeys(TIME_PARTS, 0)
    steps_ns: dict[str, tuple[str, int]] = {}
    model_calls = 0
    for step in children:
        finished = step.finished_tick_ns
        assert finished is not None  # checked above; narrows the type
        steps_ns[step.step_id] = (step.step_type, finished - step.submitted_tick_ns)
        if step.started_tick_ns is None:
            continue
        parts["queue"] += step.started_tick_ns - step.submitted_tick_ns
        model_calls += step.step_type == "model_call"
        part = EXECUTION_PART.get(step.step_type)
        if part is not None:
            parts[part] += finished - step.started_tick_ns
    measured = sum(parts.values())
    if measured > run_ns:
        return "overlapping_steps"
    parts["other"] = run_ns - measured
    return RunTiming(run_ns, parts, steps_ns, model_calls)


def model_queue_estimate_ns(run: RunRecord, timing: RunTiming) -> float | None:
    """An estimate of how long the run's model calls waited in vLLM's queue, or None.

    vLLM reports queue time only summed over every request the server finished, so this is the
    server's mean queue time per request while the run's samples were taken, times the run's
    model calls, capped at the run's model time. Runs open at the same time share the same
    mean, so it is an estimate shared by overlapping runs, never a measurement of this run.
    """
    if run.vllm_queue_counters is None or timing.model_calls == 0:
        return None
    queue_seconds, requests = run.vllm_queue_counters
    if requests <= 0 or queue_seconds < 0:
        return None
    estimate = queue_seconds / requests * timing.model_calls * NANOSECONDS_PER_SECOND
    return min(estimate, float(timing.parts_ns["model"]))


GroupKey = tuple[str, str | None, str | None]


def group_view(key: GroupKey, runs: int, baseline_runs: int) -> dict:
    task_id, server, limit = key
    return {
        "task_id": task_id,
        "model_server": server,
        "limit_setting": limit,
        "runs": runs,
        "baseline_runs": baseline_runs,
    }


def slowest_step(timing: RunTiming, typical_step_ns: dict[str, float]) -> dict | None:
    if not timing.steps_ns:
        return None
    step_id, (step_type, step_ns) = max(
        timing.steps_ns.items(),
        key=lambda item: (item[1][1] - typical_step_ns.get(item[0], 0.0), item[0]),
    )
    return {
        "step_id": step_id,
        "step_type": step_type,
        "seconds": seconds(step_ns),
        "typical_seconds": seconds(typical_step_ns.get(step_id, 0.0)),
    }


def slow_run_report(
    runs: Sequence[RunRecord],
    *,
    run_limit: int,
    truncated: bool,
    listed_limit: int,
    small_group_limit: int,
) -> dict:
    """The M11 report: runs unusually slow for their own group and where the extra time went.

    `runs` are the completed and failed runs to judge (`SLOW_RUN_STATES`); a run in any other
    state is a caller error. A group is the runs of one task with the same model server and
    limit setting (either is None when not recorded). Its baseline is its completed runs only:
    their median and percentile decide which of the group's runs are unusually slow, and typical
    is their median of each part, so a slow run's extra seconds split exactly into per-part
    differences (a part quicker than typical is negative).
    """
    unexpected = {run.state for run in runs} - set(SLOW_RUN_STATES)
    if unexpected:
        raise ValueError(f"slow-run report given runs in states {sorted(unexpected)}")
    untimed = dict.fromkeys(UNTIMED_REASONS, 0)
    groups: dict[GroupKey, list[tuple[RunRecord, RunTiming]]] = defaultdict(list)
    for run in runs:
        timing = run_timing(run.steps)
        if isinstance(timing, str):
            untimed[timing] += 1
            continue
        groups[(run.task_id, model_server(run.steps), run.limit_setting)].append((run, timing))

    baselines = {
        key: [(run, timing) for run, timing in members if run.state == BASELINE_STATE]
        for key, members in groups.items()
    }
    small = sorted(
        (
            (key, len(members), len(baselines[key]))
            for key, members in groups.items()
            if len(baselines[key]) < MIN_GROUP_RUNS
        ),
        key=lambda item: (-item[1], item[0][0], str(item[0][1]), str(item[0][2])),
    )
    slow: list[dict] = []
    judged_runs = 0
    judged_groups = 0
    for key, members in groups.items():
        baseline = baselines[key]
        if len(baseline) < MIN_GROUP_RUNS:
            continue
        judged_groups += 1
        judged_runs += len(members)
        times = [timing.run_ns for _, timing in baseline]
        group_median = median(times)
        group_percentile = percentile(times, SLOW_RUN_PERCENTILE)
        outliers = [
            (run, timing)
            for run, timing in members
            if timing.run_ns > group_percentile
            and timing.run_ns > SLOW_RUN_MEDIAN_MULTIPLE * group_median
        ]
        if not outliers:
            continue
        typical_parts = {
            part: median(timing.parts_ns[part] for _, timing in baseline) for part in TIME_PARTS
        }
        step_ids = {step_id for _, timing in outliers for step_id in timing.steps_ns}
        typical_step_ns = {
            step_id: median(
                timing.steps_ns[step_id][1] if step_id in timing.steps_ns else 0
                for _, timing in baseline
            )
            for step_id in step_ids
        }
        estimates = [model_queue_estimate_ns(run, timing) for run, timing in baseline]
        known = [value for value in estimates if value is not None]
        # Like the outlier rule, a typical estimate needs enough runs that report one.
        typical_estimate = median(known) if len(known) >= MIN_GROUP_RUNS else None
        typical_ns = sum(typical_parts.values())
        for run, timing in outliers:
            estimate = model_queue_estimate_ns(run, timing)
            slow.append(
                {
                    "run_id": run.run_id,
                    "state": run.state,
                    "created_at": run.created_at,
                    "group": group_view(key, len(members), len(baseline)),
                    "group_median_seconds": seconds(group_median),
                    "group_percentile_seconds": seconds(group_percentile),
                    "run_seconds": seconds(timing.run_ns),
                    "typical_seconds": seconds(typical_ns),
                    "extra_seconds": seconds(timing.run_ns - typical_ns),
                    "parts": [
                        {
                            "part": part,
                            "seconds": seconds(timing.parts_ns[part]),
                            "typical_seconds": seconds(typical_parts[part]),
                            "extra_seconds": seconds(timing.parts_ns[part] - typical_parts[part]),
                        }
                        for part in TIME_PARTS
                    ],
                    "slowest_step": slowest_step(timing, typical_step_ns),
                    "estimated_model_queue": None
                    if estimate is None or typical_estimate is None
                    else {
                        "seconds": seconds(estimate),
                        "typical_seconds": seconds(typical_estimate),
                        "extra_seconds": seconds(estimate - typical_estimate),
                    },
                }
            )
    slow.sort(key=lambda row: (-row["extra_seconds"], str(row["run_id"])))
    extra_by_part = {part: 0.0 for part in TIME_PARTS}
    for row in slow:
        for part in row["parts"]:
            extra_by_part[part["part"]] += part["extra_seconds"]
    estimated = [row["estimated_model_queue"] for row in slow if row["estimated_model_queue"]]
    return {
        "rule": {
            "percentile": SLOW_RUN_PERCENTILE,
            "median_multiple": SLOW_RUN_MEDIAN_MULTIPLE,
            "min_group_runs": MIN_GROUP_RUNS,
        },
        "analysed_runs": len(runs),
        "run_limit": run_limit,
        "truncated": truncated,
        "untimed_runs": untimed,
        "judged_runs": judged_runs,
        "judged_groups": judged_groups,
        "small_group_runs": sum(count for _, count, _ in small),
        "small_groups": [
            group_view(key, count, baseline_count)
            for key, count, baseline_count in small[:small_group_limit]
        ],
        "slow_run_count": len(slow),
        "extra_seconds": sum(row["extra_seconds"] for row in slow),
        "extra_by_part": [
            {"part": part, "extra_seconds": extra_by_part[part]} for part in TIME_PARTS
        ],
        "estimated_model_queue": {
            "runs": len(estimated),
            "extra_seconds": sum(row["extra_seconds"] for row in estimated),
            "model_extra_seconds": sum(
                part["extra_seconds"]
                for row in slow
                if row["estimated_model_queue"]
                for part in row["parts"]
                if part["part"] == "model"
            ),
        }
        if estimated
        else None,
        "listed_limit": listed_limit,
        "runs": slow[:listed_limit],
    }


# ---------------------------------------------------------------------------- step paths (M8)

PathToken = tuple[str, str, bool]  # (name, step type, failed)


def step_name(step_id: str) -> str:
    """A tool step id `tool-<n>-<name>` names its tool; any other id loses a trailing number."""
    match = TOOL_STEP.match(step_id)
    return match.group(1) if match else TRAILING_NUMBER.sub("", step_id)


def run_path(steps: Sequence[StepRecord]) -> list[StepRecord] | None:
    """The run's tool, retrieval and other steps under its top level, in submission order.

    Model calls are left out: they come between the agent's actions and would only repeat
    them. None when the steps were recorded on several clocks, whose ticks cannot be ordered.
    """
    if len({s.clock_id for s in steps}) > 1:
        return None
    return sorted(
        (s for s in steps if s.parent_step_id is not None and s.step_type != "model_call"),
        key=lambda s: (s.submitted_tick_ns, s.step_id),
    )


def path_token(step: StepRecord) -> PathToken:
    return (step_name(step.step_id), step.step_type, step.state == "failed")


def align_paths(
    passed: Sequence[PathToken], failed: Sequence[PathToken]
) -> list[tuple[int | None, int | None]]:
    """Rows pairing equal steps of two paths (a longest common subsequence); a step only one
    path took gets its own row with None on the other side. Ties keep the passed side first."""
    rows_a, rows_b = len(passed), len(failed)
    common = [[0] * (rows_b + 1) for _ in range(rows_a + 1)]
    for i in range(rows_a - 1, -1, -1):
        for j in range(rows_b - 1, -1, -1):
            common[i][j] = (
                common[i + 1][j + 1] + 1
                if passed[i] == failed[j]
                else max(common[i + 1][j], common[i][j + 1])
            )
    rows: list[tuple[int | None, int | None]] = []
    i = j = 0
    while i < rows_a or j < rows_b:
        if i < rows_a and j < rows_b and passed[i] == failed[j]:
            rows.append((i, j))
            i += 1
            j += 1
        elif j >= rows_b or (i < rows_a and common[i + 1][j] >= common[i][j + 1]):
            rows.append((i, None))
            i += 1
        else:
            rows.append((None, j))
            j += 1
    return rows


@dataclass
class PathGroup:
    outcome: str
    tokens: tuple[PathToken, ...]
    runs: int = 0
    model_servers: Counter | None = None
    limit_settings: Counter | None = None
    reasons: list[Counter] | None = None
    first_created_at: datetime | None = None
    last_created_at: datetime | None = None

    def add(self, run: RunRecord, path: Sequence[StepRecord]) -> None:
        self.runs += 1
        self.model_servers = self.model_servers or Counter()
        self.limit_settings = self.limit_settings or Counter()
        self.reasons = self.reasons or [Counter() for _ in self.tokens]
        self.model_servers[model_server(run.steps) or NOT_RECORDED] += 1
        self.limit_settings[run.limit_setting or NOT_RECORDED] += 1
        for index, step in enumerate(path):
            if step.state == "failed" and step.reason:
                self.reasons[index][step.reason[:MAX_REASON_CHARACTERS]] += 1
        if self.first_created_at is None or run.created_at < self.first_created_at:
            self.first_created_at = run.created_at
        if self.last_created_at is None or run.created_at > self.last_created_at:
            self.last_created_at = run.created_at

    def view(self) -> dict:
        seen: Counter = Counter()
        steps = []
        for index, (name, step_type, failed) in enumerate(self.tokens):
            seen[name] += 1
            reasons = self.reasons[index] if self.reasons else Counter()
            # Most common first; equal counts by text, so the choice is deterministic.
            reason = (
                min(reasons.items(), key=lambda item: (-item[1], item[0]))[0] if reasons else None
            )
            steps.append(
                {
                    "name": name,
                    "step_type": step_type,
                    "occurrence": seen[name],
                    "failed": failed,
                    "reason": reason if failed else None,
                }
            )
        return {
            "outcome": self.outcome,
            "runs": self.runs,
            "steps": steps,
            "model_servers": dict(sorted((self.model_servers or {}).items())),
            "limit_settings": dict(sorted((self.limit_settings or {}).items())),
            "first_created_at": self.first_created_at,
            "last_created_at": self.last_created_at,
        }


def server_outcomes(runs: Sequence[RunRecord]) -> list[dict]:
    """Passed and failed runs per model server ("not recorded" when none is), by server."""
    counts: dict[str, Counter] = defaultdict(Counter)
    for run in runs:
        outcome = OUTCOME_OF_STATE.get(run.state)
        if outcome is not None:
            counts[model_server(run.steps) or NOT_RECORDED][outcome] += 1
    return [
        {"model_server": server, "passed": count["passed"], "failed": count["failed"]}
        for server, count in sorted(counts.items())
    ]


def path_comparison(
    task_id: str,
    runs: Sequence[RunRecord],
    other_limit: int,
    server: str | None = None,
) -> dict | None:
    """The task's most common passed and failed paths, aligned; None without one of each.

    Only completed (passed) and failed runs count, and with `server` only runs whose model
    calls went to that model server ("not recorded" selects runs without one). A run whose
    steps cannot be ordered is counted in `unordered_runs` and left out. Equal counts are broken
    by the path itself so the choice does not depend on read order.
    """
    groups: dict[tuple[str, tuple[PathToken, ...]], PathGroup] = {}
    unordered = 0
    outcomes: Counter = Counter()
    for run in runs:
        outcome = OUTCOME_OF_STATE.get(run.state)
        if outcome is None:
            continue
        if server is not None and (model_server(run.steps) or NOT_RECORDED) != server:
            continue
        path = run_path(run.steps)
        if path is None:
            unordered += 1
            continue
        tokens = tuple(path_token(step) for step in path)
        group = groups.setdefault((outcome, tokens), PathGroup(outcome, tokens))
        group.add(run, path)
        outcomes[outcome] += 1
    ranked = {
        outcome: sorted(
            (g for g in groups.values() if g.outcome == outcome),
            key=lambda g: (-g.runs, g.tokens),
        )
        for outcome in ("passed", "failed")
    }
    if not ranked["passed"] or not ranked["failed"]:
        return None
    passed, failed = ranked["passed"][0], ranked["failed"][0]
    rows = align_paths(passed.tokens, failed.tokens)
    return {
        "task_id": task_id,
        "model_server": server,
        "passed_runs": outcomes["passed"],
        "failed_runs": outcomes["failed"],
        "unordered_runs": unordered,
        "passed_path": passed.view(),
        "failed_path": failed.view(),
        "rows": [{"passed": a, "failed": b} for a, b in rows],
        "difference_rows": [index for index, (a, b) in enumerate(rows) if a is None or b is None],
        "other_passed_paths": [g.view() for g in ranked["passed"][1 : 1 + other_limit]],
        "other_failed_paths": [g.view() for g in ranked["failed"][1 : 1 + other_limit]],
    }
