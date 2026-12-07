"""reference_stats on hand-built rows and a tiny fixture split; none of it is recorded evidence."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from agentwatch_data.files import file_sha256, json_text
from agentwatch_data.splits import SplitError
from agentwatch_model import reference_stats
from agentwatch_model.reference_stats import (
    REFERENCE_FILE,
    VERSION,
    ReferenceStatsError,
    build_reference,
    main,
)

IDENTITY = {
    "feature_version": "step-features-v3",
    "model_identity": "training-v1+synthetic",
    "split_sha256": "a" * 64,
    "classifier_sha256": "b" * 64,
}


def build(rows, inputs, **overrides):
    return build_reference(rows, inputs, **(IDENTITY | overrides))


def test_numeric_deciles_share_sum_to_one():
    rows = [{"x": float(value)} for value in range(1000)]

    feature = build(rows, ["x"])["features"]["x"]

    assert feature["kind"] == "numeric"
    assert len(feature["edges"]) == 9
    assert feature["edges"] == sorted(set(feature["edges"]))
    assert len(feature["shares"]) == 10
    assert feature["shares"] == pytest.approx([0.1] * 10, abs=1e-9)
    assert feature["missing_share"] == 0.0
    assert sum(feature["shares"]) + feature["missing_share"] == pytest.approx(1.0, abs=1e-9)


def test_constant_feature_has_one_bin():
    feature = build([{"x": 5.0}] * 40, ["x"])["features"]["x"]

    assert feature["edges"] == []
    assert feature["shares"] == [1.0]
    assert feature["missing_share"] == 0.0


def test_missing_is_its_own_share_not_zero():
    rows = [{"x": float(value)} for value in range(80)] + [{"x": None}] * 20

    feature = build(rows, ["x"])["features"]["x"]

    assert feature["missing_share"] == 0.2
    assert sum(feature["shares"]) == pytest.approx(0.8, abs=1e-9)
    # Missing rows were not read as zero: the lowest bin holds only its own tenth of the readings.
    assert feature["shares"][0] == pytest.approx(0.08, abs=1e-9)


def test_constant_feature_with_missing_keeps_the_remainder():
    rows = [{"x": 5.0}] * 15 + [{"x": None}] * 5

    feature = build(rows, ["x"])["features"]["x"]

    assert feature["edges"] == []
    assert feature["shares"] == [0.75]
    assert feature["missing_share"] == 0.25


def test_boolean_and_string_become_categories():
    rows = [
        {"flag": True, "name": "b"},
        {"flag": False, "name": "a"},
        {"flag": True, "name": "b"},
        {"flag": True, "name": None},
    ]

    features = build(rows, ["flag", "name"])["features"]

    assert features["flag"] == {
        "kind": "category",
        "categories": ["False", "True"],
        "shares": [0.25, 0.75],
        "missing_share": 0.0,
    }
    assert features["name"]["categories"] == ["a", "b"]
    assert features["name"]["shares"] == [0.25, 0.5]
    assert features["name"]["missing_share"] == 0.25


def test_a_boolean_is_not_counted_as_a_number():
    feature = build([{"flag": True}, {"flag": False}], ["flag"])["features"]["flag"]

    assert feature["kind"] == "category"
    assert "edges" not in feature


def test_value_equal_to_an_edge_falls_in_the_lower_bin():
    """The worker bins with bisect_left; both must put an edge value in the bin that ends at it."""
    rows = [{"x": float(value)} for value in range(100)]
    edges = build(rows, ["x"])["features"]["x"]["edges"]

    for position, edge in enumerate(edges):
        assert int(np.searchsorted(edges, edge, side="left")) == position
    assert int(np.searchsorted(edges, edges[0] + 1e-9, side="left")) == 1


def test_shares_count_values_with_the_lower_bin_rule():
    # Half the readings equal one edge value; every one of them belongs to the bin ending there.
    rows = [{"x": 1.0}] * 50 + [{"x": float(value)} for value in range(2, 52)]

    feature = build(rows, ["x"])["features"]["x"]

    edges = feature["edges"]
    assert 1.0 in edges
    assert sum(feature["shares"]) == pytest.approx(1.0, abs=1e-9)
    assert feature["shares"][edges.index(1.0)] >= 0.5


def test_rows_and_identity_recorded():
    reference = build([{"x": 1.0}, {"x": 2.0}, {"x": 3.0}], ["x"])

    assert reference["version"] == VERSION == "reference-stats-v1"
    assert reference["rows"] == 3
    assert reference["feature_version"] == "step-features-v3"
    assert reference["model_identity"] == "training-v1+synthetic"
    assert reference["split_sha256"] == "a" * 64
    assert reference["classifier_sha256"] == "b" * 64
    assert list(reference["features"]) == ["x"]


def test_empty_rows_raise_ValueError():
    with pytest.raises(ValueError, match="no rows"):
        build([], ["x"])


@pytest.mark.parametrize("bad", [math.inf, -math.inf, math.nan])
def test_non_finite_numeric_is_refused(bad):
    rows = [{"x": 1.0, "latency": 2.0}, {"x": 2.0, "latency": bad}]

    with pytest.raises(ValueError, match="latency"):
        build(rows, ["x", "latency"])


def test_a_feature_mixing_numbers_and_text_is_refused():
    with pytest.raises(ValueError, match="mixed"):
        build([{"mixed": 1.0}, {"mixed": "a"}], ["mixed"])


def test_an_input_absent_from_the_rows_is_refused():
    with pytest.raises(ValueError, match="absent"):
        build([{"x": 1.0}], ["x", "absent"])


def test_output_is_valid_json_without_nan():
    reference = build([{"x": 1.0}, {"x": None}], ["x"])

    json.loads(json_text(reference))


# main, on a tiny fixture split and candidates folder.

TRAIN = [
    {"queue_seconds": float(value), "cpu_pressure_available": value % 2 == 0, "note": None}
    for value in range(40)
]


def write_fixtures(tmp_path: Path, **report_overrides) -> tuple[Path, Path]:
    split = tmp_path / "split.json"
    split.write_text('{"fixture": true}\n')
    candidates = tmp_path / "candidates"
    candidates.mkdir()
    classifier = candidates / "classifier.txt"
    classifier.write_text("not a real model\n")
    classifier_sha256 = file_sha256(classifier)
    (candidates / "preprocessing.json").write_text(
        json_text(
            {
                "features": ["queue_seconds", "cpu_pressure_available", "note"],
                "feature_versions": ["step-features-v3"],
            }
        )
    )
    report = {
        "status": "evaluated",
        "split": {"file": split.name, "sha256": file_sha256(split)},
        "model": {"version": "training-v1+synthetic"},
        "model_files": {"classifier": classifier_sha256},
    } | report_overrides
    (candidates / "report.json").write_text(json_text(report))
    return split, candidates


def run_main(split: Path, candidates: Path, output: Path) -> int:
    return main(
        [
            "--split",
            str(split),
            "--candidates",
            str(candidates),
            "--contract",
            str(tmp_contract()),
            "--frozen-schema",
            str(tmp_contract()),
            "--output",
            str(output),
        ]
    )


def tmp_contract() -> Path:
    # The loader is replaced in these tests, so the path is only passed through.
    return Path("evaluation-contract.toml")


@pytest.fixture
def loaded(monkeypatch):
    calls = []

    def load(path, name, contract_path, frozen_schema, allow_unchecked_leakage=False):
        calls.append((name, allow_unchecked_leakage))
        return TRAIN

    monkeypatch.setattr(reference_stats, "load_split", load)
    return calls


def test_main_writes_the_reference_for_the_train_split(tmp_path, loaded):
    split, candidates = write_fixtures(tmp_path)
    output = tmp_path / "reference"

    assert run_main(split, candidates, output) == 0

    reference = json.loads((output / REFERENCE_FILE).read_text())
    assert loaded == [("train", False)]
    assert reference["rows"] == len(TRAIN)
    assert reference["feature_version"] == "step-features-v3"
    assert reference["model_identity"] == "training-v1+synthetic"
    assert reference["split_sha256"] == file_sha256(split)
    assert reference["classifier_sha256"] == file_sha256(candidates / "classifier.txt")
    assert sorted(reference["features"]) == sorted(TRAIN[0])
    assert reference["features"]["cpu_pressure_available"]["kind"] == "category"
    assert reference["features"]["note"]["missing_share"] == 1.0


def test_main_refuses_a_split_the_candidates_were_not_trained_on(tmp_path, loaded, capsys):
    split, candidates = write_fixtures(tmp_path, split={"file": "x.json", "sha256": "f" * 64})

    assert run_main(split, candidates, tmp_path / "reference") == 2
    assert "not the split" in capsys.readouterr().err
    assert not (tmp_path / "reference" / REFERENCE_FILE).exists()


def test_main_refuses_a_classifier_that_does_not_match_the_report(tmp_path, loaded, capsys):
    split, candidates = write_fixtures(tmp_path, model_files={"classifier": "0" * 64})

    assert run_main(split, candidates, tmp_path / "reference") == 2
    assert "classifier.txt" in capsys.readouterr().err


def test_main_reports_missing_candidates(tmp_path, loaded, capsys):
    split, candidates = write_fixtures(tmp_path)
    (candidates / "report.json").unlink()

    assert run_main(split, candidates, tmp_path / "reference") == 2
    assert "report.json" in capsys.readouterr().err


def test_main_reports_a_blocked_split(tmp_path, monkeypatch, capsys):
    def blocked(*args, **kwargs):
        raise SplitError("leakage check is blocked")

    monkeypatch.setattr(reference_stats, "load_split", blocked)
    split, candidates = write_fixtures(tmp_path)

    assert run_main(split, candidates, tmp_path / "reference") == 2
    assert "leakage check is blocked" in capsys.readouterr().err


def test_reference_error_is_a_value_error():
    assert issubclass(ReferenceStatsError, ValueError)
