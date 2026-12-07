"""Training-side reference for model drift monitoring: per-input bins of the train split.

Builds reference-stats.json from the train split's rows, for the inputs of the trained pair
(preprocessing.json `features`). A numeric input gets its decile cut points and the share of the
train rows in each bin; a boolean or string input gets the share per category. Missing readings
are never binned: each input records `missing_share` on its own, so a missing reading is not
counted as a zero or moved into the lowest bin.

The numeric bin rule is numpy.searchsorted(edges, values, side="left"): bin i holds the values
in (edges[i-1], edges[i]], so a value equal to an edge is in the lower bin. The worker that counts
live rows into these bins must use the same rule (bisect.bisect_left) and key categories by
str(value), or live and reference shares are not comparable.
"""

import argparse
import json
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from numbers import Real
from pathlib import Path

import numpy as np
from agentwatch_data.files import file_sha256, json_text, write_atomic
from agentwatch_data.splits import SplitError, load_split

from agentwatch_model.contract import DEFAULT_CONTRACT, ContractError
from agentwatch_model.rule_baseline import DEFAULT_SCHEMA, EXIT_ERROR, RowError
from agentwatch_model.train_candidates import DEFAULT_OUTPUT as DEFAULT_CANDIDATES
from agentwatch_model.train_candidates import PREPROCESSING, REPORT

VERSION = "reference-stats-v1"
REFERENCE_FILE = "reference-stats.json"
DEFAULT_OUTPUT = Path(".data/reference")
DEFAULT_BINS = 10
CLASSIFIER_FILE = "classifier.txt"
TRAIN_SPLIT = "train"


class ReferenceStatsError(ValueError):
    """The reference cannot be built from these rows or candidates."""


def is_number(value: object) -> bool:
    # A bool is a Real in Python but a category here, so it is excluded before any numeric use.
    return isinstance(value, Real) and not isinstance(value, bool)


def numeric_feature(name: str, values: list[float], rows: int, bins: int) -> dict:
    """Edges and bin shares of the non-missing numeric readings; shares are of all rows."""
    array = np.asarray(values, dtype=float)
    if not np.isfinite(array).all():
        raise ReferenceStatsError(f"feature {name} has a non-finite reading (NaN or infinity)")
    missing_share = (rows - len(values)) / rows
    if not values:
        # Nothing was measured: one empty bin keeps shares plus missing_share at 1.
        return {"kind": "numeric", "edges": [], "shares": [0.0], "missing_share": missing_share}
    if np.ptp(array) == 0.0:
        # A constant input has nothing to cut; its one bin holds every measured reading.
        edges = np.empty(0)
    else:
        edges = np.unique(np.quantile(array, np.linspace(0.0, 1.0, bins + 1)[1:-1]))
    counts = np.bincount(np.searchsorted(edges, array, side="left"), minlength=len(edges) + 1)
    return {
        "kind": "numeric",
        "edges": [float(edge) for edge in edges],
        "shares": [int(count) / rows for count in counts],
        "missing_share": missing_share,
    }


def category_feature(values: list[object], rows: int) -> dict:
    # Keyed by str(value), as the worker keys live values: True is "True", not "true".
    counts = Counter(str(value) for value in values)
    categories = sorted(counts)
    return {
        "kind": "category",
        "categories": categories,
        "shares": [counts[category] / rows for category in categories],
        "missing_share": (rows - len(values)) / rows,
    }


def feature_stats(name: str, rows: Sequence[Mapping[str, object]], bins: int) -> dict:
    if any(name not in row for row in rows):
        raise ReferenceStatsError(f"feature {name} is absent from some rows")
    present = [row[name] for row in rows if row[name] is not None]
    numeric = [is_number(value) for value in present]
    if any(numeric) and not all(numeric):
        raise ReferenceStatsError(f"feature {name} has mixed numeric and non-numeric readings")
    if all(numeric):
        # Also the case where nothing was measured (no present values).
        return numeric_feature(name, [float(value) for value in present], len(rows), bins)
    return category_feature(present, len(rows))


def build_reference(
    rows: Sequence[Mapping[str, object]],
    inputs: Sequence[str],
    *,
    feature_version: str,
    model_identity: str,
    split_sha256: str,
    classifier_sha256: str,
    bins: int = DEFAULT_BINS,
) -> dict:
    """The per-input bins and shares of `rows`, with the identity of the model they describe.

    An input with no non-missing reading is recorded as a numeric input with no edges, one
    empty bin and `missing_share` 1.0. A non-finite numeric reading is refused: it has no bin and
    must not be hidden among the missing ones.
    """
    if not rows:
        raise ReferenceStatsError("cannot build a reference from no rows")
    if bins < 2:
        raise ReferenceStatsError(f"bins must be at least 2, got {bins}")
    return {
        "version": VERSION,
        "feature_version": feature_version,
        "model_identity": model_identity,
        "split_sha256": split_sha256,
        "classifier_sha256": classifier_sha256,
        "rows": len(rows),
        "features": {name: feature_stats(name, rows, bins) for name in inputs},
    }


def read_json_object(path: Path, what: str) -> dict:
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise ReferenceStatsError(
            f"No {what} at {path}; run make train-candidates first"
        ) from error
    except (OSError, json.JSONDecodeError) as error:
        raise ReferenceStatsError(f"Cannot read the {what} {path}: {error}") from error
    if not isinstance(document, dict):
        raise ReferenceStatsError(f"The {what} {path} is not a JSON object")
    return document


def candidate_identity(candidates: Path, split: Path) -> dict:
    """What the reference records about the trained pair, after checking it is the split's."""
    report = read_json_object(candidates / REPORT, "candidates report")
    preprocessing = read_json_object(candidates / PREPROCESSING, "preprocessing contract")
    split_sha256 = file_sha256(split)
    if (report.get("split") or {}).get("sha256") != split_sha256:
        raise ReferenceStatsError(f"Split {split.name} is not the split the candidates trained on")
    classifier = candidates / CLASSIFIER_FILE
    if not classifier.is_file():
        raise ReferenceStatsError(f"No {CLASSIFIER_FILE} at {classifier}")
    classifier_sha256 = file_sha256(classifier)
    if (report.get("model_files") or {}).get("classifier") != classifier_sha256:
        raise ReferenceStatsError(
            f"{CLASSIFIER_FILE} does not match the hash the candidates report recorded"
        )
    version = (report.get("model") or {}).get("version")
    if not isinstance(version, str) or not version:
        raise ReferenceStatsError("The candidates report has no model.version")
    inputs = preprocessing.get("features")
    if not isinstance(inputs, list) or not inputs or not all(isinstance(i, str) for i in inputs):
        raise ReferenceStatsError(f"{PREPROCESSING} features is not a list of input names")
    versions = preprocessing.get("feature_versions")
    if not (isinstance(versions, list) and len(versions) == 1 and isinstance(versions[0], str)):
        raise ReferenceStatsError(
            f"{PREPROCESSING} feature_versions must name exactly one feature version, "
            f"got {versions!r}"
        )
    return {
        "inputs": inputs,
        "feature_version": versions[0],
        "model_identity": version,
        "split_sha256": split_sha256,
        "classifier_sha256": classifier_sha256,
    }


def run(
    split: Path,
    candidates: Path,
    output: Path,
    *,
    contract_path: Path = DEFAULT_CONTRACT,
    frozen_schema: Path = DEFAULT_SCHEMA,
) -> dict:
    """Build the reference of the candidates' train rows and write it under `output`."""
    identity = candidate_identity(candidates, split)
    inputs = identity.pop("inputs")
    # The same loader train_candidates reads its train rows through, so the leakage and
    # verdict checks apply and the rows are exactly the ones the pair was trained on.
    rows = load_split(split, TRAIN_SPLIT, contract_path, frozen_schema)
    reference = build_reference(rows, inputs, **identity)
    write_atomic(output / REFERENCE_FILE, json_text(reference))
    return reference


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the training reference (per-input bins) used to monitor model drift."
    )
    parser.add_argument("--split", type=Path, required=True, help="The split the candidates used")
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--frozen-schema", type=Path, default=DEFAULT_SCHEMA)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # Input and configuration problems exit 2; an I/O failure writing the result crashes loudly.
    input_errors = (
        ContractError,
        ReferenceStatsError,
        RowError,
        SplitError,
        tomllib.TOMLDecodeError,
    )
    try:
        reference = run(
            args.split,
            args.candidates,
            args.output,
            contract_path=args.contract,
            frozen_schema=args.frozen_schema,
        )
    except input_errors as error:
        print(f"Reference statistics error: {error}", file=sys.stderr)
        return EXIT_ERROR
    print(
        f"Wrote {args.output / REFERENCE_FILE}: {len(reference['features'])} inputs, "
        f"{reference['rows']} train rows"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
