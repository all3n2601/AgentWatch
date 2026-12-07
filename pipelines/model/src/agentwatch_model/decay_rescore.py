"""Re-score the serving pair on newer labelled recorded evidence and judge decay (decay-v1).

    python -m agentwatch_model.decay_rescore --candidates DIR --calibrated DIR \
        --datasets DIR --frozen-schema FILE --contract FILE [--registration FILE] \
        [--release DIR] [--output DIR]

Live runs carry no labels, so the pair's F1 on live traffic cannot be measured. This is a
re-score on recorded evidence instead: the pair (an M03 candidates folder and its final M04
calibration folder, as the registry ships them) is scored on labelled replay steps it never saw,
and the re-scored four-class macro F1 is compared with the test macro F1 the pair registered.
Thresholds are declared in decay-v1.toml before any real run.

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
- A row with a null `experiment` or `recorded_at` is never selected and never given a value; it
  is counted as excluded. An experiment with any undated row has no known earliest time, so
  none of its rows are selected either.

Scoring reuses the existing code rather than reimplementing it. The pair is loaded through the
serving contract's checked loader (`agentwatch_attribution.served_model`): the held-out scorer's
loader (`held_out_model.load_frozen_classifier`) is pinned to the A06 pair under
eval-contract-v3 and needs prediction records the registry does not ship. Each step's label is
the classifier's top class, with no abstention, as in the registered test macro F1; abstentions
are counted beside it. The four-class metrics are `comparison.classification`, the function the
registered report was built with, under the pair's own contract; rules-v1 is scored on the same
rows with `held_out_scorers.rule_scores`. Only steps of the pair's own feature version are
scored, and the labelled steps counted against the threshold are the single-class steps that
macro F1 covers. A macro F1 that is undefined (a class has no labelled step) is not a measured
zero: it leaves the status `no_new_evidence`.

The result is `<output>/decay-verdict.json` (`decay-verdict-v1`); an existing one is never
overwritten. A difference it reports is observed on newer evidence, not a measured cause. Exit
status: 0 for ok or no_new_evidence, 1 for breach, 2 for an input that cannot be re-scored.
"""

import argparse
import json
import math
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from agentwatch_attribution.inputs import FeatureError
from agentwatch_attribution.rules import DEFAULT_RULES, Rules, RulesError, load_rules
from agentwatch_attribution.served_model import (
    ModelPrediction,
    ServedModel,
    ServedModelError,
    load_served_model,
)
from agentwatch_data.build import BUILDS_DIR, RELEASE_NAME, published_releases
from agentwatch_data.extract import canonical_sha256
from agentwatch_data.files import file_sha256, json_text, write_atomic
from agentwatch_data.splits import SplitError, load_release, require_passing_verdict

from agentwatch_model.candidates import HASH_DIGITS
from agentwatch_model.compare_models import PairError, trained_groups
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
# A drop exactly at the limit is not a breach; the tolerance absorbs binary rounding, so that
# 0.9189 against 0.8689 (a drop that computes as 0.05000000000000004) is judged at the limit.
DROP_TOLERANCE = 1e-9
# Exclusion reasons, in the order a row is tested: each excluded row is counted once.
NULL_EXPERIMENT = "null_experiment"
NULL_RECORDED_AT = "null_recorded_at"
TRAINING_EXPERIMENT = "training_experiment"
UNDATED_EXPERIMENT = "undated_experiment"
RECORDED_BY_RELEASE = "recorded_on_or_before_release"
EXCLUSIONS = (
    NULL_EXPERIMENT,
    NULL_RECORDED_AT,
    TRAINING_EXPERIMENT,
    UNDATED_EXPERIMENT,
    RECORDED_BY_RELEASE,
)
SELECTION_DEFINITION = (
    "Rows of experiments that appear nowhere in the pair's training release and whose earliest "
    "recorded_at UTC date is strictly after the release's released_on (the UTC date of its "
    "earliest build report's built_at). Rows with a null experiment or recorded_at, and every "
    "row of an experiment with an undated row, are excluded, never given a value."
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


@dataclass(frozen=True)
class DecayVerdict:
    status: str
    text: str
    # Registered minus re-scored macro F1; None when there was nothing to compare.
    macro_f1_drop: float | None


@dataclass(frozen=True)
class EvidenceSelection:
    selected: list[Mapping]
    excluded: dict[str, int]


@dataclass(frozen=True)
class PairRecord:
    """What the pair's own records say: its registered score, release, split and contract."""

    registered_macro_f1: float
    training_release: str
    split: dict
    contract: dict
    trained_task_groups: frozenset[str]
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


def load_thresholds(path: Path = DEFAULT_THRESHOLDS) -> DecayThresholds:
    parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    if parsed.get("version") != VERSION:
        raise DecayError(f"{path.name}: version must be {VERSION!r}")
    table = parsed.get("thresholds")
    if not isinstance(table, dict):
        raise DecayError(f"{path.name} has no [thresholds] table")
    drop = table.get("max_macro_f1_drop")
    if not is_number(drop) or not 0 <= drop <= 1:
        raise DecayError(f"max_macro_f1_drop must be a number in [0, 1], got {drop!r}")
    return DecayThresholds(
        version=f"{VERSION}+{canonical_sha256(parsed)[:HASH_DIGITS]}",
        max_macro_f1_drop=float(drop),
        min_labelled_steps=positive_int(table, "min_labelled_steps"),
        min_experiments=positive_int(table, "min_experiments"),
    )


def utc_date(value: object, where: str) -> date:
    """The UTC calendar date of a timezone-aware time; any other value is refused, not guessed."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise DecayError(f"{where} must be a timezone-aware time, got {value!r}")
    return value.astimezone(UTC).date()


def release_experiments(rows: Sequence[Mapping]) -> frozenset[str]:
    """Every experiment named anywhere in a release; rows without one name none."""
    return frozenset(row["experiment"] for row in rows if row.get("experiment") is not None)


def partition_evidence(
    rows: Sequence[Mapping], training_experiments: AbstractSet[str], released_on: date
) -> EvidenceSelection:
    """The qualifying rows, and the count of every other row by its first exclusion reason."""
    earliest: dict[str, date] = {}
    undated: set[str] = set()
    for row in rows:
        experiment, recorded = row.get("experiment"), row.get("recorded_at")
        if experiment is None or experiment in training_experiments:
            continue
        if not isinstance(experiment, str):
            raise DecayError(f"experiment must be a string or null, got {experiment!r}")
        if recorded is None:
            undated.add(experiment)
            continue
        day = utc_date(recorded, f"recorded_at of experiment {experiment}")
        earliest[experiment] = min(earliest.get(experiment, day), day)
    selected: list[Mapping] = []
    excluded = dict.fromkeys(EXCLUSIONS, 0)
    for row in rows:
        experiment = row.get("experiment")
        if experiment is None:
            reason = NULL_EXPERIMENT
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
    rescored_macro_f1: float | None,
    labelled_steps: int,
    experiments: int,
    thresholds: DecayThresholds,
) -> DecayVerdict:
    """ok, breach or no_new_evidence, with a sentence saying why."""
    registered = f"the registered test macro F1 {registered_macro_f1:.4f}"
    evidence = f"{labelled_steps:,} labelled steps from {experiments} new experiments"
    if labelled_steps < thresholds.min_labelled_steps or experiments < thresholds.min_experiments:
        return DecayVerdict(
            NO_NEW_EVIDENCE,
            f"{NO_NEW_EVIDENCE}: the {METHOD} found {evidence}; at least "
            f"{thresholds.min_labelled_steps:,} steps and {thresholds.min_experiments} "
            f"experiments are needed to judge decay against {registered}.",
            None,
        )
    if rescored_macro_f1 is None:
        return DecayVerdict(
            NO_NEW_EVIDENCE,
            f"{NO_NEW_EVIDENCE}: the {METHOD} has {evidence}, but its four-class macro F1 is "
            f"undefined (a class has no labelled step), so it cannot be compared with "
            f"{registered}.",
            None,
        )
    drop = registered_macro_f1 - rescored_macro_f1
    status = BREACH if drop > thresholds.max_macro_f1_drop + DROP_TOLERANCE else OK
    judgement = "more than" if status == BREACH else "within"
    return DecayVerdict(
        status,
        f"{status}: the {METHOD} gives macro F1 {rescored_macro_f1:.4f} on {evidence}, "
        f"{rescored_macro_f1 - registered_macro_f1:+.4f} against {registered}; that is "
        f"{judgement} the declared drop limit of {thresholds.max_macro_f1_drop}. The difference "
        "is observed on newer evidence, not a measured cause.",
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


def read_pair_record(candidates_dir: Path, registration_path: Path | None) -> PairRecord:
    """The registered test macro F1 and training release, from the pair's own report; a
    registration record, when given, must agree with it."""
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
    try:
        groups = frozenset(trained_groups(report))
    except PairError as error:
        raise DecayError(f"{where}: {error}") from error
    registration = None
    if registration_path is not None:
        record = read_object(registration_path, "registration record")
        model = field(record, "model", where=str(registration_path))
        recorded = {
            "macro_f1": field(model, "macro_f1", where=str(registration_path)),
            "dataset_version": field(model, "dataset_version", where=str(registration_path)),
        }
        if recorded != {"macro_f1": macro, "dataset_version": release}:
            raise DecayError(
                f"{registration_path} records {recorded}, but {where} records macro F1 {macro} "
                f"on {release}"
            )
        registration = {
            "file_sha256": file_sha256(registration_path),
            "identity_sha256": model.get("identity_sha256"),
            "classifier_sha256": model.get("classifier_sha256"),
            "version": record.get("version"),
            "registry": record.get("registry"),
        }
    return PairRecord(
        registered_macro_f1=float(macro),
        training_release=release,
        split=field(report, "split", where=where),
        contract=field(report, "contract", where=where),
        trained_task_groups=groups,
        registration=registration,
    )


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


def top_classes(model: ServedModel, predictions: list[ModelPrediction]) -> list[str]:
    """The top raw class per step, in class order on a tie, as the registered report scored."""
    classes = model.identity.class_order
    return [max(classes, key=p.raw_probabilities.__getitem__) for p in predictions]


def rescore(
    model: ServedModel,
    rules: Rules,
    contract: Contract,
    rows: list[dict],
    trained_task_groups: frozenset[str],
    *,
    resamples: int,
    seed: int,
) -> dict:
    """The pair's and rules-v1's four-class metrics on the rows, and the evidence counts."""
    predictions = model.predict(rows)
    labels = top_classes(model, predictions)
    model_metrics = classification(contract, rows, labels, resamples, seed)
    rule_labels = [scored.label for scored in rule_scores(rules, rows)]
    # Only the rules' point estimates are reported, so their interval is not resampled.
    rules_macro = classification(contract, rows, rule_labels, 0, seed)["macro_f1"]
    view, _ = single_class(*scored_rows(rows, labels))
    task_groups = {row["task_group"] for row in view}
    macro = model_metrics["macro_f1"]
    return {
        "labelled_steps": len(view),
        "experiments": len({row["experiment"] for row in view}),
        "steps_outside_macro_f1": len(rows) - len(view),
        "macro_f1": macro["all_classes"],
        "macro_f1_defined_classes": macro["defined_classes"],
        "classes_below_minimum": macro["classes_below_minimum"],
        "interval": macro["interval"],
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
            "trained_or_validated": sorted(task_groups & trained_task_groups),
            "unseen": sorted(task_groups - trained_task_groups),
        },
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
    pair = read_pair_record(candidates_dir, registration_path)
    require_contract(contract, pair.contract)
    model = load_served_model(candidates_dir, calibrated_dir)
    registered_classifier = (pair.registration or {}).get("classifier_sha256")
    if registered_classifier not in (None, model.identity.classifier_sha256):
        raise DecayError("The registration record names another classifier than the pair's")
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
    scored = [dict(row) for row in selection.selected]
    in_version = [row for row in scored if row.get("feature_version") == model.feature_version]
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
    verdict = decay_verdict(
        pair.registered_macro_f1,
        rescored["macro_f1"],
        rescored["labelled_steps"],
        rescored["experiments"],
        thresholds,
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
            "min_labelled_steps": thresholds.min_labelled_steps,
            "min_experiments": thresholds.min_experiments,
        },
        "registered": {
            "macro_f1": pair.registered_macro_f1,
            "source": REGISTERED_SOURCE,
            "dataset_version": pair.training_release,
            "split": pair.split,
            "contract": pair.contract,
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
            "selected_rows": len(scored),
            "excluded": selection.excluded,
            "other_feature_version": len(scored) - len(in_version),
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Re-score the serving pair on newer labelled recorded evidence (decay-v1)."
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
        type=int,
        default=BOOTSTRAP_RESAMPLES,
        help="Bootstrap resamples for the re-scored macro F1 interval",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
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
    print(document["verdict"])
    print(f"Wrote {path}")
    return EXIT_BLOCKED if document["status"] == BREACH else 0


if __name__ == "__main__":
    sys.exit(main())
