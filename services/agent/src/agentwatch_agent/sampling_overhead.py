"""Measure whether resource sampling distorts the inference timing it is meant to explain.

Protocol (declared before measurement, see `PROTOCOL`): the workload is the runner's first
model request for one task, sent unchanged to the real model server. Warm-up requests are
discarded so the model is loaded, then unsampled and sampled requests alternate (ABAB) so
drift affects both conditions equally. A sampled request runs the run's CPU and GPU probes
on their own thread at the run's interval, writing every record to a journal exactly as a
live run does; live delivery is excluded (agent-overhead-v1 measures it). Each sampled
request starts its own sampler, which reads once immediately and once more when it stops
after the request, so sampling is denser around the request than in a long run. With a model
server cgroup reader (`resource-sampling-overhead-v3`, or `-v4` with service probes), each
sampled request is also bracketed by the two edge readings a run takes around every model call
(agent-runner-v6, ADR 0022), inside its timed wall. With agent-runner-v8's step timings as well
(`resource-sampling-overhead-v7`, or `-v8` with service probes; ADR 0024), every request is
sent as a run sends it: streamed, on a request thread (`wait_interruptibly`). Inside its edge
readings each sampled request runs as a run's model call step does: the step starts, a
`StreamTimer` observes the stream, and the step completes with a terminal event carrying the
`model_call_timing` the runner's own mapping builds from the call's metrics, request timing,
stream timing and wall time. Unsampled requests stream to a callback that records nothing and
take no step. (v5 and v6 are taken by agent-runner-v7's step-task readings on another branch.)

Reported per condition: median and 90th-percentile runner wall time and Ollama's reported
total, prompt-evaluation and generation durations, the generated token counts (identical
output is not guaranteed at temperature 0), and the sampler's own per-round cost. The
measurement applies no pass/fail threshold; saved results are judged against the declared
instrumentation overhead budget afterwards, by `agentwatch_data.overhead_verdict`. A failed or
interrupted measurement still returns everything measured, with its status and error.
"""

import hashlib
import json
import math
import platform
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from agentwatch_sdk.evidence_timings import model_call_timing
from agentwatch_sdk.live import ResourceRegistration
from agentwatch_worker.nvml import NvmlDevice

from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.config import (
    DEFAULT_CHAT_OPTIONS,
    DEFAULT_SAMPLING_INTERVAL_SECONDS,
    RUNNER_VERSION,
)
from agentwatch_agent.delivery import Journal
from agentwatch_agent.model import StreamTimer, chat_payload, parse_reply, wait_interruptibly
from agentwatch_agent.model_server_cgroup import (
    ModelServerCgroupSettings,
    ModelServerCpuProbe,
    PressureReading,
    fetch_pressure,
)
from agentwatch_agent.overhead import merged_availability
from agentwatch_agent.prompts import SYSTEM_PROMPT, task_message
from agentwatch_agent.resources import CpuProbe, GpuProbe, Probe, ResourceSampler
from agentwatch_agent.sampling_limits import sampling_record
from agentwatch_agent.stats import summarize
from agentwatch_agent.step_timing_counts import StepTimingCounter
from agentwatch_agent.steps import Step, StepRecorder, new_trace_id
from agentwatch_agent.tasks import Task
from agentwatch_agent.tools import tool_definitions

PROTOCOL = {
    "version": "resource-sampling-overhead-v1",
    "workload": "the runner's first chat request for the task, against the real model server",
    "warmup_requests": 3,
    "repetitions_per_condition": 30,
    "order": "alternating unsampled/sampled after warm-up",
    "sampled": "CPU and GPU probes at the run interval, journaled records, no live delivery",
    "statistics": "median and p90 of runner wall and Ollama durations; sampler round cost",
    "threshold": None,
}
# v2 adds the run's HTTP service probes (vLLM /metrics, DCGM) on their own sampling thread, as a
# vLLM run samples them: a scrape also costs the model server's API process CPU.
PROTOCOL_WITH_SERVICES = PROTOCOL | {
    "version": "resource-sampling-overhead-v2",
    "sampled": (
        "CPU and GPU probes, plus HTTP service probes on a second thread, at the run interval; "
        "journaled records, no live delivery"
    ),
    "statistics": "median and p90 of runner wall and server durations; sampler round cost",
}
# v3 and v4 (ADR 0022, agent-runner-v6) are v1 and v2 plus the model server cgroup's edge
# readings: each sampled request is bracketed by a reading just before and just after it, as a
# run brackets every model call. Both reads are inside the sampled request's timed wall, so
# their own time counts as overhead; unsampled requests take none.
EDGE_READINGS = (
    "; the model server container's cgroup cpu.pressure read just before and just after each "
    "sampled request, inside its timed wall"
)
PROTOCOL_WITH_EDGE_READINGS = PROTOCOL | {
    "version": "resource-sampling-overhead-v3",
    "sampled": PROTOCOL["sampled"] + EDGE_READINGS,
}
PROTOCOL_WITH_SERVICES_AND_EDGE_READINGS = PROTOCOL_WITH_SERVICES | {
    "version": "resource-sampling-overhead-v4",
    "sampled": PROTOCOL_WITH_SERVICES["sampled"] + EDGE_READINGS,
}
# v7 and v8 (ADR 0024, agent-runner-v8) are v3 and v4 with every request sent as a run sends it
# (streamed, on a request thread) and each sampled request run as a model call step whose
# terminal event carries its model_call_timing, all inside its timed wall. v5 and v6 name
# agent-runner-v7's step-task readings on another branch, so these skip to v7 and v8.
STREAMED_WORKLOAD = (
    "the runner's first chat request for the task, against the real model server, streamed on "
    "a request thread as a run sends it"
)
STEP_TIMINGS = (
    "; each sampled request runs as a model call step as agent-runner-v8 runs it: the step "
    "starts, a stream timer observes the reply, and the step's terminal event carries the "
    "model_call_timing built from the call's metrics, request timing, stream timing and wall "
    "time, all journaled, inside its timed wall"
)
PROTOCOL_WITH_STEP_TIMINGS = PROTOCOL_WITH_EDGE_READINGS | {
    "version": "resource-sampling-overhead-v7",
    "workload": STREAMED_WORKLOAD,
    "sampled": PROTOCOL_WITH_EDGE_READINGS["sampled"] + STEP_TIMINGS,
}
PROTOCOL_WITH_SERVICES_AND_STEP_TIMINGS = PROTOCOL_WITH_SERVICES_AND_EDGE_READINGS | {
    "version": "resource-sampling-overhead-v8",
    "workload": STREAMED_WORKLOAD,
    "sampled": PROTOCOL_WITH_SERVICES_AND_EDGE_READINGS["sampled"] + STEP_TIMINGS,
}
CONDITIONS = ("unsampled", "sampled")
# A streamed request's callback: the model's `chat(payload, on_event=...)`.
StreamingChat = Callable[[dict, Callable[[str], None]], dict]
# The model's request timing: `request_timing(metrics, client_wall_seconds)`.
RequestTiming = Callable[[dict, float], dict]
# Ollama's reported durations compared between conditions, in nanoseconds.
SERVER_DURATIONS = ("total_duration", "prompt_eval_duration", "eval_duration")


def first_request(task: Task, model: str) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task_message(task)},
    ]
    return chat_payload(model, messages, list(tool_definitions(task)), DEFAULT_CHAT_OPTIONS)


def reply_digest(response: dict) -> str:
    """Identify what the model said: its text and called functions.

    Ollama gives every tool call a new random `id`, so hashing the whole message would make
    identical replies look different.
    """
    message = response.get("message") if isinstance(response, dict) else None
    if isinstance(message, dict):
        calls = message.get("tool_calls")
        message = {
            "content": message.get("content"),
            "tool_calls": [
                call.get("function") if isinstance(call, dict) else call for call in calls
            ]
            if isinstance(calls, list)
            else calls,
        }
    canonical = json.dumps(message, sort_keys=True, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def generated_tokens(response: dict) -> object:
    """Ollama's eval_count, or the completion tokens vLLM reports in its usage."""
    if "eval_count" in response:
        return response.get("eval_count")
    usage = (response.get("vllm") or {}).get("usage") or {}
    return usage.get("completion_tokens")


def protocol_for(*, services: bool, edge_readings: bool, step_timings: bool = False) -> dict:
    """The measurement protocol a probe set records: v1 to v4, v7 or v8.

    The step timings are measured only with the edge readings: a run with a cgroup reader takes
    both around every model call, and overhead acceptance protocol v8 measures them together.
    """
    if step_timings:
        if not edge_readings:
            raise ValueError("step timings are measured with the edge readings (v7, v8)")
        return PROTOCOL_WITH_SERVICES_AND_STEP_TIMINGS if services else PROTOCOL_WITH_STEP_TIMINGS
    if edge_readings:
        return PROTOCOL_WITH_SERVICES_AND_EDGE_READINGS if services else PROTOCOL_WITH_EDGE_READINGS
    return PROTOCOL_WITH_SERVICES if services else PROTOCOL


def measure_sampling_overhead(
    task: Task,
    model: str,
    chat: Callable[[dict], dict],
    output_dir: Path,
    *,
    open_gpu: Callable[[], NvmlDevice] | None = NvmlDevice.open,
    repetitions: int = PROTOCOL["repetitions_per_condition"],
    warmup: int = PROTOCOL["warmup_requests"],
    sampling_interval_seconds: float = DEFAULT_SAMPLING_INTERVAL_SECONDS,
    proc: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    service_probes: Callable[[ResourceRegistration], list[Probe]] | None = None,
    model_server_cgroup: ModelServerCgroupSettings | None = None,
    model_server_identity: dict | None = None,
    fetch_cgroup_pressure: Callable[[str, str, float], PressureReading] = fetch_pressure,
    step_timings: bool = False,
    stream_chat: StreamingChat | None = None,
    request_timing: RequestTiming | None = None,
) -> dict:
    """Run the protocol; `service_probes` builds a run's HTTP probes for its model server.

    With `model_server_cgroup` (and the container identity `resolve_container` returned), each
    sampled request also takes the model server cgroup's edge readings (v3, or v4 with services).
    `step_timings` adds agent-runner-v8's model call step and its timing (v7, or v8 with
    services); every request then goes through `stream_chat` (the model's streaming chat) and
    `chat` is not called, and `request_timing` is the model's own request timing.
    """
    if (model_server_cgroup is None) != (model_server_identity is None):
        raise ValueError("model server cgroup settings and identity go together")
    if step_timings and model_server_cgroup is None:
        raise ValueError("step timings are measured with the edge readings (v7, v8)")
    if step_timings and (stream_chat is None or request_timing is None):
        raise ValueError("step timings need the model's streaming chat and request timing")
    if repetitions < 1 or warmup < 0:
        raise ValueError("repetitions must be positive and warmup nonnegative")
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = first_request(task, model)
    clock = MonotonicClock()
    suffix = uuid4().hex[:12]
    host = ResourceRegistration(
        resource_id=f"tool-host-{suffix}",
        service_id="agentwatch-sampling-overhead",
        resource_class="cpu_sandbox",
    )
    gpu = ResourceRegistration(
        resource_id=f"gpu-{suffix}", service_id="nvidia-nvml", resource_class="inference"
    )
    server = ResourceRegistration(
        resource_id=f"model-server-{suffix}",
        service_id="agentwatch-sampling-overhead",
        resource_class="inference",
    )
    protocol = protocol_for(
        services=service_probes is not None,
        edge_readings=model_server_cgroup is not None,
        step_timings=step_timings,
    )
    measurements: list[dict] = []
    sampling: list[dict] = []
    journal = Journal(output_dir / "sampling-journal.jsonl")
    run_id = uuid4()  # identifies journaled records only; nothing is registered live
    # One probe for the whole measurement, as one runner has one per run.
    edges = (
        ModelServerCpuProbe(
            resource=server,
            settings=model_server_cgroup,
            identity=model_server_identity,
            emit=lambda record: journal.write("record", record),
            run_id=run_id,
            task_id=task.task_id,
            clock=clock,
            fetch=fetch_cgroup_pressure,
        )
        if model_server_cgroup is not None
        else None
    )
    # Each sampled request's model call step (v7, v8), journaled like every other record here;
    # the counter shows how many terminal events carried their timing.
    timings = StepTimingCounter(lambda record: journal.write("record", record))
    steps = StepRecorder(
        run_id=run_id, task_id=task.task_id, trace_id=new_trace_id(), clock=clock, emit=timings
    )
    # Nothing cancels a request here: an interrupted measurement stops in the measuring thread.
    never_cancelled = threading.Event()

    def ignore(_event: str) -> None:
        """An unsampled request's stream callback: the run's transport, nothing recorded."""

    def streamed(request: Callable[[], dict]) -> dict:
        return wait_interruptibly(request, cancel=never_cancelled, deadline_monotonic=math.inf)

    def model_call(step: Step) -> dict:
        """One sampled request as agent-runner-v8 runs a model call step (ADR 0024)."""
        record: dict = {}
        timer = StreamTimer(clock)

        def request() -> dict:
            timer("request")
            return stream_chat(payload, timer)

        steps.start(step)
        started = time.monotonic()
        try:
            try:
                response = streamed(request)
            finally:
                record["request_wall_seconds"] = time.monotonic() - started
                record["stream_timing"] = timer.summary()
            reply = parse_reply(response)
        except BaseException as error:
            finished = steps.finish_tick()
            try:
                steps.fail(
                    step,
                    f"Sampled request failed ({type(error).__name__})",
                    timing=model_call_timing(record),
                    finished_tick_ns=finished,
                )
            # Attached to the request's own error, which is what ends the measurement.
            except Exception as end_error:  # noqa: BLE001
                error.add_note(f"The step could not be ended: {end_error!r}")
            raise
        # As the runner does: the finish tick first, then the request timing and the step
        # timing, which stay outside the step's window but inside this request's timed wall.
        finished = steps.finish_tick()
        record["metrics"] = reply.metrics
        record["timing"] = request_timing(reply.metrics, record["request_wall_seconds"])
        steps.complete(step, timing=model_call_timing(record), finished_tick_ns=finished)
        return response

    def send(step: Step | None) -> dict:
        """One request: on this thread up to v4; from v7 streamed on a request thread, as a
        run sends it, and, for a sampled request, as a model call step with its timing."""
        if not step_timings:
            return chat(payload)
        if step is None:
            return streamed(lambda: stream_chat(payload, ignore))
        return model_call(step)

    def timed(
        condition: str,
        index: int,
        probe: ModelServerCpuProbe | None = None,
        step: Step | None = None,
    ) -> dict:
        started = time.monotonic_ns()
        start = probe.start() if probe is not None else None
        response = send(step)
        end = probe.end(start) if probe is not None else None
        wall = (time.monotonic_ns() - started) / 1e9
        measured = {
            "index": index,
            "condition": condition,
            "wall_seconds": wall,
            **{key: response.get(key) for key in SERVER_DURATIONS},
            "prompt_eval_count": response.get("prompt_eval_count"),
            "eval_count": generated_tokens(response),
            "reply_digest": reply_digest(response),
        }
        if start is not None and end is not None:
            measured["edge_readings"] = {"start": start.as_dict(), "end": end.as_dict()}
        return measured

    def sampler_for(probes: list[Probe]) -> ResourceSampler:
        return ResourceSampler(
            lambda record: journal.write("record", record),
            run_id=run_id,
            task_id=task.task_id,
            clock=clock,
            probes=probes,
            interval_seconds=sampling_interval_seconds,
        )

    def sampled(index: int) -> dict:
        probes: list[Probe] = [CpuProbe(host, proc, cgroup_root)]
        if open_gpu is not None:
            probes.append(GpuProbe(gpu, open_gpu))
        samplers = [sampler_for(probes)]
        if service_probes is not None:
            samplers.append(sampler_for(service_probes(server)))
        # Submitted before the timed wall, as a run submits a call before its bracket opens.
        step = (
            steps.submit(f"sampled-request-{index}", "model_call", parent=None, resource=server)
            if step_timings
            else None
        )
        try:
            with ExitStack() as running:
                for sampler in samplers:
                    running.enter_context(sampler)
                measurement = timed("sampled", index, edges, step)
        except BaseException as error:
            # A sampler or the cgroup read failing before or after the request must not leave
            # the submitted step open in the journal: the step_timings counts would no longer
            # match its terminal events.
            if step is not None and not step.terminal:
                try:
                    steps.cancel(step, f"Sampled request stopped ({type(error).__name__})")
                except Exception as end_error:  # noqa: BLE001
                    error.add_note(f"The step could not be ended: {end_error!r}")
            raise
        for sampler in samplers:
            # A dead sampler would silently remove the work being measured.
            if sampler.error is not None:
                raise sampler.error
            sampling.append(sampler.summary())
        return measurement

    warmups: list[dict] = []
    status, error = "completed", None
    try:
        for index in range(warmup):
            warmups.append(timed("warmup", -1 - index))
        for index in range(2 * repetitions):
            condition = CONDITIONS[index % 2]
            measurements.append(
                sampled(index) if condition == "sampled" else timed(condition, index)
            )
    # Kept as failed or cancelled evidence instead of discarding what was measured.
    except KeyboardInterrupt:
        status, error = "cancelled", "Interrupted by the operator"
    except Exception as failure:  # noqa: BLE001
        status, error = "failed", f"{type(failure).__name__}: {failure}"[:500]
    finally:
        journal.close()
    report = _report(
        task, model, payload, warmups, measurements, sampling, sampling_interval_seconds
    ) | {
        "protocol": protocol,
        "status": status,
        "error": error,
        "model_server_cpu": edges.summary() if edges is not None else None,
        # The sampled requests' model call steps and their timings (ADR 0024): v7 and v8 only.
        "step_timings": (
            {"steps": sum(m["condition"] == "sampled" for m in measurements)} | timings.counts()
            if step_timings
            else None
        ),
    }
    if edges is not None:
        report["limitations"].append(
            "Each sampled request's wall includes its two model server cgroup reads, so their "
            "time counts as overhead; a read's cost on the model server itself is not separated"
        )
    if step_timings:
        report["limitations"] += [
            (
                "Each sampled request's wall includes its model call step's start and end "
                "(journaling its running and completed events), the stream timer's per-chunk "
                "ticks and the timing's construction, so their time counts as overhead"
            ),
            (
                "Requests in both conditions are streamed on a request thread, as a run sends "
                "them, so walls are not comparable with v1 to v4, which sent them unstreamed on "
                "the measuring thread"
            ),
            (
                "Requests carry no W3C trace context header, which a run sends with every vLLM "
                "call; the header is in neither condition"
            ),
        ]
    if service_probes is not None:
        report["limitations"].append(
            "Sampling rounds and per-round thread CPU combine the host and service samplers' "
            "rounds, so they are not comparable with resource-sampling-overhead-v1"
        )
    return report


def _seconds(measurements: list[dict], key: str) -> dict | None:
    values = [m[key] / 1e9 for m in measurements if isinstance(m.get(key), int)]
    return summarize(values) if values else None


def _report(
    task: Task,
    model: str,
    payload: dict,
    warmups: list[dict],
    measurements: list[dict],
    sampling: list[dict],
    sampling_interval_seconds: float,
) -> dict:
    by_condition = {c: [m for m in measurements if m["condition"] == c] for c in CONDITIONS}
    conditions = {}
    for condition, rows in by_condition.items():
        if not rows:
            conditions[condition] = None
            continue
        conditions[condition] = {
            "wall_seconds": summarize([m["wall_seconds"] for m in rows]),
            **{f"{key}_seconds": _seconds(rows, key) for key in SERVER_DURATIONS},
            "eval_counts": sorted({m["eval_count"] for m in rows}, key=str),
            "reply_digests": sorted({m["reply_digest"] for m in rows}),
        }
    walls = {
        c: conditions[c]["wall_seconds"]["median"] if conditions[c] else None for c in CONDITIONS
    }
    difference = None if None in walls.values() else walls["sampled"] - walls["unsampled"]
    costs = [s["round_cost"] for s in sampling]
    rounds = sum(s["rounds_read"] for s in sampling)
    return {
        "protocol": PROTOCOL,
        "recorded_at": datetime.now(UTC).isoformat(),
        # From agent-runner-v5 each sampler takes a final round (`sampling.final_rounds`), which
        # the protocol string does not show; the runner version tells the attempts apart.
        "runner_version": RUNNER_VERSION,
        "task_id": task.task_id,
        "model": model,
        "request_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
        "host": {"system": platform.system(), "machine": platform.machine()},
        "sampling_interval_seconds": sampling_interval_seconds,
        "conditions": conditions,
        "median_wall_difference_seconds": difference,
        "median_wall_difference_fraction": (
            None if difference is None else difference / walls["unsampled"]
        ),
        "sampling": {
            # Every round read, including each sampler's final round when it stopped.
            "rounds": rounds,
            "final_rounds": sum(s["final_round"]["status"] == "taken" for s in sampling),
            "availability_counts": merged_availability(sampling),
            # Every distinct sampled resource: host and service samplers both report theirs.
            "resources": list(
                {
                    entry["resource_id"]: entry
                    for summary in sampling
                    for entry in summary["resources"]
                }.values()
            ),
            "thread_cpu_total_seconds": sum(c["thread_cpu_total_seconds"] for c in costs),
            "thread_cpu_per_round_seconds": (
                sum(c["thread_cpu_total_seconds"] for c in costs) / rounds if rounds else None
            ),
            "round_wall_max_seconds": max(
                (c["wall_max_seconds"] for c in costs if c["wall_max_seconds"] is not None),
                default=None,
            ),
        },
        "sampling_coverage": sampling_record(sampling, sampling_interval_seconds),
        "warmups": warmups,
        "measurements": measurements,
        "limitations": [
            "One host, one model and one request; this is not an overhead budget",
            "Live delivery is excluded; agent-overhead-v1 measures it on the tool workload",
            (
                "Each sampled request starts its own sampler, which reads immediately and "
                "takes a final round when it stops, so sampling is denser around the request "
                "than in a long run"
            ),
            "Temperature 0 does not guarantee identical replies; compare eval counts",
        ],
    }
