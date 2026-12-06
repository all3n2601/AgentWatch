"""Synthetic frozen M03/M04 folders for tests of the held-out scorer.

Everything here is made up: a small LightGBM candidate trained on training_fixtures rows, with
reports and a calibration written to match it. It is not recorded evidence and is never a
substitute for the files `make train-candidates` and `make calibrate` write.

By default the pair is trained on the current inputs (FEATURES: the 57 of `step-features-v5`
unless the environment names an earlier version), as `make train-candidates` trains. `write_frozen_pair(..., feature_version="step-features-v1")`
instead writes a pair shaped like the real frozen one: a classifier trained on the 14
`step-features-v1` inputs, with validation and test rows that have no step-features-v2 column,
as dataset v1's rows have none.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from agentwatch_attribution.inputs import feature_version_of
from agentwatch_data.files import file_sha256, json_text
from agentwatch_model.calibration import scale
from agentwatch_model.candidates import (
    DEFAULT_TRAINING,
    FIXED,
    Candidate,
    fit_candidate,
    load_training_config,
    predict,
)
from agentwatch_model.features import FEATURES, INPUTS_BY_FEATURE_VERSION, feature_matrix
from agentwatch_model.held_out_model import FrozenVersions
from agentwatch_model.metrics import CLASSES
from agentwatch_model.rule_baseline import split_identity
from agentwatch_model.train_candidates import (
    MODEL_FILES,
    PREPROCESSING,
    REPORT,
    VALIDATION_PREDICTIONS,
    save_models,
)
from training_fixtures import dataset

CONTRACT = {"version": "eval-contract-v3", "hash": "1cab0cbe", "status": "accepted"}
CALIBRATION = "calibration.json"
CALIBRATED_PREDICTIONS = "predictions.jsonl"
TEMPERATURE = 0.9
THRESHOLD = 0.6
SYNTHETIC_CALIBRATION_VERSION = "calibration-v1+synthetic"
# The frozen pair was trained with training-v1, kept as training-v1.toml after training-v2
# became the packaged config; a synthetic pair is trained with the same file.
FROZEN_TRAINING = DEFAULT_TRAINING.with_name("training-v1.toml")
# The versions a synthetic pair records. Its training version is training-v1's, as for the
# real frozen M03 run; its calibration version is never a real one, so the pinned
# FROZEN_VERSIONS refuse every synthetic pair.
SYNTHETIC_VERSIONS = FrozenVersions(
    training=load_training_config(FROZEN_TRAINING).version,
    calibration=SYNTHETIC_CALIBRATION_VERSION,
)


# Rounds for the step-features-v1 fixture classifier, trained without early stopping.
V1_BOOST_ROUNDS = 20


@dataclass(frozen=True)
class FrozenPair:
    candidates_dir: Path
    calibrated_dir: Path
    # The trained candidate; None for a step-features-v1 pair, whose classifier is trained
    # directly on its 14 inputs (training code trains on the current inputs only).
    candidate: Candidate | None
    validation_rows: list[dict]
    test_rows: list[dict]
    inputs: tuple[str, ...]


def write_json(path: Path, value: dict) -> None:
    path.write_text(json_text(value))


def jsonl_text(records: list[dict]) -> str:
    return "".join(f"{json.dumps(record, sort_keys=True)}\n" for record in records)


@dataclass(frozen=True)
class Scored:
    """What a fixture classifier says about rows: the top label and class probabilities."""

    label: str
    probabilities: dict[str, float]


def candidate_scores(candidate: Candidate, rows: list[dict]) -> list[Scored]:
    return [Scored(p.label, p.probabilities) for p in predict(candidate, rows)]


def booster_scores(
    booster, class_order: tuple[str, ...], inputs: tuple[str, ...], rows: list[dict]
) -> list[Scored]:
    scored = []
    for values in booster.predict(feature_matrix(rows, inputs)):
        probabilities = dict(zip(class_order, map(float, values), strict=True))
        scored.append(Scored(max(probabilities, key=probabilities.__getitem__), probabilities))
    return scored


def calibrated_records(
    candidate: Candidate | list[Scored], rows: list[dict], temperature: float, threshold: float
) -> list[dict]:
    """M04-style test prediction records: the classifier's scores, temperature-scaled.

    `candidate` is a trained candidate or the rows' scores already computed in order.
    """
    predictions = (
        candidate_scores(candidate, rows) if isinstance(candidate, Candidate) else candidate
    )
    columns = list(predictions[0].probabilities) if predictions else []
    raw = np.array([[p.probabilities[name] for name in columns] for p in predictions])
    records = []
    for row, prediction, raw_scores, scores in zip(
        rows, predictions, raw, scale(raw, temperature), strict=True
    ):
        confidence = float(scores.max())
        records.append(
            {
                "run_id": row["run_id"],
                "step_id": row["step_id"],
                "prediction": prediction.label,
                "abstained": confidence < threshold,
                "confidence": confidence,
                "raw_confidence": float(raw_scores.max()),
                "probabilities": dict(zip(columns, map(float, scores), strict=True)),
            }
        )
    return records


def without_columns(rows: list[dict], inputs: tuple[str, ...]) -> list[dict]:
    """The rows with only the given feature columns, as a release of that definition holds."""
    dropped = set(FEATURES) - set(inputs)
    return [{key: value for key, value in row.items() if key not in dropped} for row in rows]


def fit_v1_classifier(train: list[dict], inputs: tuple[str, ...], path: Path):
    """A small multiclass booster on the given inputs, saved to `path` and loaded back, so its
    scores are exactly those of the file the frozen loader reads."""
    import lightgbm

    class_order = tuple(name for name in CLASSES if name in {r["label_resource"] for r in train})
    index = {name: position for position, name in enumerate(class_order)}
    data = lightgbm.Dataset(
        feature_matrix(train, inputs),
        np.array([index[row["label_resource"]] for row in train]),
        feature_name=list(inputs),
    )
    params = FIXED | {"objective": "multiclass", "num_class": len(class_order)}
    lightgbm.train(params, data, num_boost_round=V1_BOOST_ROUNDS).save_model(str(path))
    return lightgbm.Booster(model_file=str(path)), class_order


CURRENT_FEATURE_VERSION = feature_version_of(FEATURES)


def write_frozen_pair(
    directory: Path, split: Path, feature_version: str = CURRENT_FEATURE_VERSION
) -> FrozenPair:
    """Write a matching candidates folder and calibration folder under directory.

    Returns the folders, the in-memory candidate and the validation and test rows it was scored
    on, so a test can compare the loaded model with the trained one and call
    check_reproduces_validation and check_reproduces_calibration. Every call makes new step ids,
    so a test's split must use these rows, not another call of dataset().
    """
    candidates_dir, calibrated_dir = directory / "candidates", directory / "calibration"
    calibrated_dir.mkdir(parents=True, exist_ok=True)
    inputs = INPUTS_BY_FEATURE_VERSION[feature_version]
    train, validation, test = (
        without_columns(rows, inputs)
        for rows in (dataset(30, "train"), dataset(8, "valid"), dataset(4, "test"))
    )
    training_version = load_training_config(FROZEN_TRAINING).version
    if inputs == FEATURES:
        candidate = fit_candidate(train, validation, load_training_config(FROZEN_TRAINING))
        hashes = save_models(candidate, candidates_dir)
        class_order = candidate.class_order

        def scores(rows: list[dict]) -> list[Scored]:
            return candidate_scores(candidate, rows)
    else:
        candidate = None
        candidates_dir.mkdir(parents=True, exist_ok=True)
        classifier = candidates_dir / MODEL_FILES["classifier"]
        booster, class_order = fit_v1_classifier(train, inputs, classifier)
        hashes = {"classifier": file_sha256(classifier)}

        def scores(rows: list[dict]) -> list[Scored]:
            return booster_scores(booster, class_order, inputs, rows)

    columns = list(class_order)
    write_json(
        candidates_dir / PREPROCESSING,
        {
            "features": list(inputs),
            "feature_versions": [feature_version],
            "class_order": columns,
            "probability_columns": columns,
            "training_version": training_version,
            "model_files": {
                key: {"file": MODEL_FILES[key], "sha256": value} for key, value in hashes.items()
            },
        },
    )
    lines = [
        json.dumps(
            {
                "run_id": row["run_id"],
                "step_id": row["step_id"],
                "prediction": prediction.label,
                "probabilities": prediction.probabilities,
            },
            sort_keys=True,
        )
        for row, prediction in zip(validation, scores(validation), strict=True)
    ]
    (candidates_dir / VALIDATION_PREDICTIONS).write_text("".join(f"{line}\n" for line in lines))
    write_json(
        candidates_dir / REPORT,
        {
            "status": "evaluated",
            "split": split_identity(split),
            "contract": CONTRACT,
            "model": {"version": training_version},
            "model_files": hashes,
            "preprocessing": {
                "file": PREPROCESSING,
                "sha256": file_sha256(candidates_dir / PREPROCESSING),
            },
            "validation_predictions": {
                "file": VALIDATION_PREDICTIONS,
                "sha256": file_sha256(candidates_dir / VALIDATION_PREDICTIONS),
            },
        },
    )
    write_json(
        calibrated_dir / CALIBRATION,
        {
            "fitted": True,
            "status": "evaluated",
            "temperature": TEMPERATURE,
            "abstention_threshold": THRESHOLD,
            "training_version": training_version,
            "version": SYNTHETIC_CALIBRATION_VERSION,
            "contract": CONTRACT,
            "model_files": {
                "classifier": {"file": MODEL_FILES["classifier"], "sha256": hashes["classifier"]}
            },
            "candidates": {"report_sha256": file_sha256(candidates_dir / REPORT)},
        },
    )
    (calibrated_dir / CALIBRATED_PREDICTIONS).write_text(
        jsonl_text(calibrated_records(scores(test), test, TEMPERATURE, THRESHOLD))
    )
    write_json(
        calibrated_dir / REPORT,
        {
            "calibration": {
                "version": SYNTHETIC_CALIBRATION_VERSION,
                "temperature": TEMPERATURE,
                "abstention_threshold": THRESHOLD,
            },
            "split": split_identity(split),
            "fit": {"steps": len(validation)},
            "scored_steps": len(test),
            "joint_only_steps_not_scored": 0,
            "predictions": {
                "file": CALIBRATED_PREDICTIONS,
                "sha256": file_sha256(calibrated_dir / CALIBRATED_PREDICTIONS),
            },
        },
    )
    return FrozenPair(candidates_dir, calibrated_dir, candidate, validation, test, inputs)
