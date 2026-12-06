import json
import math
from importlib.resources import files

import pytest
from agentwatch_attribution.inputs import (
    MODEL_INPUTS,
    MODEL_INPUTS_V2,
    MODEL_INPUTS_V3,
    MODEL_INPUTS_V5,
)
from agentwatch_data.schema import feature_columns
from agentwatch_features import FEATURE_VERSION, FEATURE_VERSION_V2
from agentwatch_model.features import (
    COUNTER_INPUTS,
    FEATURE_VERSION_VARIABLE,
    FEATURES,
    STEP_FEATURES_V1_INPUTS,
    FeatureError,
    feature_matrix,
    inputs_for_feature_versions,
    preprocessing_contract,
    selected_inputs,
)
from training_fixtures import featured_row


def test_features_are_exactly_the_schema_feature_columns_in_order():
    assert FEATURES == tuple(feature_columns())
    assert "label_resource" not in FEATURES and "condition" not in FEATURES


def test_model_inputs_equal_the_dataset_schema_feature_columns():
    assert MODEL_INPUTS == tuple(feature_columns())


def test_missing_readings_stay_nan_and_booleans_become_numbers():
    row = featured_row("none", 0) | {"cpu_pressure_max_avg10": None, "cgroup_available": True}
    [values] = feature_matrix([row]).tolist()
    by_name = dict(zip(FEATURES, values, strict=True))
    assert math.isnan(by_name["cpu_pressure_max_avg10"])
    assert by_name["cgroup_available"] == 1.0 and by_name["cpu_pressure_available"] == 0.0
    assert by_name["queue_fraction"] == pytest.approx(0.03)


def test_a_row_missing_a_feature_column_is_refused():
    row = {k: v for k, v in featured_row("none", 0).items() if k != "queue_seconds"}
    with pytest.raises(FeatureError, match="queue_seconds"):
        feature_matrix([row])


def test_a_non_numeric_feature_is_refused():
    with pytest.raises(FeatureError, match="queue_fraction"):
        feature_matrix([featured_row("none", 0, queue_fraction="high")])


def test_preprocessing_contract_records_what_serving_must_reproduce():
    contract = preprocessing_contract(
        ("none", "cpu_sandbox"), "training-v1+abc", {"dataset_version": "d"}
    )
    assert contract["features"] == list(FEATURES)
    assert contract["class_order"] == ["none", "cpu_sandbox"]
    assert contract["missing_values"].startswith("NaN")
    assert contract["booleans"] == "true is 1.0, false is 0.0"
    assert contract["training_version"] == "training-v1+abc" and contract["dataset_version"] == "d"


def test_the_current_inputs_are_selected_unless_the_environment_names_a_version():
    assert FEATURE_VERSION_VARIABLE == "AGENTWATCH_MODEL_FEATURE_VERSION"
    assert selected_inputs({}) == MODEL_INPUTS_V5 == MODEL_INPUTS
    assert len(MODEL_INPUTS) == 57
    assert selected_inputs({FEATURE_VERSION_VARIABLE: ""}) == MODEL_INPUTS_V5
    assert selected_inputs({FEATURE_VERSION_VARIABLE: "step-features-v5"}) == MODEL_INPUTS_V5
    # A model trained on steps-v1.5 rows, such as the split-v7 champion, is reproduced by naming
    # step-features-v3.
    assert selected_inputs({FEATURE_VERSION_VARIABLE: "step-features-v3"}) == MODEL_INPUTS_V3
    # run_pipeline.sh names step-features-v2 to reproduce the evaluated 18-input model.
    assert selected_inputs({FEATURE_VERSION_VARIABLE: "step-features-v2"}) == MODEL_INPUTS_V2


@pytest.mark.parametrize("version", ["step-features-v1", "steps-v1.2", "step-features-v9"])
def test_an_unknown_feature_version_is_refused_by_name(version):
    with pytest.raises(ValueError, match=f"AGENTWATCH_MODEL_FEATURE_VERSION='{version}'"):
        selected_inputs({FEATURE_VERSION_VARIABLE: version})


def test_each_recorded_feature_definition_names_its_own_inputs():
    """A pair is scored with the inputs of the one feature definition it was trained on: the
    14 step-features-v1 inputs (the frozen M03/M04 pair) are the first 14 step-features-v2 inputs."""
    assert inputs_for_feature_versions([FEATURE_VERSION_V2]) == MODEL_INPUTS_V2
    assert inputs_for_feature_versions([FEATURE_VERSION]) == STEP_FEATURES_V1_INPUTS
    assert STEP_FEATURES_V1_INPUTS == MODEL_INPUTS_V2[:14]
    assert MODEL_INPUTS_V2[14:] == COUNTER_INPUTS
    v1_contract = json.loads(
        (files("agentwatch_data") / "contracts" / "steps-v1.3.json").read_text()
    )
    v1_columns = [c["name"] for c in v1_contract["columns"] if c["role"] == "feature"]
    assert list(STEP_FEATURES_V1_INPUTS) == v1_columns


@pytest.mark.parametrize(
    "recorded",
    [None, [], ["step-features-v9"], [FEATURE_VERSION, FEATURE_VERSION_V2], FEATURE_VERSION, [1]],
)
def test_no_single_known_feature_definition_has_no_inputs(recorded):
    with pytest.raises(ValueError, match="is not exactly one of"):
        inputs_for_feature_versions(recorded)


def test_a_matrix_of_given_inputs_reads_only_those_columns():
    row = dict.fromkeys(STEP_FEATURES_V1_INPUTS, 1.0) | {"cgroup_available": True}
    assert feature_matrix([row], STEP_FEATURES_V1_INPUTS).shape == (1, 14)
    with pytest.raises(FeatureError, match="cpu_psi_stall_fraction"):
        feature_matrix([row])
