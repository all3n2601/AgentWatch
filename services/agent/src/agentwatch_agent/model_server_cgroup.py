"""The model server container's cgroup CPU pressure, read at the edges of each model call.

ADR 0022. During a model call the runner's own cgroup is idle: the slowed work runs in the
model server's container (Ollama or vLLM under Docker Desktop). Docker Desktop runs containers
in another WSL2 distribution with its own cgroup namespace, so the runner cannot open their
cgroup files. The Compose service `model-server-cgroup-reader` (`cgroup_reader_server`) runs
in the host cgroup namespace and returns one container's `cpu.pressure` over loopback HTTP.

Once per run, before the run is registered, the runner resolves the configured container with
`docker inspect`: its full ID, and that it is running and publishes the model endpoint's port
on loopback, so the cgroup read is the server the run calls. Then, for every model call that
starts, it reads the file just before the step starts (after any admission wait) and just
after the step ends. PSI `total` values are cumulative microseconds in which some (`some`) or
all (`full`) of the cgroup's runnable tasks waited for a CPU; the increase between a call's two
readings covers that call, however short. These are bracketing counter readings on the call's
edges, not samples on the sampling cadence.

Each reading is three ResourceSamples of the model call's own inference resource at one tick:
the `some` and `full` totals and the read's own duration. The tick is the midpoint of ticks
taken just before and just after the read, so each total is placed within half the read's
duration of when it was read; the duration lets consumers refuse brackets whose reads were
slow against the call (`step-features-v3`, `coverage-v7`). A reading that cannot be measured is still
emitted, with a reason, so an absent reading never looks like zero stall: `unavailable` when
the container could not be resolved, the reader did not answer, the cgroup is gone, or the
cgroup ID differs from the call's start reading (the container restarted during the call);
`unsupported` when the cgroup has no `cpu.pressure` or no `full` line; `malformed` when the
reply or the file cannot be parsed. No reading is taken for a call that never starts, and a
call ended by cancellation (closed later, at run end) has no end reading.
"""

import http.client
import ipaddress
import json
import math
import re
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from agentwatch_sdk.live import ResourceRegistration, ResourceSample
from agentwatch_worker.sampler import parse_pressure

from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.config import CONTRACT_VERSION
from agentwatch_agent.docker_inspect import (
    Runner,
    container_document,
    container_name,
    inspect_container,
    published_ports,
    serves_port,
)
from agentwatch_agent.stats import p95

SOME_METRIC = ("inference.server_cgroup.cpu.psi.some.total_usec.v1", "microseconds")
FULL_METRIC = ("inference.server_cgroup.cpu.psi.full.total_usec.v1", "microseconds")
READ_SECONDS_METRIC = ("inference.server_cgroup.read_seconds.v1", "seconds")
# The cumulative counters read at both edges of every model call, in this order.
MODEL_CALL_COUNTER_METRICS = (SOME_METRIC, FULL_METRIC)
# Every record one edge reading emits: the counters, then the read's duration.
MODEL_CALL_METRICS = (*MODEL_CALL_COUNTER_METRICS, READ_SECONDS_METRIC)
MODEL_CALL_METRIC_NAMES = tuple(metric for metric, _unit in MODEL_CALL_METRICS)
# A read sits on the model call's path (its queue at the start, the next step's at the end),
# so it is bounded tightly; the reader answers in about 0.5 ms on the WSL2 laptop.
READ_TIMEOUT_SECONDS = 0.2
MAX_REPLY_BYTES = 8192
MAX_REASON_TEXT = 300
# Declared 2026-12-05, before any reading was recorded (ADR 0022). A total is read somewhere
# inside its read, so with midpoint ticks each edge is placed within half its read's duration.
# A bracket whose two reads together exceed this share of its span is too uncertain: its stall
# fraction could be off by more than half that share, so it is not used.
MAX_READ_SHARE_OF_SPAN = 0.10
# Above 1 + this, a stall fraction cannot come from read timing allowed by the share above.
STALL_FRACTION_TOLERANCE = 0.05
NANOSECONDS_PER_MICROSECOND = 1_000
DEFAULT_CONTAINERS = {"ollama": "agentwatch-ollama-1", "vllm": "agentwatch-vllm-1"}
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
# Hosts whose port is the Docker host's own: only then can a local container serve it.
LOOPBACK_NAMES = frozenset({"localhost"})
SCOPE = (
    "PSI of the model server container's own cgroup (every process in the container), read "
    "just before and just after each model call; it includes any competing request the "
    "server handled during the call"
)
# Reader error codes (cgroup_reader_server) and the availability each one means.
READER_ERRORS = {"not_found": "unavailable", "psi_unsupported": "unsupported"}

Reading = tuple[float | None, str, str | None]
NANOSECONDS_PER_SECOND = 1_000_000_000


class ReadingUnavailable(Exception):
    """One reading could not be measured; `availability` says how, `reason` why."""

    def __init__(self, availability: str, reason: str, *, timed_out: bool = False):
        super().__init__(reason)
        self.availability = availability
        self.reason = reason[:MAX_REASON_TEXT]
        self.timed_out = timed_out


@dataclass(frozen=True)
class ModelServerCgroupSettings:
    """Where to read the model server's cgroup: the reader's base URL and the container."""

    reader_url: str
    container: str

    def __post_init__(self):
        parts = urlsplit(self.reader_url)
        if parts.scheme != "http" or not parts.hostname or parts.path.strip("/"):
            raise ValueError("The cgroup reader URL must be http://host:port with no path")
        container_name(self.container)


@dataclass(frozen=True)
class PressureReading:
    """One measured read: the cgroup it came from and its PSI totals in microseconds."""

    cgroup_id: int
    some_total_usec: float
    full_total_usec: float | None  # None: the file has no `full` line


def _total(fields: dict, kind: str) -> float | None:
    line = fields.get(kind)
    if line is None:
        return None
    if "total" not in line:
        raise ReadingUnavailable("malformed", f"cpu.pressure {kind} line has no total")
    value = line["total"]
    # float() accepts "nan" and "inf"; a total is a whole, non-negative count of microseconds.
    if not math.isfinite(value) or value < 0 or value != int(value):
        raise ReadingUnavailable("malformed", f"cpu.pressure {kind} total is not a whole count")
    return float(value)


def parse_reply(body: bytes, container_id: str) -> PressureReading:
    """A reader's 200 reply as a reading; ReadingUnavailable("malformed") if it is not one."""
    if len(body) > MAX_REPLY_BYTES:
        raise ReadingUnavailable(
            "malformed", f"reader reply is longer than {MAX_REPLY_BYTES} bytes"
        )
    try:
        reply = json.loads(body)
    except ValueError as error:
        raise ReadingUnavailable("malformed", "reader reply is not JSON") from error
    if not isinstance(reply, dict) or reply.get("container_id") != container_id:
        raise ReadingUnavailable("malformed", "reader reply is not for the requested container")
    cgroup_id, text = reply.get("cgroup_id"), reply.get("cpu_pressure")
    if type(cgroup_id) is not int or cgroup_id < 0 or not isinstance(text, str):
        raise ReadingUnavailable("malformed", "reader reply lacks a cgroup ID or cpu.pressure")
    try:
        fields = parse_pressure(text)
    except ValueError as error:
        raise ReadingUnavailable("malformed", "cpu.pressure is not PSI lines") from error
    some = _total(fields, "some")
    if some is None:
        raise ReadingUnavailable("malformed", "cpu.pressure has no some line")
    return PressureReading(cgroup_id, some, _total(fields, "full"))


def _timed_out(error: BaseException) -> bool:
    return isinstance(error, TimeoutError) or isinstance(
        getattr(error, "reason", None), TimeoutError
    )


def _reader_error(error: urllib.error.HTTPError) -> ReadingUnavailable:
    try:
        reply = json.loads(error.read(MAX_REPLY_BYTES))
    # A truncated or broken error body (IncompleteRead is an HTTPException) only loses the
    # reader's detail; the status still says the read failed.
    except (OSError, ValueError, http.client.HTTPException):
        reply = None
    code = reply.get("error") if isinstance(reply, dict) else None
    detail = reply.get("detail") if isinstance(reply, dict) else None
    availability = READER_ERRORS.get(code, "unavailable")
    described = f": {detail}" if isinstance(detail, str) else ""
    return ReadingUnavailable(availability, f"cgroup reader answered HTTP {error.code}{described}")


def fetch_pressure(reader_url: str, container_id: str, timeout_seconds: float) -> PressureReading:
    """GET one container's cgroup pressure from the reader, within the timeout."""
    url = f"{reader_url.rstrip('/')}/v1/containers/{container_id}/cpu.pressure"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            body = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as error:
        with error:
            raise _reader_error(error) from error
    # URLError, timeouts and connection resets are OSErrors; a broken reply is HTTPException.
    except (OSError, http.client.HTTPException) as error:
        raise ReadingUnavailable(
            "unavailable",
            f"cgroup reader did not answer ({type(error).__name__}: {error})",
            timed_out=_timed_out(error),
        ) from error
    return parse_reply(body, container_id)


def endpoint_host(endpoint: str) -> str | None:
    """The host a model endpoint URL names, lower case, or None when it names none."""
    try:
        return urlsplit(endpoint).hostname
    except ValueError:
        return None


def is_loopback_host(host: str | None) -> bool:
    if host is None:
        return False
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def endpoint_port(endpoint: str) -> int | None:
    """The TCP port a model endpoint URL reaches, or None when it names none."""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return None
    if port is not None:
        return port
    return {"http": 80, "https": 443}.get(parts.scheme)


def resolve_container(
    settings: ModelServerCgroupSettings, endpoint: str, run: Runner = subprocess.run
) -> dict:
    """The container's identity for this run, or why its cgroup cannot be tied to the endpoint.

    `status` is `resolved` only when the endpoint is on this host's loopback and `docker inspect`
    returned one running container with a full ID that publishes the endpoint's port where
    loopback reaches it. A remote endpoint is never resolved: a local container publishing the
    same port number is not the server the run calls.
    """
    host = endpoint_host(endpoint)
    base = {
        "container": settings.container,
        "endpoint_host": host,
        "endpoint_port": endpoint_port(endpoint),
    }
    if not is_loopback_host(host):
        reason = (
            f"the model endpoint's host ({host}) is not loopback, so no local container's "
            "cgroup can be tied to it"
        )
        return base | {"status": "unavailable", "reason": reason}
    inspected = inspect_container(settings.container, run)
    if inspected.executable is None:
        reason = "docker inspect failed: " + "; ".join(inspected.failures)
        return base | {"status": "unavailable", "reason": reason[:MAX_REASON_TEXT]}
    document = container_document(inspected.stdout)
    container_id = document.get("Id") if document is not None else None
    state = document.get("State") if document is not None else None
    if (
        not isinstance(container_id, str)
        or not CONTAINER_ID.fullmatch(container_id)
        or not isinstance(state, dict)
    ):
        reason = f"{inspected.executable}: docker inspect did not return one container's identity"
        return base | {"status": "unavailable", "reason": reason}
    published = published_ports(document)
    identity = base | {
        "executable": inspected.executable,
        "container_id": container_id,
        "started_at": state.get("StartedAt") if isinstance(state.get("StartedAt"), str) else None,
        "running": state.get("Running") if isinstance(state.get("Running"), bool) else None,
        "published_ports": published,
        "serves_endpoint": serves_port(published, base["endpoint_port"]),
    }
    if identity["running"] is not True:
        return identity | {"status": "unavailable", "reason": "the container is not running"}
    if identity["serves_endpoint"] is not True:
        reason = (
            f"the container does not publish the model endpoint's port "
            f"({base['endpoint_port']}) on loopback, so its cgroup is not the server this run calls"
        )
        return identity | {"status": "unavailable", "reason": reason}
    return identity | {"status": "resolved", "reason": None}


def stall_fraction(
    start: float, end: float, span_ns: int, read_seconds: tuple[float, float]
) -> tuple[float | None, float | None, str | None]:
    """(fraction, increase in us, why the fraction is null) for one counter's edge readings.

    The values are measured totals at two midpoint ticks `span_ns` apart; `read_seconds` are
    the two reads' durations. The increase is kept whenever the counter did not decrease.
    """
    if end < start:
        return None, None, "the counter decreased between the edges (a reset)"
    increase = end - start
    if span_ns <= 0:
        return None, increase, "the edges have no span"
    if sum(read_seconds) * NANOSECONDS_PER_SECOND > MAX_READ_SHARE_OF_SPAN * span_ns:
        return (
            None,
            increase,
            (f"the two reads took more than {MAX_READ_SHARE_OF_SPAN:.0%} of the span between them"),
        )
    fraction = increase * NANOSECONDS_PER_MICROSECOND / span_ns
    if fraction > 1 + STALL_FRACTION_TOLERANCE:
        return (
            None,
            increase,
            f"the stall fraction {fraction:.3f} exceeds 1 + {STALL_FRACTION_TOLERANCE}",
        )
    return fraction, increase, None


@dataclass(frozen=True)
class EdgeReading:
    """What one edge reading recorded, for the model call's local evidence."""

    tick_ns: int  # the midpoint of the read
    availability: str
    reason: str | None
    cgroup_id: int | None
    read_seconds: float | None  # None when no read was made (container not resolved)

    def as_dict(self) -> dict:
        return {
            "tick_ns": self.tick_ns,
            "availability": self.availability,
            "reason": self.reason,
            "cgroup_id": self.cgroup_id,
            "read_seconds": self.read_seconds,
        }


class ModelServerCpuProbe:
    """Reads the model server cgroup's PSI totals at a model call's start and end.

    `identity` is the run's `resolve_container` result. Without a resolved container every
    reading is emitted `unavailable` with the resolution's reason, and the reader is never
    called. Not thread-safe: one run's model calls are sequential.
    """

    def __init__(
        self,
        *,
        resource: ResourceRegistration,
        settings: ModelServerCgroupSettings,
        identity: dict,
        emit: Callable[[ResourceSample], None],
        run_id: UUID,
        task_id: str,
        clock: MonotonicClock,
        fetch: Callable[[str, str, float], PressureReading] = fetch_pressure,
    ):
        self.resource = resource
        self.settings = settings
        self.identity = identity
        self.emit = emit
        self.run_id = run_id
        self.task_id = task_id
        self.clock = clock
        self.fetch = fetch
        self._edge_wall: list[float] = []
        self._edge_thread_cpu: list[float] = []
        self._read_seconds: list[float] = []
        self._timeouts = 0
        self._availability: dict[str, dict[str, int]] = {}

    def _read(self) -> tuple[PressureReading | ReadingUnavailable, int, int | None]:
        """One read, between two ticks; the second tick is None when no read was made."""
        before = self.clock.tick()
        if self.identity.get("status") != "resolved":
            reason = f"model server container not resolved: {self.identity.get('reason')}"
            return ReadingUnavailable("unavailable", reason), before, None
        try:
            result = self.fetch(
                self.settings.reader_url, self.identity["container_id"], READ_TIMEOUT_SECONDS
            )
        except ReadingUnavailable as failure:
            result = failure
        return result, before, self.clock.tick()

    def _edge(self, start: EdgeReading | None) -> EdgeReading:
        """Take one reading and emit its records at the read's midpoint tick.

        `start` is the call's start reading, against which the end reading's cgroup is checked.
        """
        wall_started, cpu_started = time.monotonic_ns(), time.thread_time_ns()
        result, before, after = self._read()
        observed_at = self.clock.now()
        tick = before if after is None else before + (after - before) // 2
        read_seconds = None if after is None else (after - before) / NANOSECONDS_PER_SECOND
        if read_seconds is not None:
            self._read_seconds.append(read_seconds)
        cgroup_id = None
        try:
            if isinstance(result, ReadingUnavailable):
                self._timeouts += result.timed_out
                raise result
            measured = result
            cgroup_id = measured.cgroup_id
            if start is not None and start.cgroup_id is not None and cgroup_id != start.cgroup_id:
                raise ReadingUnavailable(
                    "unavailable",
                    "the model server's cgroup changed since this call's start reading "
                    "(the container restarted or was recreated during the call)",
                )
            full: Reading = (
                (measured.full_total_usec, "measured", None)
                if measured.full_total_usec is not None
                else (None, "unsupported", "cpu.pressure has no full line")
            )
            readings: list[Reading] = [(measured.some_total_usec, "measured", None), full]
        except ReadingUnavailable as failure:
            readings = [(None, failure.availability, failure.reason)] * 2
        readings.append(
            (None, "unavailable", "no read was made: the container was not resolved")
            if read_seconds is None
            else (read_seconds, "measured", None)
        )
        for (metric, unit), (value, availability, reason) in zip(
            MODEL_CALL_METRICS, readings, strict=True
        ):
            counts = self._availability.setdefault(metric, {})
            counts[availability] = counts.get(availability, 0) + 1
            self.emit(
                ResourceSample(
                    contract_version=CONTRACT_VERSION,
                    record_type="resource_sample",
                    run_id=self.run_id,
                    task_id=self.task_id,
                    sample_id=uuid4(),
                    resource_id=self.resource.resource_id,
                    service_id=self.resource.service_id,
                    resource_class=self.resource.resource_class,
                    observed_at=observed_at,
                    clock_id=self.clock.clock_id,
                    tick_ns=tick,
                    metric=metric,
                    unit=unit,
                    value=value,
                    availability=availability,
                    reason=reason,
                )
            )
        self._edge_wall.append((time.monotonic_ns() - wall_started) / NANOSECONDS_PER_SECOND)
        self._edge_thread_cpu.append((time.thread_time_ns() - cpu_started) / NANOSECONDS_PER_SECOND)
        _value, availability, reason = readings[0]
        return EdgeReading(tick, availability, reason, cgroup_id, read_seconds)

    def start(self) -> EdgeReading:
        """The reading just before a model call's step starts."""
        return self._edge(None)

    def end(self, start: EdgeReading) -> EdgeReading:
        """The reading just after the call's step ended; unavailable if the cgroup changed."""
        return self._edge(start)

    def summary(self) -> dict:
        walls, cpu, reads = self._edge_wall, self._edge_thread_cpu, self._read_seconds
        return {
            "status": "configured",
            "reader_url": self.settings.reader_url,
            "resource_id": self.resource.resource_id,
            "service_id": self.resource.service_id,
            "metrics": list(MODEL_CALL_METRIC_NAMES),
            "scope": SCOPE,
            "read_timeout_seconds": READ_TIMEOUT_SECONDS,
            "identity": self.identity,
            "readings": len(walls),
            "availability_counts": self._availability,
            # The reads alone, between their two ticks: what makes a bracket too wide to use.
            "read_latency": {
                "reads": len(reads),
                "timeouts": self._timeouts,
                "median_seconds": statistics.median(reads) if reads else None,
                "p95_seconds": p95(reads),
                "max_seconds": max(reads) if reads else None,
            },
            "read_cost": {
                "method": (
                    "monotonic wall and runner-thread CPU per edge reading: the ticks, the "
                    "reader request, record validation and the journal write"
                ),
                "wall_median_seconds": statistics.median(walls) if walls else None,
                "wall_max_seconds": max(walls) if walls else None,
                "wall_total_seconds": sum(walls),
                "thread_cpu_total_seconds": sum(cpu),
            },
        }


NOT_CONFIGURED = {
    "status": "not_configured",
    "reason": "No cgroup reader URL was given; the model server's cgroup was not read",
}
