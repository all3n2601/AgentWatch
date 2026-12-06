"""The step-completion-to-visible-attribution latency measurement, over a stub transport.

No network and no real sleeps: the stub answers the live API's routes in memory, and a fake
clock advances only when the measurement sleeps. Every run, step and attribution here is a
synthetic fixture, never recorded evidence.
"""

import json
import math
import tomllib
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Self
from uuid import uuid4

import pytest
from agentwatch_attribution.inputs import MODEL_INPUTS_V3
from agentwatch_attribution.rules import load_rules
from agentwatch_worker import attribution_latency
from agentwatch_worker.attribution_latency import (
    DEFAULT_CONTRACT,
    MeasurementAborted,
    Transport,
    load_latency_limit,
    measure,
    p95_within_limit,
    summarize,
)
from agentwatch_worker.attribution_model import ModelService
from agentwatch_worker.attribution_store import AttributionStore
from fastapi.testclient import TestClient
from pair_fixtures import write_synthetic_pair

ROOT = Path(__file__).resolve().parents[3]
V5_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v5.toml"
LIMIT_SOURCE_SUFFIX = "[overhead] max_attribution_latency_p95_seconds"
SERVING_KEY = "c" * 64
TERMINAL_RECEIVED_AT = "2026-11-18T00:00:00.000000Z"
COMMITTED_AT = "2026-11-18T00:00:00.040000Z"
REVISION = {"git_sha": "0" * 40, "dirty": False}


class FakeClock:
    """A monotonic clock that only moves when the measurement sleeps, plus a small step per read
    so request ordering is visible."""

    def __init__(self, read_step_seconds: float = 0.001) -> None:
        self.now = 100.0
        self.read_step_seconds = read_step_seconds
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        self.now += self.read_step_seconds
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.sleeps.append(seconds)
        self.now += seconds


def model_status(state: str = "ready_not_promoted", not_promoted: bool | None = True) -> dict:
    identity = None
    if not_promoted is not None:
        identity = {
            "training_version": "training-v1+synthetic",
            "calibration_version": "calibration-v1+synthetic",
            "classifier_sha256": "1" * 64,
            "regressor_sha256": "2" * 64,
            "preprocessing_sha256": "3" * 64,
            "calibration_sha256": "4" * 64,
            "temperature": 0.9,
            "abstention_threshold": 0.6,
            "class_order": ["cpu_sandbox", "inference", "retrieval", "none"],
            "blocks_promotion": not_promoted,
        }
    return {
        "state": state,
        "reason": None,
        "identity": identity,
        "not_promoted": not_promoted,
        "serving_key": SERVING_KEY,
        "feature_version": "step-features-v3",
    }


def stub_record(run_id: str, step_id: str) -> dict:
    """A record of the published shape; the feature row is not read by the measurement."""
    return {
        "run_id": run_id,
        "step_id": step_id,
        "step_state": "completed",
        "feature_version": "step-features-v1",
        "feature_row": {},
        "missing_inputs": ["workload_iterations", "tests_per_step", "worker_capacity"],
        "telemetry_status": "present",
        "rules": {"version": "rules-v1+synthetic", "verdict": "cpu_sandbox"},
        "model": {
            "state": "ready_not_promoted",
            "reason": None,
            "training_version": "training-v1+synthetic",
            "calibration_version": "calibration-v1+synthetic",
            "not_promoted": True,
            "outcome": "predicted",
            "predicted_class": "cpu_sandbox",
            "confidence": 0.7,
            "abstention_threshold": 0.6,
            "abstained": False,
            "calibrated_probabilities": {
                "none": 0.1,
                "cpu_sandbox": 0.7,
                "inference": 0.1,
                "retrieval": 0.1,
            },
            "excess_fraction_estimate": 0.2,
        },
    }


class StubLiveApi:
    """Answers the routes `measure` calls. A terminal step becomes visible on the poll after it
    arrives unless its id is in `hidden`."""

    def __init__(self, hidden: frozenset[str] = frozenset(), status: dict | None = None) -> None:
        self.run_id = str(uuid4())
        self.hidden = hidden
        self.status = status or model_status()
        self.terminal: list[str] = []
        self.rows: list[dict] = []
        self.requests: list[tuple[str, str]] = []
        self.states: list[str] = []

    def __call__(self, method: str, path: str, payload: bytes | None) -> bytes:
        self.requests.append((method, path))
        route = path.split("?", 1)[0]
        if (method, route) == ("POST", "/v1/live/runs"):
            return self.reply({"run_id": self.run_id, "created": True})
        if (method, route) == ("GET", "/v1/live/attribution/model"):
            return self.reply(self.status)
        run_path = f"/v1/live/runs/{self.run_id}"
        if (method, route) == ("POST", f"{run_path}/state"):
            change = json.loads(payload or b"{}")
            self.states.append(change["state"])
            revision = change["expected_revision"] + 1
            return self.reply({"run_id": self.run_id, "revision": revision, "changed": True})
        if (method, route) == ("POST", f"{run_path}/records"):
            return self.reply(self.ingest(json.loads(payload or b"{}")["records"]))
        if (method, route) == ("GET", f"{run_path}/attributions"):
            return self.reply(self.page(int(path.split("after=", 1)[1].split("&", 1)[0])))
        raise AssertionError(f"unexpected request {method} {path}")

    @staticmethod
    def reply(body: dict) -> bytes:
        return json.dumps(body).encode()

    def ingest(self, records: list[dict]) -> dict:
        acknowledgements = []
        for record in records:
            if record["record_type"] == "step_event":
                acknowledgements.append({"record_id": record["event_id"], "disposition": "applied"})
                if record["state"] == "completed":
                    self.terminal.append(record["step_id"])
            else:
                acknowledgements.append(
                    {"record_id": record["sample_id"], "disposition": "applied"}
                )
        return {
            "run_id": self.run_id,
            "added": len(records),
            "acknowledgements": acknowledgements,
            "gaps": [],
        }

    def page(self, after: int) -> dict:
        written = {row["record"]["step_id"] for row in self.rows}
        for step_id in self.terminal:
            if step_id not in written and step_id not in self.hidden:
                self.rows.append(
                    {
                        "sequence": len(self.rows) + 1,
                        "serving_key": SERVING_KEY,
                        "committed_at": COMMITTED_AT,
                        "step_terminal_received_at": TERMINAL_RECEIVED_AT,
                        "evidence_changed": False,
                        "record": stub_record(self.run_id, step_id),
                    }
                )
        return {
            "run_id": self.run_id,
            "model": self.status,
            "attributions": [row for row in self.rows if row["sequence"] > after],
            "next_cursor": None,
        }


def run(stub: StubLiveApi, clock: FakeClock, steps: int = 3, **changes: float) -> dict:
    settings = {
        "poll_interval_seconds": 1.0,
        # Fake time: the sampling sleeps advance the fake clock and never block.
        "step_duration_seconds": 0.004,
        "visible_timeout_seconds": 3.0,
    } | changes
    return measure(
        "http://stub.invalid",
        steps,
        transport=stub,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
        **settings,
    )


def keys(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, nested in value.items():
            yield key
            yield from keys(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from keys(nested)


def test_summarize_uses_nearest_rank_percentiles() -> None:
    latencies = [float(value) for value in range(20, 0, -1)]

    assert summarize(latencies) == {"count": 20, "p50": 10.0, "p95": 19.0, "max": 20.0}
    # Nearest rank picks an observed value, never an interpolated one: ceil(0.95 * 3) = 3.
    assert summarize([0.5, 2.0, 1.0]) == {"count": 3, "p50": 1.0, "p95": 2.0, "max": 2.0}
    assert summarize([4.25]) == {"count": 1, "p50": 4.25, "p95": 4.25, "max": 4.25}


def test_summarize_of_nothing_is_none_not_zero() -> None:
    assert summarize([]) == {"count": 0, "p50": None, "p95": None, "max": None}


def test_summarize_rejects_non_finite_latencies() -> None:
    for invalid in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError):
            summarize([1.0, invalid])


def test_unseen_steps_are_counted_and_make_the_gate_inconclusive() -> None:
    stub = StubLiveApi(hidden=frozenset({"latency-step-0001"}))
    clock = FakeClock()

    report = run(stub, clock, steps=3)

    never = report["steps_never_visible"]
    assert never == {"count": 1, "step_ids": ["latency-step-0001"]}
    # The unseen step is a failure, not a dropped sample: two visible, three measured.
    assert report["client_latency_seconds"]["count"] == 2
    assert report["steps"] == 3
    assert report["p95_within_limit"] is None
    unseen = [step for step in report["per_step"] if step["step_id"] == "latency-step-0001"]
    assert unseen[0]["client_latency_seconds"] is None
    assert unseen[0]["visible"] is False
    # It was polled until the declared timeout, one interval apart, then given up.
    assert unseen[0]["polls"] == 3
    # Only fake sleeps happen, none longer than one poll interval.
    assert all(seconds <= 1.0 for seconds in clock.sleeps)
    # The run was closed after the steps.
    assert stub.requests[-1] == ("POST", f"/v1/live/runs/{stub.run_id}/state")
    assert stub.states == ["running", "completed"]


def test_visible_steps_are_timed_from_the_terminal_request_to_the_poll_that_shows_them() -> None:
    stub = StubLiveApi()
    clock = FakeClock()

    report = run(stub, clock, steps=2, poll_interval_seconds=1.0)

    latencies = [step["client_latency_seconds"] for step in report["per_step"]]
    # The first poll is sent one interval after the terminal request starts (a poller that
    # had just polled), so each latency includes the full interval.
    assert all(1.0 <= latency < 1.1 for latency in latencies)
    assert report["client_latency_seconds"]["count"] == 2
    assert report["server_side_seconds"] == {"count": 2, "p50": 0.04, "p95": 0.04, "max": 0.04}
    assert report["steps_never_visible"] == {"count": 0, "step_ids": []}
    assert report["p95_within_limit"] is True
    assert report["model_outcomes"] == {"predicted": 2}


def test_report_names_workload_as_synthetic_and_never_claims_promotion() -> None:
    stub = StubLiveApi(status=model_status("ready_not_promoted", not_promoted=True))

    report = run(stub, FakeClock(), steps=1)

    assert report["synthetic_workload"] is True
    assert "synthetic" in report["workload"]["description"]
    assert report["model_status"]["state"] == "ready_not_promoted"
    assert report["model_status"]["not_promoted"] is True
    assert report["limit_p95_seconds"] == 15.0
    assert "does not change any promotion state" in report["note"]
    claims = {"promoted", "promotion_passed", "gates_passed", "promotion_ready"}
    assert claims.isdisjoint(keys(report))
    text = json.dumps(report).lower()
    for wording in ("model is promoted", "promotion passed", "good model", "ready for promotion"):
        assert wording not in text
    assert report["code_revision"] == REVISION
    for timestamp in (report["started_at"], report["finished_at"]):
        assert timestamp.endswith("+00:00")
    assert {"platform", "python", "cpu_count"} <= set(report["machine"])


def test_p95_within_limit_true_and_false_cases() -> None:
    within = partial(p95_within_limit, limit_seconds=15.0)
    assert within(summarize([1.0, 15.0]), never_visible=0) is True
    # Rank 19 of 20 is 15.0 exactly: one slower step in 20 still passes, two do not.
    assert within(summarize([15.0] * 19 + [99.0]), never_visible=0) is True
    assert within(summarize([15.0] * 18 + [15.000001] * 2), never_visible=0) is False
    assert within(summarize([15.000001]), never_visible=0) is False
    # Inconclusive: nothing visible, or any step that never became visible.
    assert within(summarize([]), never_visible=0) is None
    assert within(summarize([]), never_visible=4) is None
    assert within(summarize([1.0, 2.0]), never_visible=1) is None


def test_the_default_limit_is_the_live_contract_s() -> None:
    contract = tomllib.loads((ROOT / "pipelines/model/evaluation-contract.toml").read_text())
    limit = load_latency_limit()
    assert DEFAULT_CONTRACT == ROOT / "pipelines/model/evaluation-contract.toml"
    assert limit.contract_version == contract["version"] == "eval-contract-v7"
    assert limit.p95_seconds == contract["overhead"]["max_attribution_latency_p95_seconds"] == 15.0
    # The latency gate counts a report only when its limit_source names the contract.
    assert limit.source == (
        f"pipelines/model/evaluation-contract.toml (eval-contract-v7) {LIMIT_SOURCE_SUFFIX}"
    )


def test_a_kept_contract_is_named_when_given() -> None:
    limit = load_latency_limit(V5_CONTRACT)
    assert (limit.contract_version, limit.p95_seconds) == ("eval-contract-v5", 15.0)
    assert limit.source == (
        f"pipelines/model/evaluation-contract-v5.toml (eval-contract-v5) {LIMIT_SOURCE_SUFFIX}"
    )
    v6 = load_latency_limit(ROOT / "pipelines/model/evaluation-contract-v6.toml")
    assert (v6.contract_version, v6.p95_seconds) == ("eval-contract-v6", 15.0)
    assert v6.source == (
        f"pipelines/model/evaluation-contract-v6.toml (eval-contract-v6) {LIMIT_SOURCE_SUFFIX}"
    )


def test_the_report_names_the_given_contract_and_defaults_to_the_live_one() -> None:
    stub = StubLiveApi(status=model_status("ready_not_promoted", not_promoted=True))
    live = run(stub, FakeClock(), steps=1)
    assert "(eval-contract-v7)" in live["limit_source"]
    assert "eval-contract-v7 attribution-latency gate" in live["note"]
    stub = StubLiveApi(status=model_status("ready_not_promoted", not_promoted=True))
    kept = run(stub, FakeClock(), steps=1, limit=load_latency_limit(V5_CONTRACT))
    assert kept["limit_source"] == load_latency_limit(V5_CONTRACT).source
    assert kept["limit_p95_seconds"] == 15.0
    assert "eval-contract-v5 attribution-latency gate" in kept["note"]
    assert set(kept) == set(live)


@pytest.mark.parametrize(
    "text",
    [
        "not toml [",
        'version = "eval-contract-v6"\n',
        'version = "contract-6"\n[overhead]\nmax_attribution_latency_p95_seconds = 15.0\n',
        'version = "eval-contract-v6"\n[overhead]\nmax_attribution_latency_p95_seconds = 0\n',
        'version = "eval-contract-v6"\n[overhead]\nmax_attribution_latency_p95_seconds = true\n',
    ],
)
def test_a_contract_without_a_version_or_a_positive_limit_is_refused(tmp_path, text) -> None:
    path = tmp_path / "contract.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="Evaluation contract"):
        load_latency_limit(path)
    assert not tmp_path.joinpath("missing.toml").exists()
    with pytest.raises(ValueError, match="cannot be read"):
        load_latency_limit(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    "changes",
    [
        {"steps": 0},
        {"steps": 1001},
        {"poll_interval_seconds": 0.0},
        {"poll_interval_seconds": math.inf},
        {"step_duration_seconds": -1.0},
        {"visible_timeout_seconds": 0.0},
    ],
)
def test_invalid_workload_settings_are_rejected_before_any_request(changes: dict) -> None:
    stub = StubLiveApi()
    steps = int(changes.pop("steps", 1))
    with pytest.raises(ValueError):
        run(stub, FakeClock(), steps=steps, **changes)
    assert stub.requests == []


def failing_at_ingest(stub: StubLiveApi, failing_ingest: int) -> Transport:
    """The stub, except that its `failing_ingest`-th records request raises (from 1).

    A step sends three: queued and running, its samples, then its terminal event alone.
    """
    ingests: list[int] = []

    def transport(method: str, path: str, payload: bytes | None) -> bytes:
        if path.endswith("/records"):
            ingests.append(1)
            if len(ingests) == failing_ingest:
                raise ConnectionRefusedError("worker stopped")
        return stub(method, path, payload)

    return transport


def measure_with(transport: Transport, clock: FakeClock, steps: int = 3) -> dict:
    return measure(
        "http://stub.invalid",
        steps,
        poll_interval_seconds=1.0,
        step_duration_seconds=0.004,
        visible_timeout_seconds=3.0,
        transport=transport,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
    )


def test_a_failed_request_cancels_the_run_and_reports_the_steps_done_so_far() -> None:
    stub = StubLiveApi()
    clock = FakeClock()
    # The second step's terminal record: the first step completed and was seen.
    with pytest.raises(MeasurementAborted) as aborted:
        measure_with(failing_at_ingest(stub, 6), clock)

    assert isinstance(aborted.value.__cause__, ConnectionRefusedError)
    assert stub.requests[-1] == ("POST", f"/v1/live/runs/{stub.run_id}/state")
    assert stub.states == ["running", "cancelled"]
    report = aborted.value.report
    assert report["status"] == "failed"
    assert report["error"] == {
        "type": "ConnectionRefusedError",
        "message": "worker stopped",
        "notes": [],
    }
    assert report["run_id"] == stub.run_id
    assert report["steps_completed"] == 1
    [done] = report["per_step"]
    assert done["step_id"] == "latency-step-0000"
    assert done["visible"] is True
    assert done["client_latency_seconds"] is not None
    assert report["p95_within_limit"] is None
    assert report["synthetic_workload"] is True
    assert report["steps"] == 3
    assert report["workload"]["poll_interval_seconds"] == 1.0
    assert report["model_status"]["state"] == "ready_not_promoted"
    assert report["code_revision"] == REVISION
    json.dumps(report, allow_nan=False)


def test_a_failure_before_registration_reports_no_run() -> None:
    def refused(method: str, path: str, payload: bytes | None) -> bytes:
        raise ConnectionRefusedError("no worker")

    with pytest.raises(MeasurementAborted) as aborted:
        measure_with(refused, FakeClock())

    report = aborted.value.report
    assert report["status"] == "failed"
    assert report["run_id"] is None
    assert report["model_status"] is None
    assert report["steps_completed"] == 0
    assert report["per_step"] == []


def test_a_malformed_response_is_reported_without_echoing_its_content() -> None:
    stub = StubLiveApi()

    def malformed(method: str, path: str, payload: bytes | None) -> bytes:
        if "/attributions" in path:
            return json.dumps({"run_id": stub.run_id, "attributions": "producer-detail"}).encode()
        return stub(method, path, payload)

    with pytest.raises(MeasurementAborted) as aborted:
        measure_with(malformed, FakeClock())

    error = aborted.value.report["error"]
    assert error["type"] == "ValidationError"
    assert "attributions" in error["message"]
    assert "producer-detail" not in json.dumps(aborted.value.report)


def main_with(
    monkeypatch: pytest.MonkeyPatch,
    transport: Transport,
    output: Path,
    steps: int = 3,
    extra: tuple[str, ...] = (),
) -> int:
    """`main` over the stub transport and a fake clock, never the network or real sleeps."""
    clock = FakeClock()
    monkeypatch.setattr(
        attribution_latency,
        "measure",
        partial(
            measure,
            transport=transport,
            clock=clock,
            sleep=clock.sleep,
            revision=lambda: dict(REVISION),
        ),
    )
    return attribution_latency.main(
        [
            "--base-url=http://stub.invalid",
            f"--steps={steps}",
            "--poll-interval-seconds=1.0",
            "--step-duration-seconds=0.004",
            "--visible-timeout-seconds=3.0",
            f"--output={output}",
            *extra,
        ]
    )


def test_main_records_a_failed_run_and_exits_non_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = StubLiveApi()
    output = tmp_path / "reports" / "failed.json"

    code = main_with(monkeypatch, failing_at_ingest(stub, 6), output)

    assert code == 1
    report = json.loads(output.read_text())
    assert report["status"] == "failed"
    assert report["error"]["type"] == "ConnectionRefusedError"
    assert report["steps_completed"] == 1
    assert [step["step_id"] for step in report["per_step"]] == ["latency-step-0000"]
    assert report["p95_within_limit"] is None
    errors = capsys.readouterr().err
    assert "ConnectionRefusedError" in errors
    assert str(output) in errors


def test_main_marks_a_completed_run_completed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "completed.json"

    assert main_with(monkeypatch, StubLiveApi(), output, steps=2) == 0

    report = json.loads(output.read_text())
    assert report["status"] == "completed"
    assert report["p95_within_limit"] is True
    assert len(report["per_step"]) == 2


def test_main_names_the_contract_given_with_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "v5.json"

    extra = (f"--contract={V5_CONTRACT}",)
    assert main_with(monkeypatch, StubLiveApi(), output, steps=2, extra=extra) == 0

    report = json.loads(output.read_text())
    assert report["limit_source"] == load_latency_limit(V5_CONTRACT).source


def test_main_refuses_an_unreadable_contract_before_any_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "none.json"
    extra = (f"--contract={tmp_path / 'missing.toml'}",)
    stub, requests = StubLiveApi(), []

    def transport(method: str, path: str, payload: bytes | None) -> bytes:
        requests.append(path)
        return stub(method, path, payload)

    assert main_with(monkeypatch, transport, output, extra=extra) == 2

    assert requests == [] and not output.exists()


@pytest.mark.parametrize("fails", [True, False])
def test_main_reports_a_report_it_cannot_write_on_stderr(
    fails: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub = StubLiveApi()
    transport = failing_at_ingest(stub, 6) if fails else stub
    output = tmp_path / "occupied"
    output.mkdir()  # A directory where the report file should go.

    assert main_with(monkeypatch, transport, output) == 1

    errors = capsys.readouterr().err
    assert f"Cannot write the report to {output}" in errors
    assert output.is_dir()


def test_main_rejects_invalid_settings_without_writing_a_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = StubLiveApi()
    output = tmp_path / "rejected.json"

    assert main_with(monkeypatch, stub, output, steps=0) == 2

    assert not output.exists()
    assert stub.requests == []
    assert "steps must be an integer" in capsys.readouterr().err


def serve_synthetic_pair(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, root: Path, **pair: object
) -> None:
    candidates, calibration = write_synthetic_pair(root, blocks_promotion=True, **pair)
    model = ModelService.from_environ(
        {
            "AGENTWATCH_MODEL_CANDIDATES_DIR": str(candidates),
            "AGENTWATCH_MODEL_CALIBRATION_DIR": str(calibration),
            "AGENTWATCH_ALLOW_UNPROMOTED_MODEL": "1",
        }
    )
    store = AttributionStore(client.app.state.store, load_rules(), model)
    monkeypatch.setattr(client.app.state, "attribution", store)


def measured_through(client: TestClient) -> dict:
    def transport(method: str, path: str, payload: bytes | None) -> bytes:
        headers = {} if payload is None else {"Content-Type": "application/json"}
        response = client.request(method, path, content=payload, headers=headers)
        assert response.status_code in {200, 201}, (path, response.text)
        return response.content

    clock = FakeClock()
    return measure(
        "http://testserver",
        3,
        poll_interval_seconds=2.0,
        step_duration_seconds=0.004,
        visible_timeout_seconds=30.0,
        transport=transport,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
    )


def test_measurement_drives_the_real_live_api(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The records, commands and reads `measure` sends are accepted by the worker's own API.

    TestClient runs the background attribution pass before a POST returns, so this checks
    shapes and bookkeeping, not latency. The model pair is the synthetic 20-input test pair:
    attribution-latency-v1 samples only inside each step, which a step-features-v3 row needs.
    """
    serve_synthetic_pair(client, monkeypatch, tmp_path, inputs=MODEL_INPUTS_V3)
    report = measured_through(client)

    assert report["steps_never_visible"] == {"count": 0, "step_ids": []}
    assert report["client_latency_seconds"]["count"] == 3
    assert report["p95_within_limit"] is True
    assert report["model_status"]["state"] == "ready_not_promoted"
    assert report["model_states_seen"] == ["ready_not_promoted"]
    assert report["serving_key_changed"] is False
    assert set(report["model_outcomes"]) <= {"predicted", "abstained"}
    assert sum(report["model_outcomes"].values()) == 3
    assert all(step["terminal_disposition"] == "applied" for step in report["per_step"])
    assert all(step["server_side_seconds"] >= 0 for step in report["per_step"])
    page = client.get(f"/v1/live/runs/{report['run_id']}/attributions").json()
    # The samples sent inside each step's window are the stored feature row's sources.
    for item in page["attributions"]:
        assert len(item["record"]["feature_row"]["source_sample_ids"]) == 8
        assert "telemetry_coverage" not in item["record"]["missing_inputs"]
    run = client.get(f"/v1/live/runs/{report['run_id']}").json()
    assert run["state"] == "completed"
    assert run["registration"]["task_id"] == "synthetic-latency-v1"


def test_attribution_latency_v1_cannot_measure_a_57_input_pair(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A step-features-v5 row waits for a host PSI reading at or after its finish + 0.25 s
    (ADR 0025), and attribution-latency-v1 sends its readings only inside each step and polls
    each step before starting the next, so no step becomes visible before the run closes.
    Measuring a 57-input pair's latency needs a harness that keeps sampling, as the runner
    does; until then the report says so instead of a latency figure."""
    serve_synthetic_pair(client, monkeypatch, tmp_path)
    report = measured_through(client)

    assert report["steps_never_visible"]["count"] == 3
    assert report["client_latency_seconds"]["count"] == 0


class RecordedResponse:
    def __init__(self, body: bytes = b"{}") -> None:
        self.body = body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read(self, _limit: int) -> bytes:
        return self.body


@pytest.mark.parametrize(
    ("configured", "expected"), [("service-secret-123", "Bearer service-secret-123"), (None, None)]
)
def test_http_transport_sends_the_bearer_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, configured: str | None, expected: str | None
) -> None:
    if configured is None:
        monkeypatch.delenv("AGENTWATCH_API_KEY", raising=False)
    else:
        monkeypatch.setenv("AGENTWATCH_API_KEY", configured)
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(request)
        return RecordedResponse()

    monkeypatch.setattr(attribution_latency, "urlopen", fake_urlopen)
    attribution_latency.HttpTransport("http://127.0.0.1:8090")("GET", "/v1/live/runs", None)
    assert sent[0].get_header("Authorization") == expected


def test_http_transport_rejects_a_key_it_cannot_send(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTWATCH_API_KEY", "bad key\n")
    with pytest.raises(ValueError, match="AGENTWATCH_API_KEY"):
        attribution_latency.HttpTransport("http://127.0.0.1:8090")
