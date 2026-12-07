"""decide.py: the drift verdict from reference shares, live counts and declared thresholds. Pure
decisions over plain values; nothing here reads the worker or a registry."""

import importlib.util
import math
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from agentwatch_worker.attribution import NOT_LIVE_INPUTS

MONITOR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("model_monitor_decide", MONITOR / "decide.py")
decide_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(decide_module)

Thresholds = decide_module.Thresholds
classify_psi = decide_module.classify_psi
decide = decide_module.decide
load_thresholds = decide_module.load_thresholds
psi = decide_module.psi

THRESHOLDS = load_thresholds(MONITOR / "drift-v1.toml")
THRESHOLDS_V2 = load_thresholds(MONITOR / "drift-v2.toml")
FLOOR = THRESHOLDS.psi_floor


def numeric_reference(shares: list[float], missing_share: float = 0.0) -> dict:
    """A numeric feature: len(shares) bins, so len(shares) - 1 edges."""
    return {
        "kind": "numeric",
        "edges": [float(index) for index in range(len(shares) - 1)],
        "shares": shares,
        "missing_share": missing_share,
    }


def category_reference(categories: list[str], shares: list[float], missing_share=0.0) -> dict:
    return {
        "kind": "category",
        "categories": categories,
        "shares": shares,
        "missing_share": missing_share,
    }


def reference_of(**features: dict) -> dict:
    return {"version": 1, "feature_version": "features-v1", "features": features}


def counts_of(steps: int = 1000, runs: int = 50, **features: dict) -> dict:
    return {
        "steps": steps,
        "runs": runs,
        "truncated": False,
        "truncated_by": None,
        "features": features,
    }


def uniform_ten() -> dict:
    return numeric_reference([0.1] * 10)


def matching_counts(total: int = 1000) -> dict:
    return {"counts": [total // 10] * 10, "missing": 0}


def shifted_counts(total: int = 1000) -> dict:
    return {"counts": [total] + [0] * 9, "missing": 0}


def breaching_features(count: int, **others: dict) -> tuple[dict, dict]:
    reference = {f"shifted_{index}": uniform_ten() for index in range(count)}
    counts = {f"shifted_{index}": shifted_counts() for index in range(count)}
    reference.update({name: uniform_ten() for name in others})
    counts.update(others)
    return reference_of(**reference), counts_of(**counts)


def test_thresholds_file_pins_declared_values():
    assert load_thresholds(MONITOR / "drift-v1.toml") == Thresholds(
        version="drift-v1",
        psi_warn=0.10,
        psi_breach=0.25,
        min_steps=500,
        min_runs=10,
        max_runs=200,
        window_hours=24,
        check_every_hours=6,
        breach_feature_count=3,
        psi_floor=0.0001,
    )


def test_thresholds_refuse_an_unknown_key(tmp_path):
    text = (MONITOR / "drift-v1.toml").read_text() + "\npsi_warning = 0.2\n"
    path = tmp_path / "drift.toml"
    path.write_text(text)
    with pytest.raises(ValueError, match="psi_warning"):
        load_thresholds(path)


def test_thresholds_refuse_a_missing_key(tmp_path):
    text = "\n".join(
        line
        for line in (MONITOR / "drift-v1.toml").read_text().splitlines()
        if not line.startswith("min_runs")
    )
    path = tmp_path / "drift.toml"
    path.write_text(text)
    with pytest.raises(ValueError, match="min_runs"):
        load_thresholds(path)


@pytest.mark.parametrize(
    ("old", "new", "error", "match"),
    [
        ("psi_warn = 0.10", "psi_warn = 0.30", ValueError, "warn"),
        ("psi_warn = 0.10", "psi_warn = -0.10", ValueError, "psi_warn"),
        ("min_steps = 500", "min_steps = 500.5", TypeError, "min_steps"),
        ("min_steps = 500", "min_steps = 0", ValueError, "min_steps"),
        ("max_runs = 200", 'max_runs = "200"', TypeError, "max_runs"),
        ("psi_floor = 0.0001", "psi_floor = 0.0", ValueError, "psi_floor"),
        ("window_hours = 24", "window_hours = true", TypeError, "window_hours"),
    ],
)
def test_thresholds_refuse_invalid_values(tmp_path, old, new, error, match):
    path = tmp_path / "drift.toml"
    path.write_text((MONITOR / "drift-v1.toml").read_text().replace(old, new))
    with pytest.raises(error, match=match):
        load_thresholds(path)


def test_identical_distribution_has_zero_psi():
    assert psi([0.25, 0.25, 0.25, 0.25], [250, 250, 250, 250], FLOOR) == pytest.approx(0.0)


def test_floor_keeps_psi_finite_for_an_empty_live_bin():
    value = psi([0.5, 0.5], [1000, 0], FLOOR)
    assert math.isfinite(value)
    assert value == pytest.approx(
        (1 - 0.5) * math.log(1 / 0.5) + (FLOOR - 0.5) * math.log(FLOOR / 0.5)
    )


def test_floor_keeps_psi_finite_for_an_empty_reference_bin():
    assert math.isfinite(psi([1.0, 0.0], [500, 500], FLOOR))


def test_psi_refuses_zero_live_rows_and_mismatched_bins():
    with pytest.raises(ValueError, match="no live rows"):
        psi([0.5, 0.5], [0, 0], FLOOR)
    with pytest.raises(ValueError, match="bins"):
        psi([0.5, 0.5], [1, 2, 3], FLOOR)


def test_thresholds_refuse_a_floor_of_one_or_more(tmp_path):
    path = tmp_path / "drift.toml"
    path.write_text(
        (MONITOR / "drift-v1.toml").read_text().replace("psi_floor = 0.0001", "psi_floor = 1.0")
    )
    with pytest.raises(ValueError, match="psi_floor"):
        load_thresholds(path)


MALFORMED_PSI_INPUTS = [
    pytest.param([0.5, 0.5], [math.nan, 100], "live count", id="nan-live-count"),
    pytest.param([0.5, 0.5], [math.inf, 100], "live count", id="inf-live-count"),
    pytest.param([0.5, 0.5], [1200, -200], "live count", id="negative-live-count"),
    pytest.param([0.5, 0.5], [True, 100], "live count", id="bool-live-count"),
    pytest.param([0.5, 0.5], ["5", 100], "live count", id="string-live-count"),
    pytest.param([math.nan, 0.5], [100, 100], "reference share", id="nan-reference-share"),
    pytest.param([1.5, 0.5], [100, 100], "reference share", id="reference-share-above-one"),
    pytest.param([-0.1, 0.5], [100, 100], "reference share", id="negative-reference-share"),
]


@pytest.mark.parametrize(("shares", "counts", "match"), MALFORMED_PSI_INPUTS)
def test_psi_refuses_malformed_readings(shares, counts, match):
    with pytest.raises(ValueError, match=match):
        psi(shares, counts, FLOOR)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_classify_psi_refuses_a_non_finite_value(value):
    with pytest.raises(ValueError, match="finite"):
        classify_psi(value, THRESHOLDS)


@pytest.mark.parametrize(
    "live",
    [
        {"counts": [math.nan] + [100] * 9, "missing": 0},
        {"counts": [math.inf] + [100] * 9, "missing": 0},
        {"counts": [1200, -200] + [0] * 8, "missing": 0},
        {"counts": [100] * 10, "missing": math.nan},
        {"counts": [0] * 10, "missing": 0},
    ],
    ids=["nan", "inf", "negative", "nan-missing", "all-zero"],
)
def test_decide_refuses_malformed_live_counts_naming_the_feature(live):
    with pytest.raises(ValueError, match="'drifting'"):
        decide(reference_of(drifting=uniform_ten()), counts_of(drifting=live), THRESHOLDS)


@pytest.mark.parametrize("bad_share", [math.nan, 1.5])
def test_decide_refuses_a_malformed_reference_share_naming_the_feature(bad_share):
    reference = reference_of(drifting=numeric_reference([bad_share] + [0.1] * 9))
    with pytest.raises(ValueError, match="'drifting'"):
        decide(reference, counts_of(drifting=matching_counts()), THRESHOLDS)


BAD_TOTALS = [
    pytest.param(math.nan, id="nan"),
    pytest.param(math.inf, id="inf"),
    pytest.param(-1, id="negative"),
    pytest.param(True, id="bool"),
    pytest.param("1000", id="string"),
    pytest.param(12.5, id="fractional"),
    pytest.param(10**400, id="huge-int"),
]


@pytest.mark.parametrize("key", ["steps", "runs"])
@pytest.mark.parametrize("bad", BAD_TOTALS)
def test_decide_refuses_malformed_steps_and_runs(key, bad):
    counts = counts_of(feature=matching_counts())
    counts[key] = bad
    with pytest.raises(ValueError, match=key):
        decide(reference_of(feature=uniform_ten()), counts, THRESHOLDS)


@pytest.mark.parametrize("key", ["steps", "runs"])
def test_decide_refuses_missing_steps_and_runs(key):
    counts = counts_of(feature=matching_counts())
    del counts[key]
    with pytest.raises(ValueError, match=key):
        decide(reference_of(feature=uniform_ten()), counts, THRESHOLDS)


def test_psi_refuses_a_live_count_too_large_for_a_float():
    with pytest.raises(ValueError, match="live count"):
        psi([0.5, 0.5], [10**400, 100], FLOOR)


def test_decide_names_the_feature_for_a_live_count_too_large_for_a_float():
    live = {"counts": [10**400] + [100] * 9, "missing": 0}
    with pytest.raises(ValueError, match="'drifting'"):
        decide(reference_of(drifting=uniform_ten()), counts_of(drifting=live), THRESHOLDS)


def test_steps_and_runs_at_the_minimum_pass_and_one_below_does_not():
    reference = reference_of(feature=uniform_ten())
    live = matching_counts(500)
    assert decide(reference, counts_of(500, 10, feature=live), THRESHOLDS).status == "ok"
    assert (
        decide(reference, counts_of(499, 10, feature=live), THRESHOLDS).status
        == "insufficient_data"
    )
    assert (
        decide(reference, counts_of(500, 9, feature=live), THRESHOLDS).status == "insufficient_data"
    )


def test_shifted_distribution_breaches():
    reference = reference_of(feature=uniform_ten())
    verdict = decide(reference, counts_of(feature=shifted_counts()), THRESHOLDS)
    assert verdict.features["feature"].status == "breach"
    assert verdict.features["feature"].psi > THRESHOLDS.psi_breach


def test_boundary_values():
    assert classify_psi(0.0, THRESHOLDS) == "ok"
    assert classify_psi(math.nextafter(0.10, 0.0), THRESHOLDS) == "ok"
    assert classify_psi(0.10, THRESHOLDS) == "warn"
    assert classify_psi(math.nextafter(0.25, 0.0), THRESHOLDS) == "warn"
    assert classify_psi(0.25, THRESHOLDS) == "breach"
    assert classify_psi(math.nextafter(0.25, 1.0), THRESHOLDS) == "breach"


def test_matching_traffic_is_ok():
    verdict = decide(
        reference_of(feature=uniform_ten()), counts_of(feature=matching_counts()), THRESHOLDS
    )
    assert verdict.status == "ok"
    assert (verdict.steps, verdict.runs) == (1000, 50)
    assert verdict.features["feature"].status == "ok"
    assert verdict.reason is None


def test_three_breaching_features_breach_the_model():
    reference, counts = breaching_features(3)
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.status == "breach"
    assert [feature.status for feature in verdict.features.values()] == ["breach"] * 3


def test_two_breaching_one_warning_is_warn():
    # Moving 8 points of mass between two of the ten bins gives a PSI of about 0.18.
    warn_counts = {"counts": [180, 20, 100, 100, 100, 100, 100, 100, 100, 100], "missing": 0}
    reference, counts = breaching_features(2, warned=warn_counts)
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.features["warned"].status == "warn"
    assert verdict.status == "warn"


def test_a_single_warning_is_warn():
    warn_counts = {"counts": [180, 20, 100, 100, 100, 100, 100, 100, 100, 100], "missing": 0}
    verdict = decide(reference_of(a=uniform_ten()), counts_of(a=warn_counts), THRESHOLDS)
    assert verdict.status == "warn"


def test_breach_count_is_read_from_the_thresholds():
    reference, counts = breaching_features(2)
    assert decide(reference, counts, THRESHOLDS).status == "warn"
    strict = replace(THRESHOLDS, breach_feature_count=2)
    assert decide(reference, counts, strict).status == "breach"


def test_too_few_steps_is_insufficient_data():
    reference = reference_of(feature=uniform_ten())
    counts = counts_of(steps=499, feature=shifted_counts())
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.status == "insufficient_data"
    assert verdict.features == {}
    assert "499" in verdict.reason
    at_minimum = counts_of(steps=500, runs=10, feature=shifted_counts(500))
    assert decide(reference, at_minimum, THRESHOLDS).status == "warn"


def test_too_few_runs_is_insufficient_data():
    reference = reference_of(feature=uniform_ten())
    verdict = decide(reference, counts_of(runs=9, feature=shifted_counts()), THRESHOLDS)
    assert verdict.status == "insufficient_data"
    assert verdict.runs == 9
    assert "9" in verdict.reason


def test_no_counts_is_insufficient_data():
    verdict = decide(reference_of(feature=uniform_ten()), None, THRESHOLDS)
    assert verdict.status == "insufficient_data"
    assert (verdict.steps, verdict.runs) == (0, 0)


@pytest.mark.parametrize("reference", [None, {}, {"features": {}}])
def test_missing_reference_is_no_reference(reference):
    verdict = decide(reference, counts_of(feature=shifted_counts()), THRESHOLDS)
    assert verdict.status == "no_reference"
    assert verdict.reason


def test_no_reference_wins_over_insufficient_data():
    assert decide(None, None, THRESHOLDS).status == "no_reference"
    assert decide(None, counts_of(steps=1), THRESHOLDS).status == "no_reference"


def test_all_missing_feature_is_finite():
    reference = reference_of(feature=numeric_reference([0.5, 0.5], missing_share=0.0))
    counts = counts_of(feature={"counts": [0, 0], "missing": 1000})
    verdict = decide(reference, counts, THRESHOLDS)
    assert math.isfinite(verdict.features["feature"].psi)
    assert verdict.features["feature"].status == "breach"


def test_missing_bin_registers_as_drift_when_the_reference_has_none():
    reference = reference_of(feature=numeric_reference([0.5, 0.5], missing_share=0.0))
    clean = counts_of(feature={"counts": [500, 500], "missing": 0})
    some_missing = counts_of(feature={"counts": [350, 350], "missing": 300})
    assert decide(reference, clean, THRESHOLDS).features["feature"].psi == pytest.approx(0.0)
    assert decide(reference, some_missing, THRESHOLDS).features["feature"].psi > 0.25


def test_constant_feature_reference_one_bin():
    reference = reference_of(feature=numeric_reference([1.0]))
    counts = counts_of(feature={"counts": [1000], "missing": 0})
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.status == "ok"
    assert verdict.features["feature"].psi == pytest.approx(0.0)


def test_unseen_category_registers_through_the_overflow_bin():
    reference = reference_of(tool=category_reference(["a", "b"], [0.5, 0.5]))
    seen = counts_of(tool={"counts": [500, 500, 0], "missing": 0})
    unseen = counts_of(tool={"counts": [350, 350, 300], "missing": 0})
    assert decide(reference, seen, THRESHOLDS).features["tool"].psi == pytest.approx(0.0)
    assert decide(reference, unseen, THRESHOLDS).features["tool"].status == "breach"


def test_feature_absent_from_counts_is_an_error():
    reference = reference_of(present=uniform_ten(), absent=uniform_ten())
    with pytest.raises(ValueError, match="absent"):
        decide(reference, counts_of(present=matching_counts()), THRESHOLDS)


@pytest.mark.parametrize(
    "bad_counts",
    [
        {"counts": [100] * 9, "missing": 0},
        {"counts": [100] * 11, "missing": 0},
    ],
)
def test_numeric_bin_count_mismatch_is_an_error(bad_counts):
    with pytest.raises(ValueError, match="feature"):
        decide(reference_of(feature=uniform_ten()), counts_of(feature=bad_counts), THRESHOLDS)


def test_category_bin_count_mismatch_is_an_error():
    reference = reference_of(tool=category_reference(["a", "b"], [0.5, 0.5]))
    with pytest.raises(ValueError, match="tool"):
        decide(reference, counts_of(tool={"counts": [500, 500], "missing": 0}), THRESHOLDS)


def test_truncated_read_still_gives_a_verdict_and_carries_the_reason():
    reference = reference_of(feature=uniform_ten())
    counts = counts_of(feature=shifted_counts())
    counts["truncated"] = True
    counts["truncated_by"] = "deadline"
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.status == "warn"
    assert verdict.truncated_by == "deadline"


def test_untruncated_read_has_no_truncation_reason():
    verdict = decide(
        reference_of(feature=uniform_ten()), counts_of(feature=matching_counts()), THRESHOLDS
    )
    assert verdict.truncated_by is None


# drift-v2: inputs the worker never serves live are left out of the score.

UNSCORED = ("workload_iterations", "tests_per_step", "worker_capacity")


def test_v2_thresholds_pin_every_v1_number_and_the_unscored_list():
    assert THRESHOLDS_V2 == Thresholds(
        version="drift-v2",
        psi_warn=0.10,
        psi_breach=0.25,
        min_steps=500,
        min_runs=10,
        max_runs=200,
        window_hours=24,
        check_every_hours=6,
        breach_feature_count=3,
        psi_floor=0.0001,
        unscored_features=UNSCORED,
    )


def test_v1_file_still_loads_and_scores_every_feature():
    assert THRESHOLDS.version == "drift-v1"
    assert THRESHOLDS.unscored_features == ()
    reference, counts = breaching_features(3)
    verdict = decide(reference, counts, THRESHOLDS)
    assert verdict.unscored == ()


def test_declared_unscored_list_equals_the_inputs_the_worker_never_serves_live():
    # The worker serves NOT_LIVE_INPUTS as missing; this fails if the two lists drift apart.
    declared = tomllib.loads((MONITOR / "drift-v2.toml").read_text())["unscored_features"]
    assert set(declared) == set(NOT_LIVE_INPUTS)
    assert len(declared) == len(set(declared))


def unscored_shifted_reference_and_counts(*, extra_shifted: int = 0, warned: bool = False):
    """Three unscored inputs with a big training-vs-live shift; everything else matches."""
    reference = {name: uniform_ten() for name in UNSCORED}
    counts = {name: shifted_counts() for name in UNSCORED}
    reference["scored"] = uniform_ten()
    counts["scored"] = matching_counts()
    for index in range(extra_shifted):
        reference[f"shifted_{index}"] = uniform_ten()
        counts[f"shifted_{index}"] = shifted_counts()
    if warned:
        reference["warned"] = uniform_ten()
        counts["warned"] = {
            "counts": [180, 20, 100, 100, 100, 100, 100, 100, 100, 100],
            "missing": 0,
        }
    return reference_of(**reference), counts_of(**counts)


def test_a_shift_only_in_unscored_inputs_is_ok_and_names_them():
    reference, counts = unscored_shifted_reference_and_counts()
    verdict = decide(reference, counts, THRESHOLDS_V2)
    assert verdict.status == "ok"
    assert verdict.unscored == tuple(sorted(UNSCORED))
    assert set(verdict.features) == {"scored"}
    # Under v1 the same data breaches, which is the false signal v2 removes.
    assert decide(reference, counts, THRESHOLDS).status == "breach"


def test_the_same_shift_on_scored_features_still_breaches():
    reference, counts = unscored_shifted_reference_and_counts(extra_shifted=3)
    verdict = decide(reference, counts, THRESHOLDS_V2)
    assert verdict.status == "breach"
    assert sum(f.status == "breach" for f in verdict.features.values()) == 3


def test_the_same_shift_on_one_scored_feature_warns_or_breaches_but_unscored_never_count():
    reference, counts = unscored_shifted_reference_and_counts(extra_shifted=2, warned=True)
    verdict = decide(reference, counts, THRESHOLDS_V2)
    assert verdict.status == "warn"  # two breaches plus a warning; the unscored three add none


def test_an_unscored_name_absent_from_the_reference_is_not_listed():
    reference = reference_of(feature=uniform_ten(), tests_per_step=uniform_ten())
    counts = counts_of(feature=matching_counts(), tests_per_step=shifted_counts())
    verdict = decide(reference, counts, THRESHOLDS_V2)
    assert verdict.status == "ok"
    assert verdict.unscored == ("tests_per_step",)


def test_unscored_inputs_may_be_absent_from_the_live_counts():
    reference = reference_of(feature=uniform_ten(), tests_per_step=uniform_ten())
    verdict = decide(reference, counts_of(feature=matching_counts()), THRESHOLDS_V2)
    assert verdict.status == "ok"


def test_a_scored_feature_that_reads_missing_live_is_still_scored():
    reference = reference_of(latency=uniform_ten(), tests_per_step=uniform_ten())
    all_missing = {"counts": [0] * 10, "missing": 1000}
    verdict = decide(reference, counts_of(latency=all_missing), THRESHOLDS_V2)
    assert verdict.features["latency"].status == "breach"
    assert verdict.status == "warn"


def test_a_scored_feature_missing_from_the_live_counts_is_still_refused():
    reference = reference_of(latency=uniform_ten(), tests_per_step=uniform_ten())
    with pytest.raises(ValueError, match="latency"):
        decide(reference, counts_of(tests_per_step=matching_counts()), THRESHOLDS_V2)


def test_a_reference_with_only_unscored_features_has_nothing_to_compare():
    reference = reference_of(tests_per_step=uniform_ten())
    verdict = decide(reference, counts_of(tests_per_step=shifted_counts()), THRESHOLDS_V2)
    assert verdict.status == "no_reference"
    assert verdict.reason is not None
    assert "unscored" in verdict.reason


def v2_text_with(line: str) -> str:
    text = (MONITOR / "drift-v2.toml").read_text()
    start = text.index("\nunscored_features =") + 1
    end = text.index("]", start) + 1
    return text[:start] + line + text[end:]


@pytest.mark.parametrize(
    ("line", "error", "match"),
    [
        ('unscored_features = ["a", "a"]', ValueError, "unscored_features"),
        ('unscored_features = ["a", 3]', TypeError, "unscored_features"),
        ('unscored_features = [""]', TypeError, "unscored_features"),
        ('unscored_features = "a"', TypeError, "unscored_features"),
        ("unscored_features = [true]", TypeError, "unscored_features"),
    ],
)
def test_thresholds_refuse_an_invalid_unscored_list(tmp_path, line, error, match):
    path = tmp_path / "drift.toml"
    path.write_text(v2_text_with(line))
    with pytest.raises(error, match=match):
        load_thresholds(path)


def test_an_empty_unscored_list_is_accepted(tmp_path):
    path = tmp_path / "drift.toml"
    path.write_text(v2_text_with("unscored_features = []"))
    assert load_thresholds(path).unscored_features == ()
