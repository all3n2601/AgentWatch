"""Decide a model's drift verdict from its training reference and the live feature counts.

Pure decisions over plain values: the caller loads `reference-stats.json`, reads the worker's
counting endpoint and passes both in; nothing here talks to a registry or the worker. Each feature
is scored with the population stability index (PSI) over the reference's own bins plus a missing
bin (and, for category features, an overflow bin for categories the reference never saw). A missing
reading is its own bin, never counted as zero. Thresholds come from a committed file declared
before any live evaluation (`drift-v2.toml`; `drift-v1.toml` is the historical declaration and still
loads). Inputs the thresholds declare `unscored_features` have no live producer, so they take no
part in the score; a feature that merely reads missing live is still scored.
"""

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

FeatureStatus = Literal["ok", "warn", "breach"]
VerdictStatus = Literal["ok", "warn", "breach", "insufficient_data", "no_reference"]


@dataclass(frozen=True)
class Thresholds:
    version: str
    psi_warn: float
    psi_breach: float
    min_steps: int
    min_runs: int
    max_runs: int
    window_hours: int
    check_every_hours: int
    breach_feature_count: int
    psi_floor: float
    # Inputs with no live producer; the reference may carry them, the score ignores them.
    unscored_features: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeatureVerdict:
    psi: float
    status: FeatureStatus


@dataclass(frozen=True)
class Verdict:
    status: VerdictStatus
    steps: int
    runs: int
    features: dict[str, FeatureVerdict]
    reason: str | None
    truncated_by: str | None = None  # informational: why the read stopped early, if it did
    unscored: tuple[str, ...] = ()  # declared-unscored inputs present in the reference, sorted


_FLOAT_KEYS = ("psi_warn", "psi_breach", "psi_floor")
_INT_KEYS = (
    "min_steps",
    "min_runs",
    "max_runs",
    "window_hours",
    "check_every_hours",
    "breach_feature_count",
)
_KEYS = {"version", *_FLOAT_KEYS, *_INT_KEYS}
_OPTIONAL_KEYS = {"unscored_features"}


def load_thresholds(path: Path) -> Thresholds:
    """Read and validate a thresholds file; any unknown, missing or invalid key is an error."""
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    unknown = sorted(set(raw) - _KEYS - _OPTIONAL_KEYS)
    if unknown:
        raise ValueError(f"{path}: unknown threshold keys {unknown}")
    missing = sorted(_KEYS - set(raw))
    if missing:
        raise ValueError(f"{path}: missing threshold keys {missing}")
    if not isinstance(raw["version"], str) or not raw["version"]:
        raise TypeError(f"{path}: version must be a non-empty string")
    values: dict[str, Any] = {"version": raw["version"]}
    for key in _FLOAT_KEYS:
        value = raw[key]
        # bool is an int subclass; a TOML `true` is never a threshold.
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(f"{path}: {key} must be a number, got {value!r}")
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{path}: {key} must be positive and finite, got {value!r}")
        values[key] = float(value)
    if values["psi_floor"] >= 1:
        raise ValueError(f"{path}: psi_floor must be below 1, got {values['psi_floor']!r}")
    for key in _INT_KEYS:
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{path}: {key} must be an integer, got {value!r}")
        if value <= 0:
            raise ValueError(f"{path}: {key} must be positive, got {value!r}")
        values[key] = value
    if values["psi_warn"] >= values["psi_breach"]:
        raise ValueError(
            f"{path}: psi_warn ({values['psi_warn']}) must be below psi_breach "
            f"({values['psi_breach']})"
        )
    values["unscored_features"] = _unscored_features(path, raw.get("unscored_features", []))
    return Thresholds(**values)


def _unscored_features(path: Path, value: object) -> tuple[str, ...]:
    """The declared unscored names: a list of unique, non-empty strings."""
    if not isinstance(value, list) or not all(isinstance(name, str) and name for name in value):
        raise TypeError(f"{path}: unscored_features must be a list of non-empty strings")
    if len(set(value)) != len(value):
        raise ValueError(f"{path}: unscored_features must not repeat a name, got {value!r}")
    return tuple(value)


def _is_number(value: object) -> bool:
    """A finite int or float; bool is an int subclass but never a reading."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int too large for a float is not a usable reading
        return False


def _whole_count(counts: Mapping[str, Any], key: str) -> int:
    """`counts[key]` as a non-negative whole number; anything else is a malformed payload."""
    if key not in counts:
        raise ValueError(f"live counts are missing {key!r}")
    value = counts[key]
    if not _is_number(value) or value < 0 or value != int(value):
        raise ValueError(f"live counts {key!r} must be a finite whole number >= 0, got {value!r}")
    return int(value)


def psi(
    reference_shares: Sequence[float], live_counts: Sequence[int | float], floor: float
) -> float:
    """Population stability index: the sum over bins of (l - r) * ln(l / r).

    `l` is the live share (count over all live rows, missing bin included) and `r` the reference
    share, each floored at `floor` so an empty bin keeps the logarithm finite. Shares are not
    renormalised after flooring. A reading that is not a finite number (a NaN, an infinity, a
    bool, a negative count, a reference share outside [0, 1]) raises rather than being floored,
    since a malformed reading must never come out as a passing PSI.
    """
    if len(reference_shares) != len(live_counts):
        raise ValueError(
            f"reference has {len(reference_shares)} bins but live counts have {len(live_counts)}"
        )
    for reference_share in reference_shares:
        if not _is_number(reference_share) or not 0.0 <= reference_share <= 1.0:
            raise ValueError(
                f"reference share must be finite and in [0, 1], got {reference_share!r}"
            )
    for live_count in live_counts:
        if not _is_number(live_count) or live_count < 0:
            raise ValueError(f"live count must be a finite number >= 0, got {live_count!r}")
    total = sum(live_counts)
    if total <= 0:
        raise ValueError("no live rows to compare against the reference")
    value = 0.0
    for reference_share, live_count in zip(reference_shares, live_counts, strict=True):
        reference = max(reference_share, floor)
        live = max(live_count / total, floor)
        value += (live - reference) * math.log(live / reference)
    return value


def classify_psi(value: float, thresholds: Thresholds) -> FeatureStatus:
    """A PSI exactly at a limit is already at that limit's status; a non-finite PSI is refused."""
    if not math.isfinite(value):
        raise ValueError(f"PSI must be finite, got {value!r}")
    if value >= thresholds.psi_breach:
        return "breach"
    if value >= thresholds.psi_warn:
        return "warn"
    return "ok"


def _reference_bins(name: str, feature: Mapping[str, Any]) -> list[float]:
    """The reference shares aligned with the live counts: bins, then (category) overflow, missing."""
    shares = list(feature["shares"])
    missing_share = feature["missing_share"]
    kind = feature["kind"]
    if kind == "numeric":
        return [*shares, missing_share]
    if kind == "category":
        # Categories unseen in training land in the overflow bin, which has no reference mass.
        return [*shares, 0.0, missing_share]
    raise ValueError(f"feature {name!r}: unknown reference kind {kind!r}")


def _feature_verdict(
    name: str,
    reference_feature: Mapping[str, Any],
    live_feature: Mapping[str, Any] | None,
    thresholds: Thresholds,
) -> FeatureVerdict:
    if live_feature is None:
        raise ValueError(f"feature {name!r} is in the reference but absent from the live counts")
    reference_bins = _reference_bins(name, reference_feature)
    live_bins = [*live_feature["counts"], live_feature["missing"]]
    if len(reference_bins) != len(live_bins):
        raise ValueError(
            f"feature {name!r}: reference has {len(reference_bins)} bins but live counts have "
            f"{len(live_bins)}"
        )
    try:
        value = psi(reference_bins, live_bins, thresholds.psi_floor)
        return FeatureVerdict(psi=value, status=classify_psi(value, thresholds))
    except ValueError as error:
        raise ValueError(f"feature {name!r}: {error}") from error


def decide(
    reference: Mapping[str, Any] | None,
    counts: Mapping[str, Any] | None,
    thresholds: Thresholds,
) -> Verdict:
    """Return the model's drift verdict.

    `no_reference` when there is no reference to compare with; `insufficient_data` when there are
    no counts or too few steps or runs; otherwise `breach` when `breach_feature_count` or more
    features breach, `warn` when any feature warns or breaches, else `ok`. A truncated read still
    gives a verdict from what was read. Features named in `thresholds.unscored_features` have no
    live producer: they take no part in the PSI, the breach count or the counts check, and the
    verdict lists the ones the reference carries in `unscored`. `counts` must carry `steps` and
    `runs`; a malformed payload (missing keys, non-finite or negative counts, mismatched bins)
    raises instead of passing.
    """
    if not reference or not reference.get("features"):
        return Verdict("no_reference", 0, 0, {}, "no reference statistics for this model")
    if counts is None:
        return Verdict("insufficient_data", 0, 0, {}, "no live counts were read")
    steps = _whole_count(counts, "steps")
    runs = _whole_count(counts, "runs")
    truncated_by = counts.get("truncated_by")
    shortfalls = []
    if steps < thresholds.min_steps:
        shortfalls.append(f"{steps} live steps, fewer than the {thresholds.min_steps} required")
    if runs < thresholds.min_runs:
        shortfalls.append(f"{runs} live runs, fewer than the {thresholds.min_runs} required")
    if shortfalls:
        return Verdict("insufficient_data", steps, runs, {}, "; ".join(shortfalls), truncated_by)
    live_features = counts["features"]
    unscored = tuple(sorted(set(thresholds.unscored_features) & set(reference["features"])))
    features = {
        name: _feature_verdict(name, feature, live_features.get(name), thresholds)
        for name, feature in reference["features"].items()
        if name not in thresholds.unscored_features
    }
    if not features:
        reason = "every reference feature is declared unscored, so there is nothing to compare"
        return Verdict("no_reference", steps, runs, {}, reason, truncated_by, unscored)
    breached = sum(1 for feature in features.values() if feature.status == "breach")
    status: VerdictStatus
    if breached >= thresholds.breach_feature_count:
        status = "breach"
    elif any(feature.status != "ok" for feature in features.values()):
        status = "warn"
    else:
        status = "ok"
    return Verdict(status, steps, runs, features, None, truncated_by, unscored)
