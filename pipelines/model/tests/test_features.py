import math

import pytest
from agentwatch_attribution.inputs import MODEL_INPUTS, MODEL_INPUTS_V2, MODEL_INPUTS_V3
from agentwatch_data.schema import feature_columns
from agentwatch_model.features import (
    FEATURE_VERSION_VARIABLE,
    FEATURES,
    FeatureError,
    feature_matrix,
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
    assert selected_inputs({}) == MODEL_INPUTS_V3 == MODEL_INPUTS
    assert selected_inputs({FEATURE_VERSION_VARIABLE: ""}) == MODEL_INPUTS_V3
    assert selected_inputs({FEATURE_VERSION_VARIABLE: "step-features-v3"}) == MODEL_INPUTS_V3
    # run_pipeline.sh names step-features-v2 to reproduce the evaluated 18-input model.
    assert selected_inputs({FEATURE_VERSION_VARIABLE: "step-features-v2"}) == MODEL_INPUTS_V2


@pytest.mark.parametrize("version", ["step-features-v1", "steps-v1.2", "step-features-v9"])
def test_an_unknown_feature_version_is_refused_by_name(version):
    with pytest.raises(ValueError, match=f"AGENTWATCH_MODEL_FEATURE_VERSION='{version}'"):
        selected_inputs({FEATURE_VERSION_VARIABLE: version})
