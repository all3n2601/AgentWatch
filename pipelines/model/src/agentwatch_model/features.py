"""Model inputs: the schema's feature columns, encoded identically for training and serving.

The encoding lives in agentwatch_attribution.inputs so serving reproduces it exactly.

Only columns the schema marks as features are inputs, so labels, rule output and lineage can
never leak into a model. A missing reading is passed to LightGBM as NaN and never imputed, so
it stays distinct from a measured zero.
"""

from agentwatch_attribution.inputs import MODEL_INPUTS, FeatureError, encode, feature_matrix
from agentwatch_features import (
    FEATURE_NAMES,
    FEATURE_NAMES_V2,
    FEATURE_VERSION,
    FEATURE_VERSION_V2,
)

FEATURES = MODEL_INPUTS
MISSING_VALUES = "NaN passed to LightGBM, which routes it natively; never imputed"
BOOLEANS = "true is 1.0, false is 0.0"
# The four inputs step-features-v2 adds (ADR 0020), and the 14 inputs of a pair trained on
# step-features-v1 rows (`steps-v1.3`): every other current input, in the same order. The frozen
# M03 pair's preprocessing.json records exactly this list.
COUNTER_INPUTS = FEATURE_NAMES_V2[len(FEATURE_NAMES) :]
STEP_FEATURES_V1_INPUTS = tuple(name for name in FEATURES if name not in COUNTER_INPUTS)
# The inputs of a pair trained on rows of one feature definition, by that definition's version.
# Training and serving use FEATURES (step-features-v2) only. step-features-v1's 14 inputs are
# kept so the frozen M03/M04 pair, trained on dataset v1, can still be scored by score-held-out
# and described by the feature-availability report: step-features-v2 computes each of them
# unchanged, so a v2 row read through these inputs gives the v1 row's values.
INPUTS_BY_FEATURE_VERSION: dict[str, tuple[str, ...]] = {
    FEATURE_VERSION: STEP_FEATURES_V1_INPUTS,
    FEATURE_VERSION_V2: FEATURES,
}

__all__ = [
    "BOOLEANS",
    "COUNTER_INPUTS",
    "FEATURES",
    "INPUTS_BY_FEATURE_VERSION",
    "MISSING_VALUES",
    "STEP_FEATURES_V1_INPUTS",
    "FeatureError",
    "encode",
    "feature_matrix",
    "inputs_for_feature_versions",
    "missing_by_class",
    "preprocessing_contract",
]


def inputs_for_feature_versions(feature_versions: object) -> tuple[str, ...]:
    """The inputs of a pair whose preprocessing records these `feature_versions`.

    A pair is accepted only when it records exactly one known feature definition; rows of
    several definitions, or of one this code does not know, have no single input list, so the
    pair is refused (ValueError) rather than scored with inputs it was not trained on.
    """
    if isinstance(feature_versions, list) and len(feature_versions) == 1:
        version = feature_versions[0]
        if isinstance(version, str) and version in INPUTS_BY_FEATURE_VERSION:
            return INPUTS_BY_FEATURE_VERSION[version]
    raise ValueError(
        f"feature_versions {feature_versions!r} is not exactly one of "
        f"{sorted(INPUTS_BY_FEATURE_VERSION)}"
    )


def missing_by_class(rows: list[dict]) -> dict:
    """Per labelled class (`label_resource`, `mixed` included) of the given rows: their count,
    how many miss any input, and how many miss each input.

    A class's evidence can be missing more often than the overall rate shows: across all of
    dataset v4's 36,308 rows (not just the test rows these blocks count), the counter features
    were present on 70.2% of `cpu_sandbox` rows against 84.2% overall. `missing_any` is close to
    every step on replay rows, whose workload inputs (`workload_iterations`, `tests_per_step`,
    `worker_capacity`) are never recorded, so the per-input counts are the useful part.
    """
    by_class: dict[str, list[dict]] = {}
    for row in rows:
        by_class.setdefault(row["label_resource"], []).append(row)
    return {
        label: {
            "steps": len(members),
            "missing_any": sum(any(row[name] is None for name in FEATURES) for row in members),
            "missing_each_feature": {
                name: sum(row[name] is None for row in members) for name in FEATURES
            },
        }
        for label, members in sorted(by_class.items())
    }


def preprocessing_contract(
    class_order: tuple[str, ...], training_version: str, lineage: dict
) -> dict:
    """What serving must reproduce to feed the trained models the same inputs."""
    return {
        "features": list(FEATURES),
        "missing_values": MISSING_VALUES,
        "booleans": BOOLEANS,
        "class_order": list(class_order),
        "training_version": training_version,
        **lineage,
    }
