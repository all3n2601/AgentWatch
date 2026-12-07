"""Synthetic drift demo: post short live runs whose step timings sit inside a model's training
reference (`--phase baseline`) or far above it (`--phase shifted`), so a drift check that counts
live feature rows into the reference's bins can be shown going from ok to breach.

SYNTHETIC DATA. Every run this script posts is fabricated for a demo and is never recorded
evidence. Each one is marked three ways in its registration: task id `agentwatch-demo-synthetic`,
model label `synthetic-drift-demo`, and the configuration digest SYNTHETIC_CONFIGURATION_DIGEST
(the SHA-256 of SYNTHETIC_CONFIGURATION). The live registration (`RunCreate`) has no metadata
field and refuses unknown keys, so the model label stands in for a `synthetic: true` marker.

Targets: only the candidate Cloud Run service over https (`agentwatch-worker-candidate`, its
service URL or a tagged revision URL such as
`https://v-0123456789ab---agentwatch-worker-candidate-abc.a.run.app`) or a loopback worker. The
allowlist is by service name only: a service of that name in any GCP project matches. The production service `agentwatch-worker` is always refused, as is any
other host, before any network call. The token is read from the environment variable named by
`--token-env`; it is never accepted on the command line and never printed.

The reference is `reference-stats.json` (`reference-stats-v1`, built by
`agentwatch_model.reference_stats`); see `load_reference` for the fields this script reads.

What is driven. Each run is STEPS_PER_RUN completed `tool` steps on one clock, with no resource
samples and no model-call, test-run or retrieval timings. The posted fields set these features:

- `queue_seconds`: `started_tick_ns - submitted_tick_ns`.
- `execution_seconds`: `finished_tick_ns - started_tick_ns`.
- `cpu_seconds`: the completed event's `cpu_seconds`. On the reference's `missing_share` of the
  steps (spread by the seeded shuffle) it and `cpu_scope` are null, in both phases, so the
  feature's missing bin matches training; the other driven features cannot be missing on a
  completed step.
- `previous_step_gap_seconds` (step-features-v5): a step's `submitted_tick_ns` minus the previous
  step's `finished_tick_ns`; the first step of a run has none, as in training.
- `duration_seconds` is their sum (`finished - submitted`). It is checked, not drawn: in the
  shifted phase execution is raised where needed so the duration also lands above its top edge.

In range and out of range. A numeric feature's reference has edges c1 < ... < cm and shares for
the bins (-inf, c1], (c1, c2], ..., (cm, inf); a value equal to an edge is in the lower bin.

- Baseline draws each driven feature across ALL its bins in proportion to the reference shares:
  inner bins strictly inside (c[i-1], c[i]], the lowest bin within one bin width below c1 (never
  below 0 for a duration, nor for the gap unless c1 is negative), the top bin within one bin
  width above cm. Values only inside
  (c1, cm] would leave the two outer bins, about a tenth of the training rows each for deciles,
  empty, and an empty bin alone scores a PSI of about 0.69 against a 0.10 share with a 0.0001
  floor, so the baseline itself would breach.
- Shifted puts every driven value, and the duration, in the top bin, between 2 and 3 times the
  span cm - c1 above cm, so beyond every baseline value.
- A driven feature whose reference has fewer than two edges (a constant or never-measured input)
  has no range and is held at FIXED_SECONDS in both phases; the plan lists them.

Before posting, the planned runs' feature rows are computed with the repo's own
`agentwatch_features` code and every driven value is checked against its planned bin, so what is
posted is what the worker will count. Every other model input (resource-sample telemetry, the
model/test/retrieval timings, inputs no live feature measures) is not driven: posted runs carry
whatever those inputs read without that telemetry, which can differ from training.

For the drift check of 2026-12-07 (`deploy/model-monitor/drift-v1.toml`, PR #154, not yet on
main): it needs at least 500 completed steps from at least 10 closed runs in its 24 h window and
reads the newest 200; at STEPS_PER_RUN steps a run, `--runs 25` meets that minimum. It counts
every closed run in the window, baseline runs included, so post at least as many shifted runs.

Usage: AGENTWATCH_CANDIDATE_TOKEN=... uv run python deploy/diagnostics/demo_drift.py \\
           --worker-url https://agentwatch-worker-candidate-abc.a.run.app \\
           --token-env AGENTWATCH_CANDIDATE_TOKEN --reference reference-stats.json \\
           --phase baseline --runs 25
"""

import argparse
import hashlib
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
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPMessage
from itertools import pairwise
from pathlib import Path
from typing import IO, Literal, NoReturn
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from agentwatch_attribution.inputs import INPUTS_BY_FEATURE_VERSION
from agentwatch_features import (
    FEATURE_VERSION_V2,
    FEATURE_VERSION_V3,
    FEATURE_VERSION_V5,
    compute_feature_rows_v2,
    compute_feature_rows_v3,
    compute_feature_rows_v5,
)
from agentwatch_sdk.client import API_KEY_PATTERN
from agentwatch_sdk.live import (
    BatchResult,
    ChangeResult,
    CreateResult,
    LiveBatch,
    ResponseModel,
    RunChange,
    RunCreate,
    StepEvent,
)
from pydantic import ValidationError

Phase = Literal["baseline", "shifted"]
# (url, body, headers, timeout seconds) -> (HTTP status, body text)
Post = Callable[[str, bytes, Mapping[str, str], float], tuple[int, str]]

CONTRACT_VERSION = "live-contracts-v1"
TASK_ID = "agentwatch-demo-synthetic"
MODEL_LABEL = "synthetic-drift-demo"
SYNTHETIC_CONFIGURATION = (
    "agentwatch-demo-synthetic drift demo v1: synthetic step timings, never recorded evidence"
)
SYNTHETIC_CONFIGURATION_DIGEST = hashlib.sha256(SYNTHETIC_CONFIGURATION.encode()).hexdigest()
CLOCK_ID = "agentwatch-demo-synthetic-clock"
STEP_TYPE = "tool"
STEP_ID_PREFIX = "demo"  # the text before the first "-" groups v5's execution ratio history

MAX_RUNS = 50
# 20 steps of 3 events (queued, running, completed) are 60 records: one LiveBatch (at most 256).
STEPS_PER_RUN = 20
EVENTS_PER_STEP = 3
REQUEST_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 1_000_000
MAX_REFERENCE_BYTES = 4_000_000
NANOSECONDS_PER_SECOND = 1_000_000_000
# Ticks start one second in, so a run's ticks are positive however its first step is drawn.
TICK_ORIGIN_NS = NANOSECONDS_PER_SECOND
# A fixed seed: the same reference and run count always give the same timings.
RANDOM_SEED = 20261207
# Drawn values stay this share of a bin's width away from both of its edges.
BIN_MARGIN = 0.1
SHIFT_MIN_SPANS = 2.0
SHIFT_MAX_SPANS = 3.0

REFERENCE_VERSION = "reference-stats-v1"
COMPUTE_BY_FEATURE_VERSION = {
    FEATURE_VERSION_V2: compute_feature_rows_v2,
    FEATURE_VERSION_V3: compute_feature_rows_v3,
    FEATURE_VERSION_V5: compute_feature_rows_v5,
}
# The drawn features; previous_step_gap_seconds is an input of step-features-v5 only.
DRAWN_FEATURES = ("queue_seconds", "execution_seconds", "cpu_seconds", "previous_step_gap_seconds")
DURATION_FEATURE = "duration_seconds"
# Ordinary values for a drawn feature with no training range (or absent from the reference).
FIXED_SECONDS = {
    "queue_seconds": 0.0,
    "execution_seconds": 1.0,
    "cpu_seconds": 0.1,
    "previous_step_gap_seconds": 0.0,
}
# Drawn features a posted step can leave missing: a completed step always has its ticks, so only
# its CPU time can be absent. Their reference `missing_share` is posted as missing readings.
MISSABLE_FEATURES = frozenset({"cpu_seconds"})
# The smallest value a feature can take; the gap may be negative (overlapping steps).
LOWER_BOUNDS: dict[str, float | None] = {
    "queue_seconds": 0.0,
    "execution_seconds": 0.0,
    "cpu_seconds": 0.0,
    "duration_seconds": 0.0,
    "previous_step_gap_seconds": None,
}

CANDIDATE_SERVICE = "agentwatch-worker-candidate"
PRODUCTION_SERVICE = "agentwatch-worker"
CLOUD_RUN_SUFFIX = ".run.app"
TAG_SEPARATOR = "---"  # Cloud Run tagged URL: https://<tag>---<service>-<hash>...run.app
TAG_PATTERN = re.compile(r"[a-z][a-z0-9-]*")
URL_HASH_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]*")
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
    features: Mapping[str, NumericBins | None]  # None: a category input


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


def load_reference(path: Path) -> Reference:
    """Read the fields of a `reference-stats-v1` file that this script uses, validating them.

    Assumed shape (agentwatch_model.reference_stats, PR #154): a JSON object with `version`
    "reference-stats-v1", `feature_version`, `model_identity`, `classifier_sha256`,
    `split_sha256`, `rows` and `features`, a map from model input name to either
    `{"kind": "numeric", "edges": [c1, ..., cm], "shares": [s0, ..., sm], "missing_share": x}`
    (shares of the bins (-inf, c1], (c1, c2], ..., (cm, inf); a constant input has edges [] and a
    never-measured one edges [], shares [0.0], missing_share 1.0) or
    `{"kind": "category", "categories": [...], "shares": [...], "missing_share": x}`. Only the
    version, feature version, model identity and numeric entries are read; a category entry's
    contents are not used. Every feature must be an input of the feature version.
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
    if feature_version not in COMPUTE_BY_FEATURE_VERSION:
        raise DemoError(
            f"unsupported feature_version {feature_version!r}; this script supports "
            f"{', '.join(COMPUTE_BY_FEATURE_VERSION)}"
        )
    identity = document.get("model_identity")
    features = document.get("features")
    if not isinstance(features, dict) or not features:
        raise DemoError(f"the reference {path} has no features")
    unknown = sorted(set(features) - set(INPUTS_BY_FEATURE_VERSION[feature_version]))
    if unknown:
        raise DemoError(f"reference features are not inputs of {feature_version}: {unknown}")
    parsed: dict[str, NumericBins | None] = {}
    for name, entry in features.items():
        kind = entry.get("kind") if isinstance(entry, dict) else None
        if kind == "numeric":
            parsed[name] = numeric_entry(name, entry)
        elif kind == "category":
            parsed[name] = None
        else:
            raise DemoError(f"reference feature {name}: unknown kind {kind!r}")
    return Reference(feature_version, identity if isinstance(identity, str) else None, parsed)


def check_worker_url(url: str) -> str:
    """The worker's base URL, or DemoError when the target is not allowed. No network is used.

    Allowed: http or https to a loopback host (localhost, 127.0.0.0/8, ::1), or https to the
    candidate Cloud Run service: a host ending in `.run.app` whose first label, after an optional
    `<tag>---` revision tag, is `agentwatch-worker-candidate-<hash>`. The production service
    `agentwatch-worker-<hash>` shares the prefix `agentwatch-worker-` and is refused by name.
    No userinfo, query, fragment or path beyond "/" is accepted.

    The allowlist is by service name only: a service named `agentwatch-worker-candidate` in any
    GCP project matches, since a Cloud Run hostname's hash does not name a project the script
    could check. Point --worker-url at this project's candidate service.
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
    if not (is_loopback(host) or is_candidate_service(host)):
        if is_production_service(host):
            raise DemoError(
                f"refusing the production service {PRODUCTION_SERVICE}: this demo posts "
                "synthetic runs only to the candidate service or a loopback worker"
            )
        raise DemoError(
            f"refusing host {host!r}: only the {CANDIDATE_SERVICE} Cloud Run service or a "
            "loopback worker is allowed"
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


def cloud_run_service_label(host: str) -> str | None:
    """The `<service>-<hash>` part of a Cloud Run host's first label, without a revision tag."""
    if not host.endswith(CLOUD_RUN_SUFFIX):
        return None
    label = host.split(".", 1)[0]
    tag, separator, rest = label.partition(TAG_SEPARATOR)
    if not separator:
        return label
    return rest if TAG_PATTERN.fullmatch(tag) else None


def has_service_prefix(host: str, service: str) -> bool:
    label = cloud_run_service_label(host)
    if label is None or not label.startswith(service + "-"):
        return False
    return URL_HASH_PATTERN.fullmatch(label.removeprefix(service + "-")) is not None


def is_candidate_service(host: str) -> bool:
    return has_service_prefix(host, CANDIDATE_SERVICE)


def is_production_service(host: str) -> bool:
    # Production's prefix is a prefix of the candidate's, so a candidate host is excluded first.
    return has_service_prefix(host, PRODUCTION_SERVICE) and not is_candidate_service(host)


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
class FeaturePlan:
    """How one driven feature is set in this phase: drawn from `bins`, or held at a value."""

    name: str
    bins: NumericBins | None  # None: no training range, held at FIXED_SECONDS
    missing_share: float = 0.0  # posted as missing readings (MISSABLE_FEATURES only)


@dataclass(frozen=True)
class StepTiming:
    step_id: str
    submitted_tick_ns: int
    started_tick_ns: int
    finished_tick_ns: int
    cpu_seconds: float | None


@dataclass(frozen=True)
class Plan:
    phase: Phase
    feature_version: str
    features: tuple[FeaturePlan, ...]  # the drawn features, then duration
    runs: tuple[tuple[StepTiming, ...], ...]
    # The planned bin of every drawn baseline value, per feature: what the preflight expects.
    expected_bins: Mapping[str, Mapping[int, int]]
    # Planned missing readings per missable feature, in both phases.
    expected_missing: Mapping[str, int]
    undriven: tuple[str, ...]


def feature_plans(reference: Reference) -> tuple[FeaturePlan, ...]:
    inputs = INPUTS_BY_FEATURE_VERSION[reference.feature_version]
    plans = []
    for name in (*DRAWN_FEATURES, DURATION_FEATURE):
        if name not in inputs:
            continue
        bins = reference.features.get(name)
        if name in reference.features and bins is None:
            raise DemoError(f"reference feature {name} must be numeric, not a category")
        missing = bins.missing_share if bins is not None and name in MISSABLE_FEATURES else 0.0
        ranged = bins if bins is not None and bins.has_range else None
        plans.append(FeaturePlan(name, ranged, missing))
    return tuple(plans)


def allocate(shares: Sequence[float], count: int) -> list[int]:
    """`count` split across bins in proportion to `shares` (largest remainder, ties low first)."""
    total = sum(shares)
    if total <= 0:
        raise DemoError("a reference feature with a range has no measured share")
    quotas = [count * share / total for share in shares]
    counts = [math.floor(quota) for quota in quotas]
    by_remainder = sorted(range(len(shares)), key=lambda i: (counts[i] - quotas[i], i))
    for index in by_remainder[: count - sum(counts)]:
        counts[index] += 1
    return counts


def value_in_bin(bins: NumericBins, index: int, lower: float | None, rng: random.Random) -> float:
    """A value inside bin `index`, at least BIN_MARGIN of the bin's width from its edges.

    The open-ended outer bins are given one adjacent bin's width: the lowest spans
    [c1 - (c2 - c1), c1) clipped at `lower`, the top (cm, cm + (cm - c[m-1])].
    """
    edges = bins.edges
    if index == 0:
        high = edges[0]
        low = high - (edges[1] - edges[0])
        if lower is not None:
            low = max(low, lower)
        if high <= low:
            return high  # an edge at the lower bound: the bin holds exactly that value
        return low + (high - low) * rng.uniform(BIN_MARGIN, 1 - BIN_MARGIN)
    if index == len(edges):
        low = edges[-1]
        high = low + (edges[-1] - edges[-2])
    else:
        low, high = edges[index - 1], edges[index]
    return low + (high - low) * rng.uniform(BIN_MARGIN, 1 - BIN_MARGIN)


def shifted_value(bins: NumericBins, rng: random.Random) -> float:
    span = bins.edges[-1] - bins.edges[0]
    return bins.edges[-1] + span * rng.uniform(SHIFT_MIN_SPANS, SHIFT_MAX_SPANS)


def draw(
    feature: FeaturePlan, phase: Phase, count: int, rng: random.Random
) -> tuple[list[float | None], dict[int, int], int]:
    """`count` values of one drawn feature (None: a missing reading), the bins the baseline's
    measured values were drawn in, and how many readings are missing.

    The missing readings are `missing_share` of `count` (largest remainder) in both phases, and
    in the baseline are allocated together with the bins, so measured and missing readings both
    follow the reference's shares. They are spread over the steps by the seeded shuffle.
    """
    if feature.bins is None or phase == "shifted":
        missing = allocate([1 - feature.missing_share, feature.missing_share], count)[1]
        measured = count - missing
        if feature.bins is None:
            values: list[float | None] = [FIXED_SECONDS[feature.name]] * measured
        else:
            values = [shifted_value(feature.bins, rng) for _ in range(measured)]
        values += [None] * missing
        rng.shuffle(values)
        return values, {}, missing
    lower = LOWER_BOUNDS[feature.name]
    if lower is None and feature.bins.edges[0] >= 0:
        lower = 0.0  # no negative values unless training's own lowest edge is negative
    *planned, missing = allocate([*feature.bins.shares, feature.missing_share], count)
    values = [
        value_in_bin(feature.bins, index, lower, rng)
        for index, times in enumerate(planned)
        for _ in range(times)
    ]
    values += [None] * missing
    rng.shuffle(values)
    return values, {index: times for index, times in enumerate(planned) if times}, missing


def seconds_to_ns(seconds: float) -> int:
    return round(seconds * NANOSECONDS_PER_SECOND)


def build_plan(reference: Reference, phase: Phase, runs: int) -> Plan:
    """The step timings of every run of this phase. Deterministic for a reference and count."""
    rng = random.Random(f"{RANDOM_SEED}:{phase}")
    features = feature_plans(reference)
    by_name = {feature.name: feature for feature in features}
    steps = runs * STEPS_PER_RUN
    drawn: dict[str, list[float | None]] = {}
    expected: dict[str, Mapping[int, int]] = {}
    expected_missing: dict[str, int] = {}
    for name in DRAWN_FEATURES:
        # A gap needs a previous step; a feature the version lacks still needs ordinary values.
        count = runs * (STEPS_PER_RUN - 1) if name == "previous_step_gap_seconds" else steps
        feature = by_name.get(name, FeaturePlan(name, None))
        drawn[name], expected[name], missing = draw(feature, phase, count, rng)
        if name in MISSABLE_FEATURES:
            expected_missing[name] = missing
    duration = by_name.get(DURATION_FEATURE)
    duration_floor = (
        [shifted_value(duration.bins, rng) for _ in range(steps)]
        if phase == "shifted" and duration is not None and duration.bins is not None
        else None
    )
    planned_runs = []
    for run in range(runs):
        timings: list[StepTiming] = []
        for position in range(STEPS_PER_RUN):
            step = run * STEPS_PER_RUN + position
            queue, execution = drawn["queue_seconds"][step], drawn["execution_seconds"][step]
            # Only MISSABLE_FEATURES are ever None, so the ticks always have values.
            if queue is None or execution is None:
                raise DemoError("a step's queue or execution time cannot be missing")
            if duration_floor is not None:
                # Raise execution so the sum is above the duration's top edge as well.
                execution = max(execution, duration_floor[step] - queue)
            if position == 0:
                submitted = TICK_ORIGIN_NS
            else:
                gap = drawn["previous_step_gap_seconds"][run * (STEPS_PER_RUN - 1) + position - 1]
                if gap is None:
                    raise DemoError("a step's previous_step_gap_seconds cannot be missing")
                submitted = timings[-1].finished_tick_ns + seconds_to_ns(gap)
                if submitted <= timings[-1].submitted_tick_ns:
                    raise DemoError(
                        "a drawn negative previous_step_gap_seconds would reorder the steps; "
                        "this reference's gaps need overlapping steps the demo cannot post"
                    )
            started = submitted + seconds_to_ns(queue)
            timings.append(
                StepTiming(
                    step_id=f"{STEP_ID_PREFIX}-step-{position + 1:02d}",
                    submitted_tick_ns=submitted,
                    started_tick_ns=started,
                    finished_tick_ns=started + seconds_to_ns(execution),
                    cpu_seconds=drawn["cpu_seconds"][step],
                )
            )
        planned_runs.append(tuple(timings))
    undriven = tuple(
        name for name in reference.features if name not in {feature.name for feature in features}
    )
    return Plan(
        phase,
        reference.feature_version,
        features,
        tuple(planned_runs),
        expected,
        expected_missing,
        undriven,
    )


def step_events(run_id: UUID, timings: Sequence[StepTiming]) -> list[StepEvent]:
    """Every step's queued, running and completed events, in order."""
    trace_id = uuid4().hex
    events = []
    for timing in timings:
        span_id = uuid4().hex[:16]
        if int(span_id, 16) == 0:
            span_id = "0000000000000001"  # span IDs must be nonzero
        for sequence, state in enumerate(("queued", "running", "completed")):
            events.append(
                StepEvent(
                    contract_version=CONTRACT_VERSION,
                    record_type="step_event",
                    run_id=run_id,
                    task_id=TASK_ID,
                    event_id=uuid4(),
                    step_id=timing.step_id,
                    step_type=STEP_TYPE,
                    parent_step_id=None,
                    trace_id=trace_id,
                    span_id=span_id,
                    resource_id=None,
                    service_id=None,
                    sequence=sequence,
                    state=state,
                    observed_at=datetime.now(UTC),
                    clock_id=CLOCK_ID,
                    submitted_tick_ns=timing.submitted_tick_ns,
                    started_tick_ns=None if state == "queued" else timing.started_tick_ns,
                    finished_tick_ns=timing.finished_tick_ns if state == "completed" else None,
                    cpu_seconds=timing.cpu_seconds if state == "completed" else None,
                    cpu_scope=(
                        "process"
                        if state == "completed" and timing.cpu_seconds is not None
                        else None
                    ),
                    reason=None,
                )
            )
    return events


def planned_feature_values(plan: Plan) -> tuple[dict[str, list[float]], Counter[str]]:
    """Each driven feature's measured values over all planned steps, and how many steps read it
    as missing, from the repo's own feature code."""
    compute = COMPUTE_BY_FEATURE_VERSION[plan.feature_version]
    values: dict[str, list[float]] = {feature.name: [] for feature in plan.features}
    missing: Counter[str] = Counter()
    preflight_run_id = UUID(int=1)
    for timings in plan.runs:
        try:
            computed = compute(step_events(preflight_run_id, timings), [], None)
        except ValueError as error:
            raise DemoError(f"the planned steps are not valid live evidence: {error}") from error
        if len(computed.rows) != len(timings) or computed.invalid_step_ids:
            raise DemoError("the planned steps did not all produce feature rows")
        for row in computed.rows:
            row_values = row.features.model_dump()
            for name, collected in values.items():
                if row_values[name] is None:
                    missing[name] += 1
                else:
                    collected.append(row_values[name])
    return values, missing


def preflight(plan: Plan) -> dict[str, str]:
    """Check every driven value lands where the phase intends; describe each feature's outcome."""
    computed, missing = planned_feature_values(plan)
    described = {}
    for feature in plan.features:
        values = computed[feature.name]
        expected_missing = plan.expected_missing.get(feature.name)
        if expected_missing is not None and missing[feature.name] != expected_missing:
            raise DemoError(f"planned {feature.name} readings are not missing as planned")
        missing_note = (
            f"; {expected_missing} missing (training missing share {feature.missing_share:g})"
            if expected_missing
            else ""
        )
        if feature.bins is None:
            described[feature.name] = f"no training range: held fixed{missing_note}"
            continue
        bins = [feature.bins.bin_of(value) for value in values]
        if plan.phase == "shifted":
            if any(index != feature.bins.top_bin for index in bins):
                raise DemoError(f"planned {feature.name} values are not all above the top edge")
            described[feature.name] = (
                f"all {len(values)} measured above the top edge {feature.bins.edges[-1]:g} "
                f"(lowest {min(values):g}){missing_note}"
            )
            continue
        expected = plan.expected_bins.get(feature.name)
        if expected is None:  # duration in the baseline: the sum of drawn values, not drawn
            described[feature.name] = (
                f"follows queue + execution: {sum(1 for i in bins if i == feature.bins.top_bin)}"
                f" of {len(values)} in the top bin"
            )
            continue
        counted = {index: bins.count(index) for index in set(bins)}
        if counted != dict(expected):
            raise DemoError(
                f"planned {feature.name} values do not land in their planned bins; the "
                "reference's bins may be narrower than a nanosecond tick"
            )
        proportion = (
            "measured and missing readings in proportion to the training shares and missing share"
            if feature.name in plan.expected_missing
            else "in proportion to the training shares"
        )
        described[feature.name] = (
            f"{len(values)} measured across {len(counted)} of {feature.bins.top_bin + 1} bins"
            f"{missing_note}; {proportion}"
        )
    return described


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


def default_post(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, str]:
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")


class LiveWorker:
    """POSTs live API requests with the token; the token stays out of repr and every message."""

    def __init__(self, base_url: str, token: str, post: Post):
        self.base_url = base_url
        self._token = token
        self._post = post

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


def registration() -> RunCreate:
    return RunCreate(
        contract_version=CONTRACT_VERSION,
        request_id=uuid4(),
        task_id=TASK_ID,
        configuration_digest=SYNTHETIC_CONFIGURATION_DIGEST,
        clock_ids=[CLOCK_ID],
        resources=[],
        model=MODEL_LABEL,
    )


def post_run(worker: LiveWorker, timings: Sequence[StepTiming]) -> UUID:
    """Register one run, start it, send its steps in one batch and complete it."""
    run_id = worker.send("/v1/live/runs", registration(), CreateResult).run_id
    try:
        running = worker.send(
            f"/v1/live/runs/{run_id}/state",
            RunChange(change_id=uuid4(), expected_revision=0, state="running", reason=None),
            ChangeResult,
        )
        result = worker.send(
            f"/v1/live/runs/{run_id}/records",
            LiveBatch(records=step_events(run_id, timings)),
            BatchResult,
        )
        if result.gaps or any(ack.disposition != "applied" for ack in result.acknowledgements):
            raise DemoError(f"run {run_id}: the worker did not apply every step event")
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
        help="candidate (https) or loopback worker URL; the candidate allowlist is by service "
        "name only, so a service named agentwatch-worker-candidate in any GCP project matches",
    )
    parser.add_argument(
        "--token-env", required=True, help="NAME of the environment variable holding the token"
    )
    parser.add_argument("--reference", type=Path, required=True, help="reference-stats.json")
    parser.add_argument("--phase", required=True, metavar="{baseline,shifted}")
    parser.add_argument("--runs", required=True, help=f"runs to post, 1 to {MAX_RUNS}")
    return parser.parse_args(argv)


def print_plan(
    plan: Plan, reference: Reference, base_url: str, outcomes: Mapping[str, str]
) -> None:
    steps = len(plan.runs) * STEPS_PER_RUN
    print(
        f"Synthetic {plan.phase} runs for {base_url}: {len(plan.runs)} runs, {steps} steps, "
        f"task {TASK_ID}, model label {MODEL_LABEL}"
    )
    print(
        f"Reference: {reference.model_identity or 'model identity not recorded'}, "
        f"{plan.feature_version}"
    )
    for name, outcome in outcomes.items():
        print(f"  {name}: {outcome}")
    if plan.undriven:
        print(
            f"  not driven ({len(plan.undriven)}): {', '.join(plan.undriven)}; posted runs carry "
            "no resource samples and no model, test or retrieval timings"
        )


def main(argv: Sequence[str] | None = None, post: Post = default_post) -> int:
    args = parse_args(argv)
    posted = 0
    try:
        phase, runs = checked_phase(args.phase), checked_runs(args.runs)
        base_url = check_worker_url(args.worker_url)
        token = read_token(args.token_env)
        reference = load_reference(args.reference)
        plan = build_plan(reference, phase, runs)
        outcomes = preflight(plan)
    except DemoError as error:
        print(f"demo_drift: {error}", file=sys.stderr)
        return EXIT_USAGE
    print_plan(plan, reference, base_url, outcomes)
    worker = LiveWorker(base_url, token, post)
    try:
        for timings in plan.runs:
            run_id = post_run(worker, timings)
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
