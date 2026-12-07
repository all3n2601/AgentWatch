"""Append-only step attributions over isolated PostgreSQL history.

Every run, step, sample and model pair here is a synthetic test fixture, never recorded-run
evidence. Fixture ticks are nanoseconds: a step's window is [10, 20).
"""

import json
import logging
import math
import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from agentwatch_attribution.inputs import MODEL_INPUTS_V2, MODEL_INPUTS_V5
from agentwatch_attribution.rules import Rules, load_rules
from agentwatch_features import (
    FEATURE_NAMES,
    FEATURE_NAMES_V2,
    FEATURE_VERSION_V2,
    FEATURE_VERSION_V3,
    FEATURE_VERSION_V5,
    FeatureRow,
    live_v3,
)
from agentwatch_features import live as features_live
from agentwatch_features.live_v5 import EMPTY_HISTORY_SHA256
from agentwatch_worker import attribution_store, live_api
from agentwatch_worker.attribution_model import ModelService
from agentwatch_worker.attribution_store import AttributionStore, StoredRow
from agentwatch_worker.auth import Scope
from agentwatch_worker.live_features import live_feature_rows
from agentwatch_worker.live_store import MissingRunError
from agentwatch_worker.store import RunStore
from fastapi.testclient import TestClient
from pair_fixtures import CALIBRATION_VERSION, TRAINING_VERSION, write_synthetic_pair
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from test_live_api import change, event, post, sample

INTERVAL_SECONDS = 5e-9  # a 10 ns window holds two whole intervals
MIGRATION = "0005_step_attributions.sql"
AUDIT_MIGRATION = "0006_attribution_evidence_audit.sql"
LATER_MIGRATIONS = (
    "0007_enterprise_identity.sql",
    "0008_password_reset.sql",
    "0009_live_record_minutes.sql",
    "0010_enterprise_profile.sql",
)
# An ingest or poll that waited behind an attribution transaction would take the 3 s lock_timeout.
PROMPT_SECONDS = 2.0
SECRET = "producer-secret-7f3a"
EARLIER_MIGRATIONS = (
    "0001_run_history.sql",
    "0002_live_lifecycle.sql",
    "0003_remove_duplicate_live_step_index.sql",
    "0004_concurrency_policy.sql",
)
ATTRIBUTION_KEYS = {
    "sequence",
    "serving_key",
    "committed_at",
    "step_terminal_received_at",
    "evidence_changed",
    "record",
}
IDENTITY_KEYS = {
    "training_version",
    "calibration_version",
    "classifier_sha256",
    "regressor_sha256",
    "preprocessing_sha256",
    "calibration_sha256",
    "temperature",
    "abstention_threshold",
    "class_order",
    "blocks_promotion",
}


@pytest.fixture(autouse=True)
def no_background_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests drive AttributionStore passes directly, so ingest schedules none.

    test_attribution_api.py covers the passes the live API schedules.
    """

    def skip(store: AttributionStore, run_id: UUID, **options: bool) -> None:
        return None

    monkeypatch.setattr(live_api, "attribute_after_ingest", skip)


@pytest.fixture
def rules() -> Rules:
    return load_rules()


@pytest.fixture
def unavailable() -> ModelService:
    service = ModelService.from_environ({})
    assert service.status.state == "not_configured"
    return service


def served_pair(root: Path, **pair: object) -> ModelService:
    """A ready, unpromoted synthetic pair written under root."""
    candidates, calibration = write_synthetic_pair(root, blocks_promotion=True, **pair)
    service = ModelService.from_environ(
        {
            "AGENTWATCH_MODEL_CANDIDATES_DIR": str(candidates),
            "AGENTWATCH_MODEL_CALIBRATION_DIR": str(calibration),
            "AGENTWATCH_ALLOW_UNPROMOTED_MODEL": "1",
        }
    )
    assert service.status.state == "ready_not_promoted"
    return service


@pytest.fixture
def ready(tmp_path: Path) -> ModelService:
    """A 20-input pair, trained on steps-v1.5 (step-features-v3) rows."""
    return served_pair(tmp_path)


@pytest.fixture
def ready_v5(tmp_path: Path) -> ModelService:
    """A 57-input pair, trained on the opt-in steps-v1.7 (step-features-v5) rows."""
    return served_pair(tmp_path / "v5", inputs=MODEL_INPUTS_V5)


@pytest.fixture
def ready_v2(tmp_path: Path) -> ModelService:
    """An 18-input pair, trained on steps-v1.4 (step-features-v2) rows."""
    return served_pair(tmp_path / "v2", inputs=MODEL_INPUTS_V2)


def store_of(client: TestClient) -> RunStore:
    store = client.app.state.store
    assert isinstance(store, RunStore)
    return store


def attribution_for(client: TestClient, rules: Rules, model: ModelService) -> AttributionStore:
    return AttributionStore(store_of(client), rules, model)


def new_run(client: TestClient, registration: dict, **changes: object) -> str:
    response = client.post(
        "/v1/live/runs", json=registration | {"request_id": str(uuid4())} | changes
    )
    assert response.status_code == 201
    return response.json()["run_id"]


def finish_step(
    client: TestClient, run_id: str, step_id: str = "tool-1", state: str = "completed"
) -> list[dict]:
    """Post a step's whole applied lifecycle ending in `state`; return its events."""
    if state == "cancelled":
        steps = [event(run_id, step_id=step_id), event(run_id, 1, "cancelled", step_id=step_id)]
    else:
        steps = [
            event(run_id, step_id=step_id),
            event(run_id, 1, "running", step_id=step_id),
            event(run_id, 2, state, step_id=step_id, started_tick_ns=10),
        ]
    assert post(client, run_id, *steps).status_code == 200
    return steps


def stored(client: TestClient, run_id: str) -> list[dict]:
    with store_of(client).connect() as conn:
        return conn.execute(
            "SELECT * FROM live_step_attributions WHERE run_id=%s ORDER BY sequence", (run_id,)
        ).fetchall()


def received_at(client: TestClient, record_id: str) -> object:
    with store_of(client).connect() as conn:
        row = conn.execute(
            "SELECT received_at FROM live_records WHERE record_id=%s", (record_id,)
        ).fetchone()
    assert row is not None
    return row["received_at"]


def model_of(record: dict) -> dict:
    model = record["model"]
    assert isinstance(model, dict)
    return model


def test_terminal_step_gets_one_row_with_rules_and_unavailable_model(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    steps = finish_step(client, live)
    assert post(client, live, sample(live, tick_ns=12, value=7)).status_code == 200
    attribution = attribution_for(client, rules, unavailable)

    assert attribution.attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    assert row["step_id"] == "tool-1"
    # No pair is served: the rules read no v3 input, so rows stay step-features-v2.
    assert row["feature_version"] == FEATURE_VERSION_V2
    assert row["serving_key"] == attribution.serving_key
    assert row["evidence_changed"] is False
    assert row["step_terminal_received_at"] == received_at(client, steps[-1]["event_id"])
    assert row["committed_at"] >= row["step_terminal_received_at"]
    record = row["record"]
    json.dumps(record, allow_nan=False)
    assert record["run_id"] == live
    assert record["step_state"] == "completed"
    assert record["telemetry_status"] == "present"
    # Queue 10 ns of a 20 ns step: a queue fraction of 0.5 meets the rules-v1 threshold.
    assert record["feature_row"]["features"]["queue_fraction"] == 0.5
    assert record["rules"] == {"version": rules.version, "verdict": "cpu_sandbox"}
    model = model_of(record)
    assert model["state"] == "not_configured"
    assert model["outcome"] == "unavailable"
    assert model["reason"] == "not_configured"
    assert model["predicted_class"] is None


def test_attribute_run_is_idempotent(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    finish_step(client, live)
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    [first] = stored(client, live)

    assert attribution.attribute_run(UUID(live)) == 0
    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 0

    assert stored(client, live) == [first]


def test_incomplete_steps_get_no_row(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    running = [event(live), event(live, 1, "running")]
    gapped = [event(live, step_id="tool-2"), event(live, 2, "completed", step_id="tool-2")]
    assert post(client, live, *running, *gapped).status_code == 200
    attribution = attribution_for(client, rules, unavailable)

    assert not attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 0
    assert stored(client, live) == []

    assert post(client, live, event(live, 2, "completed")).status_code == 200
    assert attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 1
    assert not attribution.has_attribution_work(UUID(live))
    assert [row["step_id"] for row in stored(client, live)] == ["tool-1"]


def test_two_threads_attributing_one_step_leave_one_row(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live)
    passes = [attribution_for(client, rules, unavailable) for _ in range(2)]
    started, read_nothing = threading.Barrier(2), threading.Barrier(2, timeout=5)
    real_read = AttributionStore.stored_rows

    def read_then_wait(
        self: AttributionStore, conn: psycopg.Connection, run_id: UUID
    ) -> dict[str, StoredRow]:
        # Both passes see no stored row before either inserts, so the unique key must decide.
        rows = real_read(self, conn, run_id)
        read_nothing.wait()
        return rows

    monkeypatch.setattr(AttributionStore, "stored_rows", read_then_wait)

    def attribute(attribution: AttributionStore) -> int:
        started.wait()
        return attribution.attribute_run(UUID(live))

    with ThreadPoolExecutor(max_workers=2) as pool:
        inserted = list(pool.map(attribute, passes))

    assert sorted(inserted) == [0, 1]
    assert len(stored(client, live)) == 1


def test_late_sample_sets_evidence_changed_and_keeps_the_stored_row(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    finish_step(client, live)
    first_sample = sample(live, tick_ns=12, value=7)
    assert post(client, live, first_sample).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    [before] = stored(client, live)

    assert post(client, live, sample(live, tick_ns=15, value=40)).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200
    assert attribution.attribute_run(UUID(live)) == 0

    [after] = stored(client, live)
    assert after["evidence_changed"] is True
    assert after["record"] == before["record"]
    assert after["sequence"] == before["sequence"]
    assert after["committed_at"] == before["committed_at"]
    feature_row = after["record"]["feature_row"]
    assert feature_row["source_sample_ids"] == [first_sample["sample_id"]]
    assert feature_row["features"]["cpu_pressure_max_avg10"] == 7.0
    [served] = attribution.page(UUID(live), 0, 10, Scope("all"))["attributions"]
    assert served["evidence_changed"] is True


PSI_TOTAL = {"metric": "cpu.psi.some.total_usec.v1", "unit": "microseconds"}


def test_a_step_waits_for_its_closing_counter_reading(
    client: TestClient, registration: dict, rules: Rules, unavailable: ModelService
) -> None:
    """Scored before the reading after its finish arrives, the step would have null counter
    inputs that its training rows had; it stays pending until that reading arrives."""
    live = new_run(client, registration, sampling_interval_seconds=INTERVAL_SECONDS)
    finish_step(client, live)  # runs 10-20 ns
    assert post(client, live, sample(live, tick_ns=5, value=100, **PSI_TOTAL)).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 0
    assert stored(client, live) == []
    assert attribution.has_attribution_work(UUID(live))

    closing = sample(live, tick_ns=25, value=100.004, **PSI_TOTAL)
    assert post(client, live, closing).status_code == 200
    assert attribution.attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    record = row["record"]
    assert record["feature_row"]["features"]["cpu_psi_stall_fraction"] == pytest.approx(0.2)
    assert closing["sample_id"] in record["feature_row"]["counter_sample_ids"]
    assert "cpu_psi_stall_fraction" not in record["missing_inputs"]
    assert row["evidence_changed"] is False


def test_a_run_that_closes_without_the_closing_reading_stores_null_counters(
    client: TestClient, registration: dict, rules: Rules, unavailable: ModelService
) -> None:
    live = new_run(client, registration, sampling_interval_seconds=INTERVAL_SECONDS)
    finish_step(client, live)
    assert post(client, live, sample(live, tick_ns=5, value=100, **PSI_TOTAL)).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 0  # open run: still waiting

    assert change(client, live, "completed", 1).status_code == 200
    assert attribution.attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    feature_row = row["record"]["feature_row"]
    assert feature_row["features"]["cpu_psi_stall_fraction"] is None
    assert feature_row["counter_sample_ids"] == []
    assert "cpu_psi_stall_fraction" in row["record"]["missing_inputs"]
    assert row["evidence_audited"] is True


def test_a_stopped_counter_is_waited_for_three_intervals_then_scored_with_null_counters(
    client: TestClient, registration: dict, rules: Rules, unavailable: ModelService
) -> None:
    """A sampler that stops one counter must not hold the step pending until the run closes:
    once another reading on the step's clock is three declared intervals (15 ns) past its
    finish (20 ns), the open run's step is stored with that counter's inputs null."""
    live = new_run(client, registration, sampling_interval_seconds=INTERVAL_SECONDS)
    finish_step(client, live)  # runs 10-20 ns
    assert post(client, live, sample(live, tick_ns=5, value=100, **PSI_TOTAL)).status_code == 200
    attribution = attribution_for(client, rules, unavailable)

    assert post(client, live, sample(live, tick_ns=30, value=7)).status_code == 200  # PSI avg10
    assert attribution.attribute_run(UUID(live)) == 0  # 10 ns past the finish: still waiting
    assert post(client, live, sample(live, tick_ns=35, value=7)).status_code == 200
    assert attribution.attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    feature_row = row["record"]["feature_row"]
    assert feature_row["features"]["cpu_psi_stall_fraction"] is None
    assert feature_row["counter_sample_ids"] == []
    assert "cpu_psi_stall_fraction" in row["record"]["missing_inputs"]
    assert row["evidence_audited"] is False  # the run is still open


def test_a_run_without_a_declared_interval_waits_for_counters_until_it_closes(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    """No declared sampling interval bounds the wait, so the step waits for its closing reading
    however far the run's other readings go, and is stored without it once the run closes."""
    finish_step(client, live)  # runs 10-20 ns
    assert post(client, live, sample(live, tick_ns=5, value=100, **PSI_TOTAL)).status_code == 200
    assert post(client, live, sample(live, tick_ns=10_000, value=7)).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 0

    assert change(client, live, "completed", 1).status_code == 200
    assert attribution.attribute_run(UUID(live)) == 1
    [row] = stored(client, live)
    assert row["record"]["feature_row"]["features"]["cpu_psi_stall_fraction"] is None
    assert row["evidence_audited"] is True


def test_a_clock_without_counter_readings_is_scored_at_once(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    finish_step(client, live)
    assert post(client, live, sample(live, tick_ns=12, value=7)).status_code == 200  # PSI avg10
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    [row] = stored(client, live)
    assert row["record"]["feature_row"]["features"]["cpu_psi_stall_fraction"] is None


def test_new_serving_configuration_appends_a_new_row_and_keeps_the_old(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService, ready: ModelService
) -> None:
    finish_step(client, live)
    old = attribution_for(client, rules, unavailable)
    assert old.attribute_run(UUID(live)) == 1
    [old_row] = stored(client, live)

    new = attribution_for(client, rules, ready)
    assert new.serving_key != old.serving_key
    assert new.has_attribution_work(UUID(live))
    assert new.attribute_run(UUID(live)) == 1
    other_rules = attribution_for(client, replace(rules, version="rules-v1+synthetic"), ready)
    assert other_rules.serving_key not in {old.serving_key, new.serving_key}
    assert other_rules.attribute_run(UUID(live)) == 1

    rows = stored(client, live)
    assert [row["serving_key"] for row in rows] == [
        old.serving_key,
        new.serving_key,
        other_rules.serving_key,
    ]
    assert rows[0] == old_row
    model = model_of(rows[1]["record"])
    assert model["state"] == "ready_not_promoted"
    assert model["training_version"] == TRAINING_VERSION
    assert model["calibration_version"] == CALIBRATION_VERSION
    assert rows[2]["record"]["rules"]["version"] == "rules-v1+synthetic"
    assert not old.has_attribution_work(UUID(live))
    served = new.page(UUID(live), 0, 10, Scope("all"))
    assert served["model"]["state"] == "ready_not_promoted"
    assert served["model"]["reason"] is None
    assert served["model"]["not_promoted"] is True
    assert set(served["model"]["identity"]) == IDENTITY_KEYS
    assert served["model"]["identity"]["training_version"] == TRAINING_VERSION
    assert isinstance(served["model"]["identity"]["class_order"], list)
    # Every stored serving configuration stays readable: the page is not filtered to one key,
    # and names the current key so superseded rows are never mistaken for current ones.
    for store, current_row in ((old, rows[0]), (new, rows[1]), (other_rules, rows[2])):
        page = store.page(UUID(live), 0, 10, Scope("all"))
        assert page["model"]["serving_key"] == store.serving_key
        assert len(page["attributions"]) == 3
        current = [a for a in page["attributions"] if a["serving_key"] == store.serving_key]
        assert [a["sequence"] for a in current] == [current_row["sequence"]]


def test_the_feature_version_is_the_served_pairs_or_step_features_v2_without_a_pair(
    client: TestClient,
    rules: Rules,
    unavailable: ModelService,
    ready: ModelService,
    ready_v5: ModelService,
    ready_v2: ModelService,
) -> None:
    by_model = {
        "none": attribution_for(client, rules, unavailable),
        "57 inputs": attribution_for(client, rules, ready_v5),
        "20 inputs": attribution_for(client, rules, ready),
        "18 inputs": attribution_for(client, rules, ready_v2),
    }
    assert {name: store.feature_version for name, store in by_model.items()} == {
        "none": FEATURE_VERSION_V2,
        "57 inputs": FEATURE_VERSION_V5,
        "20 inputs": FEATURE_VERSION_V3,
        "18 inputs": FEATURE_VERSION_V2,
    }
    for store in by_model.values():
        assert store.model_status()["feature_version"] == store.feature_version


def test_a_20_input_pair_appends_step_features_v3_rows_beside_the_rules_only_rows(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService, ready: ModelService
) -> None:
    finish_step(client, live)
    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 1
    served = attribution_for(client, rules, ready)
    assert served.attribute_run(UUID(live)) == 1

    rules_only, scored = stored(client, live)
    assert (rules_only["feature_version"], scored["feature_version"]) == (
        FEATURE_VERSION_V2,
        FEATURE_VERSION_V3,
    )
    assert scored["serving_key"] == served.serving_key != rules_only["serving_key"]
    assert scored["record"]["feature_version"] == FEATURE_VERSION_V3
    assert model_of(scored["record"])["outcome"] in {"predicted", "abstained"}
    # A second pass under the same pair writes nothing new.
    assert served.attribute_run(UUID(live)) == 0


def test_rules_only_serving_over_an_already_attributed_run_appends_nothing(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    for step_id in ("tool-1", "tool-2"):
        finish_step(client, live, step_id)
    # The rows a rules-only worker stored before step-features-v3 existed.
    pre_v3 = attribution_for(client, rules, unavailable)
    pre_v3.feature_version = FEATURE_VERSION_V2
    assert pre_v3.attribute_run(UUID(live)) == 2
    before = stored(client, live)
    assert {row["feature_version"] for row in before} == {FEATURE_VERSION_V2}

    # The rules-only serving key names no feature version, so a restarted rules-only worker
    # must find these rows current rather than recompute and append a second row per step.
    restarted = attribution_for(client, rules, unavailable)
    assert restarted.serving_key == before[0]["serving_key"]
    assert not restarted.has_attribution_work(UUID(live))
    assert restarted.attribute_run(UUID(live)) == 0
    assert stored(client, live) == before


def test_invalid_model_server_evidence_still_gets_a_rules_verdict_without_a_pair(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live)

    def refuse_server_evidence(*args: object) -> object:
        raise ValueError("synthetic invalid model server evidence")

    # Only the v3 extension fails: every v2 input of the step is valid.
    monkeypatch.setattr(live_v3, "extend_row", refuse_server_evidence)
    v3 = live_feature_rows(
        store_of(client),
        UUID(live),
        INTERVAL_SECONDS,
        isolate_invalid_steps=True,
        feature_version=FEATURE_VERSION_V3,
    )
    assert v3.invalid_step_ids == ["tool-1"]

    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    assert (row["step_id"], row["feature_version"]) == ("tool-1", FEATURE_VERSION_V2)
    assert row["record"]["rules"] == {"version": rules.version, "verdict": "cpu_sandbox"}
    assert model_of(row["record"])["outcome"] == "unavailable"


# The run's own context readings a step-features-v5 row waits for: a reading at or after
# finish + 0.25 s (ADR 0025). Fixture steps run 10-20 ns.
CONTEXT_CLOSE_NS = 20 + 250_000_000
TEST_RUN_TIMING = {"subprocess_wall_seconds": 6e-9, "reported_test_seconds": 2e-9}


def finish_timed_test_run(client: TestClient, run_id: str) -> None:
    """A 10-20 ns tool step whose terminal event carries its test run's timing."""
    steps = [
        event(run_id),
        event(run_id, 1, "running"),
        event(run_id, 2, "completed", started_tick_ns=10, test_run_timing=TEST_RUN_TIMING),
    ]
    assert post(client, run_id, *steps).status_code == 200


def test_a_57_input_pair_appends_step_features_v5_rows_with_the_carried_timing(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService, ready_v5: ModelService
) -> None:
    finish_timed_test_run(client, live)
    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 1
    served = attribution_for(client, rules, ready_v5)
    assert served.attribute_run(UUID(live)) == 1

    rules_only, scored = stored(client, live)
    assert (rules_only["feature_version"], scored["feature_version"]) == (
        FEATURE_VERSION_V2,
        FEATURE_VERSION_V5,
    )
    assert "test_subprocess_wall_seconds" not in rules_only["record"]["feature_row"]["features"]
    record = scored["record"]
    features = record["feature_row"]["features"]
    assert features["test_subprocess_wall_seconds"] == pytest.approx(6e-9)
    assert features["test_startup_seconds"] == pytest.approx(4e-9)
    assert features["test_outside_subprocess_seconds"] == pytest.approx(4e-9)  # 10 ns - 6 ns
    assert record["feature_row"]["context_sample_ids"] == []
    assert record["feature_row"]["history_step_count"] == 0
    assert record["feature_row"]["history_sha256"] == EMPTY_HISTORY_SHA256
    # A tool step has no model-call timing: missing, never a measured zero.
    assert "model_output_tokens" in record["missing_inputs"]
    assert "test_subprocess_wall_seconds" not in record["missing_inputs"]
    assert model_of(record)["outcome"] in {"predicted", "abstained"}
    assert served.attribute_run(UUID(live)) == 0


def test_a_step_waits_for_its_context_reading_under_a_57_input_pair(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService, ready_v5: ModelService
) -> None:
    """The clock has host PSI readings, none yet at or after finish + 0.25 s: one may still
    fall in the step's window, so a 57-input pair leaves it pending while the run is open."""
    finish_step(client, live)
    inside = sample(live, tick_ns=15, value=30)
    assert post(client, live, inside).status_code == 200
    served = attribution_for(client, rules, ready_v5)
    assert served.attribute_run(UUID(live)) == 0
    assert served.has_attribution_work(UUID(live))
    # Rules-only serving computes step-features-v2 rows, which never wait for this reading.
    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 1

    # Just past the window, so it closes the wait without entering the step's values.
    closing = sample(live, tick_ns=CONTEXT_CLOSE_NS + 1, value=10)
    assert post(client, live, closing).status_code == 200
    assert served.attribute_run(UUID(live)) == 1
    [row] = [row for row in stored(client, live) if row["serving_key"] == served.serving_key]
    feature_row = row["record"]["feature_row"]
    assert feature_row["features"]["host_psi_avg10_max"] == 30.0
    assert feature_row["context_sample_ids"] == [inside["sample_id"]]


def test_a_late_context_reading_sets_evidence_changed_under_a_57_input_pair(
    client: TestClient, live: str, rules: Rules, ready_v5: ModelService
) -> None:
    finish_step(client, live)
    closing = sample(live, tick_ns=CONTEXT_CLOSE_NS + 1, value=10)
    assert post(client, live, closing).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    served = attribution_for(client, rules, ready_v5)
    assert served.attribute_run(UUID(live)) == 1
    [before] = stored(client, live)

    # A reading inside the step's window arrives after the row was scored.
    assert post(client, live, sample(live, tick_ns=15, value=40)).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200
    assert served.attribute_run(UUID(live)) == 0

    [after] = stored(client, live)
    assert after["evidence_changed"] is True
    assert after["record"] == before["record"]


def test_an_earlier_submission_ingested_late_sets_evidence_changed_under_a_57_input_pair(
    client: TestClient, live: str, rules: Rules, ready_v5: ModelService
) -> None:
    """A row scored before an earlier-submitted step arrived cannot have waited for it. The
    agent runner never sends one late (it submits on one thread and delivers in order), but
    for any other producer the close audit compares the row's history digest and flags it."""
    later = [
        event(live, step_id="tool-2", submitted_tick_ns=100),
        event(live, 1, "running", step_id="tool-2", submitted_tick_ns=100, started_tick_ns=110),
        event(
            live,
            2,
            "completed",
            step_id="tool-2",
            submitted_tick_ns=100,
            started_tick_ns=110,
            finished_tick_ns=120,
        ),
    ]
    assert post(client, live, *later).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    served = attribution_for(client, rules, ready_v5)
    assert served.attribute_run(UUID(live)) == 1
    [before] = stored(client, live)
    assert before["record"]["feature_row"]["history_step_count"] == 0

    finish_step(client, live, "tool-1")  # submitted at 0, before tool-2
    assert change(client, live, "completed", 1).status_code == 200
    assert served.attribute_run(UUID(live)) == 1  # tool-1's own row

    after = {row["step_id"]: row for row in stored(client, live)}
    assert after["tool-2"]["evidence_changed"] is True
    assert after["tool-2"]["record"] == before["record"]
    assert after["tool-1"]["evidence_changed"] is False


def store_step_features_v1_row(
    client: TestClient, run_id: str, attribution: AttributionStore, *, audited: bool
) -> dict:
    """Store the row the worker wrote for a step before step-features-v2: the same step's record
    with the 14-input `step-features-v1` feature row, under the current serving key."""
    store = store_of(client)
    [row] = live_feature_rows(store, UUID(run_id), None).rows
    record = attribution_store.build_attribution(
        row, "completed", attribution.rules, attribution.model.status, attribution.model.served
    )
    v1_row = {
        key: value for key, value in record["feature_row"].items() if key != "counter_sample_ids"
    }
    v1_row["feature_version"] = "step-features-v1"
    v1_row["features"] = {
        name: value
        for name, value in v1_row["features"].items()
        if name not in FEATURE_NAMES_V2[len(FEATURE_NAMES) :]
    }
    record |= {"feature_version": "step-features-v1", "feature_row": v1_row}
    with store.connect() as conn:
        received = attribution.terminal_steps(conn, UUID(run_id))[row.step_id].received_at
        conn.execute(
            "INSERT INTO live_step_attributions(run_id,step_id,feature_version,serving_key,"
            "record,step_terminal_received_at,evidence_audited) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                run_id,
                row.step_id,
                "step-features-v1",
                attribution.serving_key,
                Jsonb(record),
                received,
                audited,
            ),
        )
    [stored_row] = stored(client, run_id)
    return stored_row


@pytest.mark.parametrize("audited", [True, False])
def test_a_saved_run_with_only_step_features_v1_rows_gains_one_v2_row_per_step(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService, audited: bool
) -> None:
    """A run attributed before step-features-v2 holds only v1 rows. Reading it again appends one
    v2 row per step for the current serving key, as a new serving configuration does; the v1
    rows are never rewritten, re-audited or removed, keep their sequence (so a poller's cursor
    stays valid), and later reads add nothing."""
    finish_step(client, live)
    assert post(client, live, sample(live, tick_ns=12, value=7)).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200  # a saved, closed run
    attribution = attribution_for(client, rules, unavailable)
    v1 = store_step_features_v1_row(client, live, attribution, audited=audited)

    assert attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 1

    rows = stored(client, live)
    assert rows[0] == v1  # record, sequence, committed_at and both evidence flags unchanged
    assert [row["feature_version"] for row in rows] == ["step-features-v1", FEATURE_VERSION_V2]
    assert rows[1]["sequence"] > v1["sequence"]
    assert rows[1]["serving_key"] == v1["serving_key"] == attribution.serving_key
    assert rows[1]["evidence_audited"] is True  # computed from the closed run's whole evidence
    # Later reads find no work and add no row: one v1 and one v2 row per step, no duplicates.
    assert not attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 0
    assert attribution_for(client, rules, unavailable).attribute_run(UUID(live)) == 0
    assert stored(client, live) == rows
    page = attribution.page(UUID(live), 0, 10, Scope("all"))["attributions"]
    assert [a["sequence"] for a in page] == [row["sequence"] for row in rows]
    assert [a["record"]["feature_version"] for a in page] == [
        "step-features-v1",
        FEATURE_VERSION_V2,
    ]
    assert (
        attribution.page(UUID(live), v1["sequence"], 10, Scope("all"))["attributions"][0][
            "sequence"
        ]
        == (rows[1]["sequence"])
    )


def test_page_cursor_and_limit(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    for step_id in ("tool-1", "tool-2", "tool-3"):
        finish_step(client, live, step_id)
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 3
    sequences = [row["sequence"] for row in stored(client, live)]

    first = attribution.page(UUID(live), 0, 2, Scope("all"))
    assert first["run_id"] == live
    assert first["model"] == {
        "state": "not_configured",
        "reason": None,
        "identity": None,
        "not_promoted": None,
        "serving_key": attribution.serving_key,
        "feature_version": FEATURE_VERSION_V2,
    }
    assert [a["sequence"] for a in first["attributions"]] == sequences[:2]
    assert all(set(a) == ATTRIBUTION_KEYS for a in first["attributions"])
    assert first["next_cursor"] == sequences[1]
    second = attribution.page(UUID(live), first["next_cursor"], 2, Scope("all"))
    assert [a["sequence"] for a in second["attributions"]] == sequences[2:]
    assert [a["record"]["step_id"] for a in second["attributions"]] == ["tool-3"]
    assert second["next_cursor"] is None
    assert attribution.page(UUID(live), 0, 3, Scope("all"))["next_cursor"] is None
    beyond = attribution.page(UUID(live), sequences[-1], 2, Scope("all"))
    assert beyond["attributions"] == []
    assert beyond["next_cursor"] is None


def test_unknown_run_raises_missing_run_error_and_empty_run_is_an_empty_page(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    attribution = attribution_for(client, rules, unavailable)
    unknown = uuid4()
    with pytest.raises(MissingRunError):
        attribution.attribute_run(unknown)
    with pytest.raises(MissingRunError):
        attribution.page(unknown, 0, 10, Scope("all"))
    with pytest.raises(MissingRunError):
        attribution.has_attribution_work(unknown)

    assert attribution.attribute_run(UUID(live)) == 0
    assert not attribution.has_attribution_work(UUID(live))
    empty = attribution.page(UUID(live), 0, 10, Scope("all"))
    assert empty["run_id"] == live
    assert empty["attributions"] == []
    assert empty["next_cursor"] is None


def test_attribution_never_mixes_runs(
    client: TestClient,
    live: str,
    registration: dict,
    rules: Rules,
    unavailable: ModelService,
) -> None:
    other = new_run(client, registration)
    finish_step(client, live)
    finish_step(client, other)
    live_sample, other_sample = (
        sample(live, tick_ns=12, value=7),
        sample(other, tick_ns=12, value=80),
    )
    assert post(client, live, live_sample).status_code == 200
    assert post(client, other, other_sample).status_code == 200
    attribution = attribution_for(client, rules, unavailable)

    assert attribution.attribute_run(UUID(live)) == 1
    assert attribution.has_attribution_work(UUID(other))
    assert attribution.page(UUID(other), 0, 10, Scope("all"))["attributions"] == []
    assert attribution.attribute_run(UUID(other)) == 1

    for run_id, expected_sample in ((live, live_sample), (other, other_sample)):
        [served] = attribution.page(UUID(run_id), 0, 10, Scope("all"))["attributions"]
        record = served["record"]
        assert record["run_id"] == run_id
        assert record["feature_row"]["run_id"] == run_id
        assert record["feature_row"]["source_sample_ids"] == [expected_sample["sample_id"]]
    assert [row["run_id"] for row in stored(client, live)] == [UUID(live)]


def test_registration_interval_reaches_telemetry_coverage(
    client: TestClient, registration: dict, rules: Rules, unavailable: ModelService
) -> None:
    declared = new_run(client, registration, sampling_interval_seconds=INTERVAL_SECONDS)
    undeclared = new_run(client, registration)
    attribution = attribution_for(client, rules, unavailable)
    features = {}
    for run_id in (declared, undeclared):
        finish_step(client, run_id)
        readings = [sample(run_id, tick_ns=10, value=3), sample(run_id, tick_ns=15, value=4)]
        assert post(client, run_id, *readings).status_code == 200
        assert attribution.attribute_run(UUID(run_id)) == 1
        [row] = stored(client, run_id)
        features[run_id] = row["record"]

    with_interval = features[declared]
    assert with_interval["feature_row"]["features"]["telemetry_coverage"] == 1.0
    assert with_interval["feature_row"]["telemetry"]["declared_interval_seconds"] == (
        INTERVAL_SECONDS
    )
    assert "telemetry_coverage" not in with_interval["missing_inputs"]
    without = features[undeclared]
    assert without["feature_row"]["features"]["telemetry_coverage"] is None
    assert without["feature_row"]["telemetry"]["declared_interval_seconds"] is None
    assert "telemetry_coverage" in without["missing_inputs"]


def test_completed_step_without_samples_is_scored_with_finite_numbers(
    client: TestClient, live: str, rules: Rules, ready: ModelService
) -> None:
    finish_step(client, live)

    assert attribution_for(client, rules, ready).attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    record = row["record"]
    json.dumps(record, allow_nan=False)
    assert record["telemetry_status"] == "empty"
    assert "cpu_pressure_max_avg10" in record["missing_inputs"]
    model = model_of(record)
    assert model["outcome"] in {"predicted", "abstained"}
    numbers = [
        model["confidence"],
        model["excess_fraction_estimate"],
        *model["calibrated_probabilities"].values(),
    ]
    assert all(isinstance(n, float) and math.isfinite(n) for n in numbers)


@pytest.mark.parametrize("state", ["failed", "cancelled"])
def test_failed_and_cancelled_steps_get_a_row_that_the_model_does_not_score(
    client: TestClient, live: str, rules: Rules, ready: ModelService, state: str
) -> None:
    finish_step(client, live, state=state)

    assert attribution_for(client, rules, ready).attribute_run(UUID(live)) == 1

    [row] = stored(client, live)
    assert row["record"]["step_state"] == state
    assert row["record"]["rules"]["version"] == rules.version
    model = model_of(row["record"])
    assert model["state"] == "ready_not_promoted"
    assert model["outcome"] == "not_scored_step_state"


def test_a_step_that_cannot_be_built_stays_pending_and_the_steps_after_it_are_attributed(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for step_id in ("tool-1", "tool-2", "tool-3"):
        finish_step(client, live, step_id)
    real_build = attribution_store.build_attribution

    def fail_on_second_step(row: FeatureRow, *args: object, **kwargs: object) -> dict:
        if row.step_id == "tool-2":
            raise ValueError("synthetic unusable evidence")
        return real_build(row, *args, **kwargs)

    monkeypatch.setattr(attribution_store, "build_attribution", fail_on_second_step)
    attribution = attribution_for(client, rules, unavailable)

    assert attribution.attribute_run(UUID(live)) == 2
    assert [row["step_id"] for row in stored(client, live)] == ["tool-1", "tool-3"]
    assert attribution.has_attribution_work(UUID(live))

    monkeypatch.setattr(attribution_store, "build_attribution", real_build)
    assert attribution.attribute_run(UUID(live)) == 1
    assert [row["step_id"] for row in stored(client, live)] == ["tool-1", "tool-3", "tool-2"]
    assert not attribution.has_attribution_work(UUID(live))


def test_a_fault_in_building_a_step_propagates_and_keeps_the_rows_committed_before_it(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for step_id in ("tool-1", "tool-2"):
        finish_step(client, live, step_id)
    real_build = attribution_store.build_attribution

    def fail_on_second_step(row: FeatureRow, *args: object, **kwargs: object) -> dict:
        if row.step_id == "tool-2":
            raise RuntimeError("synthetic serving fault")
        return real_build(row, *args, **kwargs)

    monkeypatch.setattr(attribution_store, "build_attribution", fail_on_second_step)
    attribution = attribution_for(client, rules, unavailable)

    with pytest.raises(RuntimeError, match="synthetic serving fault"):
        attribution.attribute_run(UUID(live))
    assert [row["step_id"] for row in stored(client, live)] == ["tool-1"]


def test_pending_steps_are_scored_in_one_model_call(
    client: TestClient,
    live: str,
    rules: Rules,
    ready: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for step_id in ("tool-1", "tool-2", "tool-3"):
        finish_step(client, live, step_id)
    served = type(ready.served)
    real_predict = served.predict
    batch_sizes: list[int] = []

    def counted(self: object, rows: list) -> list:
        batch_sizes.append(len(rows))
        return real_predict(self, rows)

    monkeypatch.setattr(served, "predict", counted)

    assert attribution_for(client, rules, ready).attribute_run(UUID(live)) == 3

    assert batch_sizes == [3]
    outcomes = {model_of(row["record"])["outcome"] for row in stored(client, live)}
    assert outcomes <= {"predicted", "abstained"}


def test_a_step_the_model_cannot_score_is_unavailable_and_the_others_are_scored(
    client: TestClient,
    live: str,
    rules: Rules,
    ready: ModelService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for step_id in ("tool-1", "tool-2", "tool-3"):
        finish_step(client, live, step_id)
    served = type(ready.served)
    real_predict = served.predict
    calls: list[int] = []

    def fail_batch_and_second_row(self: object, rows: list) -> list:
        # The batch call fails; the rows are then scored alone, in step order.
        calls.append(len(rows))
        if len(rows) > 1:
            raise RuntimeError(f"synthetic batch failure {SECRET}")
        if calls.count(1) == 2:
            raise ValueError(f"synthetic row failure {SECRET}")
        return real_predict(self, rows)

    monkeypatch.setattr(served, "predict", fail_batch_and_second_row)
    with caplog.at_level(logging.WARNING):
        assert attribution_for(client, rules, ready).attribute_run(UUID(live)) == 3

    assert calls == [3, 1, 1, 1]
    by_step = {row["step_id"]: model_of(row["record"]) for row in stored(client, live)}
    assert by_step["tool-2"]["outcome"] == "unavailable"
    assert by_step["tool-2"]["reason"] == "prediction_failed"
    assert by_step["tool-2"]["predicted_class"] is None
    for step_id in ("tool-1", "tool-3"):
        assert by_step[step_id]["outcome"] in {"predicted", "abstained"}
    # Every step, the failed one included, keeps its rules verdict.
    assert all(row["record"]["rules"]["verdict"] for row in stored(client, live))
    assert "RuntimeError" in caplog.text
    assert "ValueError" in caplog.text
    assert SECRET not in caplog.text


def test_a_prediction_error_that_may_not_repeat_leaves_the_step_pending(
    client: TestClient,
    live: str,
    rules: Rules,
    ready: ModelService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for step_id in ("tool-1", "tool-2"):
        finish_step(client, live, step_id)
    served = type(ready.served)
    real_predict = served.predict
    failing = {"on": True}

    def predict(self: object, rows: list) -> list:
        # Fails the batch and the single-row call alike with an error that is not about the row.
        if failing["on"]:
            raise MemoryError(f"synthetic memory pressure {SECRET}")
        return real_predict(self, rows)

    monkeypatch.setattr(served, "predict", predict)
    attribution = attribution_for(client, rules, ready)
    with caplog.at_level(logging.WARNING):
        assert attribution.attribute_run(UUID(live)) == 0

    # No permanent `unavailable` row: both steps stay pending and are scored by a later pass.
    assert stored(client, live) == []
    assert "PredictionDeferredError" in caplog.text
    assert SECRET not in caplog.text
    assert attribution.has_attribution_work(UUID(live))
    failing["on"] = False
    assert attribution.attribute_run(UUID(live)) == 2
    for row in stored(client, live):
        assert model_of(row["record"])["outcome"] in {"predicted", "abstained"}
    assert SECRET not in caplog.text


def recorded_step_ids(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the steps each feature read of a pass was limited to, and whether it locked."""
    reads: list[list[str]] = []
    real = attribution_store.live_feature_rows

    def recording(*args: object, step_ids: list[str], lock: bool, **kwargs: object) -> object:
        assert lock is False
        reads.append(sorted(step_ids))
        return real(*args, step_ids=step_ids, lock=lock, **kwargs)

    monkeypatch.setattr(attribution_store, "live_feature_rows", recording)
    return reads


def flags(client: TestClient, live: str) -> list[tuple[bool, bool]]:
    """(evidence_changed, evidence_audited) of each stored row, oldest first."""
    return [(r["evidence_changed"], r["evidence_audited"]) for r in stored(client, live)]


def test_a_pass_on_an_open_run_computes_features_only_for_pending_steps(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live, "tool-1")
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    finish_step(client, live, "tool-2")
    reads = recorded_step_ids(monkeypatch)

    assert attribution.attribute_run(UUID(live)) == 1
    assert reads == [["tool-2"]]
    # Nothing is pending and an open run is not audited: no feature read at all.
    assert attribution.attribute_run(UUID(live)) == 0
    assert reads == [["tool-2"]]


def test_a_flagged_row_is_not_recomputed_by_later_passes(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live, "tool-1")
    finish_step(client, live, "tool-2")
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 2
    assert post(client, live, sample(live, tick_ns=15, value=40)).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200
    reads = recorded_step_ids(monkeypatch)

    assert attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 0
    assert reads == [["tool-1", "tool-2"]]
    assert flags(client, live) == [(True, True), (True, True)]

    # Both rows are audited now: later passes neither read features nor open connections to
    # update them, and a poll finds no work.
    assert not attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 0
    assert reads == [["tool-1", "tool-2"]]


def test_an_open_run_is_not_audited_and_the_first_pass_after_it_closes_audits(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    finish_step(client, live, "tool-1")
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    assert post(client, live, sample(live, tick_ns=15, value=40)).status_code == 200
    finish_step(client, live, "tool-2")

    assert attribution.attribute_run(UUID(live)) == 1
    assert flags(client, live) == [(False, False), (False, False)]
    assert not attribution.has_attribution_work(UUID(live))

    assert change(client, live, "completed", 1).status_code == 200
    assert attribution.has_attribution_work(UUID(live))
    assert attribution.attribute_run(UUID(live)) == 0
    # tool-2 was stored after the sample arrived, so its row already holds it.
    assert flags(client, live) == [(True, True), (False, True)]


def test_a_failed_audit_after_the_run_closes_is_retried_by_the_next_pass(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live, "tool-1")
    assert change(client, live, "running", 0).status_code == 200
    attribution = attribution_for(client, rules, unavailable)
    assert attribution.attribute_run(UUID(live)) == 1
    assert post(client, live, sample(live, tick_ns=15, value=40)).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200

    real = attribution_store.live_feature_rows

    def failing(*args: object, **kwargs: object) -> object:
        raise psycopg.errors.QueryCanceled("synthetic statement timeout")

    monkeypatch.setattr(attribution_store, "live_feature_rows", failing)
    with pytest.raises(psycopg.errors.QueryCanceled):
        attribution.attribute_run(UUID(live))
    assert flags(client, live) == [(False, False)]
    assert attribution.has_attribution_work(UUID(live))

    monkeypatch.setattr(attribution_store, "live_feature_rows", real)
    assert attribution.attribute_run(UUID(live)) == 0
    assert flags(client, live) == [(True, True)]
    assert not attribution.has_attribution_work(UUID(live))


def test_one_step_with_invalid_evidence_does_not_stop_the_other_steps(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for step_id in ("tool-1", "tool-2", "tool-3"):
        finish_step(client, live, step_id)
    real = features_live.row_from_history

    def fail_tool_2(history: list, *args: object) -> object:
        if history[0].step_id == "tool-2":
            raise ValueError(f"synthetic invalid evidence {SECRET}")
        return real(history, *args)

    monkeypatch.setattr(features_live, "row_from_history", fail_tool_2)
    attribution = attribution_for(client, rules, unavailable)
    with caplog.at_level(logging.WARNING):
        assert attribution.attribute_run(UUID(live)) == 2

    assert [row["step_id"] for row in stored(client, live)] == ["tool-1", "tool-3"]
    assert "1 step(s) with invalid evidence" in caplog.text
    assert SECRET not in caplog.text
    # The invalid step stays pending; once its evidence is usable it is attributed.
    assert attribution.has_attribution_work(UUID(live))
    monkeypatch.setattr(features_live, "row_from_history", real)
    assert attribution.attribute_run(UUID(live)) == 1
    assert [row["step_id"] for row in stored(client, live)] == ["tool-1", "tool-3", "tool-2"]


def test_the_feature_read_for_a_pass_does_not_wait_for_the_run_row_lock(
    client: TestClient, live: str
) -> None:
    finish_step(client, live, "tool-1")
    finish_step(client, live, "tool-2")
    store = store_of(client)

    with store.connect() as holder:
        holder.execute("SELECT 1 FROM live_runs WHERE run_id=%s FOR UPDATE", (live,))
        started = time.monotonic()
        limited = live_feature_rows(store, UUID(live), None, step_ids=["tool-2"], lock=False)
        elapsed_seconds = time.monotonic() - started

    assert [row.step_id for row in limited.rows] == ["tool-2"]
    assert elapsed_seconds < PROMPT_SECONDS
    # The default read still takes the lock; it is not asked for here.
    assert [row.step_id for row in live_feature_rows(store, UUID(live), None).rows] == [
        "tool-1",
        "tool-2",
    ]


def test_an_unlocked_feature_read_of_an_unknown_run_is_a_missing_run(client: TestClient) -> None:
    with pytest.raises(MissingRunError):
        live_feature_rows(store_of(client), uuid4(), None, lock=False)


def test_ingest_and_snapshot_proceed_while_a_pass_scores_between_inserts(
    client: TestClient,
    live: str,
    rules: Rules,
    unavailable: ModelService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finish_step(client, live, "tool-1")
    finish_step(client, live, "tool-2")
    real_build = attribution_store.build_attribution
    scoring_second, release = threading.Event(), threading.Event()

    def pause_on_second_step(row: FeatureRow, *args: object, **kwargs: object) -> dict:
        if row.step_id == "tool-2":
            scoring_second.set()
            assert release.wait(timeout=10)
        return real_build(row, *args, **kwargs)

    monkeypatch.setattr(attribution_store, "build_attribution", pause_on_second_step)
    attribution = attribution_for(client, rules, unavailable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(attribution.attribute_run, UUID(live))
        try:
            assert scoring_second.wait(timeout=5)
            started = time.monotonic()
            ingested = post(client, live, sample(live, tick_ns=12, value=7))
            polled = client.get(f"/v1/live/runs/{live}")
            elapsed_seconds = time.monotonic() - started
            # tool-1's insert committed before tool-2 was scored.
            committed = [row["step_id"] for row in stored(client, live)]
        finally:
            release.set()
        assert pending.result(timeout=10) == 2

    assert ingested.status_code == 200
    assert polled.status_code == 200
    assert committed == ["tool-1"]
    # Well under the 3 s lock_timeout an ingest would hit behind an open insert transaction.
    assert elapsed_seconds < PROMPT_SECONDS


def test_evidence_flag_takes_no_lock_on_the_run_row_but_an_insert_does(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    finish_step(client, live, "tool-1")
    finish_step(client, live, "tool-2")
    attribution = attribution_for(client, rules, unavailable)
    store = store_of(client)
    tool_1, tool_2 = live_feature_rows(
        store, UUID(live), None, feature_version=attribution.feature_version
    ).rows
    record = attribution_store.build_attribution(
        tool_1, "completed", rules, unavailable.status, unavailable.served
    )

    def run_row_is_free() -> bool:
        with store.connect() as other:
            other.execute("SET LOCAL lock_timeout = '100ms'")
            try:
                other.execute("SELECT 1 FROM live_runs WHERE run_id=%s FOR UPDATE", (live,))
            except psycopg.errors.LockNotAvailable:
                return False
            return True

    with store.connect() as conn:
        received = attribution.terminal_steps(conn, UUID(live))
        assert (
            attribution.insert(
                conn, UUID(live), tool_1, record, received["tool-1"].received_at, False
            )
            == 1
        )
        # The foreign-key check holds FOR KEY SHARE on the run row until this commits.
        assert run_row_is_free() is False
    with store.connect() as conn:
        attribution.mark_audited(conn, UUID(live), [tool_1.step_id, tool_2.step_id], [])
        assert run_row_is_free() is True
    # tool-2 has no row: only tool-1 is updated.
    assert [(row["evidence_changed"], row["evidence_audited"]) for row in stored(client, live)] == [
        (True, True)
    ]


def waits_for_an_advisory_lock(store: RunStore, pid: int, pending: Future[int]) -> bool:
    """True once backend `pid` waits for an advisory lock; False if `pending` finishes first."""
    deadline = time.monotonic() + PROMPT_SECONDS
    while time.monotonic() < deadline:
        with store.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM pg_locks WHERE pid=%s AND locktype='advisory' AND NOT granted",
                (pid,),
            ).fetchone():
                return True
        # Doubles as the poll delay: returns at once if the insert already finished.
        if wait([pending], timeout=0.01).done:
            return False
    return False


def test_inserts_for_one_run_commit_in_sequence_order(
    client: TestClient, live: str, rules: Rules, unavailable: ModelService
) -> None:
    """A poller that advanced past a committed sequence must never miss an earlier one."""
    finish_step(client, live, "tool-1")
    finish_step(client, live, "tool-2")
    attribution = attribution_for(client, rules, unavailable)
    store = store_of(client)
    tool_1, tool_2 = live_feature_rows(store, UUID(live), None).rows
    records = [
        attribution_store.build_attribution(
            row, "completed", rules, unavailable.status, unavailable.served
        )
        for row in (tool_1, tool_2)
    ]
    with store.connect() as conn:
        received = attribution.terminal_steps(conn, UUID(live))
    second = store.connect()
    second_pid = second.info.backend_pid

    def insert_second() -> int:
        with second:
            second.execute("SET LOCAL lock_timeout = '5s'")
            return attribution.insert(
                second, UUID(live), tool_2, records[1], received["tool-2"].received_at, False
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.connect() as first:
            assert attribution.insert(
                first, UUID(live), tool_1, records[0], received["tool-1"].received_at, False
            )
            pending = pool.submit(insert_second)
            # tool-1's sequence is taken but not committed: tool-2 must not take a later one
            # and commit first.
            blocked = waits_for_an_advisory_lock(store, second_pid, pending)
            finished_before_commit = pending.done()
        assert pending.result(timeout=5) == 1

    assert blocked is True
    assert finished_before_commit is False
    rows = stored(client, live)
    assert [row["step_id"] for row in rows] == ["tool-1", "tool-2"]
    assert rows[0]["committed_at"] <= rows[1]["committed_at"]


def test_inserts_for_different_runs_do_not_wait_for_each_other(
    client: TestClient, live: str, registration: dict, rules: Rules, unavailable: ModelService
) -> None:
    other = new_run(client, registration)
    finish_step(client, live)
    finish_step(client, other)
    attribution = attribution_for(client, rules, unavailable)
    store = store_of(client)
    [live_row] = live_feature_rows(store, UUID(live), None).rows
    [other_row] = live_feature_rows(store, UUID(other), None).rows

    def insert(conn: psycopg.Connection, run_id: str, row: FeatureRow) -> int:
        record = attribution_store.build_attribution(
            row, "completed", rules, unavailable.status, unavailable.served
        )
        received = attribution.terminal_steps(conn, UUID(run_id))[row.step_id].received_at
        return attribution.insert(conn, UUID(run_id), row, record, received, False)

    with store.connect() as first:
        assert insert(first, live, live_row) == 1
        with store.connect() as second:
            # A wait on the first run's uncommitted insert would raise LockNotAvailable.
            second.execute("SET LOCAL lock_timeout = '500ms'")
            assert insert(second, other, other_row) == 1
    assert len(stored(client, live)) == len(stored(client, other)) == 1


@pytest.fixture
def pre_0005_dsn() -> Iterator[str]:
    """A schema migrated only through 0004 by the same SQL files, as an existing database is."""
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL migration tests")
    schema = "aw_test_" + uuid4().hex
    migrations = files("agentwatch_worker").joinpath("migrations")
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(dsn, options=f"-csearch_path={schema}")
    try:
        with psycopg.connect(scoped) as conn:
            conn.execute(
                "CREATE TABLE schema_migrations "
                "(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())"
            )
            for name in EARLIER_MIGRATIONS:
                conn.execute(migrations.joinpath(name).read_text(), prepare=False)
                conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (name,))
        yield scoped
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def schema_shape(conn: psycopg.Connection) -> dict[str, list[tuple]]:
    """Columns, constraints and indexes of every table except the one 0005 adds."""
    scope = "table_schema=current_schema() AND table_name<>'live_step_attributions'"
    return {
        "columns": conn.execute(
            "SELECT table_name,column_name,data_type,is_nullable,column_default "
            f"FROM information_schema.columns WHERE {scope} ORDER BY 1,2"
        ).fetchall(),
        "constraints": conn.execute(
            "SELECT table_name,constraint_name,constraint_type "
            f"FROM information_schema.table_constraints WHERE {scope} ORDER BY 1,2"
        ).fetchall(),
        "indexes": conn.execute(
            "SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname=current_schema() "
            "AND tablename<>'live_step_attributions' ORDER BY 1,2"
        ).fetchall(),
    }


def test_migration_is_additive_and_applies_after_0004(pre_0005_dsn: str) -> None:
    run_id, request_id = uuid4(), uuid4()
    with psycopg.connect(pre_0005_dsn) as conn:
        conn.execute(
            "INSERT INTO live_runs(run_id,request_id,registration) VALUES (%s,%s,'{}')",
            (run_id, request_id),
        )
        # This test scopes additivity to 0005 and 0006. Later migrations change other tables
        # on purpose (0007 adds enterprise_id, 0008 adds invite columns, 0009 adds the per-minute
        # record totals, which reference 0007's enterprises), so mark them applied
        # and let migrate() skip them.
        for later in LATER_MIGRATIONS:
            conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (later,))
        before = schema_shape(conn)
        existing = conn.execute("SELECT * FROM live_runs").fetchall()

    RunStore(pre_0005_dsn).migrate()
    RunStore(pre_0005_dsn).migrate()  # re-running applies nothing twice

    with psycopg.connect(pre_0005_dsn) as conn:
        assert schema_shape(conn) == before
        assert conn.execute("SELECT * FROM live_runs").fetchall() == existing
        versions = [
            row[0]
            for row in conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
        assert versions == [*EARLIER_MIGRATIONS, MIGRATION, AUDIT_MIGRATION, *LATER_MIGRATIONS]
        columns = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE "
            "table_schema=current_schema() AND table_name='live_step_attributions' ORDER BY 1"
        ).fetchall()
        assert [c[0] for c in columns] == sorted(
            [
                "sequence",
                "run_id",
                "step_id",
                "feature_version",
                "serving_key",
                "record",
                "step_terminal_received_at",
                "committed_at",
                "evidence_changed",
                "evidence_audited",
            ]
        )
        assert conn.execute("SELECT count(*) FROM live_step_attributions").fetchone() == (0,)
