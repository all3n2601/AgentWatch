"""Step dataset columns: one row per measured agent step.

Only FEATURE columns may be model inputs. The other roles keep rows traceable and
labels reproducible without leaking experiment design into predictions.

steps-v1.1 and steps-v1.2 add columns to steps-v1 without changing any existing column, so
v1 readers remain valid for the columns they know.

steps-v1.3 holds CPU/coding run rows and agent replay rows in one release. It keeps every
steps-v1.2 column name, type and role, appends the replay identity and lineage columns, makes
the readings replay evidence lacks nullable, and widens kind, label_resource, label_basis and
telemetry_status. feature_version names the feature definition each row follows: run rows use
the steps-v1.2 window and replay rows use step-features-v1, so the shared FEATURE columns are
labeled by definition rather than presented as one.

steps-v1.4 keeps every steps-v1.3 column name, type and role and appends four FEATURE columns
of step-features-v2 (ADR 0020): CPU counter rates over the samples bracketing each replay step.
Replay rows now follow step-features-v2, whose other features are step-features-v1's, unchanged;
run rows leave the four columns null.

steps-v1.5 keeps every steps-v1.4 column name, type and role and appends two FEATURE columns of
step-features-v3 (ADR 0022): the model server container's cgroup CPU stall over each model
call's edge readings. Replay rows now follow step-features-v3, whose other features are
step-features-v2's, unchanged; rows of replays recorded before agent-runner-v6 (or without a
cgroup reader), steps that are not model calls, and run rows leave the two columns null.

steps-v1.7 keeps every steps-v1.5 column name, type and role and appends 37 FEATURE columns of
step-features-v5 (ADR 0025): each step's own model-call, test-run and retrieval timings and its
run's GPU, host PSI and earlier-step context. Replay rows now follow step-features-v5, whose other
features are step-features-v3's, unchanged; the step timings of journals recorded before
agent-runner-v8 are backfilled from their runs' `agent-evidence.json` (agentwatch_data.timing_backfill).
Run rows leave the 37 columns null. steps-v1.6 is the schema of the unmerged step-features-v4
change (ADR 0023) and is not part of this lineage.

The current schema, which the build writes by default, is steps-v1.5 (CURRENT_SCHEMA, the one
eval-contract-v7 pins). steps-v1.7 is opt-in (DATASET_SCHEMAS, `build --schema-version`) until
an evaluation contract pinning it is accepted (ADR 0025).

REPLAY_LABEL_COLUMNS describes the rows of replay-experiment labels (replay_labels.py), before
features are joined and they become release rows.
"""

import math
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from agentwatch_attribution.classes import RESOURCE_CLASSES
from agentwatch_features import FEATURE_VERSION_V3, FEATURE_VERSION_V5, LEGACY_FEATURE_VERSION
from agentwatch_features.live_v3 import STALL_FRACTION_TOLERANCE

SOURCES = ("measured", "simulated", "rcaeval")
KINDS = ("cpu", "coding", "agent_replay")
CONDITIONS = ("baseline", "clean", "contended")
# unaligned comes from step-features-v1 (kept by v2): replay samples with no clock mapping.
TELEMETRY_STATUSES = ("present", "empty", "missing", "no_overlap", "unaligned")
LABEL_BASES = (
    "baseline_reference",
    "clean_within_noise",
    "clean_exceeded_noise",
    "contention_exceeded_threshold",
    "contention_below_threshold",
)
# Replay-experiment labels (labels-v2). `mixed` is a label value only: it is not a
# resource class, so rule predictions and the model package keep RESOURCE_CLASSES.
MIXED = "mixed"
LABEL_RESOURCE_VALUES = (*RESOURCE_CLASSES, MIXED)
REPLAY_CONDITIONS = ("clean", "cpu", "inference", "retrieval", "mixed")
REPLAY_ROLES = ("baseline", "contended", "clean_control")
REPLAY_LABEL_BASES = (
    "baseline_reference",
    "clean_within_noise",
    "clean_exceeded_noise",
    "contention_below_threshold",
    "contention_exceeded_threshold",
    "mixed_below_threshold",
    "mixed_confirmed",
    "mixed_partial",
    "mixed_joint_only",
)
# A release mixes both rule sets, so label_basis allows either one's bases.
RELEASE_LABEL_BASES = tuple(dict.fromkeys(LABEL_BASES + REPLAY_LABEL_BASES))
# Run rows follow the steps-v1.2 window; steps-v1.5 replay rows follow step-features-v3
# (steps-v1.4 replay rows followed step-features-v2 and steps-v1.3's step-features-v1;
# steps-v1.5 holds neither), and steps-v1.7 replay rows follow step-features-v5.
FEATURE_VERSIONS = (LEGACY_FEATURE_VERSION, FEATURE_VERSION_V3)
FEATURE_VERSIONS_V1_7 = (LEGACY_FEATURE_VERSION, FEATURE_VERSION_V5)
INT64_MIN, INT64_MAX = -(2**63), 2**63 - 1
FLOAT64_EXACT_INTEGER = 2**53


class Role(StrEnum):
    ID = "id"  # joins, grouping, and split keys
    FEATURE = "feature"  # observable at prediction time; the only model inputs
    LABEL = "label"  # training targets
    RULE = "rule"  # rule baseline output, kept for comparison
    LINEAGE = "lineage"  # provenance and label evidence


class SchemaError(ValueError):
    """A row that does not satisfy the dataset schema."""


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str  # Arrow type name, applied when the Parquet file is written
    role: Role
    description: str
    nullable: bool = False
    allowed: tuple[str, ...] | None = None
    minimum: float | None = None
    maximum: float | None = None
    # A string column normally rejects "" (an unrecorded value must be null, not blank). Only a
    # column whose empty string is itself a meaningful value sets this.
    allow_empty: bool = False


def seconds(name: str, role: Role, description: str) -> Column:
    return Column(name, "float64", role, description, minimum=0)


def fraction(name: str, role: Role, description: str, nullable: bool = False) -> Column:
    return Column(name, "float64", role, description, nullable, minimum=0, maximum=1)


COLUMNS = (
    # Identity
    Column("run_id", "string", Role.ID, "Experiment run UUID"),
    Column("step_id", "string", Role.ID, "Step name within the run; reveals the condition"),
    Column("task_id", "string", Role.ID, "Task identity; splits are grouped by this key"),
    Column(
        "kind", "string", Role.ID, "Experiment kind recorded by the ingestion API", allowed=KINDS
    ),
    Column("source", "string", Role.ID, f"Data origin: {', '.join(SOURCES)}", allowed=SOURCES),
    Column("recorded_at", "timestamp[us, tz=UTC]", Role.ID, "When the run was saved", True),
    # Timing features, from worker enqueue/start/finish timestamps
    seconds("queue_seconds", Role.FEATURE, "Measured wait before a worker started"),
    seconds("execution_seconds", Role.FEATURE, "Worker start to finish wall time"),
    seconds("duration_seconds", Role.FEATURE, "Submission to finish wall time"),
    Column(
        "cpu_seconds",
        "float64",
        Role.FEATURE,
        "Process and child CPU time; null when the step recorded none",
        True,
        minimum=0,
    ),
    fraction("queue_fraction", Role.FEATURE, "queue_seconds / duration_seconds"),
    # Workload features
    Column(
        "workload_iterations",
        "int64",
        Role.FEATURE,
        "Fixed work size of the step; null where none is recorded (replay rows)",
        True,
        minimum=1,
    ),
    Column(
        "tests_per_step", "int64", Role.FEATURE, "Tests executed by the tool step", True, minimum=0
    ),
    Column(
        "worker_capacity",
        "int64",
        Role.FEATURE,
        "Sandbox workers available; null where none is recorded (replay rows)",
        True,
        minimum=1,
    ),
    # Resource-window features; missing readings stay null, never zero
    Column(
        "cpu_pressure_max_avg10",
        "float64",
        Role.FEATURE,
        "Max host CPU PSI some avg10 (%) during the step",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "cpu_pressure_available", "bool", Role.FEATURE, "Whether PSI was readable in the window"
    ),
    Column(
        "cgroup_throttled_usec_delta",
        "int64",
        Role.FEATURE,
        "cgroup v2 throttled time gained during the step",
        True,
        minimum=0,
    ),
    Column("cgroup_available", "bool", Role.FEATURE, "Whether a throttling delta was measured"),
    Column(
        "telemetry_sample_count",
        "int64",
        Role.FEATURE,
        "Resource samples inside the window",
        minimum=0,
    ),
    fraction(
        "telemetry_coverage",
        Role.FEATURE,
        "Samples received / samples expected at the run's measured sampling interval",
        nullable=True,
    ),
    # Targets
    Column(
        "label_resource",
        "string",
        Role.LABEL,
        f"Resource that caused excess waiting: {', '.join(LABEL_RESOURCE_VALUES)}",
        allowed=LABEL_RESOURCE_VALUES,
    ),
    fraction(
        "label_excess_fraction",
        Role.LABEL,
        "max(0, min(1, (T - B) / T)) against the clean baseline mean B",
    ),
    # Rule baseline output
    Column(
        "rule_prediction",
        "string",
        Role.RULE,
        "Resource named by the threshold rule; null where the evidence has no rule output",
        True,
        allowed=RESOURCE_CLASSES,
    ),
    Column("rule_version", "string", Role.RULE, "Version of the rule that produced it", True),
    # Provenance and label evidence
    Column(
        "condition",
        "string",
        Role.LINEAGE,
        "Experiment condition: baseline, clean, contended",
        allowed=CONDITIONS,
    ),
    Column("workload", "string", Role.LINEAGE, "Human-readable workload description"),
    Column(
        "injection_method",
        "string",
        Role.LINEAGE,
        "How contention was applied to the step, or none",
    ),
    Column("agent_model", "string", Role.LINEAGE, "Model that invoked the tool, if any", True),
    Column("run_passed", "bool", Role.LINEAGE, "Whether every experiment check passed"),
    Column(
        "failed_checks", "string", Role.LINEAGE, "Comma-separated failed experiment checks", True
    ),
    Column(
        "telemetry_status",
        "string",
        Role.LINEAGE,
        f"Run telemetry: {', '.join(TELEMETRY_STATUSES)}",
        allowed=TELEMETRY_STATUSES,
    ),
    Column(
        "sampling_interval_seconds",
        "float64",
        Role.LINEAGE,
        "Sampler interval declared by the run; telemetry_coverage is judged against it",
        True,
        minimum=0,
    ),
    Column(
        "measured_sampling_interval_seconds",
        "float64",
        Role.LINEAGE,
        "Median gap between the run's samples, for comparison with the declared interval",
        True,
        minimum=0,
    ),
    seconds("baseline_mean_seconds", Role.LINEAGE, "Clean baseline mean duration B"),
    seconds("noise_threshold_seconds", Role.LINEAGE, "Frozen slowdown threshold"),
    Column(
        "label_basis",
        "string",
        Role.LINEAGE,
        "Why the step received its label",
        allowed=RELEASE_LABEL_BASES,
    ),
    Column(
        "label_version",
        "string",
        Role.LINEAGE,
        "Labeling rules version and fingerprint: labels-v1.1 for runs, labels-v2 for replays",
    ),
    Column("schema_version", "string", Role.LINEAGE, "Dataset schema version of the row"),
    Column("dataset_version", "string", Role.LINEAGE, "Dataset release this row belongs to"),
    Column("source_sha256", "string", Role.LINEAGE, "SHA-256 of the run's results and samples"),
    # steps-v1.3: replay identity and lineage; null on CPU/coding run rows unless noted
    Column(
        "feature_version",
        "string",
        Role.LINEAGE,
        "Feature definition the row's FEATURE values follow",
        allowed=FEATURE_VERSIONS,
    ),
    Column(
        "task_group",
        "string",
        Role.ID,
        "Task family; splits keep related tasks together (task_id on run rows)",
    ),
    Column("experiment", "string", Role.ID, "Replay experiment name", True),
    Column("plan_sha256", "string", Role.ID, "SHA-256 of the experiment plan the replay ran", True),
    Column(
        "replay_index",
        "int64",
        Role.ID,
        "Position of the replay in its experiment",
        True,
        minimum=0,
    ),
    Column("step_type", "string", Role.ID, "Kind of step recorded by the agent run", True),
    Column(
        "replay_role",
        "string",
        Role.LINEAGE,
        f"Replay role: {', '.join(REPLAY_ROLES)}",
        True,
        allowed=REPLAY_ROLES,
    ),
    Column(
        "replay_condition",
        "string",
        Role.LINEAGE,
        f"Injected replay condition: {', '.join(REPLAY_CONDITIONS)}",
        True,
        allowed=REPLAY_CONDITIONS,
    ),
    Column(
        "label_resources",
        "string",
        Role.LABEL,
        "Sorted comma-separated confirmed contended resources; the empty string means none",
        allow_empty=True,
    ),
    Column(
        "control_exceeded_noise",
        "bool",
        Role.LINEAGE,
        "Whether the clean control exceeded noise on this step; null when no usable control",
        True,
    ),
    Column(
        "configuration_sha256",
        "string",
        Role.LINEAGE,
        "Digest of the replay's registered configuration",
        True,
    ),
    # steps-v1.4: step-features-v2 counter features (docs/step-features.md); null on run rows
    # and wherever a bracketing counter reading is missing, unmeasured or reset
    Column(
        "cpu_psi_stall_fraction",
        "float64",
        Role.FEATURE,
        "Host CPU PSI some stall time / wall time over the readings bracketing the step",
        True,
        minimum=0,
    ),
    Column(
        "cgroup_psi_stall_fraction",
        "float64",
        Role.FEATURE,
        "Runner cgroup CPU PSI some stall time / wall time over the bracketing readings",
        True,
        minimum=0,
    ),
    Column(
        "cgroup_cpu_usage_rate",
        "float64",
        Role.FEATURE,
        "Runner cgroup CPU time / wall time over the bracketing readings (CPU cores used)",
        True,
        minimum=0,
    ),
    Column(
        "cpu_window_seconds",
        "float64",
        Role.FEATURE,
        "Length of the host PSI bracket; null exactly when cpu_psi_stall_fraction is null",
        True,
        minimum=0,
    ),
    # steps-v1.5: step-features-v3 model server features (docs/step-features.md); null except on
    # model calls with both edge readings measured, read quickly and consistent (ADR 0022)
    Column(
        "model_server_psi_stall_fraction",
        "float64",
        Role.FEATURE,
        "Model server cgroup PSI some stall / wall time between the call's edge readings",
        True,
        minimum=0,
        maximum=1 + STALL_FRACTION_TOLERANCE,
    ),
    Column(
        "model_server_psi_full_stall_fraction",
        "float64",
        Role.FEATURE,
        "Model server cgroup PSI full stall / wall time between the call's edge readings",
        True,
        minimum=0,
        maximum=1 + STALL_FRACTION_TOLERANCE,
    ),
)

# steps-v1.7 (opt-in): the 37 step-features-v5 FEATURE columns appended to COLUMNS (ADR 0025).
TIMING_COLUMNS = (
    # steps-v1.7: step-features-v5 timing features (docs/step-features.md, ADR 0025), in the study's
    # ALL_noC order; null where the step type does not apply, an operand is missing, a
    # denominator is zero or the run has no earlier value, never zero for missing
    Column(
        "model_output_seconds_per_token",
        "float64",
        Role.FEATURE,
        "Model call: server generation seconds per output token (Ollama eval_duration / eval_count)",
        True,
        minimum=0,
    ),
    Column(
        "model_prompt_seconds_per_token",
        "float64",
        Role.FEATURE,
        "Model call: server prompt-evaluation seconds per prompt token",
        True,
        minimum=0,
    ),
    Column(
        "model_server_load_seconds",
        "float64",
        Role.FEATURE,
        "Model call: server model-load seconds the server reported",
        True,
        minimum=0,
    ),
    Column(
        "model_server_unattributed_seconds",
        "float64",
        Role.FEATURE,
        "Model call: server total minus its load, prompt and generation seconds (estimate)",
        True,
        minimum=0,
    ),
    Column(
        "model_client_outside_server_seconds",
        "float64",
        Role.FEATURE,
        "Model call: runner wall time around the request minus the server total (estimate across two clocks)",
        True,
        minimum=0,
    ),
    Column(
        "model_time_to_first_output_seconds",
        "float64",
        Role.FEATURE,
        "Model call: seconds from the request to the first streamed output",
        True,
        minimum=0,
    ),
    Column(
        "model_first_output_to_last_chunk_seconds",
        "float64",
        Role.FEATURE,
        "Model call: time to the last chunk minus time to the first output, in seconds; may be negative",
        True,
    ),
    Column(
        "model_request_offset_seconds",
        "float64",
        Role.FEATURE,
        "Model call: seconds from the step's start tick to its request tick",
        True,
        minimum=0,
    ),
    Column(
        "model_output_tokens",
        "int64",
        Role.FEATURE,
        "Model call: output tokens the server reported",
        True,
        minimum=0,
    ),
    Column(
        "model_prompt_tokens",
        "int64",
        Role.FEATURE,
        "Model call: prompt tokens the server reported",
        True,
        minimum=0,
    ),
    Column(
        "model_runner_overhead_seconds",
        "float64",
        Role.FEATURE,
        "Model call: execution_seconds minus the runner's wall time around the request; signed",
        True,
    ),
    Column(
        "gpu_utilization_mean_percent",
        "float64",
        Role.FEATURE,
        "Mean whole-device GPU utilization over the step window plus 0.25 s each side, in percent",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "gpu_utilization_max_percent",
        "float64",
        Role.FEATURE,
        "Maximum whole-device GPU utilization over that window, in percent",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "gpu_sm_clock_mean_mhz",
        "float64",
        Role.FEATURE,
        "Mean GPU SM clock over that window, in MHz",
        True,
        minimum=0,
    ),
    Column(
        "gpu_power_mean_watts",
        "float64",
        Role.FEATURE,
        "Mean GPU power over that window, in watts",
        True,
        minimum=0,
    ),
    Column(
        "gpu_memory_utilization_mean_percent",
        "float64",
        Role.FEATURE,
        "Mean GPU memory-controller utilization over that window, in percent",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "previous_step_gap_seconds",
        "float64",
        Role.FEATURE,
        "Submission tick minus the previous history step's finish tick, in seconds; may be negative",
        True,
    ),
    Column(
        "test_subprocess_wall_seconds",
        "float64",
        Role.FEATURE,
        "Test run: runner wall time around the test subprocess, in seconds",
        True,
        minimum=0,
    ),
    Column(
        "test_startup_seconds",
        "float64",
        Role.FEATURE,
        "Test run: subprocess wall seconds minus the seconds the test framework reported; signed",
        True,
    ),
    Column(
        "test_cpu_seconds_per_wall_second",
        "float64",
        Role.FEATURE,
        "Test run: the step's cpu_seconds / subprocess wall seconds",
        True,
        minimum=0,
    ),
    Column(
        "test_outside_subprocess_seconds",
        "float64",
        Role.FEATURE,
        "Test run: execution_seconds minus subprocess wall seconds; signed",
        True,
    ),
    Column(
        "retrieval_service_wall_seconds",
        "float64",
        Role.FEATURE,
        "Retrieval: the search service's own wall time, in seconds",
        True,
        minimum=0,
    ),
    Column(
        "retrieval_service_cpu_seconds",
        "float64",
        Role.FEATURE,
        "Retrieval: the calling thread's CPU time during the search, in seconds",
        True,
        minimum=0,
    ),
    Column(
        "retrieval_cpu_seconds_per_wall_second",
        "float64",
        Role.FEATURE,
        "Retrieval: service thread CPU seconds / service wall seconds",
        True,
        minimum=0,
    ),
    Column(
        "retrieval_outside_service_seconds",
        "float64",
        Role.FEATURE,
        "Retrieval: execution_seconds minus service wall seconds; signed",
        True,
    ),
    Column(
        "host_psi_stall_fraction_before_start",
        "float64",
        Role.FEATURE,
        "Host PSI some stall / wall time from the latest total at or before start - 1 s to the earliest at or after start",
        True,
        minimum=0,
    ),
    Column(
        "host_psi_peak_stall_fraction",
        "float64",
        Role.FEATURE,
        "Largest host PSI some stall fraction between consecutive totals overlapping start - 0.5 s to finish + 0.25 s",
        True,
        minimum=0,
    ),
    Column(
        "host_psi_avg10_before_start",
        "float64",
        Role.FEATURE,
        "Latest host PSI some avg10 at or before the step's start, in percent",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "host_psi_avg10_max",
        "float64",
        Role.FEATURE,
        "Maximum host PSI some avg10 from start - 1 s to finish + 0.25 s (or the latest before), in percent",
        True,
        minimum=0,
        maximum=100,
    ),
    Column(
        "host_psi_avg10_change_since_run_start",
        "float64",
        Role.FEATURE,
        "host_psi_avg10_before_start minus the run's first avg10 reading, in percentage points",
        True,
        minimum=-100,
        maximum=100,
    ),
    Column(
        "model_output_seconds_per_token_to_run_median",
        "float64",
        Role.FEATURE,
        "Output seconds per token / median of the run's earlier model calls",
        True,
        minimum=0,
    ),
    Column(
        "model_prompt_seconds_per_token_to_run_median",
        "float64",
        Role.FEATURE,
        "Prompt seconds per token / median of the run's earlier model calls",
        True,
        minimum=0,
    ),
    Column(
        "model_client_outside_server_seconds_to_run_median",
        "float64",
        Role.FEATURE,
        "Client outside server seconds / median of the run's earlier model calls",
        True,
        minimum=0,
    ),
    Column(
        "model_server_unattributed_seconds_to_run_median",
        "float64",
        Role.FEATURE,
        "Server unattributed seconds / median of the run's earlier model calls",
        True,
        minimum=0,
    ),
    Column(
        "model_server_load_seconds_to_run_median",
        "float64",
        Role.FEATURE,
        "Server load seconds / median of the run's earlier model calls",
        True,
        minimum=0,
    ),
    Column(
        "test_subprocess_wall_seconds_to_run_median",
        "float64",
        Role.FEATURE,
        "Test subprocess wall seconds / median of the run's earlier test runs",
        True,
        minimum=0,
    ),
    Column(
        "execution_seconds_to_run_median",
        "float64",
        Role.FEATURE,
        "execution_seconds / median of the run's earlier steps of the same type and step-id prefix",
        True,
        minimum=0,
    ),
)
# steps-v1.7 keeps every steps-v1.5 column, with feature_version allowing step-features-v5
# instead of step-features-v3, and appends TIMING_COLUMNS.
COLUMNS_V1_7 = (
    *(
        replace(column, allowed=FEATURE_VERSIONS_V1_7)
        if column.name == "feature_version"
        else column
        for column in COLUMNS
    ),
    *TIMING_COLUMNS,
)


@dataclass(frozen=True)
class DatasetSchema:
    """A schema version the build can write: its columns and its replay rows' feature version."""

    version: str
    columns: tuple[Column, ...]
    replay_feature_version: str


STEPS_V1_5 = DatasetSchema("steps-v1.5", COLUMNS, FEATURE_VERSION_V3)
STEPS_V1_7 = DatasetSchema("steps-v1.7", COLUMNS_V1_7, FEATURE_VERSION_V5)
DATASET_SCHEMAS = {schema.version: schema for schema in (STEPS_V1_5, STEPS_V1_7)}
# What the build writes, the split and the model read by default: the schema eval-contract-v7
# pins. steps-v1.7 stays opt-in until an evaluation contract pinning it is accepted.
CURRENT_SCHEMA = STEPS_V1_5
SCHEMA_VERSION = CURRENT_SCHEMA.version

COLUMNS_BY_NAME = {column.name: column for column in COLUMNS}

# Replay label rows (replay_labels.ROW_KEYS, in that order). A name shared with COLUMNS reuses
# its definition unless the replay row's values differ: identity columns that are nullable in
# the release are required here, and condition and label_basis use the replay rule set's own
# values (the release maps role to condition). Every column here is an ID, LABEL or LINEAGE
# except the three shared timings, which keep their release FEATURE role; the experiment
# design (condition, role, injection, label metadata) is never a feature.
REPLAY_LABEL_COLUMNS = (
    Column("experiment", "string", Role.ID, "Experiment name; replays are grouped by it"),
    COLUMNS_BY_NAME["task_id"],
    Column("task_group", "string", Role.ID, "Task family; splits keep related tasks together"),
    Column("plan_sha256", "string", Role.ID, "SHA-256 of the experiment plan the replays ran"),
    COLUMNS_BY_NAME["agent_model"],
    COLUMNS_BY_NAME["run_id"],
    Column("replay_index", "int64", Role.ID, "Position of the replay in the experiment", minimum=0),
    Column(
        "role",
        "string",
        Role.LINEAGE,
        "Replay role: baseline, contended, clean_control",
        allowed=REPLAY_ROLES,
    ),
    Column(
        "condition",
        "string",
        Role.LINEAGE,
        f"Injected condition: {', '.join(REPLAY_CONDITIONS)}",
        allowed=REPLAY_CONDITIONS,
    ),
    COLUMNS_BY_NAME["step_id"],
    Column("step_type", "string", Role.ID, "Kind of step recorded by the agent run"),
    COLUMNS_BY_NAME["duration_seconds"],
    COLUMNS_BY_NAME["queue_seconds"],
    COLUMNS_BY_NAME["execution_seconds"],
    COLUMNS_BY_NAME["label_resource"],
    COLUMNS_BY_NAME["label_resources"],
    COLUMNS_BY_NAME["label_excess_fraction"],
    Column(
        "label_basis",
        "string",
        Role.LINEAGE,
        "Why the step received its label",
        allowed=REPLAY_LABEL_BASES,
    ),
    COLUMNS_BY_NAME["injection_method"],
    COLUMNS_BY_NAME["baseline_mean_seconds"],
    COLUMNS_BY_NAME["noise_threshold_seconds"],
    Column(
        "control_exceeded_noise",
        "bool",
        Role.LINEAGE,
        "Whether the clean control exceeded noise on this step; null when no usable control",
        True,
    ),
    COLUMNS_BY_NAME["failed_checks"],
    COLUMNS_BY_NAME["label_version"],
)

# Columns that encode the experiment design or its answer; never model inputs.
LEAKY_COLUMNS = frozenset(
    {
        "step_id",
        "condition",
        "rule_prediction",
        "baseline_mean_seconds",
        "label_basis",
        "injection_method",
        "failed_checks",
        "run_passed",
        "replay_role",
        "replay_condition",
        "replay_index",
        "control_exceeded_noise",
        "experiment",
    }
)

# Added by the release build, not by the per-run stages.
RELEASE_COLUMNS = frozenset({"dataset_version"})


def contract(schema: DatasetSchema = CURRENT_SCHEMA) -> dict:
    """The column contract as JSON-ready data, shipped with every release as schema.json.

    Tools that cannot import this package (the TFDV quality gate runs in its own
    environment) read the contract from the release instead.
    """
    return {
        "schema_version": schema.version,
        "columns": [
            {
                "name": column.name,
                "dtype": column.dtype,
                "role": str(column.role),
                "nullable": column.nullable,
                "allowed": list(column.allowed) if column.allowed is not None else None,
                "minimum": column.minimum,
                "maximum": column.maximum,
                "allow_empty": column.allow_empty,
            }
            for column in schema.columns
        ],
    }


def columns_from(document: dict) -> tuple[Column, ...]:
    """The columns a contract() document describes (descriptions are not shipped).

    Contracts frozen before steps-v1.3 have no allow_empty key; none of their columns allowed
    the empty string.
    """
    return tuple(
        Column(
            entry["name"],
            entry["dtype"],
            Role(entry["role"]),
            "",
            entry["nullable"],
            tuple(entry["allowed"]) if entry["allowed"] is not None else None,
            entry["minimum"],
            entry["maximum"],
            entry.get("allow_empty", False),
        )
        for entry in document["columns"]
    )


def columns_with(role: Role, columns: tuple[Column, ...] = COLUMNS) -> list[str]:
    return [column.name for column in columns if column.role == role]


def feature_columns(columns: tuple[Column, ...] = COLUMNS) -> list[str]:
    return columns_with(Role.FEATURE, columns)


def finite_number(value) -> float | None:
    """value as a finite float64, or None when it is not one.

    Booleans are not numbers here, and an integer too large for float64 (JSON and TOML both
    allow arbitrarily large integers) is rejected instead of raising OverflowError.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def brief(value) -> str:
    """A short repr for error messages; a huge integer is described, not printed."""
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 10**18:
        return f"an integer with {len(str(abs(value)))} digits"
    return repr(value)


def check_value(column: Column, value) -> str | None:
    """Return why value violates the column, or None when it is valid."""
    if value is None:
        return None if column.nullable else "is null"
    if column.dtype == "string":
        if not isinstance(value, str):
            return f"must be a string, got {value!r}"
        if value == "" and column.allow_empty:
            return None
        if not value.strip():
            return f"must be a nonempty string, got {value!r}"
        if column.allowed is not None and value not in column.allowed:
            return f"must be one of {', '.join(column.allowed)}, got {value!r}"
        return None
    if column.dtype == "bool":
        return None if isinstance(value, bool) else f"must be a boolean, got {value!r}"
    if column.dtype.startswith("timestamp"):
        if not isinstance(value, datetime) or value.tzinfo is None:
            return f"must be a timezone-aware datetime, got {value!r}"
        return None
    # Numeric columns. bool is an int subclass, so it is rejected explicitly.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return f"must be a number, got {value!r}"
    if column.dtype == "int64":
        if not isinstance(value, int):
            return f"must be an integer, got {value!r}"
        if not INT64_MIN <= value <= INT64_MAX:
            return f"is outside the int64 range: {value}"
    else:
        try:
            finite = math.isfinite(value)
        except OverflowError:  # an integer too large to be a float64
            return f"is too large for float64 ({len(str(abs(value)))}-digit integer)"
        if not finite:
            return f"must be finite, got {value!r}"
        # Arrow refuses to store an integer in a float64 column unless it converts exactly.
        if isinstance(value, int) and abs(value) > FLOAT64_EXACT_INTEGER:
            return f"is an integer float64 cannot hold exactly: {brief(value)}"
    if column.minimum is not None and value < column.minimum:
        return f"must be at least {column.minimum}, got {value}"
    if column.maximum is not None and value > column.maximum:
        return f"must be at most {column.maximum}, got {value}"
    return None


def validate_rows(
    rows: list[dict], expected: frozenset[str] | None = None, columns: tuple[Column, ...] = COLUMNS
) -> None:
    """Require every row to have exactly the expected columns, each with a valid value.

    By default the expected columns are the full schema minus release-only columns, which
    is what the per-run stages produce. columns defaults to the current contract; a release
    built under an earlier one is checked against that one.
    """
    by_name = {column.name: column for column in columns}
    expected = expected or frozenset(by_name) - RELEASE_COLUMNS
    for index, row in enumerate(rows):
        missing, extra = expected - row.keys(), row.keys() - expected
        if missing or extra:
            raise SchemaError(f"Row {index}: missing {sorted(missing)}, unexpected {sorted(extra)}")
        for name in expected:
            problem = check_value(by_name[name], row[name])
            if problem:
                raise SchemaError(f"Row {index} ({row.get('step_id')}): {name} {problem}")
