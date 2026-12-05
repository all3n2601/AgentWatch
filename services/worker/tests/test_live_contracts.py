"""SDK and published API schemas must describe the final live router."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from agentwatch_features.live import validate_interval
from agentwatch_sdk.client import LiveClient
from agentwatch_sdk.live import LiveBatch, ResourceSample, RunCreate, StepEvent
from agentwatch_worker.export_live_contracts import (
    analysis_openapi_document,
    analysis_typescript_document,
    attribution_openapi_document,
    identity_openapi_document,
    openapi_document,
    policy_openapi_document,
    typescript_document,
)
from pydantic import ValidationError
from test_live_api import event, sample

ROOT = Path(__file__).resolve().parents[3]


def test_published_live_contracts_match_router():
    document = openapi_document()
    assert json.loads((ROOT / "api/openapi/live.json").read_text()) == document
    assert (ROOT / "packages/sdk-typescript/src/live.ts").read_text() == typescript_document(
        document
    )


def test_published_analysis_contracts_match_router():
    document = analysis_openapi_document()
    assert json.loads((ROOT / "api/openapi/analysis.json").read_text()) == document
    assert (ROOT / "packages/sdk-typescript/src/analysis.ts").read_text() == (
        analysis_typescript_document(document, openapi_document())
    )


def test_published_identity_contract_matches_router():
    assert json.loads((ROOT / "api/openapi/identity.json").read_text()) == (
        identity_openapi_document()
    )


# The sign-in routes are the only operations reachable without credentials.
OPEN_IDENTITY_OPERATIONS = {
    ("post", "/v1/auth/login"),
    ("post", "/v1/auth/accept-invite"),
    ("post", "/v1/auth/reset-password"),
}


def test_every_guarded_operation_documents_credential_errors():
    error = {"$ref": "#/components/schemas/ErrorResponse"}
    for document in (
        openapi_document(),
        policy_openapi_document(),
        attribution_openapi_document(),
        analysis_openapi_document(),
        identity_openapi_document(),
    ):
        for path, operations in document["paths"].items():
            for method, operation in operations.items():
                responses = operation["responses"]
                if (method, path) in OPEN_IDENTITY_OPERATIONS:
                    assert "403" not in responses, (method, path)
                    continue
                for status in ("401", "403"):
                    assert responses[status]["content"]["application/json"]["schema"] == error, (
                        method,
                        path,
                        status,
                    )


def test_login_documents_failed_sign_in_and_rate_limit():
    login = identity_openapi_document()["paths"]["/v1/auth/login"]["post"]["responses"]
    assert {"401", "429", "413"} <= set(login)


def test_nonfinite_and_strict_producer_records():
    record = event(str(uuid4()), 2, "completed", cpu_seconds=float("inf"), cpu_scope="process")
    with pytest.raises(ValidationError):
        StepEvent.model_validate(record)
    with pytest.raises(ValidationError):
        LiveBatch.model_validate({"records": [record]})


@pytest.mark.parametrize(
    ("interval", "valid"),
    [
        (0, False),
        (-0.25, False),
        (float("nan"), False),
        (float("inf"), False),
        (True, False),
        ("0.25", False),
        # Feature computation needs at least 1 ns and a finite nanosecond value.
        (1e-10, False),
        (5e-10, False),
        (1e300, False),
        (1e-9, True),
        (0.25, True),
    ],
)
def test_sampling_interval_rejects_zero_negative_nan_and_inf(registration, interval, valid):
    declared = registration | {"sampling_interval_seconds": interval}
    if valid:
        assert RunCreate.model_validate(declared).sampling_interval_seconds == interval
        assert RunCreate.model_validate_json(json.dumps(declared)).sampling_interval_seconds == (
            interval
        )
    else:
        with pytest.raises(ValidationError):
            RunCreate.model_validate(declared)
        with pytest.raises(ValidationError):
            RunCreate.model_validate_json(json.dumps(declared))
    undeclared = RunCreate.model_validate(registration | {"sampling_interval_seconds": None})
    assert undeclared.sampling_interval_seconds is None
    # Undeclared registrations keep the pre-field wire and storage form.
    assert json.loads(undeclared.model_dump_json()) == undeclared.model_dump(mode="json")
    assert "sampling_interval_seconds" not in undeclared.model_dump(mode="json")


@pytest.mark.parametrize("interval", [1e-9, 1e-10, 5e-10, 1e-8, 0.25, 1e299, 1e300])
def test_sdk_interval_bound_matches_feature_validation(registration, interval):
    # A registration the SDK accepts must never carry an interval feature computation refuses.
    try:
        validate_interval(interval)
    except ValueError:
        features_accept = False
    else:
        features_accept = True
    try:
        RunCreate.model_validate(registration | {"sampling_interval_seconds": interval})
    except ValidationError:
        sdk_accepts = False
    else:
        sdk_accepts = True
    assert sdk_accepts == features_accept


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True, False])
def test_sdk_rejects_unbounded_timeouts(timeout):
    with pytest.raises(ValueError):
        LiveClient("http://localhost:8090", timeout)


def test_sdk_validates_response_and_propagates_transport_failure(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError

    from agentwatch_sdk import client as sdk_client
    from agentwatch_sdk.live import RunCreate

    registration = RunCreate.model_validate(
        {
            "contract_version": "live-contracts-v1",
            "request_id": str(uuid4()),
            "task_id": "fixture",
            "configuration_digest": "a" * 64,
            "clock_ids": ["clock"],
            "resources": [],
        }
    )
    run_id = str(uuid4())
    sent = []

    def response(request, timeout):
        sent.append((request.full_url, json.loads(request.data), timeout))
        return BytesIO(json.dumps({"run_id": run_id, "created": True}).encode())

    monkeypatch.setattr(sdk_client, "urlopen", response)
    sdk = LiveClient("http://localhost:8090", 2)
    assert str(sdk.create_run(registration).run_id) == run_id
    assert sent == [("http://localhost:8090/v1/live/runs", registration.model_dump(mode="json"), 2)]

    def malformed(request, timeout):
        return BytesIO(b'{"created":true}')

    monkeypatch.setattr(sdk_client, "urlopen", malformed)
    with pytest.raises(ValidationError):
        sdk.create_run(registration)

    def failure(request, timeout):
        raise HTTPError(request.full_url, 409, "Conflict", {}, None)

    monkeypatch.setattr(sdk_client, "urlopen", failure)
    with pytest.raises(HTTPError) as caught:
        sdk.create_run(registration)
    assert caught.value.code == 409


def test_sdk_rejects_path_injection_before_network():
    sdk = LiveClient("http://localhost:8090")
    with pytest.raises(ValueError):
        sdk.get_run("../other")


GPU_METRICS = {
    "gpu.nvml.utilization.gpu.v1": ("percent", 100),
    "gpu.nvml.utilization.memory.v1": ("percent", 100),
    "gpu.nvml.memory.used_bytes.v1": ("bytes", None),
    "gpu.nvml.power.usage_watts.v1": ("watts", None),
    "gpu.nvml.clock.sm_mhz.v1": ("megahertz", None),
}


def gpu_sample(metric, **changes):
    unit, _ = GPU_METRICS[metric]
    return (
        sample(str(uuid4()), resource_class="inference", metric=metric, unit=unit, value=0)
        | changes
    )


CPU_COUNTERS = (
    "cpu.psi.some.total_usec.v1",
    "cpu.cgroup.usage_usec.v1",
    "cpu.cgroup.psi.some.total_usec.v1",
)


@pytest.mark.parametrize("metric", CPU_COUNTERS)
def test_cpu_counters_are_nonnegative_microseconds_for_cpu_resources(metric):
    counter = {"metric": metric, "unit": "microseconds", "value": 499_359_020}
    assert ResourceSample.model_validate(sample(str(uuid4()), **counter)).value == 499_359_020
    with pytest.raises(ValidationError, match="outside registered bounds"):
        ResourceSample.model_validate(sample(str(uuid4()), **counter | {"value": -1}))
    with pytest.raises(ValidationError, match="class/unit mismatch"):
        ResourceSample.model_validate(sample(str(uuid4()), **counter | {"unit": "percent"}))
    with pytest.raises(ValidationError, match="class/unit mismatch"):
        ResourceSample.model_validate(
            sample(str(uuid4()), **counter | {"resource_class": "inference"})
        )


@pytest.mark.parametrize("metric", GPU_METRICS)
def test_gpu_metrics_are_registered_for_inference_resources(metric):
    ResourceSample.model_validate(gpu_sample(metric))
    unsupported = gpu_sample(metric, value=None, availability="unsupported", reason="No NVML")
    assert ResourceSample.model_validate(unsupported).value is None
    with pytest.raises(ValidationError, match="class/unit mismatch"):
        ResourceSample.model_validate(gpu_sample(metric, resource_class="cpu_sandbox"))
    with pytest.raises(ValidationError, match="class/unit mismatch"):
        ResourceSample.model_validate(gpu_sample(metric, unit="milliwatts"))
    with pytest.raises(ValidationError, match="outside registered bounds"):
        ResourceSample.model_validate(gpu_sample(metric, value=-1))


SERVER_METRICS = {
    "inference.vllm.requests_waiting.v1": ("requests", None),
    "inference.vllm.kv_cache_usage.v1": ("fraction", 1),
    "inference.vllm.request_queue.seconds_total.v1": ("seconds", None),
    "inference.vllm.prompt_tokens_total.v1": ("tokens", None),
    "inference.vllm.preemptions_total.v1": ("preemptions", None),
    "gpu.dcgm.energy.total_mj.v1": ("millijoules", None),
    "gpu.dcgm.temperature.gpu_c.v1": ("celsius", None),
    "gpu.dcgm.prof.sm_active.v1": ("fraction", 1),
    "gpu.dcgm.utilization.gpu.v1": ("percent", 100),
}


@pytest.mark.parametrize(("metric", "definition"), SERVER_METRICS.items())
def test_vllm_and_dcgm_metrics_are_bounded_inference_readings(metric, definition):
    unit, maximum = definition

    def reading(**changes):
        values = {"resource_class": "inference", "metric": metric, "unit": unit, "value": 0}
        return sample(str(uuid4()), **values | changes)

    assert ResourceSample.model_validate(reading()).value == 0
    unavailable = reading(value=None, availability="unavailable", reason="not exported")
    assert ResourceSample.model_validate(unavailable).availability == "unavailable"
    with pytest.raises(ValidationError, match="outside registered bounds"):
        ResourceSample.model_validate(reading(value=-1))
    with pytest.raises(ValidationError, match="class/unit mismatch"):
        ResourceSample.model_validate(reading(resource_class="cpu_sandbox"))
    if maximum is not None:
        with pytest.raises(ValidationError, match="outside registered bounds"):
            ResourceSample.model_validate(reading(value=maximum + 0.5))


@pytest.mark.parametrize(
    "metric", [m for m, (_, maximum) in GPU_METRICS.items() if maximum is not None]
)
def test_gpu_percentages_are_bounded(metric):
    with pytest.raises(ValidationError, match="outside registered bounds"):
        ResourceSample.model_validate(gpu_sample(metric, value=100.5))


@pytest.mark.parametrize(
    ("label", "valid"),
    [
        ("qwen3:1.7b", True),
        ("hf.co/org/model-Q4_K_M:latest", True),
        ("modèle 日本語", True),
        ("a" * 128, True),
        ("a" * 129, False),
        ("", False),
        (" ", False),
        ("tab\there", False),
        ("new\nline", False),
        ("nul\x00", False),
        ("esc\x1b[0m", False),
        ("rlo\u202e", False),
        ("lone\ud800", False),
        (7, False),
        (True, False),
    ],
)
def test_model_label_bounds_and_characters(registration, label, valid):
    declared = registration | {"model": label}
    if valid:
        assert RunCreate.model_validate(declared).model == label
        assert RunCreate.model_validate_json(json.dumps(declared)).model == label
    else:
        with pytest.raises(ValidationError):
            RunCreate.model_validate(declared)


def test_unset_model_is_not_serialized(registration):
    undeclared = RunCreate.model_validate(registration | {"model": None})
    assert undeclared.model is None
    assert "model" not in undeclared.model_dump(mode="json")
    assert "model" not in json.loads(undeclared.model_dump_json())
    assert json.loads(RunCreate.model_validate(registration).model_dump_json()) == registration
