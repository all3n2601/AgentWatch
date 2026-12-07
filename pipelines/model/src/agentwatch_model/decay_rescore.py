"""Re-score the serving pair on newer labelled recorded evidence and judge decay (decay-v1).

    python -m agentwatch_model.decay_rescore --candidates DIR --calibrated DIR \
        --datasets DIR --frozen-schema FILE --contract FILE [--registration FILE] \
        [--release DIR] [--output DIR]

Live runs carry no labels, so the pair's F1 on live traffic cannot be measured. This is a
re-score on recorded evidence instead: the pair (an M03 candidates folder and its final M04
calibration folder, as the registry ships them) is scored on labelled replay steps it never saw,
and the re-scored four-class macro F1 is compared with the test macro F1 the pair registered.
The rules are declared in decay-v1.toml before any real run.

What counts as new evidence (`select_new_evidence`):

- The training release is the one the pair's own report names (`dataset_version`); its
  `released_on` is the UTC date of the earliest committed build report in `<datasets>/builds/`
  that names it (`built_at`). A pair naming no release, or a release with no build report or no
  timezone-aware `built_at`, is refused: no date is ever assumed.
- Training experiments are every `experiment` value anywhere in the training release, in any
  split or excluded from all splits. The pair's split grouped by task, not by experiment, so an
  experiment in its validation or test split, or one the split left out, still counts as already
  seen; this is the conservative reading.
- An experiment qualifies only when it is not a training experiment and its earliest
  `recorded_at` UTC date is strictly after `released_on`; same-day evidence is left out.
- A row with a missing `experiment` (null or empty, as split_assignment treats it) or a null
  `recorded_at` is never selected and never given a value; it is counted as excluded. An
  experiment with any undated row has no known earliest time, so none of its rows are selected.
- Of the selected rows, only those of a source the pair's contract allows in a test split
  (`test_sources`) and of the pair's own feature version are scored; the others are counted.

The pair's records are cross-checked before scoring: the classifier and regressor hashes its
report records must be the loaded files', and a registration record, when given, must name the
same macro F1, release, split, training and calibration versions and classifier.

Scoring reuses the existing code rather than reimplementing it. The pair is loaded through the
serving contract's checked loader (`agentwatch_attribution.served_model`): the held-out scorer's
loader (`held_out_model.load_frozen_classifier`) is pinned to the A06 pair under
eval-contract-v3 and needs prediction records the registry does not ship. Each step's label is
the classifier's top class, with no abstention, as in the registered test macro F1; abstentions
are counted beside it. The four-class metrics are `comparison.classification`, the function the
registered report was built with, under the pair's own contract; rules-v1 is scored on the same
rows with `held_out_scorers.rule_scores`. The labelled steps counted against the threshold are
the single-class steps macro F1 covers.

The verdict (decay-v1) is judged on the steps of the new experiments whose task group
(`split_assignment.group_of`) the pair never trained or validated on (`population`,
"unseen_task_groups"). That is like for like: the registered test macro F1 was measured only on
task groups the pair had never seen, so a re-score that included steps of groups it trained on
would be compared with a figure measured on a different population. Every minimum below is
applied to that subset, not to all new experiments: it is no_new_evidence when the subset has
too few labelled steps or experiments (however many the new experiments have in all), when it
is empty (no unseen task group), when its macro F1 is undefined (a class has no labelled step;
never read as a measured zero), or when a class has fewer steps in it than the pair's contract
requires of a test split (`per_class_minimum`). The macro F1 over all qualifying new
experiments is still reported (`rescored.macro_f1`, `judged` false) and the verdict text gives it
for information, with how many of its steps came from groups the pair trained or validated on;
it never decides the verdict.

The result is `<output>/decay-verdict.json` (`decay-verdict-v1`); an existing one is never
overwritten. A difference it reports is observed on newer evidence, not a measured cause.

Exit status: 0 for ok or no_new_evidence, 1 for breach only, 2 for anything that could not be
re-scored, including an unexpected failure. That holds only once this module imported: a failed
import at startup (a package missing from the job image) exits 1 by Python's default, the breach
code, and the guarded entry point (`entry`) cannot catch it. A caller must therefore read
`status` from `decay-verdict.json` and treat a missing or unreadable file as an error, whatever
the exit status was. The served-model stack is imported inside `entry`'s guard, so its import
failure exits 2 with a one-line message.
"""

import argparse
import json
import logging
import math
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from agentwatch_attribution.inputs import FeatureError
from agentwatch_attribution.rules import DEFAULT_RULES, Rules, RulesError, load_rules
from agentwatch_data.build import BUILDS_DIR, RELEASE_NAME, published_releases
from agentwatch_data.extract import canonical_sha256
from agentwatch_data.files import file_sha256, json_text, write_atomic
from agentwatch_data.split_assignment import group_of
from agentwatch_data.splits import SplitError, load_release, require_passing_verdict
from agentwatch_data.splits import load_contract as load_split_contract

from agentwatch_model.candidates import HASH_DIGITS
from agentwatch_model.compare_models import PairError, recorded_hash, trained_groups
from agentwatch_model.comparison import classification
from agentwatch_model.contract import Contract, ContractError, load_contract
from agentwatch_model.held_out_scorers import rule_scores
from agentwatch_model.metrics import is_number
from agentwatch_model.mixed import scored_rows, single_class
from agentwatch_model.rule_baseline import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    EXIT_BLOCKED,
    EXIT_ERROR,
    RowError,
    validate_rows,
)

if TYPE_CHECKING:
    # Imported where used (`run`, `main`), so a failure to import the served-model stack is an
    # ImportError inside `entry`'s guard rather than at module import.
    from agentwatch_attribution.served_model import ModelPrediction, ServedModel

LOGGER = logging.getLogger(__name__)
PACKAGE = Path(__file__).parent
DEFAULT_THRESHOLDS = PACKAGE / "decay-v1.toml"
DEFAULT_OUTPUT = Path(".data/decay-rescore")
VERSION = "decay-v1"
SCHEMA = "decay-verdict-v1"
METHOD = "re-score on recorded evidence"
VERDICT_FILE = "decay-verdict.json"
CANDIDATES_REPORT = "report.json"
REGISTERED_SOURCE = "candidates/report.json comparison.macro_f1_all_classes.model"
OK, BREACH, NO_NEW_EVIDENCE = "ok", "breach", "no_new_evidence"
# The only rule values decay-v1 declares for these two settings.
PER_CLASS_MINIMUM = "contract"
POPULATION = "unseen_task_groups"
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# Exclusion reasons, in the order a row is tested: each excluded row is counted once.
MISSING_EXPERIMENT = "missing_experiment"
NULL_RECORDED_AT = "null_recorded_at"
TRAINING_EXPERIMENT = "training_experiment"
UNDATED_EXPERIMENT = "undated_experiment"
RECORDED_BY_RELEASE = "recorded_on_or_before_release"
EXCLUSIONS = (
    MISSING_EXPERIMENT,
    NULL_RECORDED_AT,
    TRAINING_EXPERIMENT,
    UNDATED_EXPERIMENT,
    RECORDED_BY_RELEASE,
)
SELECTION_DEFINITION = (
    "Rows of experiments that appear nowhere in the pair's training release and whose earliest "
    "recorded_at UTC date is strictly after the release's released_on (the UTC date of its "
    "earliest build report's built_at). Rows with a missing experiment or a null recorded_at, "
    "and every row of an experiment with an undated row, are excluded, never given a value. Of "
    "those selected, rows of a source outside the contract's test_sources or of another feature "
    "version than the pair's are not scored."
)
LABEL_DEFINITION = (
    "The classifier's top class on every step, with no abstention, as in the registered test "
    "macro F1; abstained_steps counts the steps the served pair would have abstained on."
)


class DecayError(ValueError):
    """A pair, release or configuration that cannot be re-scored as declared."""


@dataclass(frozen=True)
class DecayThresholds:
    version: str
    max_macro_f1_drop: float
    min_labelled_steps: int
    min_experiments: int
    drop_tolerance: float
    per_class_minimum: str = PER_CLASS_MINIMUM
    population: str = POPULATION


@dataclass(frozen=True)
class DecayVerdict:
    status: str
    text: str
    # Registered minus re-scored macro F1; None when there was nothing to compare.
    macro_f1_drop: float | None


@dataclass(frozen=True)
class AllNewEvidence:
    """The re-score over every qualifying step of the new experiments: reported beside the
    verdict, never judged. `seen_task_group_steps` of its steps are from task groups the pair
    trained or validated on; `macro_f1` is None when undefined."""

    labelled_steps: int
    macro_f1: float | None
    seen_task_group_steps: int


@dataclass(frozen=True)
class EvidenceSelection:
    selected: list[Mapping]
    excluded: dict[str, int]


@dataclass(frozen=True)
class PairRecord:
    """What the pair's own records say: its registered score, release, split, contract and the
    model file hashes its report recorded."""

    registered_macro_f1: float
    training_release: str
    split: dict
    contract: dict
    trained_task_groups: frozenset[str]
    model_files: dict[str, str]
    registration: dict | None


@dataclass(frozen=True)
class ReleaseDate:
    built_at: datetime
    released_on: date
    build_ids: list[str]


def positive_int(table: dict, key: str) -> int:
    value = table.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise DecayError(f"{key} must be a positive integer, got {value!r}")
    return value


def fraction(table: dict, key: str) -> float:
    value = table.get(key)
    if not is_number(value) or not 0 <= value <= 1:
        raise DecayError(f"{key} must be a number in [0, 1], got {value!r}")
    return float(value)


def declared(table: dict, key: str, accepted: str) -> str:
    value = table.get(key)
    if value != accepted:
        raise DecayError(f"{key} must be {accepted!r}, got {value!r}")
    return value


def load_thresholds(path: Path = DEFAULT_THRESHOLDS) -> DecayThresholds:
    parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    if parsed.get("version") != VERSION:
        raise DecayError(f"{path.name}: version must be {VERSION!r}")
    tables = [parsed.get(name) for name in ("thresholds", "evidence")]
    if not all(isinstance(table, dict) for table in tables):
        raise DecayError(f"{path.name} needs a [thresholds] and an [evidence] table")
    thresholds, evidence = tables
    return DecayThresholds(
        version=f"{VERSION}+{canonical_sha256(parsed)[:HASH_DIGITS]}",
        max_macro_f1_drop=fraction(thresholds, "max_macro_f1_drop"),
        min_labelled_steps=positive_int(thresholds, "min_labelled_steps"),
        min_experiments=positive_int(thresholds, "min_experiments"),
        drop_tolerance=fraction(thresholds, "drop_tolerance"),
        per_class_minimum=declared(thresholds, "per_class_minimum", PER_CLASS_MINIMUM),
        population=declared(evidence, "population", POPULATION),
    )


def utc_date(value: object, where: str) -> date:
    """The UTC calendar date of a timezone-aware time; any other value is refused, not guessed."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise DecayError(f"{where} must be a timezone-aware time, got {value!r}")
    return value.astimezone(UTC).date()


def experiment_of(row: Mapping) -> str | None:
    """The row's experiment, or None when it has none (null or empty, as split_assignment)."""
    experiment = row.get("experiment")
    if experiment is not None and not isinstance(experiment, str):
        raise DecayError(f"experiment must be a string or null, got {experiment!r}")
    return experiment or None


def release_experiments(rows: Sequence[Mapping]) -> frozenset[str]:
    """Every experiment named anywhere in a release; rows without one name none."""
    return frozenset(name for name in map(experiment_of, rows) if name is not None)


def partition_evidence(
    rows: Sequence[Mapping], training_experiments: AbstractSet[str], released_on: date
) -> EvidenceSelection:
    """The qualifying rows, and the count of every other row by its first exclusion reason."""
    earliest: dict[str, date] = {}
    undated: set[str] = set()
    for row in rows:
        experiment, recorded = experiment_of(row), row.get("recorded_at")
        if experiment is None or experiment in training_experiments:
            continue
        if recorded is None:
            undated.add(experiment)
            continue
        day = utc_date(recorded, f"recorded_at of experiment {experiment}")
        earliest[experiment] = min(earliest.get(experiment, day), day)
    selected: list[Mapping] = []
    excluded = dict.fromkeys(EXCLUSIONS, 0)
    for row in rows:
        experiment = experiment_of(row)
        if experiment is None:
            reason = MISSING_EXPERIMENT
        elif row.get("recorded_at") is None:
            reason = NULL_RECORDED_AT
        elif experiment in training_experiments:
            reason = TRAINING_EXPERIMENT
        elif experiment in undated:
            reason = UNDATED_EXPERIMENT
        elif earliest[experiment] <= released_on:
            reason = RECORDED_BY_RELEASE
        else:
            selected.append(row)
            continue
        excluded[reason] += 1
    return EvidenceSelection(selected, excluded)


def select_new_evidence(
    rows: Sequence[Mapping], training_experiments: AbstractSet[str], released_on: date
) -> list[Mapping]:
    """Rows of experiments not in the training release and first recorded after released_on."""
    return partition_evidence(rows, training_experiments, released_on).selected


def decay_verdict(
    registered_macro_f1: float,
    judged_macro_f1: float | None,
    judged_steps: int,
    judged_experiments: int,
    thresholds: DecayThresholds,
    *,
    classes_below_minimum: Sequence[str] = (),
    all_new: AllNewEvidence | None = None,
) -> DecayVerdict:
    """ok, breach or no_new_evidence, with a sentence saying why.

    The `judged_*` figures are those of the judged population: the labelled steps of task groups
    the pair never trained or validated on. `classes_below_minimum` are the classes with fewer
    labelled steps in it than the contract's per-class minimum. `all_new`, when known, is the
    figure over all new experiments, reported for information and never judged.
    """
    registered = f"the registered test macro F1 {registered_macro_f1:.4f}"
    evidence = (
        f"{judged_steps:,} labelled steps from {judged_experiments} new experiments in task "
        "groups the pair never trained or validated on"
    )
    if all_new is not None:
        shown = "undefined" if all_new.macro_f1 is None else f"{all_new.macro_f1:.4f}"
        information = (
            f" For information, not judged: the macro F1 over all {all_new.labelled_steps:,} "
            f"labelled steps of the new experiments, {all_new.seen_task_group_steps:,} of them "
            f"from task groups the pair trained or validated on, is {shown}."
        )
    else:
        information = ""
    if (
        judged_steps < thresholds.min_labelled_steps
        or judged_experiments < thresholds.min_experiments
    ):
        return DecayVerdict(
            NO_NEW_EVIDENCE,
            f"{NO_NEW_EVIDENCE}: the {METHOD} found {evidence}; at least "
            f"{thresholds.min_labelled_steps:,} steps and {thresholds.min_experiments} "
            f"experiments are needed to judge decay against {registered}.{information}",
            None,
        )
    if judged_macro_f1 is None:
        return DecayVerdict(
            NO_NEW_EVIDENCE,
            f"{NO_NEW_EVIDENCE}: the {METHOD} has {evidence}, but its four-class macro F1 is "
            f"undefined (a class has no labelled step), so it cannot be compared with "
            f"{registered}.{information}",
            None,
        )
    if classes_below_minimum:
        return DecayVerdict(
            NO_NEW_EVIDENCE,
            f"{NO_NEW_EVIDENCE}: the {METHOD} has {evidence}, but "
            f"{', '.join(classes_below_minimum)} have fewer labelled steps than the contract "
            f"requires of a test split, so its macro F1 {judged_macro_f1:.4f} is not judged "
            f"against {registered}.{information}",
            None,
        )
    drop = registered_macro_f1 - judged_macro_f1
    limit = thresholds.max_macro_f1_drop
    status = BREACH if drop > limit + thresholds.drop_tolerance else OK
    judgement = "more than" if status == BREACH else "within"
    return DecayVerdict(
        status,
        f"{status}: the {METHOD} gives macro F1 {judged_macro_f1:.4f} on {evidence}, "
        f"{judged_macro_f1 - registered_macro_f1:+.4f} against {registered}; that is "
        f"{judgement} the declared drop limit of {limit}. The difference is observed on newer "
        f"evidence, not a measured cause.{information}",
        drop,
    )


def read_object(path: Path, what: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DecayError(f"Cannot read the {what} {path}: {error}") from error
    if not isinstance(value, dict):
        raise DecayError(f"The {what} {path} is not a JSON object")
    return value


def field(document: dict, *keys: str, where: str) -> object:
    value: object = document
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise DecayError(f"{where} has no {'.'.join(keys)}")
        value = value[key]
    return value


def text(document: dict, *keys: str, where: str) -> str:
    value = field(document, *keys, where=where)
    if not isinstance(value, str) or not value:
        raise DecayError(f"{where} {'.'.join(keys)} must be a non-empty string, got {value!r}")
    return value


def sha256_text(document: dict, *keys: str, where: str) -> str:
    value = text(document, *keys, where=where)
    if not SHA256_HEX.fullmatch(value):
        raise DecayError(f"{where} {'.'.join(keys)} must be 64 lowercase hex digits")
    return value


def report_groups(report: dict, where: str) -> frozenset[str]:
    """The task groups the pair trained or validated on, as its report's gate recorded them."""
    try:
        groups = trained_groups(report)
    except (PairError, AttributeError, TypeError) as error:
        # AttributeError/TypeError: a `gates` or `unseen_tasks` that is not an object.
        raise DecayError(f"{where} records no training and validation task groups") from error
    if not all(isinstance(group, str) and group for group in groups):
        raise DecayError(f"{where} task groups must be non-empty strings")
    return frozenset(groups)


def report_model_files(report: dict, where: str) -> dict[str, str]:
    files = {}
    for key in ("classifier", "regressor"):
        try:
            files[key] = recorded_hash(report, key, where)
        except (PairError, AttributeError) as error:
            raise DecayError(f"{where} records no {key} SHA-256") from error
    return files


def read_registration(path: Path, macro: float, release: str, split_sha256: str) -> dict:
    """The registration record's identity, refused unless it agrees with the pair's report."""
    where = str(path)
    record = read_object(path, "registration record")
    model = field(record, "model", where=where)
    if not isinstance(model, dict):
        raise DecayError(f"{where} model must be an object")
    recorded = {
        "macro_f1": field(model, "macro_f1", where=where),
        "dataset_version": field(model, "dataset_version", where=where),
        "split_sha256": field(model, "split_sha256", where=where),
    }
    expected = {"macro_f1": macro, "dataset_version": release, "split_sha256": split_sha256}
    if recorded != expected:
        raise DecayError(f"{where} records {recorded}, but the pair's report records {expected}")
    return {
        "file_sha256": file_sha256(path),
        "identity_sha256": model.get("identity_sha256"),
        "training_version": text(model, "training_version", where=where),
        "calibration_version": text(model, "calibration_version", where=where),
        "classifier_sha256": sha256_text(model, "classifier_sha256", where=where),
        "split_sha256": split_sha256,
        "version": record.get("version"),
        "registry": record.get("registry"),
    }


def read_pair_record(candidates_dir: Path, registration_path: Path | None) -> PairRecord:
    """The registered test macro F1, training release and model hashes, from the pair's own
    report; a registration record, when given, must agree with it."""
    where = str(candidates_dir / CANDIDATES_REPORT)
    report = read_object(candidates_dir / CANDIDATES_REPORT, "candidates report")
    if report.get("status") != "evaluated" or report.get("scored_split") != "test":
        raise DecayError(f"{where} is not an evaluated test report")
    macro = field(report, "comparison", "macro_f1_all_classes", "model", where=where)
    if not is_number(macro) or not math.isfinite(macro):
        raise DecayError(f"{where} records no registered test macro F1, got {macro!r}")
    release = field(report, "dataset_version", where=where)
    # The name becomes a folder under --datasets, so only a release name is accepted.
    if not isinstance(release, str) or not RELEASE_NAME.fullmatch(release):
        raise DecayError(f"{where} names no training release (dataset_version), got {release!r}")
    split, contract = field(report, "split", where=where), field(report, "contract", where=where)
    if not isinstance(split, dict) or not isinstance(contract, dict):
        raise DecayError(f"{where} split and contract must be objects")
    split_sha256 = sha256_text(split, "sha256", where=where)
    registration = None
    if registration_path is not None:
        registration = read_registration(registration_path, macro, release, split_sha256)
    return PairRecord(
        registered_macro_f1=float(macro),
        training_release=release,
        split=split,
        contract=contract,
        trained_task_groups=report_groups(report, where),
        model_files=report_model_files(report, where),
        registration=registration,
    )


def require_same_pair(pair: PairRecord, model: "ServedModel") -> None:
    """The loaded files must be the ones the report, and the registration, name."""
    identity = model.identity
    loaded = {
        "classifier": identity.classifier_sha256,
        "regressor": identity.regressor_sha256,
    }
    if pair.model_files != loaded:
        raise DecayError(
            f"The candidates report records model files {pair.model_files}, but the loaded pair "
            f"is {loaded}"
        )
    if pair.registration is None:
        return
    registered = {
        key: pair.registration[key]
        for key in ("training_version", "calibration_version", "classifier_sha256")
    }
    actual = {
        "training_version": identity.training_version,
        "calibration_version": identity.calibration_version,
        "classifier_sha256": identity.classifier_sha256,
    }
    if registered != actual:
        raise DecayError(f"The registration records {registered}, but the loaded pair is {actual}")


def release_date(datasets_dir: Path, release: str) -> ReleaseDate:
    """When the release was built: the earliest committed build report that names it."""
    found: list[tuple[datetime, str]] = []
    for path in sorted((datasets_dir / BUILDS_DIR).glob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # an unreadable report publishes nothing, as in build.published_releases
        if not isinstance(report, dict) or report.get("release") != release:
            continue
        try:
            built_at = datetime.fromisoformat(report["built_at"])
        except (KeyError, TypeError, ValueError) as error:
            raise DecayError(f"Build report {path.name} has no readable built_at") from error
        if built_at.tzinfo is None:
            raise DecayError(f"Build report {path.name} built_at has no timezone")
        found.append((built_at, str(report.get("build_id", path.stem))))
    if not found:
        raise DecayError(
            f"No build report in {datasets_dir / BUILDS_DIR} names {release}; its release date "
            "is unknown, so no evidence can be shown to be newer"
        )
    built_at = min(moment for moment, _ in found)
    return ReleaseDate(built_at, utc_date(built_at, "built_at"), [b for _, b in sorted(found)])


def require_contract(contract: Contract, recorded: dict) -> None:
    if {"version": contract.version, "hash": contract.hash} != {
        "version": recorded.get("version"),
        "hash": recorded.get("hash"),
    }:
        raise DecayError(
            f"The pair was evaluated under {recorded}; pass that contract, not "
            f"{contract.version}+{contract.hash}"
        )


def top_classes(model: "ServedModel", predictions: "list[ModelPrediction]") -> list[str]:
    """The top raw class per step, in class order on a tie, as the registered report scored."""
    classes = model.identity.class_order
    return [max(classes, key=p.raw_probabilities.__getitem__) for p in predictions]


def unseen_group_scores(
    contract: Contract,
    rows: list[dict],
    labels: list[str],
    trained_task_groups: frozenset[str],
    seed: int,
) -> dict:
    """Point estimates on the steps of task groups the pair never trained or validated on: the
    judged population. With no such step nothing is scored and every figure is None or zero."""
    pairs = [
        (row, label)
        for row, label in zip(rows, labels, strict=True)
        if group_of(row) not in trained_task_groups
    ]
    if not pairs:
        return {
            "labelled_steps": 0,
            "experiments": 0,
            "macro_f1": None,
            "macro_f1_defined_classes": None,
            "classes_below_minimum": [],
            "judged": True,
        }
    subset = [row for row, _ in pairs]
    metrics = classification(contract, subset, [label for _, label in pairs], 0, seed)
    view, _ = single_class(*scored_rows(subset, [label for _, label in pairs]))
    macro = metrics["macro_f1"]
    return {
        "labelled_steps": len(view),
        "experiments": len({row["experiment"] for row in view}),
        "macro_f1": macro["all_classes"],
        "macro_f1_defined_classes": macro["defined_classes"],
        "classes_below_minimum": macro["classes_below_minimum"],
        "judged": True,
    }


def rescore(
    model: "ServedModel",
    rules: Rules,
    contract: Contract,
    rows: list[dict],
    trained_task_groups: frozenset[str],
    *,
    resamples: int,
    seed: int,
) -> dict:
    """The pair's and rules-v1's four-class metrics on the rows, and the evidence counts.

    The figures at this level cover every row (all new experiments) and are not judged; the
    judged population is under `unseen_task_groups`."""
    predictions = model.predict(rows)
    labels = top_classes(model, predictions)
    model_metrics = classification(contract, rows, labels, resamples, seed)
    rule_labels = [scored.label for scored in rule_scores(rules, rows)]
    # Only the rules' point estimates are reported, so their interval is not resampled.
    rules_macro = classification(contract, rows, rule_labels, 0, seed)["macro_f1"]
    view, _ = single_class(*scored_rows(rows, labels))
    groups = [group_of(row) for row in view]
    macro = model_metrics["macro_f1"]
    return {
        "judged": False,
        "labelled_steps": len(view),
        "experiments": len({row["experiment"] for row in view}),
        "steps_outside_macro_f1": len(rows) - len(view),
        "macro_f1": macro["all_classes"],
        "macro_f1_defined_classes": macro["defined_classes"],
        "classes_below_minimum": macro["classes_below_minimum"],
        "min_steps_per_class": contract.min_test_steps_per_class,
        "interval": macro["interval"],
        "interval_of": macro["interval_of"],
        "confusion_matrix": model_metrics["confusion_matrix"],
        "class_scores": model_metrics["class_scores"],
        "label_definition": LABEL_DEFINITION,
        "abstained_steps": sum(p.abstained for p in predictions),
        "rules_macro_f1": {
            "version": rules.version,
            "all_classes": rules_macro["all_classes"],
            "defined_classes": rules_macro["defined_classes"],
        },
        "task_groups": {
            "trained_or_validated": sorted(set(groups) & trained_task_groups),
            "unseen": sorted(set(groups) - trained_task_groups),
            "trained_or_validated_steps": sum(group in trained_task_groups for group in groups),
        },
        "unseen_task_groups": unseen_group_scores(
            contract, rows, labels, trained_task_groups, seed
        ),
    }


def run(
    candidates_dir: Path,
    calibrated_dir: Path,
    datasets_dir: Path,
    *,
    frozen_schema: Path,
    contract_path: Path,
    release_dir: Path | None = None,
    registration_path: Path | None = None,
    rules_path: Path = DEFAULT_RULES,
    thresholds_path: Path = DEFAULT_THRESHOLDS,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    now: datetime | None = None,
) -> dict:
    """The decay-verdict-v1 document; nothing is written."""
    thresholds = load_thresholds(thresholds_path)
    contract, rules = load_contract(contract_path), load_rules(rules_path)
    test_sources = load_split_contract(contract_path).test_sources
    pair = read_pair_record(candidates_dir, registration_path)
    require_contract(contract, pair.contract)
    from agentwatch_attribution.served_model import load_served_model

    model = load_served_model(candidates_dir, calibrated_dir)
    require_same_pair(pair, model)
    dated = release_date(datasets_dir, pair.training_release)
    training_dir = datasets_dir / pair.training_release
    training_manifest, training_rows = load_release(training_dir)
    training_experiments = release_experiments(training_rows)

    if release_dir is None:
        published = published_releases(datasets_dir)
        if not published:
            raise DecayError(f"{datasets_dir} holds no published release")
        release_dir = published[-1]
    if release_dir.resolve() == training_dir.resolve():
        manifest, evidence_rows = training_manifest, training_rows
    else:
        manifest, evidence_rows = load_release(release_dir)
    require_passing_verdict(release_dir, manifest, frozen_schema)

    selection = partition_evidence(evidence_rows, training_experiments, dated.released_on)
    selected = [dict(row) for row in selection.selected]
    tested = [row for row in selected if row.get("source") in test_sources]
    in_version = [row for row in tested if row.get("feature_version") == model.feature_version]
    validate_rows(in_version, "evidence")
    rescored = rescore(
        model,
        rules,
        contract,
        in_version,
        pair.trained_task_groups,
        resamples=resamples,
        seed=seed,
    )
    unseen = rescored["unseen_task_groups"]
    verdict = decay_verdict(
        pair.registered_macro_f1,
        unseen["macro_f1"],
        unseen["labelled_steps"],
        unseen["experiments"],
        thresholds,
        classes_below_minimum=unseen["classes_below_minimum"],
        all_new=AllNewEvidence(
            labelled_steps=rescored["labelled_steps"],
            macro_f1=rescored["macro_f1"],
            seen_task_group_steps=rescored["task_groups"]["trained_or_validated_steps"],
        ),
    )
    identity = model.identity
    return {
        "schema": SCHEMA,
        "method": METHOD,
        "status": verdict.status,
        "verdict": verdict.text,
        "macro_f1_drop": verdict.macro_f1_drop,
        "generated_at": (now or datetime.now(UTC)).isoformat(),
        "thresholds": {
            "version": thresholds.version,
            "max_macro_f1_drop": thresholds.max_macro_f1_drop,
            "drop_tolerance": thresholds.drop_tolerance,
            "min_labelled_steps": thresholds.min_labelled_steps,
            "min_experiments": thresholds.min_experiments,
            "per_class_minimum": thresholds.per_class_minimum,
            "population": thresholds.population,
        },
        "registered": {
            "macro_f1": pair.registered_macro_f1,
            "source": REGISTERED_SOURCE,
            "dataset_version": pair.training_release,
            "split": pair.split,
            "contract": pair.contract,
            "model_files": pair.model_files,
            "registration": pair.registration,
        },
        "pair": {
            "training_version": identity.training_version,
            "calibration_version": identity.calibration_version,
            "classifier_sha256": identity.classifier_sha256,
            "regressor_sha256": identity.regressor_sha256,
            "preprocessing_sha256": identity.preprocessing_sha256,
            "calibration_sha256": identity.calibration_sha256,
            "feature_version": model.feature_version,
        },
        "training_release": {
            "dataset_version": pair.training_release,
            "built_at": dated.built_at.isoformat(),
            "released_on": dated.released_on.isoformat(),
            "build_ids": dated.build_ids,
            "experiments": len(training_experiments),
        },
        "evidence_release": {
            "dataset_version": manifest.get("dataset_version"),
            "rows": len(evidence_rows),
        },
        "selection": {
            "definition": SELECTION_DEFINITION,
            "selected_rows": len(selected),
            "excluded": selection.excluded,
            "test_sources": list(test_sources),
            "other_source": len(selected) - len(tested),
            "other_feature_version": len(tested) - len(in_version),
            "experiments": dict(sorted(Counter(row["experiment"] for row in in_version).items())),
        },
        "rescored": rescored,
    }


def refuse_existing(output: Path) -> Path:
    path = output / VERDICT_FILE
    if path.exists():
        raise DecayError(f"{path} already exists; choose a new --output")
    return path


def write_verdict(output: Path, document: dict) -> Path:
    """Write decay-verdict.json into output; an existing one is never replaced."""
    path = refuse_existing(output)
    write_atomic(path, json_text(document))
    return path


def resample_count(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {count}")
    return count


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Re-score the serving pair on newer labelled recorded evidence (decay-v1), judged on "
            "the new experiments' task groups the pair never trained or validated on. Exit "
            "status: 0 ok or no_new_evidence, 1 breach, 2 not re-scored. It is trustworthy only "
            "if this module imported: an import failure at startup exits 1 (Python's default). "
            "Read status from decay-verdict.json and treat a missing or unreadable file as an "
            "error."
        )
    )
    parser.add_argument("--candidates", type=Path, required=True, help="M03 candidates folder")
    parser.add_argument("--calibrated", type=Path, required=True, help="Final M04 folder")
    parser.add_argument(
        "--datasets", type=Path, required=True, help="Folder holding builds/ and the releases"
    )
    parser.add_argument(
        "--release", type=Path, default=None, help="Evidence release (default: newest published)"
    )
    parser.add_argument("--registration", type=Path, default=None, help="registration.json")
    parser.add_argument("--frozen-schema", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True, help="The pair's contract")
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    parser.add_argument("--thresholds", type=Path, default=DEFAULT_THRESHOLDS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--resamples",
        type=resample_count,
        default=BOOTSTRAP_RESAMPLES,
        help="Bootstrap resamples for the re-scored macro F1 interval (at least 1)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from agentwatch_attribution.served_model import ServedModelError

    args = parse_args(argv)
    errors = (
        DecayError,
        ContractError,
        RulesError,
        ServedModelError,
        SplitError,
        RowError,
        FeatureError,
        tomllib.TOMLDecodeError,
        OSError,
    )
    try:
        # Checked first too, so an existing verdict is refused before any scoring.
        refuse_existing(args.output)
        document = run(
            args.candidates,
            args.calibrated,
            args.datasets,
            frozen_schema=args.frozen_schema,
            contract_path=args.contract,
            release_dir=args.release,
            registration_path=args.registration,
            rules_path=args.rules,
            thresholds_path=args.thresholds,
            resamples=args.resamples,
        )
        path = write_verdict(args.output, document)
    except errors as error:
        print(f"Decay re-score error: {error}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as error:
        # Exit 1 means breach, so a failure must never reach it: anything unforeseen is logged
        # with its traceback and exits 2, and no verdict is written.
        LOGGER.exception("Decay re-score failed unexpectedly")
        print(
            f"Decay re-score failed unexpectedly ({type(error).__name__}: {error}); no verdict "
            "was written. This is a defect or an input outside the expected format, not a breach.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    print(document["verdict"])
    print(f"Wrote {path}")
    return EXIT_BLOCKED if document["status"] == BREACH else 0


def entry(argv: list[str] | None = None) -> int:
    """`main`, with a failed import of the served-model stack reported as exit 2 (not re-scored),
    never the breach code 1 that Python's default exit on an uncaught exception would be."""
    try:
        return main(argv)
    except ImportError as error:
        print(
            f"Decay re-score error: a required package could not be imported ({error}); no "
            "verdict was written.",
            file=sys.stderr,
        )
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(entry())
