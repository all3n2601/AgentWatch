"""Read-only run analyses over the caller's live runs (M11 slow runs, M8 step paths).

Every duration is measured from one run's own step ticks (one clock); runs are never timed
against each other. A slow-run report describes runs that were unusually slow for their own
group; a path comparison describes what passed and failed runs did. Neither establishes a
cause. See docs/live-ingestion.md ("Run analyses").
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from agentwatch_sdk.live import ResponseModel, State

# Where a slow run's time went, in the order the parts are reported. `queue`: waiting for a
# runner slot (each step's start minus its submission). `model`, `tools`, `retrieval`: the
# execution time of model-call, tool and retrieval steps. `other`: the rest of the run's time,
# including "other" steps and time between steps.
TimePart = Literal["queue", "model", "tools", "retrieval", "other"]
# Why an ended run could not be timed, so it is left out instead of being counted as zero:
# no_single_top_step: not exactly one top-level step with a start and a finish tick.
# missing_ticks: a step under the top-level step is unfinished or lacks a finish tick.
# several_clocks: its steps were recorded on more than one clock, whose ticks cannot be
# subtracted. overlapping_steps: its steps overlap, so their times do not add up to the run's.
UntimedReason = Literal[
    "no_single_top_step", "missing_ticks", "several_clocks", "overlapping_steps"
]
PathOutcome = Literal["passed", "failed"]


class SlowRunRule(ResponseModel):
    """The declared rule: a completed or failed run is unusually slow when its time is above
    the `percentile` of its group's completed runs (linear interpolation, as PostgreSQL
    `percentile_cont`) and more than `median_multiple` times their median, in a group with at
    least `min_group_runs` completed runs. Only completed runs set the baseline, so quick
    failures cannot lower it; cancelled runs are not read."""

    percentile: float
    median_multiple: float
    min_group_runs: int


class TimePartSeconds(ResponseModel):
    """One part of a run's time: the run's seconds, the group's median seconds for that part,
    and the difference (negative when the part was quicker than typical)."""

    part: TimePart
    seconds: float
    typical_seconds: float
    extra_seconds: float


class SlowestStep(ResponseModel):
    """The step whose time (queue plus execution) was furthest above the group's median for
    the same step id; a group run without that step counts as 0 s for it."""

    step_id: str
    step_type: Literal["model_call", "tool", "retrieval", "other"]
    seconds: float
    typical_seconds: float


class RunGroup(ResponseModel):
    """Runs compared with each other: the same task, model server and limit setting. A null
    `model_server` or `limit_setting` was not recorded for these runs, so they are grouped
    without it. `runs` counts the group's timed completed and failed runs; `baseline_runs`
    counts its timed completed runs, whose times set the median and percentile."""

    task_id: str
    model_server: str | None
    limit_setting: str | None
    runs: int
    baseline_runs: int


class ModelQueueEstimate(ResponseModel):
    """An estimate, shared by overlapping runs, of how long the run's model calls waited in
    vLLM's queue: the server's mean queue time per finished request while the run's samples
    were taken, times the run's model calls, capped at its model time. vLLM reports queue time
    only for the whole server, so runs open at the same time share the same mean. It is part of
    the measured `model` time, not added to it. `typical_seconds` is the group's median."""

    seconds: float
    typical_seconds: float
    extra_seconds: float


class SlowRun(ResponseModel):
    """One unusually slow run. `group_median_seconds`, `group_percentile_seconds` and every
    `typical_seconds` come from the group's completed runs."""

    run_id: UUID
    state: State
    created_at: datetime
    group: RunGroup
    group_median_seconds: float
    group_percentile_seconds: float
    run_seconds: float
    # The sum of the group's per-part medians; run_seconds = typical_seconds + extra_seconds.
    typical_seconds: float
    extra_seconds: float
    parts: list[TimePartSeconds]
    slowest_step: SlowestStep | None
    # Null when the run has no usable vLLM queue counters (Ollama reports none) or fewer than
    # `rule.min_group_runs` runs of its group do.
    estimated_model_queue: ModelQueueEstimate | None


class PartTotal(ResponseModel):
    part: TimePart
    extra_seconds: float


class ModelQueueEstimateTotal(ResponseModel):
    """Over the slow runs that have an estimate: how many, the sum of their estimated extra
    queue seconds, and the sum of their measured extra model seconds it is part of."""

    runs: int
    extra_seconds: float
    model_extra_seconds: float


class SlowRunReport(ResponseModel):
    """Unusually slow completed and failed runs in the caller's scope and where their extra
    seconds went.

    `analysed_runs` completed and failed runs were read, newest first, at most `run_limit`
    (cancelled runs are not read); `truncated` says older ones exist and were not read. Of
    those, `untimed_runs` (by reason) could not be timed and `small_group_runs` are in groups
    with fewer than the minimum of completed runs, so neither is judged.
    `extra_by_part` sums every slow run's extra seconds per part; `runs` lists the slowest
    `listed_limit` by extra seconds.
    """

    rule: SlowRunRule
    analysed_runs: int
    run_limit: int
    truncated: bool
    untimed_runs: dict[UntimedReason, int]
    judged_runs: int
    judged_groups: int
    small_group_runs: int
    small_groups: list[RunGroup]
    slow_run_count: int
    extra_seconds: float
    extra_by_part: list[PartTotal]
    # Null when no slow run has an estimate.
    estimated_model_queue: ModelQueueEstimateTotal | None
    listed_limit: int
    runs: list[SlowRun]
    # The database time this report's data was read. The worker reuses a report until the
    # scope's runs change, so a repeat request can return an earlier time; None from workers
    # that predate reuse.
    computed_at: datetime | None = None


class TaskOutcomes(ResponseModel):
    """A task's ended runs in the scope: passed (completed) and failed."""

    task_id: str
    passed: int
    failed: int


class PathStep(ResponseModel):
    """One step of a path. `name` is the tool name from a `tool-<n>-<name>` step id, otherwise
    the step id without a trailing step number; `occurrence` counts earlier steps of the same
    name in the path (1 for the first). `failed` marks a step that ended failed (the runner
    refused it or the tool failed); `reason` is the most common recorded failure reason among
    the path's runs at that step, cut to 200 characters, and null for steps that did not fail.
    Tool arguments, such as which file a read opened, are not recorded."""

    name: str
    step_type: Literal["tool", "retrieval", "other"]
    occurrence: int
    failed: bool
    reason: str | None


class ObservedPath(ResponseModel):
    """Runs of one outcome that took exactly the same steps in the same order, with the model
    servers and limit settings they ran with and when they were registered."""

    outcome: PathOutcome
    runs: int
    steps: list[PathStep]
    model_servers: dict[str, int]
    limit_settings: dict[str, int]
    first_created_at: datetime
    last_created_at: datetime


class AlignedRow(ResponseModel):
    """One row of the side-by-side comparison: indexes into the passed and failed path's steps,
    or null where that side skipped the step."""

    passed: int | None
    failed: int | None


class PathComparison(ResponseModel):
    """The most common passed path beside the most common failed path, aligned so the same step
    sits on the same row. `difference_rows` are the rows only one side took, empty when both
    took the same steps. `other_*_paths` are the next most common variants, not drawn.
    `model_server` echoes the requested model server filter, null for every server."""

    task_id: str
    model_server: str | None
    passed_runs: int
    failed_runs: int
    unordered_runs: int
    passed_path: ObservedPath
    failed_path: ObservedPath
    rows: list[AlignedRow]
    difference_rows: list[int]
    other_passed_paths: list[ObservedPath]
    other_failed_paths: list[ObservedPath]


class ServerOutcomes(ResponseModel):
    """The requested task's passed and failed runs on one model server ("not recorded" for runs
    whose model calls name none)."""

    model_server: str
    passed: int
    failed: int


class PathReport(ResponseModel):
    """Tasks in the scope with ended runs (those with both a passed and a failed run first) and,
    for the requested task, its runs per model server and its comparison. `comparison` is null
    when no task was requested or the selection lacks a passed or a failed run."""

    tasks: list[TaskOutcomes]
    tasks_truncated: bool
    task_id: str | None
    model_server: str | None
    server_outcomes: list[ServerOutcomes]
    comparable: bool
    run_limit: int
    truncated: bool
    comparison: PathComparison | None
    # As in `SlowRunReport`: when this report's data was read; None from older workers.
    computed_at: datetime | None = None
