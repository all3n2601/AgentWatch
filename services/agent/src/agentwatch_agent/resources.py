"""Sample the run's resources as live ResourceSamples, on one background thread.

Each probe reads one registered resource. CPU readers are shared with the worker's existing
sampler and GPU readings come from NVML. Every reading is emitted with an explicit
availability: macOS has no procfs or NVML, so it records `unsupported` rather than zero, and a
missing cgroup, device or counter stays distinct from a measured value. PSI is host-wide, the
cgroup counter covers the runner's whole cgroup and NVML describes the whole device, so none
of them is step-exclusive.
"""

import math
import statistics
import threading
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from agentwatch_sdk.live import ResourceRegistration, ResourceSample
from agentwatch_worker.nvml import NvmlDevice, NvmlError, NvmlUnavailable
from agentwatch_worker.sampler import discover_cgroup, read_cpu_stat, read_pressure

from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.config import CONTRACT_VERSION
from agentwatch_agent.stats import p90

PSI_METRIC = ("cpu.psi.some.avg10.v1", "percent")
THROTTLED_METRIC = ("cpu.cgroup.throttled_usec.v1", "microseconds")
PSI_TOTAL_METRIC = ("cpu.psi.some.total_usec.v1", "microseconds")
CGROUP_USAGE_METRIC = ("cpu.cgroup.usage_usec.v1", "microseconds")
CGROUP_PSI_TOTAL_METRIC = ("cpu.cgroup.psi.some.total_usec.v1", "microseconds")
GPU_UTILIZATION_METRIC = ("gpu.nvml.utilization.gpu.v1", "percent")
GPU_MEMORY_UTILIZATION_METRIC = ("gpu.nvml.utilization.memory.v1", "percent")
GPU_MEMORY_USED_METRIC = ("gpu.nvml.memory.used_bytes.v1", "bytes")
GPU_POWER_METRIC = ("gpu.nvml.power.usage_watts.v1", "watts")
GPU_SM_CLOCK_METRIC = ("gpu.nvml.clock.sm_mhz.v1", "megahertz")
# The first two keep their original order, so sampled_metrics stays a stable prefix.
CPU_METRICS = (
    PSI_METRIC,
    THROTTLED_METRIC,
    PSI_TOTAL_METRIC,
    CGROUP_USAGE_METRIC,
    CGROUP_PSI_TOTAL_METRIC,
)
# Cumulative counters: their increase across a window is the measurement, and any decrease
# is a reset (no delta), never negative load.
COUNTER_METRICS = frozenset(
    metric
    for metric, _ in (
        THROTTLED_METRIC,
        PSI_TOTAL_METRIC,
        CGROUP_USAGE_METRIC,
        CGROUP_PSI_TOTAL_METRIC,
    )
)
GPU_METRICS = (
    GPU_UTILIZATION_METRIC,
    GPU_MEMORY_UTILIZATION_METRIC,
    GPU_MEMORY_USED_METRIC,
    GPU_POWER_METRIC,
    GPU_SM_CLOCK_METRIC,
)
# A gap this many declared intervals long means a round was late. The sampler then takes the
# overdue rounds back to back (gaps under EARLY_ROUND_FACTOR), so late rounds are bunched,
# not lost: missed rounds come from the span, not from the late gaps.
LATE_ROUND_FACTOR = 1.5
EARLY_ROUND_FACTOR = 0.5
Reading = tuple[float | None, str, str | None]
MetricReading = tuple[tuple[str, str], Reading]


class Probe(Protocol):
    resource: ResourceRegistration
    metrics: tuple[tuple[str, str], ...]
    scope: str

    def read(self) -> list[MetricReading]: ...
    def describe(self) -> dict: ...
    def close(self) -> None: ...


PSI_UNSUPPORTED: Reading = (None, "unsupported", "CPU PSI is not exposed by this kernel")
NO_PROCFS: Reading = (None, "unsupported", "procfs is not available on this platform")
NO_CGROUP: Reading = (None, "unavailable", "cgroup v2 membership was not found")
CGROUP_PSI_UNSUPPORTED: Reading = (
    None,
    "unsupported",
    "cgroup cpu.pressure does not exist (PSI is not enabled for cgroups)",
)


def _pressure(path: Path, name: str, missing: Reading) -> tuple[dict | None, Reading | None]:
    """The `some` line of a PSI file, or the reading that explains why it is unusable."""
    try:
        return read_pressure(path)["some"], None
    except FileNotFoundError:
        return None, missing
    except OSError as error:
        return None, (None, "unavailable", f"{name} could not be read ({type(error).__name__})")
    except (ValueError, KeyError):
        return None, (None, "malformed", f"{name} did not contain a numeric some line")


def _cpu_stat(stat_path: Path) -> tuple[dict | None, Reading | None]:
    try:
        return read_cpu_stat(stat_path), None
    except FileNotFoundError:
        reason = "cgroup cpu.stat does not exist (CPU controller disabled)"
        return None, (None, "unavailable", reason)
    except OSError as error:
        reason = f"cgroup cpu.stat could not be read ({type(error).__name__})"
        return None, (None, "unavailable", reason)
    except ValueError:
        return None, (None, "malformed", "cgroup cpu.stat was not key/integer lines")


def _field(
    fields: dict | None,
    failure: Reading | None,
    key: str,
    name: str,
    *,
    absent: str = "malformed",
    maximum: float | None = None,
) -> Reading:
    if fields is None:
        return failure
    if key not in fields:
        return None, absent, f"{name} has no {key} field"
    value = fields[key]
    # float() accepts "nan" and "inf", which compare false against both bounds.
    if not math.isfinite(value) or value < 0 or (maximum is not None and value > maximum):
        bounds = f"0-{maximum:g}" if maximum is not None else "nonnegative"
        return None, "malformed", f"{name} {key} was outside {bounds}"
    return float(value), "measured", None


def cpu_readings(proc: Path, stat_path: Path | None) -> list[MetricReading]:
    """One round of CPU readings; each file is read once and yields all of its metrics."""
    if not proc.is_dir():
        return [(metric, NO_PROCFS) for metric in CPU_METRICS]
    host, host_failure = _pressure(proc / "pressure/cpu", "CPU PSI", PSI_UNSUPPORTED)
    if stat_path is None:
        stat, stat_failure = None, NO_CGROUP
        group, group_failure = None, NO_CGROUP
    else:
        stat, stat_failure = _cpu_stat(stat_path)
        group, group_failure = _pressure(
            stat_path.parent / "cpu.pressure", "cgroup CPU PSI", CGROUP_PSI_UNSUPPORTED
        )
    # A counter the controller does not provide is unavailable, not a malformed file.
    return [
        (PSI_METRIC, _field(host, host_failure, "avg10", "CPU PSI some", maximum=100)),
        (
            THROTTLED_METRIC,
            _field(stat, stat_failure, "throttled_usec", "cgroup cpu.stat", absent="unavailable"),
        ),
        (PSI_TOTAL_METRIC, _field(host, host_failure, "total", "CPU PSI some")),
        (
            CGROUP_USAGE_METRIC,
            _field(stat, stat_failure, "usage_usec", "cgroup cpu.stat", absent="unavailable"),
        ),
        (CGROUP_PSI_TOTAL_METRIC, _field(group, group_failure, "total", "cgroup CPU PSI some")),
    ]


class CpuProbe:
    metrics = CPU_METRICS
    scope = (
        "host CPU PSI (whole kernel; in WSL2 the whole VM); cgroup v2 usage, throttling and "
        "PSI of the runner's own cgroup, which includes its test subprocesses"
    )

    def __init__(
        self,
        resource: ResourceRegistration,
        proc: Path = Path("/proc"),
        cgroup_root: Path = Path("/sys/fs/cgroup"),
    ):
        self.resource = resource
        self.proc = proc
        self.stat_path = discover_cgroup(proc, cgroup_root)

    def read(self) -> list[MetricReading]:
        return cpu_readings(self.proc, self.stat_path)

    def describe(self) -> dict:
        return {"cgroup_found": self.stat_path is not None}

    def close(self) -> None:
        pass


def _nvml_failure(error: NvmlError) -> Reading:
    return None, "unsupported" if error.not_supported else "unavailable", str(error)


def _percent(value: int, name: str) -> Reading:
    if not 0 <= value <= 100:
        return None, "malformed", f"NVML {name} was outside 0-100 percent"
    return float(value), "measured", None


class GpuProbe:
    """Whole-device NVML gauges for one GPU index; the device is opened once, on creation.

    If NVML cannot be opened, every round still emits each metric with the opening failure
    as its reason, so an absent GPU never looks like an idle one.
    """

    metrics = GPU_METRICS
    scope = "one whole NVIDIA device through NVML, every process on it; not per process"

    def __init__(
        self,
        resource: ResourceRegistration,
        open_device: Callable[[], NvmlDevice] = NvmlDevice.open,
    ):
        self.resource = resource
        self.device: NvmlDevice | None = None
        self.unavailable: Reading | None = None
        try:
            self.device = open_device()
        except NvmlUnavailable as error:
            availability = "unsupported" if error.unsupported else "unavailable"
            self.unavailable = (None, availability, str(error))

    def read(self) -> list[MetricReading]:
        if self.device is None:
            return [(metric, self.unavailable) for metric in self.metrics]
        readings: list[MetricReading] = []
        try:
            gpu, memory = self.device.utilization_percent()
            utilization = (_percent(gpu, "GPU utilization"), _percent(memory, "memory utilization"))
        except NvmlError as error:
            utilization = (_nvml_failure(error),) * 2
        readings += zip((GPU_UTILIZATION_METRIC, GPU_MEMORY_UTILIZATION_METRIC), utilization)
        try:
            used, total = self.device.memory_bytes()
            memory_reading: Reading = (
                (float(used), "measured", None)
                if used <= total
                else (None, "malformed", "NVML memory used exceeded total memory")
            )
        except NvmlError as error:
            memory_reading = _nvml_failure(error)
        readings.append((GPU_MEMORY_USED_METRIC, memory_reading))
        for metric, read in (
            (GPU_POWER_METRIC, self.device.power_watts),
            (GPU_SM_CLOCK_METRIC, self.device.sm_clock_mhz),
        ):
            try:
                readings.append((metric, (float(read()), "measured", None)))
            except NvmlError as error:
                readings.append((metric, _nvml_failure(error)))
        return readings

    def describe(self) -> dict:
        if self.device is None:
            _, availability, reason = self.unavailable
            return {"device": None, "availability": availability, "reason": reason}
        identity = self.device.identity
        return {
            "device": {
                "index": identity.index,
                "device_count": identity.device_count,
                "name": identity.name,
                "driver_version": identity.driver_version,
                "memory_total_bytes": identity.memory_total_bytes,
            },
            "availability": "measured",
            "reason": None,
        }

    def close(self) -> None:
        if self.device is not None:
            self.device.close()


def interval_summary(ticks_ns: list[int], declared_seconds: float) -> dict:
    """Achieved gaps between consecutive sampling rounds, against the declared interval.

    `missed_rounds` is the rounds the declared cadence expects over the sampled span (first
    to last round, inclusive) minus the rounds taken. Rounds taken late and bunched together
    afterwards are counted as late and early, not missed.
    """
    gaps = [(b - a) / 1e9 for a, b in pairwise(ticks_ns)]
    declared_ns = round(declared_seconds * 1e9)
    expected = (ticks_ns[-1] - ticks_ns[0]) // declared_ns + 1 if ticks_ns else 0
    return {
        "sample_rounds": len(ticks_ns),
        "observed_interval_median_seconds": statistics.median(gaps) if gaps else None,
        "observed_interval_p90_seconds": p90(gaps),
        "observed_interval_max_seconds": max(gaps) if gaps else None,
        "late_rounds": sum(gap > LATE_ROUND_FACTOR * declared_seconds for gap in gaps),
        "early_rounds": sum(gap < EARLY_ROUND_FACTOR * declared_seconds for gap in gaps),
        "expected_rounds": expected,
        "missed_rounds": max(expected - len(ticks_ns), 0),
    }


# How long stopping waits for the sampling thread to finish its in-flight round.
STOP_JOIN_TIMEOUT_SECONDS = 10


def _final_round_not_taken(reason: str) -> dict:
    return {
        "status": "not_taken",
        "reason": reason,
        "ticks": [],
        "seconds_after_last_scheduled_round": None,
    }


class ResourceSampler:
    """One sampling thread for every probe, at a fixed cadence, measuring its own cost.

    Stopping takes one final round of every probe on the stopping thread, after the sampling
    thread has ended and before the probes close. Callers stop the sampler only after every
    step has reached its terminal event and before the run's close is recorded, so every step
    has a reading at or after its finish. The final round emits the same records as any other
    round, but it is not on the declared cadence: the interval statistics exclude it, and
    `final_round` reports it (each probe's tick, and the gap after the last scheduled round).
    """

    def __init__(
        self,
        emit: Callable[[ResourceSample], None],
        *,
        run_id: UUID,
        task_id: str,
        clock: MonotonicClock,
        probes: list[Probe],
        interval_seconds: float,
    ):
        self.emit = emit
        self.run_id = run_id
        self.task_id = task_id
        self.clock = clock
        self.probes = probes
        self.interval_seconds = interval_seconds
        # Scheduled rounds only: the cadence the interval statistics judge.
        self._round_ticks: list[int] = []
        # Every round read, scheduled and final: the sampler's own cost.
        self._round_wall_ns: list[int] = []
        self._round_thread_cpu_ns: list[int] = []
        self._availability: dict[str, dict[str, int]] = {}
        self._final_round: dict | None = None
        self._stop = threading.Event()
        self._stop_lock = threading.Lock()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="resource-sampler", daemon=True)
        self.error: BaseException | None = None

    def _read_round(self, probe_ticks: list[dict]) -> None:
        """Read every probe once and emit its readings, appending each probe's tick."""
        for probe in self.probes:
            # Each probe gets its own tick, taken just before it reads.
            tick = self.clock.tick()
            observed_at = self.clock.now()
            probe_ticks.append(
                {
                    "resource_id": probe.resource.resource_id,
                    "service_id": probe.resource.service_id,
                    "clock_id": self.clock.clock_id,
                    "tick_ns": tick,
                }
            )
            for (metric, unit), (value, availability, reason) in probe.read():
                counts = self._availability.setdefault(metric, {})
                counts[availability] = counts.get(availability, 0) + 1
                self.emit(
                    ResourceSample(
                        contract_version=CONTRACT_VERSION,
                        record_type="resource_sample",
                        run_id=self.run_id,
                        task_id=self.task_id,
                        sample_id=uuid4(),
                        resource_id=probe.resource.resource_id,
                        service_id=probe.resource.service_id,
                        resource_class=probe.resource.resource_class,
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

    def _record_cost(self, wall_started: int, cpu_started: int) -> None:
        # The round's cost includes reading, record validation and the journal write in emit.
        self._round_wall_ns.append(time.monotonic_ns() - wall_started)
        self._round_thread_cpu_ns.append(time.thread_time_ns() - cpu_started)

    def sample_once(self) -> None:
        """One scheduled round, counted in the interval statistics."""
        wall_started, cpu_started = time.monotonic_ns(), time.thread_time_ns()
        probe_ticks: list[dict] = []
        self._read_round(probe_ticks)
        self._round_ticks.append(probe_ticks[0]["tick_ns"] if probe_ticks else None)
        self._record_cost(wall_started, cpu_started)

    def _take_final_round(self) -> dict:
        wall_started, cpu_started = time.monotonic_ns(), time.thread_time_ns()
        probe_ticks: list[dict] = []
        try:
            self._read_round(probe_ticks)
        except BaseException as error:
            self._final_round = {
                "status": "failed",
                "reason": f"The final round raised {type(error).__name__}",
                # The probes read before the failure; some of their records were emitted.
                "ticks": probe_ticks,
                "seconds_after_last_scheduled_round": None,
            }
            # An interrupt (KeyboardInterrupt) propagates; anything else is reported like a
            # failed scheduled round, and the caller fails the run on `error`.
            if not isinstance(error, Exception):
                raise
            self.error = error
            return self._final_round
        self._record_cost(wall_started, cpu_started)
        previous = self._round_ticks[-1] if self._round_ticks else None
        first = probe_ticks[0]["tick_ns"] if probe_ticks else None
        return {
            "status": "taken",
            "reason": None,
            "ticks": probe_ticks,
            "seconds_after_last_scheduled_round": (
                (first - previous) / 1e9 if first is not None and previous is not None else None
            ),
        }

    def _run(self) -> None:
        next_due = time.monotonic()
        while not self._stop.is_set():
            try:
                self.sample_once()
            # Re-raised by the runner, so sampling never stops silently.
            except Exception as error:  # noqa: BLE001
                self.error = error
                return
            # Schedule against a fixed cadence so slow readings do not accumulate drift.
            next_due += self.interval_seconds
            self._stop.wait(max(next_due - time.monotonic(), 0))

    def __enter__(self):
        self._thread.start()
        return self

    def stop(self) -> None:
        """End the sampling thread, take the final round and close the probes, once.

        No final round is taken when the thread failed (its error already decides the run)
        or is still reading: a probe must not be read or closed under an in-flight read.
        """
        with self._stop_lock:
            if self._stopped:
                return
            self._stopped = True
        self._stop.set()
        started = self._thread.ident is not None
        if started:
            self._thread.join(timeout=STOP_JOIN_TIMEOUT_SECONDS)
            if self._thread.is_alive():
                self._final_round = _final_round_not_taken(
                    f"The sampling thread did not stop within {STOP_JOIN_TIMEOUT_SECONDS} s"
                )
                return
        try:
            if not started:
                self._final_round = _final_round_not_taken("Sampling never started")
            elif self.error is not None:
                self._final_round = _final_round_not_taken("The sampling thread had failed")
            else:
                self._final_round = self._take_final_round()
        # Even when the final round is interrupted, every probe closes, once.
        finally:
            for probe in self.probes:
                probe.close()

    def __exit__(self, *_):
        self.stop()

    def summary(self) -> dict:
        """Declared versus achieved sampling and the sampler's own cost, for evidence."""
        ticks = self._round_ticks
        walls = [ns / 1e9 for ns in self._round_wall_ns]
        cpu = [ns / 1e9 for ns in self._round_thread_cpu_ns]
        span = (ticks[-1] - ticks[0]) / 1e9 if len(ticks) > 1 else None
        return {
            "declared_interval_seconds": self.interval_seconds,
            # Scheduled rounds only; the final round is reported under `final_round`.
            **interval_summary(ticks, self.interval_seconds),
            # Every round read in full, scheduled and final. A final round that failed partway
            # is not counted here, but the readings it took are in the availability counts.
            "rounds_read": len(walls),
            # None until the sampler is stopped.
            "final_round": self._final_round,
            "availability_counts": self._availability,
            "resources": [
                {
                    "resource_id": probe.resource.resource_id,
                    "resource_class": probe.resource.resource_class,
                    "metrics": [metric for metric, _ in probe.metrics],
                    "scope": probe.scope,
                }
                | probe.describe()
                for probe in self.probes
            ],
            "round_cost": {
                "method": (
                    "monotonic wall and reading-thread CPU per round read: the sampler thread "
                    "for scheduled rounds, the stopping thread for the final round"
                ),
                "wall_median_seconds": statistics.median(walls) if walls else None,
                "wall_max_seconds": max(walls) if walls else None,
                "thread_cpu_median_seconds": statistics.median(cpu) if cpu else None,
                "thread_cpu_total_seconds": sum(cpu),
                # Share of one core the scheduled rounds used over their span; the last
                # scheduled round and the final round end after the span does.
                "thread_cpu_fraction_of_span": sum(cpu[: len(ticks) - 1]) / span if span else None,
            },
        }
