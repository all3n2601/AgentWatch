"""Score saved model pairs on one frozen test split: the contract's regression check.

`[promotion] regression_references` asks that a candidate not regress against its reference
models "compared on the same frozen test split and dataset version", within
`max_macro_f1_drop`, `max_clean_none_rate_drop` and `max_mae_increase`. `register-model` only
compares a champion scored on the same split, so a pair evaluated on an earlier split was never
compared. This scores each saved pair (a `train-candidates` output folder) on the given split's
test rows through the same report builder `train-candidates` uses, so every pair is judged on
identical rows with identical metrics, and writes the deltas against each reference.

Nothing is fitted or refitted. A pair is scored with the inputs of the one feature definition its
preprocessing records, and its model files must match the hashes its preprocessing and report
record. A pair is refused when any of the split's test task groups was one of its training or
validation groups (read from its own recorded report), since it would then be scored on tasks it
learned from. When the split is the one a pair was evaluated on, its recorded report and every
recorded test prediction must be reproduced exactly; scoring a pair on its own split, with no
references, is how a reference is shown to load as evaluated before it is compared elsewhere.

The comparison scores test rows, but it evaluates no new candidate: the regression references are
part of the candidate's own promotion evaluation, so it adds no entry to test-split-uses.toml.
Calibration and abstention are not compared; registration and the contract limits judge the
uncalibrated candidate report, which is what this reproduces.
"""

import argparse
import json
import math
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from agentwatch_attribution.rules import DEFAULT_RULES, Rules, RulesError, load_rules
from agentwatch_data.files import file_sha256, json_text, write_atomic
from agentwatch_data.splits import SplitError, load_split

from agentwatch_model.candidates import Prediction, TrainingError, check_lightgbm
from agentwatch_model.comparison import build_model_report
from agentwatch_model.contract import (
    DEFAULT_CONTRACT,
    Contract,
    ContractError,
    load_contract,
    section,
)
from agentwatch_model.features import feature_matrix, inputs_for_feature_versions
from agentwatch_model.generalization_gates import groups
from agentwatch_model.rule_baseline import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    DEFAULT_SCHEMA,
    EXIT_BLOCKED,
    EXIT_ERROR,
    split_identity,
    validate_dataset_version,
    validate_rows,
)
from agentwatch_model.train_candidates import (
    MODEL_FILES,
    PREDICTIONS,
    PREPROCESSING,
    REPORT,
    attempt_errors,
)

if TYPE_CHECKING:
    import lightgbm

METHOD = "model-regression-comparison-v1"
RESULT = "comparison.json"
SPLITS = ("train", "validation", "test")
# Re-scoring a saved pair runs the same LightGBM and NumPy code on the same rows, so the recorded
# values come back bit for bit; the tolerance only absorbs a different summation order.
REPRODUCTION_TOLERANCE = 1e-9
# Classifier SHA-256 digits in a pair's label, after its split's name.
LABEL_DIGITS = 8
LIMITS = ("max_macro_f1_drop", "max_clean_none_rate_drop", "max_mae_increase")

Loader = Callable[..., list[dict]]


class PairError(ValueError):
    """A saved pair that cannot be scored as evaluated, or a comparison that cannot be made."""


@dataclass(frozen=True)
class RegressionLimits:
    max_macro_f1_drop: float
    max_clean_none_rate_drop: float
    max_mae_increase: float


@dataclass(frozen=True)
class SavedPair:
    label: str
    class_order: tuple[str, ...]
    inputs: tuple[str, ...]
    classifier: "lightgbm.Booster"
    regressor: "lightgbm.Booster"
    best_iterations: dict[str, int]
    report: dict
    identity: dict
    predictions: Path


def load_regression_limits(contract_path: Path) -> RegressionLimits:
    """The contract's `[promotion]` regression limits; Contract does not load them."""
    with contract_path.open("rb") as handle:
        promotion = section(tomllib.load(handle), "promotion")
    values = {}
    for key in LIMITS:
        value = promotion.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
            raise ContractError(f"Evaluation contract [promotion] {key} must be a number in [0, 1]")
        values[key] = float(value)
    return RegressionLimits(**values)


def read_object(path: Path, what: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PairError(f"Cannot read {what} {path.name}: {error}") from error
    if not isinstance(value, dict):
        raise PairError(f"{what} {path.name} is not a JSON object")
    return value


def recorded_hash(document: dict, key: str, where: str) -> str:
    entry = document.get("model_files", {}).get(key)
    value = entry.get("sha256") if isinstance(entry, dict) else entry
    if not isinstance(value, str):
        raise PairError(f"{where} records no {key} SHA-256")
    return value


REQUIRED_REPORT_FIELDS = (
    ("comparison", "macro_f1_all_classes", "model"),
    ("comparison", "macro_f1_all_classes", "rules"),
    ("comparison", "rows"),
    ("metrics", "regression", "mae"),
    ("gates", "clean_none_rate", "value"),
    ("gates", "unseen_tasks", "per_test_task_group"),
)


# The required values the reproduction check compares as numbers; a clean `none` rate may be null.
NUMERIC_REPORT_FIELDS = REQUIRED_REPORT_FIELDS[:2] + REQUIRED_REPORT_FIELDS[3:5]


def check_report_fields(report: dict) -> None:
    """The recorded values the reproduction check compares; a report without them is refused."""
    for keys in REQUIRED_REPORT_FIELDS:
        value: object = report
        for key in keys:
            if not isinstance(value, dict) or key not in value:
                raise PairError(f"The pair's report has no {'.'.join(keys)}")
            value = value[key]
        if keys in NUMERIC_REPORT_FIELDS and not (value is None or is_number(value)):
            raise PairError(f"The pair's report has {'.'.join(keys)} that is not a number")


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def load_pair(directory: Path) -> SavedPair:
    """A saved `train-candidates` pair, refused unless it is an evaluated, unaltered one."""
    import lightgbm

    preprocessing = read_object(directory / PREPROCESSING, "preprocessing")
    report = read_object(directory / REPORT, "report")
    if report.get("status") != "evaluated" or preprocessing.get("status") != "evaluated":
        raise PairError("The pair's report is not an evaluated one; exploratory pairs are refused")
    split = report.get("split")
    if not isinstance(split, dict) or not isinstance(split.get("file"), str):
        raise PairError("The pair's report names no split file")
    hashes = {}
    for key, name in MODEL_FILES.items():
        path = directory / name
        if not path.is_file():
            raise PairError(f"The pair has no {name}")
        actual = file_sha256(path)
        for document, where in ((preprocessing, "preprocessing"), (report, "report")):
            if recorded_hash(document, key, where) != actual:
                raise PairError(f"{name} does not match the SHA-256 its {where} records")
        hashes[key] = actual
    try:
        inputs = inputs_for_feature_versions(preprocessing.get("feature_versions"))
    except ValueError as error:
        raise PairError(f"The pair has no single input list: {error}") from error
    if preprocessing.get("features") != list(inputs):
        raise PairError("The pair's preprocessing lists other inputs than its feature definition's")
    # Class order, iterations and inputs are read from preprocessing.json, so it must be the file
    # the report bound, and agree with the report's model record.
    for name, key in ((PREPROCESSING, "preprocessing"), (PREDICTIONS, "predictions")):
        recorded = report.get(key)
        path = directory / name
        if (
            not path.is_file()
            or not isinstance(recorded, dict)
            or file_sha256(path) != recorded.get("sha256")
        ):
            raise PairError(f"{name} does not match the SHA-256 the report records")
    class_order = preprocessing.get("class_order")
    iterations = preprocessing.get("best_iterations")
    model = report.get("model")
    if (
        not isinstance(class_order, list)
        or not class_order
        or not all(isinstance(name, str) for name in class_order)
        or not isinstance(iterations, dict)
        or not all(
            isinstance(iterations.get(key), int) and not isinstance(iterations.get(key), bool)
            for key in MODEL_FILES
        )
        or not isinstance(model, dict)
    ):
        raise PairError("The pair records no valid class order, best iterations or model")
    class_order = tuple(class_order)
    if list(class_order) != model.get("class_order") or iterations != model.get("best_iterations"):
        raise PairError("The pair's preprocessing and report disagree on classes or iterations")
    check_report_fields(report)
    return SavedPair(
        # The split alone does not name a pair: two pairs can be evaluated on one split.
        label=f"{Path(split['file']).stem}-{hashes['classifier'][:LABEL_DIGITS]}",
        class_order=class_order,
        inputs=inputs,
        classifier=lightgbm.Booster(model_file=str(directory / MODEL_FILES["classifier"])),
        regressor=lightgbm.Booster(model_file=str(directory / MODEL_FILES["regressor"])),
        best_iterations={key: int(iterations[key]) for key in MODEL_FILES},
        report=report,
        identity={
            "evaluated_on_split": split,
            "dataset_version": report.get("dataset_version"),
            "training_version": preprocessing.get("training_version"),
            "feature_versions": preprocessing.get("feature_versions"),
            "inputs": len(inputs),
            "model_files": hashes,
            "preprocessing_sha256": file_sha256(directory / PREPROCESSING),
            "report_sha256": file_sha256(directory / REPORT),
        },
        predictions=directory / PREDICTIONS,
    )


def predict_pair(pair: SavedPair, rows: list[dict]) -> list[Prediction]:
    """The pair's class, probabilities and clipped excess fraction for each row, as trained."""
    if not rows:
        return []
    matrix = feature_matrix(rows, pair.inputs)
    probabilities = np.asarray(
        pair.classifier.predict(matrix, num_iteration=pair.best_iterations["classifier"])
    )
    fractions = np.clip(
        pair.regressor.predict(matrix, num_iteration=pair.best_iterations["regressor"]), 0.0, 1.0
    )
    predictions = []
    for scores, fraction in zip(probabilities, fractions, strict=True):
        predictions.append(
            Prediction(
                label=pair.class_order[int(np.argmax(scores))],
                probabilities={
                    name: float(score) for name, score in zip(pair.class_order, scores, strict=True)
                },
                excess_fraction=float(fraction),
            )
        )
    return predictions


def trained_groups(report: dict) -> set[str]:
    gate = report.get("gates", {}).get("unseen_tasks", {})
    train, validation = gate.get("train_task_groups"), gate.get("validation_task_groups")
    if not isinstance(train, list) or not isinstance(validation, list):
        raise PairError("The pair's report records no training and validation task groups")
    return set(train) | set(validation)


def headline(report: dict) -> dict:
    """The three values the contract's regression limits compare, and the per-task results."""
    unseen = report["gates"]["unseen_tasks"]
    return {
        "macro_f1": report["comparison"]["macro_f1_all_classes"]["model"],
        "clean_none_rate": report["gates"]["clean_none_rate"].get("value"),
        "mae": report["metrics"]["regression"]["mae"],
        "rules_macro_f1": report["comparison"]["macro_f1_all_classes"]["rules"],
        "scored_steps": report["comparison"]["rows"],
        "test_task_groups": unseen["per_test_task_group"],
        "gates": {name: gate.get("outcome") for name, gate in report["gates"].items()},
    }


def close(value: object, recorded: object) -> bool:
    if value is None or recorded is None:
        return value is recorded
    return math.isclose(float(value), float(recorded), rel_tol=0.0, abs_tol=REPRODUCTION_TOLERANCE)


def check_reproduces(
    pair: SavedPair, test: list[dict], predictions: list[Prediction], report: dict
) -> None:
    """On the pair's own split, every recorded prediction and headline value must come back."""
    lines = pair.predictions.read_text(encoding="utf-8").splitlines()
    if len(lines) != len(test):
        raise PairError(
            f"{pair.label}: {len(test)} test rows, but {len(lines)} recorded predictions"
        )
    for number, (row, prediction, line) in enumerate(zip(test, predictions, lines, strict=True)):
        try:
            record = json.loads(line)
            step = (record["run_id"], record["step_id"])
            label, fraction = record["prediction"], record["excess_fraction"]
        except (ValueError, KeyError, TypeError) as error:
            raise PairError(
                f"{pair.label}: recorded prediction {number + 1} is malformed"
            ) from error
        if step != (row["run_id"], row["step_id"]) or label != prediction.label:
            raise PairError(f"{pair.label}: step {row['step_id']} is not predicted as recorded")
        if not isinstance(fraction, int | float) or not close(prediction.excess_fraction, fraction):
            raise PairError(f"{pair.label}: step {row['step_id']}'s excess fraction differs")
    ours, recorded = headline(report), headline(pair.report)
    for key in ("macro_f1", "clean_none_rate", "mae", "rules_macro_f1"):
        if not close(ours[key], recorded[key]):
            raise PairError(
                f"{pair.label}: {key} {ours[key]} differs from the recorded {recorded[key]}"
            )


def score(
    contract: Contract,
    rules: Rules,
    pair: SavedPair,
    splits: dict[str, list[dict]],
    split_sha256: str | None,
    resamples: int,
    seed: int,
) -> tuple[dict, bool]:
    """The pair's report on the split's test rows, and whether it reproduced its own record."""
    test = splits["test"]
    shared = sorted(trained_groups(pair.report) & groups(test))
    if shared:
        raise PairError(
            f"{pair.label} trained or validated on test task groups: {', '.join(shared)}"
        )
    predictions = predict_pair(pair, test)
    report = build_model_report(
        contract,
        rules,
        pair.report["model"],
        splits["train"],
        test,
        [p.label for p in predictions],
        [p.excess_fraction for p in predictions],
        [rules.predict(row) for row in test],
        validation=splits["validation"],
        evaluation=True,
        resamples=resamples,
        seed=seed,
    )
    recorded_split = pair.identity["evaluated_on_split"].get("sha256")
    own_split = split_sha256 is not None and recorded_split == split_sha256
    if own_split:
        check_reproduces(pair, test, predictions, report)
    return report, own_split


def delta(candidate: float | None, reference: float | None) -> float | None:
    return None if candidate is None or reference is None else candidate - reference


def worst(outcomes: set[str]) -> str:
    """fail over inconclusive over pass: an unjudged limit never counts as a pass."""
    if "fail" in outcomes:
        return "fail"
    return "inconclusive" if "inconclusive" in outcomes else "pass"


def regression(candidate: dict, reference: dict, limits: RegressionLimits) -> dict:
    """The candidate against one reference, on the contract's three limits."""
    checks = {
        "macro_f1_drop": (
            delta(reference["macro_f1"], candidate["macro_f1"]),
            limits.max_macro_f1_drop,
        ),
        "clean_none_rate_drop": (
            delta(reference["clean_none_rate"], candidate["clean_none_rate"]),
            limits.max_clean_none_rate_drop,
        ),
        "mae_increase": (delta(candidate["mae"], reference["mae"]), limits.max_mae_increase),
    }
    judged = {}
    for name, (value, limit) in checks.items():
        if value is None:
            outcome = "inconclusive"
        else:
            outcome = "pass" if value <= limit + REPRODUCTION_TOLERANCE else "fail"
        judged[name] = {"value": value, "limit": limit, "outcome": outcome}
    outcomes = {check["outcome"] for check in judged.values()}
    return {"checks": judged, "outcome": worst(outcomes)}


def compare(
    split: Path,
    candidate_dir: Path,
    reference_dirs: list[Path],
    *,
    contract_path: Path = DEFAULT_CONTRACT,
    frozen_schema: Path = DEFAULT_SCHEMA,
    rules_path: Path = DEFAULT_RULES,
    loader: Loader | None = None,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[dict, dict[str, dict]]:
    """The comparison record and each pair's full report on the split's test rows."""
    contract = load_contract(contract_path)
    limits = load_regression_limits(contract_path)
    rules = load_rules(rules_path)
    check_lightgbm()
    # The pairs are checked before the release is read, so a bad folder fails fast.
    candidate = load_pair(candidate_dir)
    references = [load_pair(directory) for directory in reference_dirs]
    labels = [candidate.label] + [pair.label for pair in references]
    if len(set(labels)) != len(labels):
        raise PairError(f"The same pair was given twice: {labels}")
    load = loader or load_split
    splits = {name: load(split, name, contract_path, frozen_schema) for name in SPLITS}
    for name, rows in splits.items():
        validate_rows(rows, name)
    validate_dataset_version(splits["train"] + splits["validation"] + splits["test"])
    identity = split_identity(split)
    reports, pairs = {}, {}
    for role, pair in [("candidate", candidate)] + [("reference", p) for p in references]:
        report, reproduced = score(
            contract, rules, pair, splits, identity["sha256"], resamples, seed
        )
        reports[pair.label] = report
        pairs[pair.label] = {"role": role, "reproduced_own_report": reproduced} | pair.identity
    scores = {label: headline(report) for label, report in reports.items()}
    comparisons = {
        pair.label: regression(scores[candidate.label], scores[pair.label], limits)
        for pair in references
    }
    outcomes = {result["outcome"] for result in comparisons.values()}
    record = {
        "method": METHOD,
        "split": identity,
        "dataset_version": reports[candidate.label]["dataset_version"],
        "contract": {"version": contract.version, "hash": contract.hash},
        "rules": reports[candidate.label]["rules"],
        "limits": {key: getattr(limits, key) for key in LIMITS},
        "candidate": candidate.label,
        "pairs": pairs,
        "scores": scores,
        "comparisons": comparisons,
        "outcome": worst(outcomes) if comparisons else "not_compared",
    }
    return record, reports


def refuse_existing(output: Path) -> None:
    if output.exists():
        raise PairError(f"Output folder {output.name} already exists; choose a new one")


def write_outputs(output: Path, record: dict, reports: dict[str, dict]) -> None:
    """Write the record and each pair's report into a new folder; an existing one is refused."""
    refuse_existing(output)
    output.mkdir(parents=True)
    for label, report in reports.items():
        write_atomic(output / f"{label}-report.json", json_text(report))
    write_atomic(output / RESULT, json_text(record))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score saved model pairs on one frozen split's test rows and compare them."
    )
    parser.add_argument("--split", type=Path, required=True, help="Frozen split file")
    parser.add_argument("--candidate", type=Path, required=True, help="Candidate pair folder")
    parser.add_argument(
        "--reference", type=Path, action="append", default=[], help="Reference pair folder"
    )
    parser.add_argument("--output", type=Path, required=True, help="New folder for the results")
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--frozen-schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # Every input or environment failure exits 2, never 1, which means the candidate regressed.
    errors = (ContractError, PairError, RulesError, SplitError, TrainingError)
    # An unreadable input or an output folder that cannot be created is not a regression either.
    errors += (tomllib.TOMLDecodeError, OSError)
    try:
        check_lightgbm()
        # Row, feature and LightGBM failures; resolved after LightGBM is known to load.
        errors += attempt_errors()
        refuse_existing(args.output)
        record, reports = compare(
            args.split,
            args.candidate,
            args.reference,
            contract_path=args.contract,
            frozen_schema=args.frozen_schema,
            rules_path=args.rules,
        )
        write_outputs(args.output, record, reports)
    except errors as error:
        print(f"Comparison error: {error}", file=sys.stderr)
        return EXIT_ERROR
    for label, result in record["comparisons"].items():
        print(f"{record['candidate']} against {label}: {result['outcome']}")
    print(f"Comparison {record['outcome']}")
    return EXIT_BLOCKED if record["outcome"] in ("fail", "inconclusive") else 0


if __name__ == "__main__":
    sys.exit(main())
