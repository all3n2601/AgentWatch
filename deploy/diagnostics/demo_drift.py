"""Synthetic drift demo: post short live runs whose step-features-v2 inputs follow a model's
training reference (`--phase baseline`) or have their timings pushed far above it
(`--phase shifted`), so the drift check of `deploy/model-monitor` can be shown going from ok to
breach on the candidate lane.

SYNTHETIC DATA. Every run this script posts is fabricated for a demo and is never recorded
evidence. Each one is marked three ways in its registration: task id `agentwatch-demo-synthetic`,
model label `synthetic-drift-demo`, and the configuration digest SYNTHETIC_CONFIGURATION_DIGEST
(the SHA-256 of SYNTHETIC_CONFIGURATION). The live registration (`RunCreate`) has no metadata
field and refuses unknown keys, so the model label stands in for a `synthetic: true` marker.

Targets: only the candidate Cloud Run service over https at its one registered host,
CANDIDATE_HOST (no port, userinfo or path; tagged revision URLs are other hosts and are refused),
or a loopback worker. The host is pinned exactly, not matched by service name: a Cloud Run
hostname's hash does not name a project, so a service of the same name in another project would
otherwise receive the candidate's platform token. The production service is refused by name, as
is any other host, before any network call. The token is read from the environment variable
named by `--token-env`; it is never accepted on the command line and never printed, and no
proxy from the environment is ever used.

The reference is `reference-stats.json` (`reference-stats-v1`, built by
`agentwatch_model.reference_stats`); see `load_reference` for the fields this script reads. Only
step-features-v2 references are supported (the candidate lane's model, m-008af1ca3879): v3 and
v5 add model-server, GPU and host-context telemetry this script does not generate.

What is posted. Each run registers one `cpu_sandbox` resource, declares a sampling interval of
SAMPLING_INTERVAL_SECONDS and holds STEPS_PER_RUN completed `tool` steps on one clock, with
resource samples of the five CPU metrics step-features-v2 reads. Every value is drawn from the
reference: a numeric input's measured readings are spread over its bins in proportion to the
training shares (inner bins strictly inside (c[i-1], c[i]], the outer bins within one bin width
of the first and last edge), and its missing share is posted as steps without that reading.

- `queue_seconds`, `execution_seconds`: submitted, started and finished ticks. The two are drawn
  from their own bins and then paired (a bounded, seeded swap search) so that
  `duration_seconds` (their sum) and `queue_fraction` (queue over duration) also follow their
  bins.
- `cpu_seconds`: the completed event's `cpu_seconds` on its measured share of the steps, the
  largest CPU times on the longest steps; null, with null `cpu_scope`, on the others.
- `telemetry_sample_count`: that many `cpu.psi.some.avg10.v1` and `cpu.cgroup.throttled_usec.v1`
  readings inside the step's window, on the step's resource. A step with none is not attached to
  the resource. `cpu_pressure_max_avg10` is the avg10 value of those readings (drawn from its
  bins), so `cpu_pressure_available` is true exactly on the steps with a reading;
  `cgroup_throttled_usec_delta` (0, from a flat counter) and `cgroup_available` need two.
- `telemetry_coverage`: readings over whole declared intervals in the execution, so it exists
  only on attached steps at least one interval long; its present share picks how many attached
  steps are that long.
- `cpu_psi_stall_fraction`, `cgroup_psi_stall_fraction`, `cgroup_cpu_usage_rate`,
  `cpu_window_seconds`: the three cumulative counters (`cpu.psi.some.total_usec.v1`,
  `cpu.cgroup.psi.some.total_usec.v1`, `cpu.cgroup.usage_usec.v1`) read just before the start and
  just after the finish. The bracket's length is drawn from `cpu_window_seconds` and paired by
  rank with the execution time (a bracket always covers its step); each counter's gain is its
  drawn rate times that length. On the window's missing share of the steps the opening reading
  is posted `unavailable` with a reason, which leaves all four null.
- `workload_iterations`, `tests_per_step` and `worker_capacity` are never measured live (always
  missing), as in the candidate's training rows.

Shifted posts the same samples (the same seeded draws and the same steps attached, counted and
bracketed) with the timings pushed above their top edges: queue, execution and CPU time between
2 and 3 times the span cm - c1 above cm, so duration too. Side effects follow from the timings and
are not hidden: `queue_fraction` moves with the new queue and execution times, a bracket must
still cover its step so `cpu_window_seconds` grows with the execution, and `telemetry_coverage`
appears on every attached step once all executions exceed one interval.

Before any request, the planned runs' feature rows are computed with `agentwatch_features` (v2).
The baseline those runs come from (the shifted phase's too) must follow the reference: every drawn
input's bin counts, missing count included, may differ from the reference's allocation
(`allocate(shares, n)`) by at most ALLOCATION_TOLERANCE readings per bin, or the script refuses
and names the inputs, with how many brackets were lengthened to cover their step and how many
attached steps had to fall back to a long execution. The planned runs are then scored offline
exactly as the monitor scores live rows (`deploy/model-monitor/run.py`'s `drift_request` specs,
`agentwatch_worker.drift.bin_counts`, then `deploy/model-monitor/decide.py` under drift-v1.toml),
and the per-feature PSI of these runs alone and that verdict are printed. Finally the worker's
`GET /v1/live/attribution/model` must report a loaded pair (state ready_promoted or
ready_not_promoted) whose `classifier_sha256` is the reference's, computing the reference's
feature version, or nothing is posted.

ACCEPTANCE CRITERION, declared on 2026-12-07 before the result was evaluated and not to be changed
afterwards: with the candidate lane's reference (`attribution-reference` m-008af1ca3879,
step-features-v2) and `deploy/model-monitor/drift-v1.toml` unchanged, scoring the posted payloads
with `agentwatch_features` v2, then `agentwatch_worker.drift` binning, then
`deploy/model-monitor/decide.py` gives verdict `ok` for 25 baseline runs, and `breach` for those 25
baseline runs plus 25 shifted runs in the same window. tests/test_demo_drift.py checks the same
criterion on a small v2 fixture reference, and on the real file when AGENTWATCH_DEMO_REFERENCE
names it.

For the monitor (drift-v1): it needs at least 500 completed steps from at least 10 closed runs in
its 24 h window and reads the newest 200 runs. At STEPS_PER_RUN steps a run, `--runs 25` is
exactly 500 steps, so one lost run would leave the check `insufficient_data`: use `--runs 30` or
more. It counts every closed run in the window, baseline runs included.

A cold candidate (scaled to zero) can take longer than REQUEST_TIMEOUT_SECONDS to answer its first
request, which the script reports as a transport failure before anything is posted: warm it up
(for example with a read of the model status) and rerun. For a local demo against a loopback
worker, use a throwaway database: the runs it posts are synthetic and stay in it.

Usage: AGENTWATCH_CANDIDATE_TOKEN=... uv run python deploy/diagnostics/demo_drift.py \\
           --worker-url https://agentwatch-worker-candidate-wpszzd7ura-uc.a.run.app \\
           --token-env AGENTWATCH_CANDIDATE_TOKEN --reference reference-stats.json \\
           --phase baseline --runs 30
"""

import argparse
import hashlib
import importlib.util
import ipaddress
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from http.client import HTTPMessage
from itertools import pairwise
from pathlib import Path
from types import ModuleType
from typing import IO, Any, Literal, NoReturn
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from agentwatch_attribution.inputs import INPUTS_BY_FEATURE_VERSION
from agentwatch_features import FEATURE_VERSION_V2, FeatureRowV2, compute_feature_rows_v2
from agentwatch_features.live import PSI_METRIC, THROTTLED_METRIC
from agentwatch_features.live_v2 import COUNTER_FEATURES, COUNTER_METRICS
from agentwatch_sdk.attribution import ModelStatusView
from agentwatch_sdk.client import API_KEY_PATTERN
from agentwatch_sdk.live import (
    METRICS,
    BatchResult,
    ChangeResult,
    CreateResult,
    LiveBatch,
    ResourceRegistration,
    ResourceSample,
    ResponseModel,
    RunChange,
    RunCreate,
    StepEvent,
)
from agentwatch_worker.attribution import model_input_row
from agentwatch_worker.drift import FeatureSpec, bin_counts
from pydantic import ValidationError

Phase = Literal["baseline", "shifted"]
Record = StepEvent | ResourceSample
# (url, body, headers, timeout seconds) -> (HTTP status, body text)
Post = Callable[[str, bytes, Mapping[str, str], float], tuple[int, str]]
# (url, headers, timeout seconds) -> (HTTP status, body text), as deploy/model-deploy/smoke.py
Fetch = Callable[[str, Mapping[str, str], float], tuple[int, str]]

CONTRACT_VERSION = "live-contracts-v1"
TASK_ID = "agentwatch-demo-synthetic"
MODEL_LABEL = "synthetic-drift-demo"
SYNTHETIC_CONFIGURATION = (
    "agentwatch-demo-synthetic drift demo v1: synthetic step timings, never recorded evidence"
)
SYNTHETIC_CONFIGURATION_DIGEST = hashlib.sha256(SYNTHETIC_CONFIGURATION.encode()).hexdigest()
CLOCK_ID = "agentwatch-demo-synthetic-clock"
RESOURCE_ID = "agentwatch-demo-synthetic-sandbox"
SERVICE_ID = "agentwatch-demo-synthetic-sampler"
RESOURCE_CLASS = "cpu_sandbox"
UNAVAILABLE_REASON = "synthetic demo: reading withheld to reproduce the training missing share"
STEP_TYPE = "tool"
STEP_ID_PREFIX = "demo"

MAX_RUNS = 50
STEPS_PER_RUN = 20
EVENTS_PER_STEP = 3  # queued, running, completed
# live-contracts-v1's LiveBatch bound. A run's records are split between steps, never inside one.
MAX_BATCH_RECORDS = 256
REQUEST_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 1_000_000
MAX_REFERENCE_BYTES = 4_000_000
NANOSECONDS_PER_SECOND = 1_000_000_000
NANOSECONDS_PER_MICROSECOND = 1_000
# The training runs sampled every 0.25 s (step-features-v5's WINDOW_MARGIN_NS notes the same).
SAMPLING_INTERVAL_SECONDS = 0.25
SAMPLING_INTERVAL_NS = round(SAMPLING_INTERVAL_SECONDS * NANOSECONDS_PER_SECOND)
# Ticks start one second in; steps are a second apart, which no drawn queue time reaches.
TICK_ORIGIN_NS = NANOSECONDS_PER_SECOND
STEP_GAP_NS = NANOSECONDS_PER_SECOND
# A bracket is at least this much longer than its step, so both readings lie outside it.
MIN_BRACKET_SLACK_NS = 2_000
# The counters' first readings (microseconds), and the flat throttling counter's value.
COUNTER_ORIGIN_USEC = 1_000_000.0
THROTTLED_USEC = 0.0
MAX_PRESSURE_PERCENT = 100.0  # cpu.psi.some.avg10.v1's registered maximum
# A fixed seed: the same reference and run count always give the same runs.
RANDOM_SEED = 20261207
# Drawn values stay this share of a bin's width away from both of its edges.
BIN_MARGIN = 0.1
SHIFT_MIN_SPANS = 2.0
SHIFT_MAX_SPANS = 3.0
# Swap attempts per step when pairing queue and execution times.
PAIRING_SWAPS_PER_STEP = 200

REFERENCE_VERSION = "reference-stats-v1"
SUPPORTED_FEATURE_VERSION = FEATURE_VERSION_V2
MONITOR = Path(__file__).resolve().parents[1] / "model-monitor"
DRIFT_THRESHOLDS = MONITOR / "drift-v1.toml"
MODEL_STATUS_PATH = "/v1/live/attribution/model"
# Readings per bin (the missing count included) by which a planned baseline input may differ from
# the reference's allocation. This is a guard derived from observation, NOT the declared acceptance
# criterion: it was set after the fact from the worst case seen on the candidate lane's reference
# (m-008af1ca3879), which is at most one reading off at 10 to 30 runs and queue_fraction two off at
# 50. It only refuses a baseline that has plainly stopped following its reference; the acceptance
# criterion in the module docstring is what decides whether the demo works.
ALLOCATION_TOLERANCE = 2
# The numeric inputs whose bins this script draws from; each must be in the reference.
DRAWN_INPUTS = (
    "queue_seconds",
    "execution_seconds",
    "duration_seconds",
    "queue_fraction",
    "cpu_seconds",
    "telemetry_sample_count",
    "telemetry_coverage",
    "cpu_pressure_max_avg10",
    "cpu_window_seconds",
    *COUNTER_FEATURES,
)
# A value for a drawn input whose reference has no edges: one bin, which every value falls in.
# load_reference refuses a single edge for the inputs drawn from bins (BIN_DRAWN_INPUTS), where a
# fixed value could fall on the wrong side of it.
FIXED_VALUES = {
    "queue_seconds": 0.0005,
    "execution_seconds": 0.1,
    "cpu_seconds": 0.05,
    "telemetry_sample_count": 0,
    "cpu_pressure_max_avg10": 5.0,
    "cpu_window_seconds": 0.25,
    "cpu_psi_stall_fraction": 0.05,
    "cgroup_psi_stall_fraction": 0.01,
    "cgroup_cpu_usage_rate": 0.2,
}
TIMING_INPUTS = ("queue_seconds", "execution_seconds", "duration_seconds")
# Inputs drawn value by value from their bins; a single edge leaves an open bin with no width.
BIN_DRAWN_INPUTS = (
    "queue_seconds",
    "execution_seconds",
    "cpu_seconds",
    "cpu_pressure_max_avg10",
    "cpu_window_seconds",
    *COUNTER_FEATURES,
)

# The only non-loopback hosts this script names. The candidate's is the one host that may receive
# its platform token; the production host is listed only to refuse it with a clear message.
CANDIDATE_HOST = "agentwatch-worker-candidate-wpszzd7ura-uc.a.run.app"
PRODUCTION_HOST = "agentwatch-worker-wpszzd7ura-uc.a.run.app"
LOOPBACK_NAMES = frozenset({"localhost"})
TOKEN_ENV_PATTERN = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")

EXIT_FAILED = 1
EXIT_USAGE = 2
HTTP_HINTS = {
    400: "the worker could not parse the body",
    401: "the worker rejected the token; check that the variable holds this service's token",
    403: "the token may not use this route, or its enterprise is suspended",
    404: "the run or route does not exist on this worker; check --worker-url",
    408: "the body upload timed out; retry",
    409: "an identity or lifecycle conflict; rerun to start new runs",
    413: "the body is larger than the worker accepts",
    422: "the worker refused the payload; its live contract may differ from this script's SDK",
    503: "the worker's database is unavailable or timed out; retry later",
}


class DemoError(Exception):
    """A refusal or failure with a message safe to print: it never holds the token."""


class TransportError(DemoError):
    """A request whose outcome is unknown: it may or may not have reached the worker."""


@dataclass(frozen=True)
class NumericBins:
    edges: tuple[float, ...]
    shares: tuple[float, ...]
    missing_share: float

    @property
    def has_range(self) -> bool:
        return len(self.edges) >= 2

    @property
    def top_bin(self) -> int:
        return len(self.edges)

    def bin_of(self, value: float) -> int:
        # The reference builder's rule (numpy searchsorted side="left"): an edge is in the lower bin.
        return bisect_left(self.edges, value)


@dataclass(frozen=True)
class Reference:
    feature_version: str
    model_identity: str | None
    numeric: Mapping[str, NumericBins]
    document: Mapping[str, Any]  # the validated file, as the monitor's decide() reads it

    def bins(self, name: str) -> NumericBins:
        return self.numeric[name]


def finite_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def numeric_entry(name: str, entry: Mapping[str, object]) -> NumericBins:
    edges, shares, missing = entry.get("edges"), entry.get("shares"), entry.get("missing_share")
    if not isinstance(edges, list) or not all(finite_number(edge) for edge in edges):
        raise DemoError(f"reference feature {name}: edges must be a list of finite numbers")
    if any(upper <= lower for lower, upper in pairwise(edges)):
        raise DemoError(f"reference feature {name}: edges must be strictly increasing")
    if (
        not isinstance(shares, list)
        or len(shares) != len(edges) + 1
        or not all(finite_number(share) and 0 <= share <= 1 for share in shares)
    ):
        raise DemoError(
            f"reference feature {name}: shares must be len(edges) + 1 numbers in [0, 1]"
        )
    if not finite_number(missing) or not 0 <= missing <= 1:
        raise DemoError(f"reference feature {name}: missing_share must be a number in [0, 1]")
    return NumericBins(tuple(map(float, edges)), tuple(map(float, shares)), float(missing))


def category_entry(name: str, entry: Mapping[str, object]) -> None:
    categories, shares = entry.get("categories"), entry.get("shares")
    if (
        not isinstance(categories, list)
        or not all(isinstance(category, str) for category in categories)
        or len(set(categories)) != len(categories)
        or not isinstance(shares, list)
        or len(shares) != len(categories)
        or not all(finite_number(share) and 0 <= share <= 1 for share in shares)
        or not finite_number(entry.get("missing_share"))
    ):
        raise DemoError(
            f"reference feature {name}: a category entry needs distinct string categories, one "
            "share each and a missing_share"
        )


def load_reference(path: Path) -> Reference:
    """Read and validate a `reference-stats-v1` file.

    Shape (agentwatch_model.reference_stats): a JSON object with `version` "reference-stats-v1",
    `feature_version`, `model_identity`, `classifier_sha256`, `split_sha256`, `rows` and
    `features`, a map from model input name to either
    `{"kind": "numeric", "edges": [c1, ..., cm], "shares": [s0, ..., sm], "missing_share": x}`
    (shares of the bins (-inf, c1], (c1, c2], ..., (cm, inf); a constant input has edges [] and a
    never-measured one edges [], shares [0.0], missing_share 1.0) or
    `{"kind": "category", "categories": [...], "shares": [...], "missing_share": x}`. Every
    feature must be an input of the feature version, which must be step-features-v2, and every
    input in DRAWN_INPUTS must be a numeric entry.
    """
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_REFERENCE_BYTES + 1)
    except OSError as error:
        raise DemoError(f"cannot read the reference {path}: {error.strerror}") from error
    if len(raw) > MAX_REFERENCE_BYTES:
        raise DemoError(f"the reference {path} exceeds {MAX_REFERENCE_BYTES} bytes")
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise DemoError(f"the reference {path} is not valid JSON") from error
    if not isinstance(document, dict):
        raise DemoError(f"the reference {path} is not a JSON object")
    version = document.get("version")
    if version != REFERENCE_VERSION:
        raise DemoError(
            f"unknown reference version {version!r}; this script reads {REFERENCE_VERSION}"
        )
    feature_version = document.get("feature_version")
    if feature_version != SUPPORTED_FEATURE_VERSION:
        raise DemoError(
            f"unsupported feature_version {feature_version!r}: this demo generates the "
            f"{SUPPORTED_FEATURE_VERSION} inputs only; step-features-v3 and -v5 add model-server, "
            "GPU and host-context telemetry it does not post"
        )
    identity = document.get("model_identity")
    features = document.get("features")
    if not isinstance(features, dict) or not features:
        raise DemoError(f"the reference {path} has no features")
    unknown = sorted(set(features) - set(INPUTS_BY_FEATURE_VERSION[feature_version]))
    if unknown:
        raise DemoError(f"reference features are not inputs of {feature_version}: {unknown}")
    numeric: dict[str, NumericBins] = {}
    for name, entry in features.items():
        kind = entry.get("kind") if isinstance(entry, dict) else None
        if kind == "numeric":
            numeric[name] = numeric_entry(name, entry)
        elif kind == "category":
            category_entry(name, entry)
        else:
            raise DemoError(f"reference feature {name}: unknown kind {kind!r}")
    absent = [name for name in DRAWN_INPUTS if name not in numeric]
    if absent:
        raise DemoError(f"the reference lacks numeric entries for {', '.join(absent)}")
    single = [name for name in BIN_DRAWN_INPUTS if len(numeric[name].edges) == 1]
    if single:
        raise DemoError(
            f"reference inputs with exactly one edge cannot be drawn from: {', '.join(single)}"
        )
    return Reference(
        feature_version, identity if isinstance(identity, str) else None, numeric, document
    )


def check_worker_url(url: str) -> str:
    """The worker's base URL, or DemoError when the target is not allowed. No network is used.

    Allowed: http or https to a loopback host (localhost, 127.0.0.0/8, ::1), or https to exactly
    CANDIDATE_HOST on the default port. Matching the host exactly, not by service name, keeps a
    lookalike Cloud Run service in another project from receiving the candidate's token. The
    production host is refused by name. No userinfo, query, fragment or path beyond "/" is
    accepted.
    """
    try:
        parts = urlsplit(url)
        port = parts.port  # parsing the port validates it
    except ValueError as error:
        raise DemoError("--worker-url is not a valid URL") from error
    if parts.scheme not in ("http", "https"):
        raise DemoError("--worker-url must use http or https")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise DemoError("--worker-url must not contain user information")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise DemoError("--worker-url must be the worker's base URL, with no path or query")
    host = parts.hostname
    if not host:
        raise DemoError("--worker-url has no host")
    if parts.scheme != "https" and not is_loopback(host):
        # Plain http would send the token in cleartext before Cloud Run redirects to https.
        raise DemoError("--worker-url must use https for any host other than loopback")
    if host == PRODUCTION_HOST:
        raise DemoError(
            "refusing the production service agentwatch-worker: this demo posts synthetic runs "
            "only to the candidate service or a loopback worker"
        )
    if not (is_loopback(host) or (host == CANDIDATE_HOST and port is None)):
        raise DemoError(
            f"refusing host {host!r}: only {CANDIDATE_HOST} (https, default port) or a loopback "
            "worker is allowed"
        )
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc += f":{port}"
    return f"{parts.scheme}://{netloc}"


def is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_token(variable: str) -> str:
    """The bearer token from `variable`. Messages name the variable, never its value."""
    if TOKEN_ENV_PATTERN.fullmatch(variable) is None:
        # Not echoed: a token pasted here by mistake must not be printed.
        raise DemoError(
            "--token-env takes the NAME of an environment variable (uppercase letters, digits "
            "and underscores), not the token itself"
        )
    token = os.environ.get(variable)
    if not token:
        raise DemoError(f"environment variable {variable} is unset or empty; set it to the token")
    if API_KEY_PATTERN.fullmatch(token) is None:
        raise DemoError(
            f"environment variable {variable} does not hold a usable token: it must be visible "
            "ASCII with no spaces; check it for a trailing newline"
        )
    return token


@dataclass(frozen=True)
class Counters:
    """A step's counter bracket: its length and each counter's rate over it."""

    window_seconds: float
    rates: tuple[float, ...]  # COUNTER_METRICS order: host PSI, cgroup PSI, cgroup usage


@dataclass(frozen=True)
class StepPlan:
    queue_seconds: float
    execution_seconds: float
    cpu_seconds: float | None
    # avg10 and throttling readings inside the window; above zero attaches the step to the resource.
    sample_count: int
    pressure_avg10: float | None
    counters: Counters | None  # None: the bracket's opening reading is posted unavailable


@dataclass(frozen=True)
class BaselineDraw:
    steps: list[StepPlan]
    # Brackets lengthened past their drawn window to cover the step's execution.
    window_overrides: int
    # Attached steps given a long execution because too few short ones were left.
    attachment_fallbacks: int


@dataclass(frozen=True)
class Plan:
    phase: Phase
    runs: tuple[tuple[StepPlan, ...], ...]
    # The baseline these runs come from (the runs themselves in the baseline phase).
    baseline: tuple[tuple[StepPlan, ...], ...]
    window_overrides: int
    attachment_fallbacks: int


def allocate(shares: Sequence[float], count: int) -> list[int]:
    """`count` split across bins in proportion to `shares` (largest remainder, ties low first)."""
    total = sum(shares)
    if total <= 0:
        return [0] * len(shares)
    quotas = [count * share / total for share in shares]
    counts = [math.floor(quota) for quota in quotas]
    by_remainder = sorted(range(len(shares)), key=lambda i: (counts[i] - quotas[i], i))
    for index in by_remainder[: count - sum(counts)]:
        counts[index] += 1
    return counts


def measured_count(bins: NumericBins, count: int) -> int:
    """How many of `count` readings are measured, from the reference's missing share."""
    return allocate([1 - bins.missing_share, bins.missing_share], count)[0]


def value_in_bin(bins: NumericBins, index: int, rng: random.Random) -> float:
    """A non-negative value inside bin `index`, at least BIN_MARGIN of its width from its edges.

    The open-ended outer bins are given one adjacent bin's width: the lowest spans
    [c1 - (c2 - c1), c1) clipped at 0, the top (cm, cm + (cm - c[m-1])].
    """
    edges = bins.edges
    if index == 0:
        high = edges[0]
        low = max(high - (edges[1] - edges[0]), 0.0)
        if high <= low:
            return high  # an edge at zero: the bin holds exactly that value
    elif index == len(edges):
        low = edges[-1]
        high = low + (edges[-1] - edges[-2])
    else:
        low, high = edges[index - 1], edges[index]
    return low + (high - low) * rng.uniform(BIN_MARGIN, 1 - BIN_MARGIN)


def draw(name: str, bins: NumericBins, count: int, rng: random.Random) -> list[float]:
    """`count` measured values across the bins in proportion to their shares, shuffled."""
    if not bins.has_range:
        return [float(FIXED_VALUES[name])] * count
    values = [
        value_in_bin(bins, index, rng)
        for index, times in enumerate(allocate(bins.shares, count))
        for _ in range(times)
    ]
    rng.shuffle(values)
    return values


def whole_number_in_bin(bins: NumericBins, index: int) -> int:
    """The smallest whole number >= 0 in bin `index`, for a count such as telemetry_sample_count."""
    edges = bins.edges
    low = math.floor(edges[index - 1]) + 1 if index > 0 else 0
    if index < len(edges) and low > edges[index]:
        raise DemoError(
            f"a bin of the reference's sample count, up to {edges[index]}, holds no count"
        )
    return max(low, 0)


def draw_counts(bins: NumericBins, count: int, rng: random.Random) -> list[int]:
    if not bins.edges:
        return [int(FIXED_VALUES["telemetry_sample_count"])] * count
    values = [
        whole_number_in_bin(bins, index)
        for index, times in enumerate(allocate(bins.shares, count))
        for _ in range(times)
    ]
    rng.shuffle(values)
    return values


def seconds_to_ns(seconds: float) -> int:
    return round(seconds * NANOSECONDS_PER_SECOND)


def timing_bins(
    queue_ns: int, execution_ns: int, duration: NumericBins, fraction: NumericBins
) -> tuple[int, int]:
    """The duration and queue-fraction bins of one step, computed as the feature code does."""
    queue_s = queue_ns / NANOSECONDS_PER_SECOND
    duration_s = (queue_ns + execution_ns) / NANOSECONDS_PER_SECOND
    return duration.bin_of(duration_s), fraction.bin_of(queue_s / duration_s)


def pair_timings(
    queue: list[float], execution: list[float], reference: Reference, rng: random.Random
) -> list[float]:
    """`execution` reordered so that queue + execution and queue / (queue + execution) follow the
    duration and queue-fraction bins as closely as a bounded swap search finds.

    Each marginal of queue and execution is untouched (only the pairing changes). A swap of two
    steps' executions is kept when it does not increase the summed squared difference between
    the duration and queue-fraction bin counts and their reference allocations.
    """
    duration, fraction = reference.bins("duration_seconds"), reference.bins("queue_fraction")
    count = len(queue)
    queue_ns = [seconds_to_ns(value) for value in queue]
    paired = list(execution)
    targets = (allocate(duration.shares, count), allocate(fraction.shares, count))
    held = ([0] * len(targets[0]), [0] * len(targets[1]))
    bins = [
        timing_bins(queue_ns[i], seconds_to_ns(paired[i]), duration, fraction) for i in range(count)
    ]
    for step_bins in bins:
        for feature, index in enumerate(step_bins):
            held[feature][index] += 1

    def change(feature: int, index: int, by: int) -> int:
        """The error change of moving one count of `feature` bin `index` by `by`."""
        before = held[feature][index] - targets[feature][index]
        return (before + by) ** 2 - before**2

    for _ in range(PAIRING_SWAPS_PER_STEP * count):
        i, j = rng.randrange(count), rng.randrange(count)
        if i == j:
            continue
        new_i = timing_bins(queue_ns[i], seconds_to_ns(paired[j]), duration, fraction)
        new_j = timing_bins(queue_ns[j], seconds_to_ns(paired[i]), duration, fraction)
        delta = 0
        for feature in (0, 1):
            moves = [(bins[i][feature], -1), (bins[j][feature], -1)]
            moves += [(new_i[feature], 1), (new_j[feature], 1)]
            for index, by in moves:
                delta += change(feature, index, by)
                held[feature][index] += by
        if delta <= 0:
            paired[i], paired[j] = paired[j], paired[i]
            bins[i], bins[j] = new_i, new_j
        else:
            for feature in (0, 1):
                for index, by in ((bins[i][feature], 1), (bins[j][feature], 1)):
                    held[feature][index] += by
                for index, by in ((new_i[feature], -1), (new_j[feature], -1)):
                    held[feature][index] += by
    return paired


def baseline_steps(reference: Reference, count: int) -> BaselineDraw:
    """`count` steps whose v2 inputs follow the reference's bins and missing shares."""
    rng = random.Random(f"{RANDOM_SEED}:baseline")
    queue = draw("queue_seconds", reference.bins("queue_seconds"), count, rng)
    execution = pair_timings(
        queue,
        draw("execution_seconds", reference.bins("execution_seconds"), count, rng),
        reference,
        rng,
    )
    longest_first = sorted(range(count), key=lambda i: execution[i], reverse=True)

    cpu_bins = reference.bins("cpu_seconds")
    cpu: list[float | None] = [None] * count
    measured_cpu = sorted(draw("cpu_seconds", cpu_bins, measured_count(cpu_bins, count), rng))
    # The largest CPU times go to the longest steps, the pairing a real runner would show.
    for step, value in zip(longest_first, reversed(measured_cpu), strict=False):
        cpu[step] = value

    sample_counts = draw_counts(reference.bins("telemetry_sample_count"), count, rng)
    sampled = [value for value in sample_counts if value > 0]
    covered = min(measured_count(reference.bins("telemetry_coverage"), count), len(sampled))
    # Coverage exists only on an attached step at least one declared interval long.
    long = [i for i in range(count) if seconds_to_ns(execution[i]) >= SAMPLING_INTERVAL_NS]
    short = [i for i in range(count) if seconds_to_ns(execution[i]) < SAMPLING_INTERVAL_NS]
    attached = rng.sample(long, min(covered, len(long)))
    attached += rng.sample(short, min(len(sampled) - len(attached), len(short)))
    fallbacks = len(sampled) - len(attached)
    if fallbacks:
        chosen = set(attached)
        attached += rng.sample([i for i in long if i not in chosen], fallbacks)
    pressure_bins = reference.bins("cpu_pressure_max_avg10")
    pressures = [
        min(value, MAX_PRESSURE_PERCENT)
        for value in draw("cpu_pressure_max_avg10", pressure_bins, len(sampled), rng)
    ]
    per_step_count, per_step_pressure = [0] * count, [None] * count
    for step, value, pressure in zip(attached, sampled, pressures, strict=True):
        per_step_count[step], per_step_pressure[step] = value, pressure

    window_bins = reference.bins("cpu_window_seconds")
    bracketed = sorted(
        rng.sample(range(count), measured_count(window_bins, count)), key=lambda i: execution[i]
    )
    windows = sorted(draw("cpu_window_seconds", window_bins, len(bracketed), rng))
    rates = [draw(name, reference.bins(name), len(bracketed), rng) for name in COUNTER_FEATURES]
    counters: list[Counters | None] = [None] * count
    overrides = 0
    # Windows are paired by rank with executions, so a bracket covers its step.
    for position, step in enumerate(bracketed):
        floor = execution[step] + MIN_BRACKET_SLACK_NS / NANOSECONDS_PER_SECOND
        overrides += windows[position] < floor
        window = max(windows[position], floor)
        counters[step] = Counters(window, tuple(values[position] for values in rates))
    steps = [
        StepPlan(
            queue[i], execution[i], cpu[i], per_step_count[i], per_step_pressure[i], counters[i]
        )
        for i in range(count)
    ]
    return BaselineDraw(steps, overrides, fallbacks)


def shifted_value(bins: NumericBins, rng: random.Random) -> float:
    span = bins.edges[-1] - bins.edges[0]
    return bins.edges[-1] + span * rng.uniform(SHIFT_MIN_SPANS, SHIFT_MAX_SPANS)


def shifted_steps(reference: Reference, steps: list[StepPlan]) -> list[StepPlan]:
    """The baseline's steps with queue, execution and CPU time above their top edges.

    The samples are the baseline's; a bracket is lengthened only where the longer execution no
    longer fits in it, since a bracket covers its step.
    """
    rng = random.Random(f"{RANDOM_SEED}:shifted")
    queue_bins, execution_bins = (
        reference.bins("queue_seconds"),
        reference.bins("execution_seconds"),
    )
    duration_bins, cpu_bins = reference.bins("duration_seconds"), reference.bins("cpu_seconds")
    shifted = []
    for step in steps:
        queue = shifted_value(queue_bins, rng) if queue_bins.has_range else step.queue_seconds
        execution = (
            shifted_value(execution_bins, rng)
            if execution_bins.has_range
            else step.execution_seconds
        )
        if duration_bins.has_range:
            # Raise execution where needed so the sum is above the duration's top edge as well.
            execution = max(execution, shifted_value(duration_bins, rng) - queue)
        cpu = step.cpu_seconds
        if cpu is not None and cpu_bins.has_range:
            cpu = shifted_value(cpu_bins, rng)
        counters = step.counters
        if counters is not None:
            floor = execution + MIN_BRACKET_SLACK_NS / NANOSECONDS_PER_SECOND
            counters = replace(counters, window_seconds=max(counters.window_seconds, floor))
        shifted.append(
            replace(
                step,
                queue_seconds=queue,
                execution_seconds=execution,
                cpu_seconds=cpu,
                counters=counters,
            )
        )
    return shifted


def build_plan(reference: Reference, phase: Phase, runs: int) -> Plan:
    """Every run's steps for this phase. Deterministic for a reference, phase and run count."""
    drawn = baseline_steps(reference, runs * STEPS_PER_RUN)
    steps = shifted_steps(reference, drawn.steps) if phase == "shifted" else drawn.steps

    def by_run(planned: list[StepPlan]) -> tuple[tuple[StepPlan, ...], ...]:
        return tuple(
            tuple(planned[run * STEPS_PER_RUN : (run + 1) * STEPS_PER_RUN]) for run in range(runs)
        )

    return Plan(
        phase,
        by_run(steps),
        by_run(drawn.steps),
        drawn.window_overrides,
        drawn.attachment_fallbacks,
    )


def sample(
    run_id: UUID, tick_ns: int, metric: str, value: float | None, observed_at: datetime
) -> ResourceSample:
    return ResourceSample(
        contract_version=CONTRACT_VERSION,
        record_type="resource_sample",
        run_id=run_id,
        task_id=TASK_ID,
        observed_at=observed_at,
        clock_id=CLOCK_ID,
        sample_id=uuid4(),
        resource_id=RESOURCE_ID,
        service_id=SERVICE_ID,
        resource_class=RESOURCE_CLASS,
        tick_ns=tick_ns,
        metric=metric,
        unit=METRICS[metric][1],
        value=value,
        availability="measured" if value is not None else "unavailable",
        reason=None if value is not None else UNAVAILABLE_REASON,
    )


def step_events(
    run_id: UUID, step_id: str, step: StepPlan, ticks: tuple[int, int, int], trace_id: str
) -> list[StepEvent]:
    """The step's queued, running and completed events for (submitted, started, finished)."""
    submitted, started, finished = ticks
    span_id = uuid4().hex[:16]
    if int(span_id, 16) == 0:
        span_id = "0000000000000001"  # span IDs must be nonzero
    attached = step.sample_count > 0
    events = []
    for sequence, state in enumerate(("queued", "running", "completed")):
        completed = state == "completed"
        events.append(
            StepEvent(
                contract_version=CONTRACT_VERSION,
                record_type="step_event",
                run_id=run_id,
                task_id=TASK_ID,
                event_id=uuid4(),
                step_id=step_id,
                step_type=STEP_TYPE,
                parent_step_id=None,
                trace_id=trace_id,
                span_id=span_id,
                resource_id=RESOURCE_ID if attached else None,
                service_id=SERVICE_ID if attached else None,
                sequence=sequence,
                state=state,
                observed_at=datetime.now(UTC),
                clock_id=CLOCK_ID,
                submitted_tick_ns=submitted,
                started_tick_ns=None if state == "queued" else started,
                finished_tick_ns=finished if completed else None,
                cpu_seconds=step.cpu_seconds if completed else None,
                cpu_scope="process" if completed and step.cpu_seconds is not None else None,
                reason=None,
            )
        )
    return events


def run_records(run_id: UUID, steps: Sequence[StepPlan]) -> list[list[Record]]:
    """A run's records on one clock, one group per step: its resource samples, then its events.

    A step's readings come before its completion, so a step is never complete without the
    readings its features need, however the run is split into batches. Steps are STEP_GAP_NS
    apart. Each step's counters are read once just before its start and once just after its
    finish, the bracket's slack split evenly; its avg10 and throttling readings are evenly spaced
    from its start inside the window.
    """
    trace_id = uuid4().hex
    observed_at = datetime.now(UTC)
    groups: list[list[Record]] = []
    counters = dict.fromkeys(COUNTER_METRICS, COUNTER_ORIGIN_USEC)
    cursor, previous_finish = TICK_ORIGIN_NS, 0
    for position, step in enumerate(steps):
        queue_ns, execution_ns = (
            seconds_to_ns(step.queue_seconds),
            seconds_to_ns(step.execution_seconds),
        )
        if step.counters is None:
            window_ns = execution_ns + MIN_BRACKET_SLACK_NS
        else:
            window_ns = max(
                seconds_to_ns(step.counters.window_seconds), execution_ns + MIN_BRACKET_SLACK_NS
            )
        before = (window_ns - execution_ns) // 2
        opening = max(cursor, previous_finish + queue_ns - before)
        started = opening + before
        finished = started + execution_ns
        closing = opening + window_ns
        samples: list[Record] = []
        for index, metric in enumerate(COUNTER_METRICS):
            opened = None if step.counters is None else counters[metric]
            samples.append(sample(run_id, opening, metric, opened, observed_at))
            if step.counters is not None:
                gain_usec = step.counters.rates[index] * window_ns / NANOSECONDS_PER_MICROSECOND
                counters[metric] += gain_usec
            samples.append(sample(run_id, closing, metric, counters[metric], observed_at))
        for reading in range(step.sample_count):
            tick = started + reading * execution_ns // step.sample_count
            samples.append(sample(run_id, tick, PSI_METRIC, step.pressure_avg10, observed_at))
            samples.append(sample(run_id, tick, THROTTLED_METRIC, THROTTLED_USEC, observed_at))
        events = step_events(
            run_id,
            f"{STEP_ID_PREFIX}-step-{position + 1:02d}",
            step,
            (started - queue_ns, started, finished),
            trace_id,
        )
        groups.append([*samples, *events])
        cursor, previous_finish = closing + STEP_GAP_NS, finished
    return groups


def batches(groups: Sequence[Sequence[Record]]) -> list[list[Record]]:
    """Step groups packed into batches of at most MAX_BATCH_RECORDS, never splitting a group."""
    packed: list[list[Record]] = []
    for group in groups:
        if len(group) > MAX_BATCH_RECORDS:
            raise DemoError(f"one step needs {len(group)} records, more than a batch holds")
        if not packed or len(packed[-1]) + len(group) > MAX_BATCH_RECORDS:
            packed.append([])
        packed[-1].extend(group)
    return packed


def feature_rows(run_id: UUID, groups: Sequence[Sequence[Record]]) -> list[FeatureRowV2]:
    """The run's step-features-v2 rows, as the worker computes them from these records."""
    records = [record for group in groups for record in group]
    events = [record for record in records if isinstance(record, StepEvent)]
    samples = [record for record in records if isinstance(record, ResourceSample)]
    computed = compute_feature_rows_v2(events, samples, SAMPLING_INTERVAL_SECONDS)
    if (
        computed.invalid_step_ids
        or computed.incomplete_step_ids
        or len(computed.rows) != len(events) // EVENTS_PER_STEP
    ):
        raise DemoError(f"run {run_id}: the planned steps did not all produce feature rows")
    return computed.rows


def load_by_path(name: str, path: Path) -> ModuleType:
    """A monitor script by path: the deploy folders are not packages."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise DemoError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Monitor:
    """The monitor's own code (deploy/model-monitor/run.py, which loads its decide.py): the drift
    request it sends the worker and the decision it takes on the counts."""

    run: ModuleType

    @classmethod
    def load(cls) -> "Monitor":
        return cls(load_by_path("demo_drift_monitor_run", MONITOR / "run.py"))

    def specs(self, reference: Reference) -> dict[str, FeatureSpec]:
        """Each reference feature's bins as the monitor sends them to the worker."""
        request = self.run.drift_request(reference.document, self.thresholds())
        return {entry["name"]: FeatureSpec(**entry) for entry in request["features"]}

    def thresholds(self) -> Any:
        return self.run.load_thresholds(DRIFT_THRESHOLDS)

    def verdict(
        self, reference: Reference, inputs: Sequence[Mapping[str, object]], runs: int
    ) -> Any:
        """The monitor's verdict on these model input rows: the worker's binning, then decide."""
        features = {}
        for name, spec in self.specs(reference).items():
            counts, missing = bin_counts([row[name] for row in inputs], spec)
            features[name] = {"counts": counts, "missing": missing}
        counts = {"steps": len(inputs), "runs": runs, "features": features}
        return self.run.decide(reference.document, counts, self.thresholds())


def planned_inputs(plan_runs: Sequence[Sequence[StepPlan]]) -> list[dict[str, object]]:
    """The model input rows the worker computes from these runs' records."""
    preflight_run_id = UUID(int=1)
    inputs: list[dict[str, object]] = []
    try:
        for steps in plan_runs:
            groups = run_records(preflight_run_id, steps)
            # post_run batches the same groups; refuse an oversized step here, before any request.
            batches(groups)
            inputs.extend(model_input_row(row) for row in feature_rows(preflight_run_id, groups))
        return inputs
    except ValueError as error:  # pydantic's ValidationError included
        raise DemoError(f"the planned steps are not valid live evidence: {error}") from None


def allocation_misses(
    reference: Reference, specs: Mapping[str, FeatureSpec], inputs: Sequence[Mapping[str, object]]
) -> dict[str, int]:
    """Each drawn input whose bin or missing counts differ from the reference's allocation by
    more than ALLOCATION_TOLERANCE, with its largest difference. No threshold is read."""
    misses = {}
    for name in DRAWN_INPUTS:
        bins = reference.bins(name)
        counts, missing = bin_counts([row[name] for row in inputs], specs[name])
        expected = allocate([*bins.shares, bins.missing_share], len(inputs))
        worst = max(
            abs(live - want) for live, want in zip([*counts, missing], expected, strict=True)
        )
        if worst > ALLOCATION_TOLERANCE:
            misses[name] = worst
    return misses


def preflight(reference: Reference, plan: Plan, monitor: Monitor) -> Any:
    """Refuse a plan that is not valid live evidence, whose baseline does not follow the
    reference, or whose shifted timings are not above their top edges; return the monitor's
    offline verdict on these runs alone."""
    specs = monitor.specs(reference)
    baseline = planned_inputs(plan.baseline)
    misses = allocation_misses(reference, specs, baseline)
    if misses:
        listed = ", ".join(f"{name} (off by {worst})" for name, worst in misses.items())
        raise DemoError(
            f"the baseline cannot follow this reference within {ALLOCATION_TOLERANCE} readings "
            f"per bin: {listed}; {plan.window_overrides} brackets were lengthened to cover their "
            f"step and {plan.attachment_fallbacks} attached steps fell back to a long execution"
        )
    inputs = baseline if plan.phase == "baseline" else planned_inputs(plan.runs)
    if plan.phase == "shifted":
        for name in TIMING_INPUTS:
            bins = reference.bins(name)
            if bins.has_range and any(bins.bin_of(row[name]) != bins.top_bin for row in inputs):
                raise DemoError(f"planned {name} values are not all above the top edge")
    return monitor.verdict(reference, inputs, len(plan.runs))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, so the token is never re-sent to another location (as in smoke.py)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> None:
        return None  # urllib then raises the 3xx as an HTTPError


def build_opener() -> urllib.request.OpenerDirector:
    """A client that follows no redirect and uses no proxy: urllib would otherwise read HTTP_PROXY
    and friends from the environment and send the bearer token to that proxy, in cleartext for a
    loopback http target."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def default_post(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, str]:
    opener = build_opener()
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")


def default_fetch(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
    opener = build_opener()
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")


class LiveWorker:
    """Sends live API requests with the token; the token stays out of repr and every message."""

    def __init__(self, base_url: str, token: str, post: Post, fetch: Fetch):
        self.base_url = base_url
        self._token = token
        self._post = post
        self._fetch = fetch

    def __repr__(self) -> str:
        return f"LiveWorker(base_url={self.base_url!r}, token=<set>)"

    def send[Model: ResponseModel](
        self, path: str, payload: RunCreate | RunChange | LiveBatch, response_type: type[Model]
    ) -> Model:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        try:
            status, body = self._post(
                self.base_url + path,
                payload.model_dump_json().encode(),
                headers,
                REQUEST_TIMEOUT_SECONDS,
            )
        except Exception as error:  # noqa: BLE001 - every transport failure stops the demo
            # The type only: a transport message may quote the request, headers included.
            raise TransportError(f"POST {path} failed: {type(error).__name__}") from None
        if not 200 <= status < 300:
            hint = HTTP_HINTS.get(status)
            if 300 <= status < 400:
                hint = "redirects are refused; point --worker-url at the service itself"
            raise DemoError(f"POST {path} returned HTTP {status}" + (f": {hint}" if hint else ""))
        try:
            return response_type.model_validate_json(body)
        except ValidationError:
            # The body is not quoted: it is the worker's, and the error would repeat it.
            raise DemoError(f"POST {path} returned an unexpected response body") from None

    def model_status(self) -> ModelStatusView:
        """GET the serving model's status (a platform route) through the no-redirect client."""
        path = MODEL_STATUS_PATH
        try:
            status, body = self._fetch(
                self.base_url + path,
                {"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                REQUEST_TIMEOUT_SECONDS,
            )
        except Exception as error:  # noqa: BLE001 - every transport failure stops the demo
            raise TransportError(f"GET {path} failed: {type(error).__name__}") from None
        if status != 200:
            hint = HTTP_HINTS.get(status)
            if 300 <= status < 400:
                hint = "redirects are refused; point --worker-url at the service itself"
            raise DemoError(f"GET {path} returned HTTP {status}" + (f": {hint}" if hint else ""))
        try:
            return ModelStatusView.model_validate_json(body)
        except ValidationError:
            raise DemoError(f"GET {path} returned an unexpected response body") from None


LOADED_PAIR_STATES = frozenset({"ready_promoted", "ready_not_promoted"})
HASH_PREFIX_LENGTH = 12


def check_served_model(status: ModelStatusView, reference: Reference) -> str:
    """The worker's feature version, or DemoError unless the worker serves the reference's model.

    The runs this demo posts are scored by the model the monitor's reference belongs to, so the
    worker must serve a loaded pair (not not_configured, load_failed or not_promoted_refused)
    whose classifier hash is the reference's, and compute the reference's feature version: rows
    computed under another definition would not be the inputs this demo plans. A status with no
    identity cannot be checked and is refused. Messages never hold the token."""
    if status.state not in LOADED_PAIR_STATES:
        raise DemoError(f"the worker serves no model (state {status.state}); nothing was posted")
    expected = reference.document.get("classifier_sha256")
    if not isinstance(expected, str):
        raise DemoError("the reference records no classifier_sha256; nothing was posted")
    if status.identity is None:
        raise DemoError(
            f"the worker reports no model identity (state {status.state}), so it cannot be "
            "checked against the reference; nothing was posted"
        )
    if status.identity.classifier_sha256 != expected:
        raise DemoError(
            "the worker serves a different model: its classifier_sha256 is "
            f"{status.identity.classifier_sha256[:HASH_PREFIX_LENGTH]}..., the reference's is "
            f"{expected[:HASH_PREFIX_LENGTH]}...; nothing was posted"
        )
    # A worker from before step-features-v3 omits the field; absent means step-features-v2.
    served = status.feature_version or FEATURE_VERSION_V2
    if served != reference.feature_version:
        raise DemoError(
            f"the worker computes {served} rows (model state {status.state}), not the "
            f"reference's {reference.feature_version}; nothing was posted"
        )
    return served


def registration() -> RunCreate:
    return RunCreate(
        contract_version=CONTRACT_VERSION,
        request_id=uuid4(),
        task_id=TASK_ID,
        configuration_digest=SYNTHETIC_CONFIGURATION_DIGEST,
        clock_ids=[CLOCK_ID],
        resources=[
            ResourceRegistration(
                resource_id=RESOURCE_ID, service_id=SERVICE_ID, resource_class=RESOURCE_CLASS
            )
        ],
        sampling_interval_seconds=SAMPLING_INTERVAL_SECONDS,
        model=MODEL_LABEL,
    )


def post_run(worker: LiveWorker, steps: Sequence[StepPlan]) -> UUID:
    """Register one run, start it, send its records in batches of whole steps and complete it."""
    run_id = worker.send("/v1/live/runs", registration(), CreateResult).run_id
    try:
        running = worker.send(
            f"/v1/live/runs/{run_id}/state",
            RunChange(change_id=uuid4(), expected_revision=0, state="running", reason=None),
            ChangeResult,
        )
        for records in batches(run_records(run_id, steps)):
            result = worker.send(
                f"/v1/live/runs/{run_id}/records", LiveBatch(records=records), BatchResult
            )
            if result.gaps or any(ack.disposition != "applied" for ack in result.acknowledgements):
                raise DemoError(f"run {run_id}: the worker did not apply every record")
    except DemoError as error:
        raise DemoError(f"{error} (run {run_id} was left open)") from None
    try:
        worker.send(
            f"/v1/live/runs/{run_id}/state",
            RunChange(
                change_id=uuid4(),
                expected_revision=running.revision,
                state="completed",
                reason=None,
            ),
            ChangeResult,
        )
    except TransportError as error:
        # The completion may have been applied before the connection failed.
        raise DemoError(
            f"{error} (run {run_id}: its state is unknown; the completion may have been applied)"
        ) from None
    except DemoError as error:
        raise DemoError(f"{error} (run {run_id} was left open)") from None
    return run_id


PHASES: tuple[Phase, ...] = ("baseline", "shifted")
# argparse messages that name only options, never a value the caller typed.
SAFE_ARGPARSE_ERRORS = ("the following arguments are required:",)


class QuietArgumentParser(argparse.ArgumentParser):
    """An ArgumentParser whose errors never repeat a value: a token pasted as a stray argument
    would otherwise be printed back in "unrecognized arguments: ..."."""

    def error(self, message: str) -> NoReturn:
        if not message.startswith(SAFE_ARGPARSE_ERRORS) and not re.fullmatch(
            r"argument --[a-z-]+: expected one argument", message
        ):
            message = (
                "unrecognized or invalid arguments (values are not repeated); see --help for the "
                "options this script takes"
            )
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def checked_runs(text: str) -> int:
    """The run count, or DemoError; the typed text is not repeated."""
    runs = int(text) if re.fullmatch(r"[0-9]{1,3}", text) else 0
    if not 1 <= runs <= MAX_RUNS:
        raise DemoError(f"--runs must be an integer from 1 to {MAX_RUNS}")
    return runs


def checked_phase(text: str) -> Phase:
    for phase in PHASES:
        if text == phase:
            return phase
    raise DemoError(f"--phase must be one of {', '.join(PHASES)}")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    # Values are checked after parsing (checked_runs, checked_phase), so no argparse message
    # quotes them; allow_abbrev=False keeps a prefix of an option from being taken for it.
    parser = QuietArgumentParser(
        description="Post synthetic live runs inside or outside a model's training reference.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--worker-url",
        required=True,
        help=f"https://{CANDIDATE_HOST} (the only candidate host accepted) or a loopback worker "
        "URL",
    )
    parser.add_argument(
        "--token-env", required=True, help="NAME of the environment variable holding the token"
    )
    parser.add_argument("--reference", type=Path, required=True, help="reference-stats.json")
    parser.add_argument("--phase", required=True, metavar="{baseline,shifted}")
    parser.add_argument(
        "--runs",
        required=True,
        help=f"runs to post, 1 to {MAX_RUNS}; use 30 or more for a baseline, since the monitor "
        f"needs 500 steps and a run has {STEPS_PER_RUN}",
    )
    return parser.parse_args(argv)


def print_plan(plan: Plan, reference: Reference, base_url: str, verdict: Any) -> None:
    steps = len(plan.runs) * STEPS_PER_RUN
    print(
        f"Synthetic {plan.phase} runs for {base_url}: {len(plan.runs)} runs, {steps} steps, "
        f"task {TASK_ID}, model label {MODEL_LABEL}"
    )
    print(
        f"Reference: {reference.model_identity or 'model identity not recorded'}, "
        f"{reference.feature_version}"
    )
    print(
        f"Offline score of these {len(plan.runs)} runs alone ({DRIFT_THRESHOLDS.name}): "
        f"{verdict.status}" + (f" ({verdict.reason})" if verdict.reason else "")
    )
    for name, feature in sorted(verdict.features.items()):
        print(f"  {name}: PSI {feature.psi:.3f} {feature.status}")
    print(
        "  The live check scores every closed run in its window, earlier runs included, so its "
        "verdict can differ."
    )


def main(
    argv: Sequence[str] | None = None, post: Post = default_post, fetch: Fetch = default_fetch
) -> int:
    args = parse_args(argv)
    posted = 0
    try:
        phase, runs = checked_phase(args.phase), checked_runs(args.runs)
        base_url = check_worker_url(args.worker_url)
        token = read_token(args.token_env)
        reference = load_reference(args.reference)
        plan = build_plan(reference, phase, runs)
        verdict = preflight(reference, plan, Monitor.load())
    except DemoError as error:
        print(f"demo_drift: {error}", file=sys.stderr)
        return EXIT_USAGE
    print_plan(plan, reference, base_url, verdict)
    worker = LiveWorker(base_url, token, post, fetch)
    try:
        served = check_served_model(worker.model_status(), reference)
    except DemoError as error:
        print(f"demo_drift: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"The worker serves the reference's model and computes {served} rows.")
    try:
        for steps in plan.runs:
            run_id = post_run(worker, steps)
            posted += 1
            print(f"  run {posted}/{len(plan.runs)} completed: {run_id}", flush=True)
    except DemoError as error:
        print(
            f"demo_drift: {error}. Stopped after {posted} of {len(plan.runs)} runs were posted.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    print(f"Posted {posted} synthetic {plan.phase} runs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
