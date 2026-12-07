"""Counting live feature rows into the bins of a model's training reference (drift monitoring).

The worker holds no reference and decides nothing: the monitor sends each feature's bin edges or
categories (from `reference-stats.json`, built by `agentwatch_model.reference_stats`) and the worker
returns how many live rows fall in each bin. PSI and thresholds live in the caller.

Binning rules, which must match the reference builder or live and training shares are not
comparable:

- Numeric: `bisect.bisect_left(edges, value)`, the same rule as numpy's
  `searchsorted(edges, value, side="left")`. Bin i holds (edges[i-1], edges[i]], so a value equal
  to an edge is in the lower bin. `counts` has `len(edges) + 1` entries.
- Category: the key is `str(value)`, so `True` is "True". A value not in `categories` counts in the
  last (overflow) bin, at index `len(categories)`; `counts` has `len(categories) + 1` entries.
- Missing: `None` and NaN are counted in `missing`, never in a bin. So is a reading that cannot be
  a number for a numeric feature (a string or a bool, which is a category value, as when the
  reference had no measured reading and so no edges) and a non-finite number (an infinity): it has
  no bin, and counting it as zero would fabricate a reading.
"""

import math
from bisect import bisect_left
from collections.abc import Sequence
from itertools import pairwise
from typing import Annotated, Literal, Self

from agentwatch_sdk.attribution import ModelIdentityView
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_EDGES = 64
MAX_CATEGORIES = 64
MAX_FEATURES = 80
MAX_NAME_LENGTH = 128
MAX_CATEGORY_LENGTH = 256
MIN_WINDOW_HOURS = 1
MAX_WINDOW_HOURS = 168
MIN_RUNS = 1
MAX_RUNS = 500
MAX_FEATURE_VERSION_LENGTH = 64
# Wall-time budget of one drift read, checked before each run is read. The handler shares a
# threadpool with ingest, and the 5 s statement timeout bounds a statement, not the 500 runs.
DRIFT_DEADLINE_SECONDS = 20.0

DriftRefusalCode = Literal["no_model", "feature_version_mismatch"]
TruncationReason = Literal["max_runs", "deadline"]


class DriftRefusal(Exception):
    """The worker will not count: there is no serving model, or the reference is for another
    feature version than the one it serves."""

    def __init__(self, code: DriftRefusalCode, message: str) -> None:
        super().__init__(message)
        self.code = code


class UnknownFeatureError(ValueError):
    """A requested feature is not an input of the serving model's feature version."""


class DriftModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class FeatureSpec(DriftModel):
    """One feature's bins: `edges` for a numeric one, `categories` for a category one."""

    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    kind: Literal["numeric", "category"]
    edges: list[float] = Field(default_factory=list, max_length=MAX_EDGES)
    categories: list[Annotated[str, Field(max_length=MAX_CATEGORY_LENGTH)]] = Field(
        default_factory=list, max_length=MAX_CATEGORIES
    )

    @field_validator("edges")
    @classmethod
    def edges_increase(cls, edges: list[float]) -> list[float]:
        if any(upper <= lower for lower, upper in pairwise(edges)):
            raise ValueError("edges must be strictly increasing")
        return edges

    @field_validator("categories")
    @classmethod
    def categories_are_distinct(cls, categories: list[str]) -> list[str]:
        if len(set(categories)) != len(categories):
            raise ValueError("categories must be distinct")
        return categories

    @model_validator(mode="after")
    def only_the_kinds_fields(self) -> Self:
        if self.kind == "numeric" and self.categories:
            raise ValueError("a numeric feature has edges, not categories")
        if self.kind == "category" and self.edges:
            raise ValueError("a category feature has categories, not edges")
        return self


class DriftRequest(DriftModel):
    feature_version: str = Field(min_length=1, max_length=MAX_FEATURE_VERSION_LENGTH)
    window_hours: int = Field(ge=MIN_WINDOW_HOURS, le=MAX_WINDOW_HOURS)
    max_runs: int = Field(ge=MIN_RUNS, le=MAX_RUNS)
    features: list[FeatureSpec] = Field(min_length=1, max_length=MAX_FEATURES)

    @field_validator("features")
    @classmethod
    def names_are_distinct(cls, features: list[FeatureSpec]) -> list[FeatureSpec]:
        names = [feature.name for feature in features]
        if len(set(names)) != len(names):
            raise ValueError("feature names must be distinct")
        return features


class FeatureCounts(DriftModel):
    """Live rows per bin (see the module docstring for the layout) and rows with no reading."""

    counts: list[int]
    missing: int


class DriftResponse(DriftModel):
    """Counts of the serving model's live rows from closed runs in the window.

    `runs` are the runs read; `skipped_runs` closed runs in the window whose evidence could not
    be turned into feature rows (or that vanished before being read), which are in neither `runs`
    nor the counts. `steps` and the counts cover completed steps only, the ones the model scores.
    `truncated` is set when the newest closed runs were read but not all of them: `truncated_by`
    is "max_runs" when more closed runs than `max_runs` were in the window and "deadline" when
    the read stopped at `DRIFT_DEADLINE_SECONDS` (it wins when both apply); null otherwise.
    """

    feature_version: str
    serving_key: str
    identity: ModelIdentityView | None
    window_hours: int
    runs: int
    skipped_runs: int
    steps: int
    truncated: bool
    truncated_by: TruncationReason | None
    features: dict[str, FeatureCounts]


def is_missing_numeric(value: object) -> bool:
    """Whether a reading has no numeric bin: absent, NaN, infinite, or not a number."""
    if value is None or isinstance(value, bool) or not isinstance(value, int | float):
        return True
    # An int is finite whatever its size; isfinite would overflow converting a huge one.
    return isinstance(value, float) and not math.isfinite(value)


def is_missing_category(value: object) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def bin_counts(values: Sequence[object], spec: FeatureSpec) -> tuple[list[int], int]:
    """Per-bin counts of `values` for `spec`, and how many had no usable reading."""
    missing = 0
    if spec.kind == "numeric":
        counts = [0] * (len(spec.edges) + 1)
        for value in values:
            if is_missing_numeric(value):
                missing += 1
            else:
                counts[bisect_left(spec.edges, value)] += 1
        return counts, missing
    index = {category: position for position, category in enumerate(spec.categories)}
    overflow = len(spec.categories)
    counts = [0] * (overflow + 1)
    for value in values:
        if is_missing_category(value):
            missing += 1
        else:
            counts[index.get(str(value), overflow)] += 1
    return counts, missing
