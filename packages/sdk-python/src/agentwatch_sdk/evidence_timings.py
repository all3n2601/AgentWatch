"""The optional step timings of live-contracts-v1 (ADR 0024), built from the agent runner's
evidence records.

The agent runner (agent-runner-v8 and later) builds each step's timing object here from the
same evidence record it writes to `agent-evidence.json`, and sends it on the step's terminal
event. The same mapping can build these objects from the evidence of runs recorded before
agent-runner-v8, whose live events lack them, so a backfilled value and a live value agree.

Only what the runner knows when the step ends is used, so a backfilled value is one the live
event could have carried: server counts and durations come only from an Ollama request timing
(method `ollama-request-timing-v1`), never from the vLLM timing the runner joins from trace
spans after the run. A value that is absent, not a number, negative or non-finite is None
(missing), never 0. The one exception is a derived difference within the request timing's own
tolerance below zero, which that timing reports as consistent: it is 0.
"""

import math
import re
from collections.abc import Mapping

from agentwatch_sdk.live import (
    MAX_SAFE_INTEGER,
    NANOSECONDS_PER_SECOND,
    ModelCallTiming,
    ProjectTestRunTiming,
    RetrievalTiming,
)

# The request-timing method whose server values the runner has when a model call's step ends.
OLLAMA_REQUEST_TIMING_METHOD = "ollama-request-timing-v1"
# Ollama response fields (counts) and their contract names.
TOKEN_COUNTS = {"prompt_tokens": "prompt_eval_count", "output_tokens": "eval_count"}
# Ollama durations in nanoseconds and their contract names, in seconds.
SERVER_DURATIONS = {
    "prompt_eval_seconds": "prompt_eval_duration",
    "output_eval_seconds": "eval_duration",
    "server_load_seconds": "load_duration",
    "server_total_seconds": "total_duration",
}
# Values the Ollama request timing derives (estimates across the runner's and Ollama's clocks).
DERIVED_SECONDS = ("server_unattributed_seconds", "client_outside_server_seconds")
# How far below zero the Ollama request timing still reports a derived difference as consistent
# (agentwatch_worker.ollama.TIMING_TOLERANCE_SECONDS; a test keeps the two equal). Such a value
# is rounding across the two clocks, so it is 0 here; one further below is inconsistent: None.
DERIVED_TOLERANCE_SECONDS = 1e-6
STREAM_SECONDS = ("time_to_first_output_seconds", "time_to_last_chunk_seconds")
# unittest's summary line; the elapsed time is the framework's own measurement.
REPORTED_TEST_SECONDS = re.compile(r"^Ran \d+ tests? in ([0-9]+(?:\.[0-9]+)?)s\b", re.MULTILINE)


def seconds(value: object) -> float | None:
    """A finite, non-negative number of seconds, or None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def count(value: object) -> int | None:
    """A whole non-negative count within the contract's bound, or None."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_SAFE_INTEGER:
        return None
    return value


def derived_seconds(value: object) -> float | None:
    """A derived difference of the request timing: in-tolerance rounding below zero is 0."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if -DERIVED_TOLERANCE_SECONDS <= value < 0:
        return 0.0
    return seconds(value)


def mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def model_call_timing(call: Mapping) -> ModelCallTiming | None:
    """The timing of one `model_calls` evidence record, or None when it holds no timing at all.

    `request_wall_seconds` is the runner's wall time around the request; it is None when the
    run stopped waiting for the request (`abandoned_request` recorded), since the request may
    still have been running, and so is the time to the last chunk. Token counts and server
    durations come from an Ollama call's `metrics`; the two derived differences from its
    Ollama request timing; the stream values from `stream_timing`.
    """
    metrics = mapping(call.get("metrics"))
    timing = mapping(call.get("timing"))
    stream = mapping(call.get("stream_timing"))
    ollama = timing.get("method") == OLLAMA_REQUEST_TIMING_METHOD
    values: dict[str, object] = {
        name: count(metrics.get(key)) if ollama else None for name, key in TOKEN_COUNTS.items()
    }
    for name, key in SERVER_DURATIONS.items():
        nanoseconds = count(metrics.get(key)) if ollama else None
        values[name] = None if nanoseconds is None else nanoseconds / NANOSECONDS_PER_SECOND
    for name in DERIVED_SECONDS:
        values[name] = derived_seconds(timing.get(name)) if ollama else None
    # A request the run stopped waiting for has no end the runner saw: its wall time so far
    # and its last chunk so far are lower bounds, not the request's own values.
    ended = "abandoned_request" not in call
    values["client_wall_seconds"] = seconds(call.get("request_wall_seconds")) if ended else None
    values["request_tick_ns"] = count(stream.get("request_tick_ns"))
    for name in STREAM_SECONDS:
        values[name] = seconds(stream.get(name))
    if not ended:
        values["time_to_last_chunk_seconds"] = None
    if all(value is None for value in values.values()):
        return None
    return ModelCallTiming.model_validate(values)


def reported_test_seconds(output: object) -> float | None:
    """The elapsed time in unittest's last `Ran N tests in Xs` line, or None."""
    if not isinstance(output, str):
        return None
    found = REPORTED_TEST_SECONDS.findall(output)
    return seconds(float(found[-1])) if found else None


def project_test_run_timing(evidence: Mapping) -> ProjectTestRunTiming | None:
    """The timing of one project test run's evidence (a `run_tests` tool call or the runner's
    verification), or None when it holds neither value."""
    wall = seconds(evidence.get("subprocess_wall_seconds"))
    reported = reported_test_seconds(evidence.get("output_tail"))
    if wall is None and reported is None:
        return None
    return ProjectTestRunTiming(subprocess_wall_seconds=wall, reported_test_seconds=reported)


def retrieval_timing(evidence: Mapping) -> RetrievalTiming | None:
    """The service timing of one `search_docs` call's evidence, or None when it has none."""
    timing = mapping(evidence.get("timing"))
    wall = seconds(timing.get("service_wall_seconds"))
    cpu = seconds(timing.get("service_thread_cpu_seconds"))
    if wall is None and cpu is None:
        return None
    return RetrievalTiming(service_wall_seconds=wall, service_thread_cpu_seconds=cpu)
