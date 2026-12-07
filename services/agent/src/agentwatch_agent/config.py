"""Declared run configuration, its limits, and the digest registered with the live run."""

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field

from agentwatch_worker.ollama import CHAT_TIMEOUT_SECONDS

# v2 (A04): GPU sampling, per-round sampler cost and the inference request-timing breakdown.
# v3 (M2, ADR 0007): streamed model calls timed on the runner's clock, a vLLM backend with its
# server metrics and per-request trace spans, and optional DCGM device fields.
# v4 (O03, ADR 0010): model requests and test jobs wait for runner-process admission permits
# under the active concurrency policy; the declared queue bounds are part of the configuration.
# v5: stopping a sampler takes a final round of every probe after every step has ended and
# before the run closes, so each step has a reading at or after its finish.
# v6 (ADR 0022): with a cgroup reader configured, the model server container's cgroup CPU PSI
# totals are read just before and just after every model call (`model_call_metrics`).
# v8 (ADR 0024): each executed model call, test run and retrieval call's terminal step event
# carries its timings (`model_call_timing`, `test_run_timing`, `retrieval_timing`), which were
# only in the run evidence before. v7 is taken by the unmerged step-task CPU wait (ADR 0023).
RUNNER_VERSION = "agent-runner-v8"
MODEL_BACKENDS = ("ollama", "vllm")
# Model calls stream so the runner observes the first output. Recorded so that a different
# transport, if one is added, never shares a digest with streamed runs.
MODEL_TRANSPORTS = ("stream",)
CONTRACT_VERSION = "live-contracts-v1"
DEFAULT_MODEL = "qwen3:1.7b"
# Greedy decoding with bounded output. Temperature 0 does not by itself make runs repeatable.
# num_ctx matches the LLM demo's 4096; recorded runs peak near 900 prompt tokens. Lowering it
# from 8192 reduced model memory (2.3 to 1.8 GiB). CPU inference speed in Docker on the
# development Mac still varied 3-10x between runs with this setting; the cause is unknown.
DEFAULT_CHAT_OPTIONS = {"temperature": 0, "num_ctx": 4096, "num_predict": 512}
MODEL_SOCKET_TIMEOUT_SECONDS = CHAT_TIMEOUT_SECONDS
DEFAULT_SAMPLING_INTERVAL_SECONDS = 0.25
DEFAULT_CANCEL_POLL_SECONDS = 1.0
# The live API retains at most 100,000 records per run; keep sampling well below that so step
# events always fit. Each sampling round emits one record per sampled metric. The budget
# counts timeout / interval rounds; the immediate first round and the final round at stop add
# two rounds per sampler, which the 20,000-record headroom covers. Readings bracketing model
# calls (agent-runner-v6) are off the cadence and counted per call on top of the rounds.
MAX_SAMPLE_RECORDS_PER_RUN = 80_000
# Each model call is bracketed by a start and an end reading of every model-call metric.
READINGS_PER_MODEL_CALL = 2


def _positive_int(name: str, value: object) -> None:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _positive_seconds(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be finite and positive seconds")


def model_call_records(max_model_calls: int, metrics_per_reading: int) -> int:
    """The most records the edge readings of a run's model calls can add to its samples."""
    return max_model_calls * READINGS_PER_MODEL_CALL * metrics_per_reading


def validate_sample_budget(
    run_timeout_seconds: float,
    sampling_interval_seconds: float,
    records_per_round: int,
    bracket_records: int = 0,
) -> None:
    """Refuse settings whose resource samples could exceed the live per-run record budget.

    `bracket_records` are the most off-cadence readings the run can take (model-call brackets).
    """
    _positive_seconds("run_timeout_seconds", run_timeout_seconds)
    _positive_seconds("sampling_interval_seconds", sampling_interval_seconds)
    _positive_int("records_per_round", records_per_round)
    if type(bracket_records) is not int or bracket_records < 0:
        raise ValueError("bracket_records must be a nonnegative integer")
    if bracket_records >= MAX_SAMPLE_RECORDS_PER_RUN:
        raise ValueError(
            f"{bracket_records} model-call readings exceed the {MAX_SAMPLE_RECORDS_PER_RUN}-record "
            "sample budget per live run; allow fewer model calls"
        )
    rounds = run_timeout_seconds / sampling_interval_seconds
    budget = MAX_SAMPLE_RECORDS_PER_RUN - bracket_records
    if rounds * records_per_round > budget:
        longest = budget / records_per_round * sampling_interval_seconds
        raise ValueError(
            f"A {run_timeout_seconds:g} s run sampled every {sampling_interval_seconds:g} s "
            f"exceeds the {MAX_SAMPLE_RECORDS_PER_RUN}-record sample budget per live run; "
            f"use at most {longest:g} s"
        )


@dataclass(frozen=True)
class RunLimits:
    """Bounds that end a run as failed instead of letting a model loop indefinitely."""

    max_model_calls: int = 8
    max_tool_calls: int = 12
    test_timeout_seconds: float = 60
    run_timeout_seconds: float = 900
    max_tool_output_chars: int = 4000

    def __post_init__(self):
        _positive_int("max_model_calls", self.max_model_calls)
        _positive_int("max_tool_calls", self.max_tool_calls)
        _positive_int("max_tool_output_chars", self.max_tool_output_chars)
        _positive_seconds("test_timeout_seconds", self.test_timeout_seconds)
        _positive_seconds("run_timeout_seconds", self.run_timeout_seconds)


@dataclass(frozen=True)
class RunConfiguration:
    """Everything that determines the workload, excluding where its services are hosted.

    Endpoint URLs are recorded in run evidence but excluded from the digest: the same model and
    task served from another host is the same configuration on different resources.
    """

    task_id: str
    task_content_sha256: str
    model: str
    system_prompt: str
    tools: tuple[dict, ...]
    # Every metric sampled each round, in order. Which of them a host can actually measure
    # is evidence, not configuration.
    sampled_metrics: tuple[str, ...]
    # The serving software is part of the workload: a different server, weights format or
    # transport is a different configuration, never a repetition of the same one.
    model_backend: str = "ollama"
    model_transport: str = "stream"
    chat_options: dict = field(default_factory=lambda: dict(DEFAULT_CHAT_OPTIONS))
    limits: RunLimits = field(default_factory=RunLimits)
    sampling_interval_seconds: float = DEFAULT_SAMPLING_INTERVAL_SECONDS
    cancel_poll_seconds: float = DEFAULT_CANCEL_POLL_SECONDS
    model_socket_timeout_seconds: float = MODEL_SOCKET_TIMEOUT_SECONDS
    # Declared admission settings (method, scope and queue bounds), or None when the run
    # consults no concurrency policy. The policy version in force is evidence, not
    # configuration: it can change while the run is open.
    admission: dict | None = None
    # Metrics recorded at the start and end of every model call (agent-runner-v6), in order;
    # empty when no model server cgroup reader is configured. Whether a host could read them
    # is evidence, not configuration.
    model_call_metrics: tuple[str, ...] = ()
    runner_version: str = RUNNER_VERSION
    contract_version: str = CONTRACT_VERSION

    def __post_init__(self):
        if not self.model.strip():
            raise ValueError("model must be nonblank")
        if self.model_backend not in MODEL_BACKENDS:
            raise ValueError(f"model_backend must be one of {', '.join(MODEL_BACKENDS)}")
        if self.model_transport not in MODEL_TRANSPORTS:
            raise ValueError(f"model_transport must be one of {', '.join(MODEL_TRANSPORTS)}")
        _positive_seconds("sampling_interval_seconds", self.sampling_interval_seconds)
        _positive_seconds("cancel_poll_seconds", self.cancel_poll_seconds)
        validate_sample_budget(
            self.limits.run_timeout_seconds,
            self.sampling_interval_seconds,
            len(self.sampled_metrics),
            model_call_records(self.limits.max_model_calls, len(self.model_call_metrics)),
        )

    def as_dict(self) -> dict:
        return asdict(self)

    def digest(self) -> str:
        """Lowercase SHA-256 of canonical JSON; key order and whitespace do not matter."""
        canonical = json.dumps(
            self.as_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
