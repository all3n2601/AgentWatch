"""Counting live rows into drift bins: pure behavior, no database.

Every value here is a synthetic fixture, never recorded-run evidence.
"""

import numpy as np
import pytest
from agentwatch_worker.drift import (
    MAX_FEATURES,
    DriftRequest,
    FeatureSpec,
    bin_counts,
)
from pydantic import ValidationError


def numeric(*edges: float) -> FeatureSpec:
    return FeatureSpec(name="cpu_seconds", kind="numeric", edges=list(edges))


def category(*categories: str) -> FeatureSpec:
    return FeatureSpec(name="resource", kind="category", categories=list(categories))


def request(features: list[dict], **changes: object) -> dict:
    return {
        "feature_version": "step-features-v3",
        "window_hours": 24,
        "max_runs": 200,
        "features": features,
    } | changes


def test_value_equal_to_edge_goes_to_lower_bin() -> None:
    counts, missing = bin_counts([1.0, 2.0, 3.0, 0.5, 3.5], numeric(1.0, 2.0, 3.0))

    # (-inf,1] holds 1.0 and 0.5; (1,2] holds 2.0; (2,3] holds 3.0; (3,inf) holds 3.5.
    assert counts == [2, 1, 1, 1]
    assert missing == 0


def test_numeric_binning_matches_numpy_searchsorted_of_the_reference_builder() -> None:
    edges = [-1.5, 0.0, 0.25, 7.0]
    values = [-9.0, -1.5, -1.4999, 0.0, 0.1, 0.25, 0.2500001, 7.0, 7.1, 1e12, -1e12, 3, 0]
    expected = np.bincount(np.searchsorted(edges, values, side="left"), minlength=len(edges) + 1)

    counts, missing = bin_counts(values, numeric(*edges))

    assert counts == expected.tolist()
    assert missing == 0


def test_numeric_without_edges_counts_every_reading_in_its_one_bin() -> None:
    assert bin_counts([1.0, -4.0, 0.0], numeric()) == ([3], 0)


def test_missing_none_is_counted_separately_not_in_lowest_bin() -> None:
    counts, missing = bin_counts([None, 0.5, None, float("nan")], numeric(1.0))

    assert counts == [1, 0]
    assert missing == 3


@pytest.mark.parametrize("value", ["slow", True, float("inf"), float("-inf"), [1.0]])
def test_unusable_numeric_reading_is_missing_never_zero(value: object) -> None:
    # A reference with edges [] built from an all-missing column can meet strings or booleans
    # live; a non-finite number has no bin. None of them may land in a bin, the lowest included.
    counts, missing = bin_counts([value, 5.0], numeric(1.0))

    assert counts == [0, 1]
    assert missing == 1


def test_category_unseen_value_goes_to_overflow_bin() -> None:
    counts, missing = bin_counts(["gpu", "cpu", "tpu", "cpu", "disk"], category("cpu", "gpu"))

    assert counts == [2, 1, 2]
    assert missing == 0


def test_category_missing_is_counted_separately_and_overflow_exists_when_empty() -> None:
    assert bin_counts([None, float("nan")], category("cpu")) == ([0, 0], 2)
    assert bin_counts(["x"], category()) == ([1], 0)


def test_bool_values_use_str_true_false_categories() -> None:
    # The reference keys categories by str(value): True is "True", not "true" or "1".
    counts, missing = bin_counts([True, False, True, None], category("False", "True"))

    assert counts == [1, 2, 0]
    assert missing == 1

    counts, _ = bin_counts([True, False], category("true", "false"))
    assert counts == [0, 0, 2]


def test_a_bool_is_a_category_value_before_it_is_a_number() -> None:
    # 1 and True differ: True is "True", the int 1 is "1".
    counts, _ = bin_counts([True, 1, 1.5], category("1", "True"))

    assert counts == [1, 1, 1]


def test_edges_must_increase() -> None:
    for edges in ([1.0, 1.0], [2.0, 1.0]):
        with pytest.raises(ValidationError):
            FeatureSpec(name="x", kind="numeric", edges=edges)
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="numeric", edges=[1.0, float("nan")])
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="numeric", edges=[1.0, float("inf")])


def test_a_spec_carries_only_its_kind_fields_within_bounds() -> None:
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="numeric", edges=[1.0], categories=["a"])
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="category", edges=[1.0], categories=["a"])
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="category", categories=["a", "a"])
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="numeric", edges=[float(i) for i in range(65)])
    with pytest.raises(ValidationError):
        FeatureSpec(name="x", kind="category", categories=[str(i) for i in range(65)])
    with pytest.raises(ValidationError):
        FeatureSpec(name="", kind="numeric")
    FeatureSpec(name="x", kind="numeric", edges=[float(i) for i in range(64)])
    FeatureSpec(name="x", kind="category", categories=[str(i) for i in range(64)])


def test_too_many_features_refused() -> None:
    def features(count: int) -> list[dict]:
        return [{"name": f"f{i}", "kind": "numeric"} for i in range(count)]

    assert len(DriftRequest.model_validate(request(features(MAX_FEATURES))).features) == 80
    for body in (features(MAX_FEATURES + 1), []):
        with pytest.raises(ValidationError):
            DriftRequest.model_validate(request(body))


def test_request_bounds_and_unique_feature_names() -> None:
    feature = {"name": "a", "kind": "numeric"}
    DriftRequest.model_validate(request([feature], window_hours=1, max_runs=1))
    DriftRequest.model_validate(request([feature], window_hours=168, max_runs=500))
    for changes in (
        {"window_hours": 0},
        {"window_hours": 169},
        {"max_runs": 0},
        {"max_runs": 501},
        {"feature_version": ""},
    ):
        with pytest.raises(ValidationError):
            DriftRequest.model_validate(request([feature], **changes))
    with pytest.raises(ValidationError):
        DriftRequest.model_validate(request([feature, feature]))
    with pytest.raises(ValidationError):
        DriftRequest.model_validate(request([feature | {"extra": 1}]))
