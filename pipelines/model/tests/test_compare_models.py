import json
from pathlib import Path

import pytest
from agentwatch_attribution.inputs import feature_version_of
from agentwatch_data.files import file_sha256
from training_fixtures import dataset, require_lightgbm

require_lightgbm()

from agentwatch_model.candidates import TrainingError
from agentwatch_model.compare_models import (
    PairError,
    RegressionLimits,
    compare,
    load_regression_limits,
    main,
    regression,
    write_outputs,
)
from agentwatch_model.contract import DEFAULT_CONTRACT, ContractError
from agentwatch_model.features import FEATURES
from agentwatch_model.train_candidates import run as train

RESAMPLES = 20
VERSION = feature_version_of(FEATURES)
LIMITS = RegressionLimits(
    max_macro_f1_drop=0.01, max_clean_none_rate_drop=0.0, max_mae_increase=0.01
)


def rows(per_class: int, prefix: str, classes=("none", "cpu_sandbox", "inference", "retrieval")):
    return [row | {"feature_version": VERSION} for row in dataset(per_class, prefix, classes)]


SPLITS = {
    "train": rows(25, "train"),
    "validation": rows(6, "valid"),
    "test": rows(6, "test"),
}


def loader(splits):
    def load(path, name, contract_path, frozen_schema, allow_unchecked_leakage=False):
        return splits[name]

    return load


def trained_pair(
    tmp_path: Path, name: str, splits=SPLITS, split_name: str | None = None
) -> tuple[Path, Path]:
    """A real `train-candidates` folder, evaluated on the split file `split_name` (or `name`)."""
    split = tmp_path / f"{split_name or name}.json"
    split.write_text(json.dumps({"split_id": split_name or name}))
    output = tmp_path / f"{name}-pair"
    outcome = train(
        split,
        output,
        loader=loader(splits),
        tracking_uri=f"sqlite:///{tmp_path / f'{name}-mlflow.db'}",
        artifact_root=tmp_path / f"{name}-artifacts",
        resamples=RESAMPLES,
    )
    assert outcome.status == "evaluated"
    return split, output


def scored(split, candidate, references=(), splits=SPLITS):
    return compare(split, candidate, list(references), loader=loader(splits), resamples=RESAMPLES)


def label(record: dict, split_name: str, role: str) -> str:
    """The label of the one pair of this role evaluated on `split_name`."""
    (found,) = [
        name
        for name, pair in record["pairs"].items()
        if name.startswith(f"{split_name}-") and pair["role"] == role
    ]
    return found


def rewrite_json(path: Path, change) -> None:
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))


def rebind(pair: Path, key: str, name: str) -> None:
    """Record a changed file's hash in the report, as a careful forger would."""
    rewrite_json(
        pair / "report.json", lambda report: report[key].update(sha256=file_sha256(pair / name))
    )


def test_a_pair_on_its_own_split_reproduces_its_recorded_report(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    record, reports = scored(split, pair)
    recorded = json.loads((pair / "report.json").read_text())
    name = label(record, "split-a", "candidate")
    assert record["outcome"] == "not_compared"
    assert record["pairs"][name]["reproduced_own_report"] is True
    assert (
        record["scores"][name]["macro_f1"]
        == recorded["comparison"]["macro_f1_all_classes"]["model"]
    )
    assert reports[name]["metrics"]["regression"]["mae"] == recorded["metrics"]["regression"]["mae"]


def test_an_identical_reference_on_the_same_rows_passes_with_zero_deltas(tmp_path):
    split, candidate = trained_pair(tmp_path, "split-a")
    _, reference = trained_pair(tmp_path, "split-b")
    record, _ = scored(split, candidate, [reference])
    name = label(record, "split-b", "reference")
    assert record["pairs"][name]["reproduced_own_report"] is False
    checks = record["comparisons"][name]["checks"]
    assert {name: check["value"] for name, check in checks.items()} == {
        "macro_f1_drop": 0.0,
        "clean_none_rate_drop": 0.0,
        "mae_increase": 0.0,
    }
    assert record["outcome"] == "pass"


def test_a_candidate_worse_than_its_reference_fails(tmp_path):
    # Trained without retrieval steps, the candidate can never predict retrieval.
    worse = SPLITS | {"train": rows(25, "train", ("none", "cpu_sandbox", "inference"))}
    split, candidate = trained_pair(tmp_path, "split-a", worse)
    _, reference = trained_pair(tmp_path, "split-b")
    record, _ = scored(split, candidate, [reference], worse)
    result = record["comparisons"][label(record, "split-b", "reference")]
    assert result["checks"]["macro_f1_drop"]["outcome"] == "fail"
    assert result["outcome"] == "fail" and record["outcome"] == "fail"


def test_a_reference_that_trained_on_a_test_task_is_refused(tmp_path):
    split, candidate = trained_pair(tmp_path, "split-a")
    leaked = SPLITS | {"train": SPLITS["train"] + rows(3, "test")}
    _, reference = trained_pair(tmp_path, "split-b", leaked)
    with pytest.raises(PairError, match="trained or validated on test task groups: test-0"):
        scored(split, candidate, [reference])


def test_an_altered_model_file_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    classifier = pair / "classifier.txt"
    classifier.write_text(classifier.read_text() + "\n")
    with pytest.raises(PairError, match="classifier.txt does not match"):
        scored(split, pair)


def test_a_recorded_prediction_that_does_not_come_back_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    predictions = pair / "predictions.jsonl"
    lines = predictions.read_text().splitlines()
    first = json.loads(lines[0])
    first["prediction"] = "retrieval" if first["prediction"] != "retrieval" else "none"
    predictions.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    rebind(pair, "predictions", "predictions.jsonl")
    with pytest.raises(PairError, match="is not predicted as recorded"):
        scored(split, pair)


def test_a_malformed_recorded_prediction_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    predictions = pair / "predictions.jsonl"
    lines = predictions.read_text().splitlines()
    predictions.write_text("\n".join(["{}", *lines[1:]]) + "\n")
    rebind(pair, "predictions", "predictions.jsonl")
    with pytest.raises(PairError, match="recorded prediction 1 is malformed"):
        scored(split, pair)


def test_an_altered_preprocessing_file_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    rewrite_json(pair / "preprocessing.json", lambda p: p["class_order"].reverse())
    with pytest.raises(PairError, match="preprocessing.json does not match"):
        scored(split, pair)


def test_preprocessing_that_disagrees_with_the_report_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    rewrite_json(pair / "preprocessing.json", lambda p: p["best_iterations"].update(classifier=1))
    rebind(pair, "preprocessing", "preprocessing.json")
    with pytest.raises(PairError, match="disagree on classes or iterations"):
        scored(split, pair)


def test_a_report_without_a_compared_value_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    rewrite_json(pair / "report.json", lambda report: report["metrics"]["regression"].pop("mae"))
    with pytest.raises(PairError, match="has no metrics.regression.mae"):
        scored(split, pair)


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p["best_iterations"].pop("regressor"),
        lambda p: p["best_iterations"].update(classifier="many"),
        lambda p: p.update(class_order=5),
    ],
    ids=["missing-iterations", "text-iterations", "class-order-not-a-list"],
)
def test_preprocessing_with_malformed_iterations_or_classes_is_refused(tmp_path, change):
    split, pair = trained_pair(tmp_path, "split-a")
    rewrite_json(pair / "preprocessing.json", change)
    rebind(pair, "preprocessing", "preprocessing.json")
    with pytest.raises(PairError, match="no valid class order, best iterations or model"):
        scored(split, pair)


def test_a_report_with_a_compared_value_that_is_not_a_number_is_refused(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    rewrite_json(pair / "report.json", lambda r: r["metrics"]["regression"].update(mae="high"))
    with pytest.raises(PairError, match="metrics.regression.mae that is not a number"):
        scored(split, pair)


def test_two_pairs_evaluated_on_the_same_split_are_both_scored(tmp_path):
    worse = SPLITS | {"train": rows(25, "train", ("none", "cpu_sandbox", "inference"))}
    split, candidate = trained_pair(tmp_path, "candidate", split_name="split-a")
    _, reference = trained_pair(tmp_path, "reference", worse, split_name="split-a")
    record, _ = scored(split, candidate, [reference])
    assert all(pair["reproduced_own_report"] for pair in record["pairs"].values())
    assert record["outcome"] == "pass"


def test_the_same_pair_given_twice_is_refused(tmp_path):
    split, candidate = trained_pair(tmp_path, "split-a")
    with pytest.raises(PairError, match="given twice"):
        scored(split, candidate, [candidate])


def test_regression_limits_are_inclusive_and_an_unmeasured_value_is_inconclusive():
    reference = {"macro_f1": 0.90, "clean_none_rate": 0.99, "mae": 0.07}
    at_limits = {"macro_f1": 0.89, "clean_none_rate": 0.99, "mae": 0.08}
    assert regression(at_limits, reference, LIMITS)["outcome"] == "pass"
    lower_none = at_limits | {"clean_none_rate": 0.989}
    result = regression(lower_none, reference, LIMITS)
    assert result["checks"]["clean_none_rate_drop"]["outcome"] == "fail"
    assert result["outcome"] == "fail"
    unmeasured = at_limits | {"clean_none_rate": None}
    assert regression(unmeasured, reference, LIMITS)["outcome"] == "inconclusive"


def test_the_contract_limits_are_read_and_a_bad_one_is_refused(tmp_path):
    assert load_regression_limits(DEFAULT_CONTRACT) == LIMITS
    bad = tmp_path / "contract.toml"
    bad.write_text("[promotion]\nmax_macro_f1_drop = 0.01\nmax_clean_none_rate_drop = -1\n")
    with pytest.raises(ContractError, match="max_clean_none_rate_drop"):
        load_regression_limits(bad)


def test_main_refuses_a_missing_pair_without_writing_anything(tmp_path, capsys):
    split = tmp_path / "split.json"
    split.write_text("{}")
    output = tmp_path / "new"
    arguments = ["--split", str(split), "--candidate", str(tmp_path / "missing")]
    assert main([*arguments, "--output", str(output)]) == 2
    assert "Comparison error" in capsys.readouterr().err
    assert not output.exists()


def test_main_exits_2_when_lightgbm_cannot_load(tmp_path, capsys, monkeypatch):
    import agentwatch_model.compare_models as module

    def unavailable():
        raise TrainingError("LightGBM cannot load")

    monkeypatch.setattr(module, "check_lightgbm", unavailable)
    arguments = ["--split", str(tmp_path / "s.json"), "--candidate", str(tmp_path)]
    assert main([*arguments, "--output", str(tmp_path / "new")]) == 2
    assert "LightGBM cannot load" in capsys.readouterr().err


def test_main_exits_2_when_the_output_cannot_be_written(tmp_path, capsys, monkeypatch):
    import agentwatch_model.compare_models as module

    monkeypatch.setattr(module, "compare", lambda *args, **kwargs: ({"outcome": "pass"}, {}))
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, so nothing can be created beneath it")
    arguments = ["--split", str(tmp_path / "s.json"), "--candidate", str(tmp_path)]
    assert main([*arguments, "--output", str(blocker / "new")]) == 2
    assert "Comparison error" in capsys.readouterr().err


def test_main_refuses_an_existing_output_before_scoring(tmp_path, capsys):
    output = tmp_path / "out"
    output.mkdir()
    arguments = ["--split", str(tmp_path / "split.json"), "--candidate", str(tmp_path)]
    assert main([*arguments, "--output", str(output)]) == 2
    assert "already exists" in capsys.readouterr().err


def test_outputs_hold_the_record_and_each_pair_report(tmp_path):
    split, pair = trained_pair(tmp_path, "split-a")
    record, reports = scored(split, pair)
    output = tmp_path / "comparison"
    write_outputs(output, record, reports)
    assert json.loads((output / "comparison.json").read_text()) == record
    assert (output / f"{label(record, 'split-a', 'candidate')}-report.json").is_file()
    with pytest.raises(PairError, match="already exists"):
        write_outputs(output, record, reports)
