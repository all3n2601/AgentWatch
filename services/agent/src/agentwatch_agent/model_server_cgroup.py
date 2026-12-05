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

Each reading is two ResourceSamples (`some`, `full`) of the model call's own inference
resource at one tick, taken just before the read. A reading that cannot be measured is still
emitted, with a reason, so an absent reading never looks like zero stall: `unavailable` when
the container could not be resolved, the reader did not answer, the cgroup is gone, or the
cgroup ID differs from the call's start reading (the container restarted during the call);
`unsupported` when the cgroup has no `cpu.pressure` or no `full` line; `malformed` when the
reply or the file cannot be parsed. No reading is taken for a call that never starts, and a
call ended by cancellation (closed later, at run end) has no end reading.
"""

import http.client
import json
import math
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
    inspect_container,
    published_ports,
    serves_port,
)

SOME_METRIC = ("inference.server_cgroup.cpu.psi.some.total_usec.v1", "microseconds")
FULL_METRIC = ("inference.server_cgroup.cpu.psi.full.total_usec.v1", "microseconds")
# Read together at both edges of every model call, in this order.
MODEL_CALL_COUNTER_METRICS = (SOME_METRIC, FULL_METRIC)
MODEL_CALL_COUNTER_NAMES = tuple(metric for metric, _unit in MODEL_CALL_COUNTER_METRICS)
# Two readings (start and end) per model call, each one record per metric.
RECORDS_PER_MODEL_CALL = 2 * len(MODEL_CALL_COUNTER_METRICS)
# A read sits on the model call's path (its queue at the start, the next step's at the end),
# so it is bounded tightly; the reader answers in about 0.5 ms on the WSL2 laptop.
READ_TIMEOUT_SECONDS = 0.2
MAX_REPLY_BYTES = 8192
MAX_REASON_TEXT = 300
DEFAULT_CONTAINERS = {"ollama": "agentwatch-ollama-1", "vllm": "agentwatch-vllm-1"}
CONTAINER_ID_LENGTH = 64
SCOPE = (
    "PSI of the model server container's own cgroup (every process in the container), read "
    "just before and just after each model call; it includes any competing request the "
    "server handled during the call"
)
# Reader error codes (cgroup_reader_server) and the availability each one means.
READER_ERRORS = {"not_found": "unavailable", "psi_unsupported": "unsupported"}

Reading = tuple[float | None, str, str | None]


class ReadingUnavailable(Exception):
    """One reading could not be measured; `availability` says how, `reason` why."""

    def __init__(self, availability: str, reason: str):
        super().__init__(reason)
        self.availability = availability
        self.reason = reason[:MAX_REASON_TEXT]


@dataclass(frozen=True)
class ModelServerCgroupSettings:
    """Where to read the model server's cgroup: the reader's base URL and the container."""

    reader_url: str
    container: str

    def __post_init__(self):
        parts = urlsplit(self.reader_url)
        if parts.scheme != "http" or not parts.hostname or parts.path.strip("/"):
            raise ValueError("The cgroup reader URL must be http://host:port with no path")
        if not self.container.strip():
            raise ValueError("The model server container name must be nonblank")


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


def _reader_error(error: urllib.error.HTTPError) -> ReadingUnavailable:
    try:
        reply = json.loads(error.read(MAX_REPLY_BYTES))
    except (OSError, ValueError):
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
            "unavailable", f"cgroup reader did not answer ({type(error).__name__}: {error})"
        ) from error
    return parse_reply(body, container_id)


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

    `status` is `resolved` only when `docker inspect` returned one running container with a full
    ID that publishes the endpoint's port where loopback reaches it.
    """
    base = {"container": settings.container, "endpoint_port": endpoint_port(endpoint)}
    inspected = inspect_container(settings.container, run)
    if inspected.executable is None:
        reason = "docker inspect failed: " + "; ".join(inspected.failures)
        return base | {"status": "unavailable", "reason": reason[:MAX_REASON_TEXT]}
    document = container_document(inspected.stdout)
    container_id = document.get("Id") if document is not None else None
    state = document.get("State") if document is not None else None
    if (
        not isinstance(container_id, str)
        or len(container_id) != CONTAINER_ID_LENGTH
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


@dataclass(frozen=True)
class EdgeReading:
    """What one edge reading recorded, for the model call's local evidence."""

    tick_ns: int
    availability: str
    reason: str | None
    cgroup_id: int | None
    read_wall_seconds: float

    def as_dict(self) -> dict:
        return {
            "tick_ns": self.tick_ns,
            "availability": self.availability,
            "reason": self.reason,
            "cgroup_id": self.cgroup_id,
            "read_wall_seconds": self.read_wall_seconds,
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
        self._read_wall: list[float] = []
        self._read_thread_cpu: list[float] = []
        self._availability: dict[str, dict[str, int]] = {}

    def _read(self) -> PressureReading:
        if self.identity.get("status") != "resolved":
            raise ReadingUnavailable(
                "unavailable",
                f"model server container not resolved: {self.identity.get('reason')}",
            )
        return self.fetch(
            self.settings.reader_url, self.identity["container_id"], READ_TIMEOUT_SECONDS
        )

    def _edge(self, start: EdgeReading | None) -> EdgeReading:
        """Take one reading at a fresh tick and emit both metrics; `start` checks the cgroup."""
        wall_started, cpu_started = time.monotonic_ns(), time.thread_time_ns()
        tick = self.clock.tick()
        observed_at = self.clock.now()
        cgroup_id = None
        try:
            measured = self._read()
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
        for (metric, unit), (value, availability, reason) in zip(
            MODEL_CALL_COUNTER_METRICS, readings, strict=True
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
        wall = (time.monotonic_ns() - wall_started) / 1e9
        self._read_wall.append(wall)
        self._read_thread_cpu.append((time.thread_time_ns() - cpu_started) / 1e9)
        _value, availability, reason = readings[0]
        return EdgeReading(tick, availability, reason, cgroup_id, wall)

    def start(self) -> EdgeReading:
        """The reading just before a model call's step starts."""
        return self._edge(None)

    def end(self, start: EdgeReading) -> EdgeReading:
        """The reading just after the call's step ended; unavailable if the cgroup changed."""
        return self._edge(start)

    def summary(self) -> dict:
        walls, cpu = self._read_wall, self._read_thread_cpu
        return {
            "status": "configured",
            "reader_url": self.settings.reader_url,
            "resource_id": self.resource.resource_id,
            "service_id": self.resource.service_id,
            "metrics": list(MODEL_CALL_COUNTER_NAMES),
            "scope": SCOPE,
            "read_timeout_seconds": READ_TIMEOUT_SECONDS,
            "identity": self.identity,
            "readings": len(walls),
            "availability_counts": self._availability,
            "read_cost": {
                "method": (
                    "monotonic wall and runner-thread CPU per edge reading: the reader request, "
                    "record validation and the journal write"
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
