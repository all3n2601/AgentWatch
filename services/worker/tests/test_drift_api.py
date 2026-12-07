"""The counting-only drift endpoint over isolated PostgreSQL history.

Every run, step and model pair here is a synthetic test fixture, never recorded-run evidence.
Fixture steps carry a `cpu_seconds` reading (or none), which the tests bin.
"""

import logging
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from agentwatch_sdk.live import ErrorResponse
from agentwatch_worker import attribution_store
from agentwatch_worker.attribution_model import ModelService
from agentwatch_worker.attribution_store import AttributionStore
from agentwatch_worker.drift import DriftResponse
from fastapi.testclient import TestClient
from test_attribution_api import ALLOW_UNPROMOTED, install, pair_environment, store_of
from test_live_api import change, event, post
from test_tenancy_live import bearer

DRIFT = "/v1/live/drift"
CPU = {"name": "cpu_seconds", "kind": "numeric", "edges": [1.0]}
PRESSURE = {
    "name": "cpu_pressure_available",
    "kind": "category",
    "categories": ["False", "True"],
}
SECRET = "producer-secret-7f3a"


@pytest.fixture
def serving(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> AttributionStore:
    """A served (unpromoted, synthetic) pair, so the worker has a feature version to count."""
    environ = pair_environment(tmp_path, blocks_promotion=True, **{ALLOW_UNPROMOTED: "1"})
    return install(client, monkeypatch, ModelService.from_environ(environ))


def body(attribution: AttributionStore, features: list[dict] | None = None, **changes: object):
    return {
        "feature_version": attribution.feature_version,
        "window_hours": 24,
        "max_runs": 200,
        "features": [CPU, PRESSURE] if features is None else features,
    } | changes


def new_run(client: TestClient) -> str:
    registration = {
        "contract_version": "live-contracts-v1",
        "request_id": str(uuid4()),
        "task_id": "synthetic-tool-v1",
        "configuration_digest": "a" * 64,
        "clock_ids": ["fixture-clock"],
        "resources": [
            {
                "resource_id": "fixture-worker",
                "service_id": "fixture-service",
                "resource_class": "cpu_sandbox",
            }
        ],
    }
    response = client.post("/v1/live/runs", json=registration)
    assert response.status_code == 201
    return response.json()["run_id"]


def add_steps(client: TestClient, run_id: str, cpu_readings: list[float | None]) -> None:
    for index, reading in enumerate(cpu_readings):
        step_id = f"tool-{index}"
        measured = {} if reading is None else {"cpu_seconds": reading, "cpu_scope": "process"}
        records = [
            event(run_id, step_id=step_id),
            event(run_id, 1, "running", step_id=step_id),
            event(run_id, 2, "completed", step_id=step_id, **measured),
        ]
        assert post(client, run_id, *records).status_code == 200


def close(client: TestClient, run_id: str, state: str = "completed") -> None:
    assert change(client, run_id, "running", 0).status_code == 200
    assert change(client, run_id, state, 1).status_code == 200


def closed_run(client: TestClient, cpu_readings: list[float | None]) -> str:
    run_id = new_run(client)
    add_steps(client, run_id, cpu_readings)
    close(client, run_id)
    return run_id


def age_run(client: TestClient, run_id: str, **ago: float) -> None:
    """Set the run's last-update (closing) time `ago` before the database clock."""
    with store_of(client).connect() as conn:
        conn.execute(
            "UPDATE live_runs SET updated_at=clock_timestamp()-%s WHERE run_id=%s",
            (timedelta(**ago), run_id),
        )


def drift(client: TestClient, payload: dict) -> dict:
    response = client.post(DRIFT, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_platform_only(auth_client: TestClient, tenants, monkeypatch, tmp_path) -> None:
    attribution = install(
        auth_client,
        monkeypatch,
        ModelService.from_environ(
            pair_environment(tmp_path, blocks_promotion=True, **{ALLOW_UNPROMOTED: "1"})
        ),
    )
    payload = body(attribution)

    assert auth_client.post(DRIFT, json=payload).status_code == 401
    for token in (tenants.first.member_token, tenants.first.key_token):
        refused = auth_client.post(DRIFT, json=payload, headers=bearer(token))
        assert refused.status_code == 403
        ErrorResponse.model_validate(refused.json())
    for token in (tenants.admin_token, tenants.service_token):
        allowed = auth_client.post(DRIFT, json=payload, headers=bearer(token))
        assert allowed.status_code == 200
        DriftResponse.model_validate(allowed.json())


def test_counts_rows_of_closed_runs_in_window_only(
    client: TestClient, serving: AttributionStore
) -> None:
    first = closed_run(client, [0.5, 2.0])
    second = closed_run(client, [0.25, None])
    failed = new_run(client)
    add_steps(client, failed, [3.0])
    assert change(client, failed, "failed", 0, reason="Fixture failure").status_code == 200
    outside = closed_run(client, [9.0, 9.0, 9.0])
    age_run(client, outside, hours=25)
    still_open = new_run(client)
    add_steps(client, still_open, [9.0])
    assert change(client, still_open, "running", 0).status_code == 200
    queued = new_run(client)
    add_steps(client, queued, [9.0])
    for run_id in (first, second, failed):
        age_run(client, run_id, hours=1)

    result = drift(client, body(serving))

    assert result["runs"] == 3
    assert result["steps"] == 5
    assert result["truncated"] is False
    assert result["skipped_runs"] == 0
    assert result["window_hours"] == 24
    # cpu_seconds edges [1.0]: 0.5, 0.25 in the lower bin; 2.0, 3.0 in the upper; None missing.
    assert result["features"]["cpu_seconds"] == {"counts": [2, 2], "missing": 1}
    # No fixture step measured PSI, so every row reads False; none is missing or unseen.
    assert result["features"]["cpu_pressure_available"] == {"counts": [5, 0, 0], "missing": 0}
    assert result["feature_version"] == serving.feature_version
    assert result["serving_key"] == serving.serving_key
    assert result["identity"] == serving.model_status()["identity"]
    DriftResponse.model_validate(result)

    # The window is a request parameter: a 48-hour window now includes the older run.
    assert drift(client, body(serving, window_hours=48))["runs"] == 4


def test_window_is_measured_on_the_database_clock(
    client: TestClient, serving: AttributionStore
) -> None:
    run_id = closed_run(client, [0.5])

    age_run(client, run_id, minutes=59)
    assert drift(client, body(serving, window_hours=1))["runs"] == 1
    age_run(client, run_id, minutes=61)
    assert drift(client, body(serving, window_hours=1))["runs"] == 0


def test_truncated_when_max_runs_cut_the_window(
    client: TestClient, serving: AttributionStore
) -> None:
    # Closed oldest to newest; the newest two (cpu 2.0 and 3.0) must be the ones read.
    for hours, reading in ((3, 0.5), (2, 2.0), (1, 3.0)):
        age_run(client, closed_run(client, [reading]), hours=hours)

    cut = drift(client, body(serving, [CPU], max_runs=2))

    assert cut["runs"] == 2
    assert cut["truncated"] is True
    assert cut["features"]["cpu_seconds"] == {"counts": [0, 2], "missing": 0}
    exact = drift(client, body(serving, [CPU], max_runs=3))
    assert (exact["runs"], exact["truncated"]) == (3, False)
    assert exact["features"]["cpu_seconds"] == {"counts": [1, 2], "missing": 0}


def test_zero_runs_returns_zero_counts_not_error(
    client: TestClient, serving: AttributionStore
) -> None:
    open_run = new_run(client)
    add_steps(client, open_run, [0.5])

    result = drift(client, body(serving))

    assert (result["runs"], result["steps"], result["truncated"]) == (0, 0, False)
    assert result["features"]["cpu_seconds"] == {"counts": [0, 0], "missing": 0}
    assert result["features"]["cpu_pressure_available"] == {"counts": [0, 0, 0], "missing": 0}


def test_feature_version_mismatch_is_409_and_does_no_feature_work(
    client: TestClient, serving: AttributionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed_run(client, [0.5])
    reads: list[UUID] = []
    listings: list[object] = []
    monkeypatch.setattr(
        attribution_store, "live_feature_rows", lambda *args, **kwargs: reads.append(args[1])
    )
    monkeypatch.setattr(
        serving.live, "closed_runs_since", lambda *args, **kwargs: listings.append(args)
    )

    response = client.post(DRIFT, json=body(serving, feature_version="step-features-v1"))

    assert response.status_code == 409
    error = ErrorResponse.model_validate(response.json())
    assert isinstance(error.detail, str)
    assert serving.feature_version in error.detail
    assert reads == [] and listings == []


def test_no_serving_model_is_409(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    unserved = install(client, monkeypatch, ModelService.from_environ({}))
    closed_run(client, [0.5])

    response = client.post(DRIFT, json=body(unserved))

    assert response.status_code == 409
    error = ErrorResponse.model_validate(response.json())
    assert isinstance(error.detail, str)
    assert "no serving model" in error.detail.lower()
    assert client.get("/v1/live/attribution/model").json()["state"] == "not_configured"


def test_read_does_not_lock_runs(
    client: TestClient, serving: AttributionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = closed_run(client, [0.5])
    real = attribution_store.live_feature_rows
    calls: list[tuple[UUID, dict]] = []

    def spy(store, read_run_id, *args, **kwargs):
        calls.append((read_run_id, kwargs))
        return real(store, read_run_id, *args, **kwargs)

    monkeypatch.setattr(attribution_store, "live_feature_rows", spy)

    assert drift(client, body(serving))["runs"] == 1

    [(read_run_id, options)] = calls
    assert read_run_id == UUID(run_id)
    assert options["lock"] is False
    assert options["isolate_invalid_steps"] is True
    assert options["feature_version"] == serving.feature_version


def test_unknown_feature_name_is_422_not_an_all_missing_column(
    client: TestClient, serving: AttributionStore
) -> None:
    closed_run(client, [0.5])

    response = client.post(DRIFT, json=body(serving, [CPU, {"name": "no_such", "kind": "numeric"}]))

    assert response.status_code == 422
    error = ErrorResponse.model_validate(response.json())
    assert "no_such" in str(error.detail)


def test_invalid_bodies_are_422(client: TestClient, serving: AttributionStore) -> None:
    for payload in (
        body(serving, [{"name": "cpu_seconds", "kind": "numeric", "edges": [2.0, 1.0]}]),
        body(serving, []),
        body(serving, window_hours=0),
        body(serving, max_runs=501),
    ):
        assert client.post(DRIFT, json=payload).status_code == 422


def test_a_run_whose_evidence_cannot_be_read_is_skipped_and_counted(
    client: TestClient,
    serving: AttributionStore,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    good = closed_run(client, [0.5])
    bad = closed_run(client, [3.0])
    real = attribution_store.live_feature_rows

    def broken_for_one_run(store, run_id, *args, **kwargs):
        if str(run_id) == bad:
            raise ValueError(f"Row 0 feature cpu_seconds is not finite: {SECRET}")
        return real(store, run_id, *args, **kwargs)

    monkeypatch.setattr(attribution_store, "live_feature_rows", broken_for_one_run)
    with caplog.at_level(logging.INFO):
        result = drift(client, body(serving, [CPU]))

    assert (result["runs"], result["skipped_runs"], result["steps"]) == (1, 1, 1)
    assert result["features"]["cpu_seconds"] == {"counts": [1, 0], "missing": 0}
    assert good != bad
    assert "ValueError" in caplog.text
    assert SECRET not in caplog.text
    # Counts only: no feature value reaches the log.
    assert "0.5" not in caplog.text
