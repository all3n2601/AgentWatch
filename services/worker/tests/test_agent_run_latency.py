"""The real-agent-run attribution latency session, over an in-memory live API and scripted agents.

No model server, worker, database or agent process: the stub answers the live API's routes in
memory, each scripted agent sends its requests through the recording proxy one action per
process poll, and a fake clock advances only when the session sleeps. Every run, step and
attribution here is a synthetic fixture, never recorded evidence.
"""

import hashlib
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
from agentwatch_worker import agent_run_latency
from agentwatch_worker.agent_run_latency import (
    Forwarded,
    NotStarted,
    RecordingProxy,
    Settings,
    measure_agent_runs,
    pair_identity,
    serve_proxy,
    stop_signals_raise,
)
from agentwatch_worker.attribution_latency import (
    LatencyLimit,
    MeasurementAborted,
    load_latency_limit,
)

SERVING_KEY = "c" * 64
TERMINAL_RECEIVED_AT = "2026-12-04T00:00:00.000000Z"
COMMITTED_AT = "2026-12-04T00:00:00.040000Z"
REVISION = {"git_sha": "0" * 40, "dirty": False}
JSON = "application/json"
IDENTITY = {
    "training_version": "training-v2+synthetic",
    "calibration_version": "calibration-v2+synthetic",
    "classifier_sha256": "1" * 64,
    "regressor_sha256": "2" * 64,
    "preprocessing_sha256": "3" * 64,
    "calibration_sha256": "4" * 64,
}
PAIR = {"candidates_dir": "pair/candidates", "calibration_dir": "pair/calibration"}
ROOT = Path(__file__).resolve().parents[3]
V5_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v5.toml"
RECORDS = re.compile(r"/v1/live/runs/([^/]+)/records")
STATE = re.compile(r"/v1/live/runs/([^/]+)/state")
ATTRIBUTIONS = re.compile(r"/v1/live/runs/([^/]+)/attributions")


class FakeClock:
    """A monotonic clock that moves only when the session sleeps, plus a small step per read."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        self.now += 0.001
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds


def model_status(identity: dict | None = IDENTITY, state: str = "ready_not_promoted") -> dict:
    served = None
    if identity is not None:
        served = identity | {
            "temperature": 0.9,
            "abstention_threshold": 0.6,
            "class_order": ["cpu_sandbox", "inference", "retrieval", "none"],
            "blocks_promotion": True,
        }
    return {
        "state": state,
        "reason": None,
        "identity": served,
        "not_promoted": True,
        "serving_key": SERVING_KEY,
        # The evaluated pair takes the 18 step-features-v2 inputs.
        "feature_version": "step-features-v2",
    }


def reply(body: dict, status: int = 200) -> Forwarded:
    return Forwarded(status, JSON, json.dumps(body).encode())


class StubLiveApi:
    """The routes an agent run and the session use. A terminal step's row appears on the first
    attributions read after it arrives, unless its step id is in `hidden`. A step id in
    `pending` is acknowledged `pending` (held behind a gap), never `applied`."""

    def __init__(
        self,
        hidden: frozenset[str] = frozenset(),
        status: dict | None = None,
        pending: frozenset[str] = frozenset(),
    ) -> None:
        self.hidden = hidden
        self.pending = pending
        self.status = status or model_status()
        self.terminal: dict[str, list[tuple[str, str]]] = {}
        self.rows: dict[str, list[dict]] = {}

    def forward(self, method: str, path: str, body: bytes | None) -> Forwarded:
        route = path.split("?", 1)[0]
        if (method, route) == ("POST", "/v1/live/runs"):
            run_id = str(uuid4())
            self.terminal[run_id], self.rows[run_id] = [], []
            return reply({"run_id": run_id, "created": True})
        records = RECORDS.fullmatch(route)
        if method == "POST" and records:
            run_id = records.group(1)
            if run_id not in self.terminal:
                return reply({"detail": "Unknown run"}, 404)
            try:
                batch = json.loads(body or b"{}")["records"]
            except ValueError:
                return reply({"detail": "Invalid records batch"}, 422)
            for record in batch:
                if record["state"] in {"completed", "failed", "cancelled"}:
                    self.terminal[run_id].append((record["step_id"], record["state"]))
            acknowledgements = [
                {
                    "record_id": record["event_id"],
                    "disposition": "pending" if record["step_id"] in self.pending else "applied",
                }
                for record in batch
            ]
            return reply(
                {
                    "run_id": run_id,
                    "added": len(batch),
                    "acknowledgements": acknowledgements,
                    "gaps": [],
                }
            )
        state = STATE.fullmatch(route)
        if method == "POST" and state:
            if state.group(1) not in self.terminal:
                return reply({"detail": "Unknown run"}, 404)
            return reply({"run_id": state.group(1), "revision": 2, "changed": True})
        raise AssertionError(f"unexpected forwarded request {method} {path}")

    def __call__(self, method: str, path: str, payload: bytes | None) -> bytes:
        """The session's own reads: the model status and attribution pages."""
        if (method, path) == ("GET", "/v1/live/attribution/model"):
            return json.dumps(self.status).encode()
        attributions = ATTRIBUTIONS.fullmatch(path.split("?", 1)[0])
        if method != "GET" or not attributions:
            raise AssertionError(f"unexpected read {method} {path}")
        run_id = attributions.group(1)
        after = int(path.split("after=", 1)[1].split("&", 1)[0])
        rows = self.rows[run_id]
        written = {row["record"]["step_id"] for row in rows}
        for step_id, state in self.terminal[run_id]:
            if step_id not in written and step_id not in self.hidden:
                rows.append(self.row(run_id, step_id, state, len(rows) + 1))
        page = {
            "run_id": run_id,
            "model": self.status,
            "attributions": [row for row in rows if row["sequence"] > after],
            "next_cursor": None,
        }
        return json.dumps(page).encode()

    @staticmethod
    def row(run_id: str, step_id: str, state: str, sequence: int) -> dict:
        scored = state == "completed"
        return {
            "sequence": sequence,
            "serving_key": SERVING_KEY,
            "committed_at": COMMITTED_AT,
            "step_terminal_received_at": TERMINAL_RECEIVED_AT,
            "evidence_changed": False,
            "record": {
                "run_id": run_id,
                "step_id": step_id,
                "step_state": state,
                "feature_version": "step-features-v2",
                "feature_row": {},
                "missing_inputs": [],
                "telemetry_status": "present",
                "rules": {"version": "rules-v1+synthetic", "verdict": "inference"},
                "model": {
                    "state": "ready_not_promoted",
                    "reason": None,
                    "training_version": IDENTITY["training_version"],
                    "calibration_version": IDENTITY["calibration_version"],
                    "not_promoted": True,
                    "outcome": "predicted" if scored else "not_scored_step_state",
                    "predicted_class": "inference" if scored else None,
                    "confidence": 0.7 if scored else None,
                    "abstention_threshold": 0.6,
                    "abstained": False if scored else None,
                    "calibrated_probabilities": None,
                    "excess_fraction_estimate": 0.2 if scored else None,
                },
            },
        }


def step_event(run_id: str, step_id: str, sequence: int, state: str) -> dict:
    return {
        "record_type": "step_event",
        "run_id": run_id,
        "event_id": str(uuid4()),
        "step_id": step_id,
        "sequence": sequence,
        "state": state,
    }


class FakeAgent:
    """An agent run scripted against the proxy: one action per process poll, then its exit.

    It registers a run (at once when `register_at_start`), sends each step's running and
    terminal events in one batch, then closes the run with `close_state` (None: never closes).
    `interrupt` sends this process SIGTERM after registering."""

    def __init__(
        self,
        proxy: RecordingProxy,
        steps: tuple[str, ...] = ("model-call-1", "tool-1-read_file"),
        exit_code: int = 0,
        register: bool = True,
        exits: bool = True,
        terminal_state: str = "completed",
        close_state: str | None = "completed",
        register_at_start: bool = False,
        interrupt: bool = False,
    ) -> None:
        self.proxy = proxy
        self.exit_code = exit_code
        self.exits = exits
        self.log_name = "fake-agent.log"
        self.run_id: str | None = None
        self.stopped = False
        self.actions: list[Callable[[], None]] = []
        if register_at_start:
            self.register()
        elif register:
            self.actions.append(self.register)
        if register or register_at_start:
            if interrupt:
                self.actions.append(lambda: os.kill(os.getpid(), signal.SIGTERM))
            self.actions += [self.sender(step, terminal_state) for step in steps]
            if close_state is not None:
                self.actions.append(lambda: self.close(close_state))

    def close(self, state: str) -> None:
        change = {"state": state, "expected_revision": 1, "reason": None}
        answer = self.proxy.handle(
            "POST", f"/v1/live/runs/{self.run_id}/state", json.dumps(change).encode()
        )
        assert answer.status == 200

    def register(self) -> None:
        answer = self.proxy.handle("POST", "/v1/live/runs", b"{}")
        self.run_id = json.loads(answer.body)["run_id"]

    def sender(self, step_id: str, state: str) -> Callable[[], None]:
        def send() -> None:
            assert self.run_id is not None
            batch = {
                "records": [
                    step_event(self.run_id, step_id, 1, "running"),
                    step_event(self.run_id, step_id, 2, state),
                ]
            }
            answer = self.proxy.handle(
                "POST", f"/v1/live/runs/{self.run_id}/records", json.dumps(batch).encode()
            )
            assert answer.status == 200

        return send

    def poll(self) -> int | None:
        if self.actions:
            self.actions.pop(0)()
            return None
        return self.exit_code if self.exits else None

    def stop(self) -> int:
        self.stopped = True
        return -15


class FakeLauncher:
    """Serves the proxy without a socket and starts one scripted agent per declared run."""

    def __init__(self, scripts: dict[int, dict] | None = None) -> None:
        self.scripts = scripts or {}
        self.proxy: RecordingProxy | None = None
        self.started: list[tuple[int, str, str]] = []
        self.agents: list[FakeAgent] = []

    @contextmanager
    def serve(self, proxy: RecordingProxy) -> Iterator[str]:
        self.proxy = proxy
        yield "http://proxy.invalid"

    def __call__(self, index: int, task: str, api_url: str) -> FakeAgent:
        assert self.proxy is not None
        self.started.append((index, task, api_url))
        agent = FakeAgent(self.proxy, **self.scripts.get(index, {}))
        self.agents.append(agent)
        return agent


def settings(**changes: object) -> Settings:
    values: dict = {
        "base_url": "http://stub.invalid",
        "tasks": ("fix-mean-empty", "fix-slug-case"),
        "runs_per_task": 2,
        "poll_interval_seconds": 2.0,
        "visible_timeout_seconds": 60.0,
        "agent_timeout_seconds": 720.0,
        "agent_command": ("agent", "run", "--model-backend", "vllm"),
    } | changes
    return Settings(**values)


def measure(
    stub: StubLiveApi,
    launcher: FakeLauncher,
    clock: FakeClock | None = None,
    expected: dict[str, str] = IDENTITY,
    limit: LatencyLimit | None = None,
    **changes: object,
) -> dict:
    clock = clock or FakeClock()
    return measure_agent_runs(
        settings(**changes),
        dict(PAIR),
        dict(expected),
        api=stub,
        forward=stub.forward,
        launch=launcher,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
        serve=launcher.serve,
        limit=limit,
    )


def test_each_terminal_step_is_timed_from_its_forwarded_request_to_the_poll_showing_it() -> None:
    stub, launcher = StubLiveApi(), FakeLauncher()

    report = measure(stub, launcher)

    assert report["status"] == "completed"
    assert report["synthetic_workload"] is False
    assert report["workload"]["kind"] == "real-agent-runs"
    # Round-robin order, one run at a time, each told to report through the proxy.
    order = ["fix-mean-empty", "fix-slug-case", "fix-mean-empty", "fix-slug-case"]
    assert report["workload"]["run_order"] == order
    assert launcher.started == [(i, task, "http://proxy.invalid") for i, task in enumerate(order)]
    # Two terminal steps per run; the running events are not steps to time.
    assert report["steps"] == 8 == len(report["per_step"])
    assert report["terminal_states"] == {"completed": 8}
    latencies = [step["client_latency_seconds"] for step in report["per_step"]]
    # The fixed-rate poll after the terminal request shows each row: one interval, give or take
    # the fake clock's read steps.
    assert all(1.99 <= latency <= 2.02 for latency in latencies)
    assert report["client_latency_seconds"]["count"] == 8
    assert report["server_side_seconds"] == {"count": 8, "p50": 0.04, "p95": 0.04, "max": 0.04}
    assert report["steps_never_visible"] == {"count": 0, "step_ids": []}
    assert report["p95_within_limit"] is True
    assert report["model_outcomes"] == {"predicted": 8}
    assert report["feature_versions_seen"] == ["step-features-v2"]
    assert report["serving_key_changed"] is False
    assert report["model_states_seen"] == ["ready_not_promoted"]
    assert report["pair"] == PAIR | {"identity": IDENTITY, "served_identity_matches": True}
    assert [run["exit_code"] for run in report["agent_runs"]] == [0, 0, 0, 0]
    assert all(len(run["run_ids"]) == 1 for run in report["agent_runs"])
    assert {step["task"] for step in report["per_step"]} == set(order)
    assert all(step["terminal_disposition"] == "applied" for step in report["per_step"])
    assert report["proxy"] == {"unparsed_bodies": 0, "upstream_errors": 0}
    assert report["poll_spacing_seconds"]["max"] < 2.1
    assert "does not change any promotion state" in report["note"]
    json.dumps(report, allow_nan=False)


RUNS_FOR_GATE = 8  # 2 tasks x 8 runs x 2 terminal steps = 32


def test_the_promotion_gate_counts_a_completed_report_only_for_the_measured_pair(
    tmp_path: Path,
) -> None:
    gates = pytest.importorskip("agentwatch_model.evidence_gates")
    contract_module = pytest.importorskip("agentwatch_model.contract")
    contract = contract_module.load_contract(contract_module.DEFAULT_CONTRACT)
    path = tmp_path / "latency.json"
    # Enough runs for the gate's minimum of 30 measured steps.
    report = measure(StubLiveApi(), FakeLauncher(), runs_per_task=RUNS_FOR_GATE)
    path.write_text(json.dumps(report, indent=2))
    evidence = gates.LatencyEvidence(path, hashlib.sha256(path.read_bytes()).hexdigest())
    # The served-identity fields the gate compares with the evaluated pair.
    gated_fields = (
        "training_version",
        "calibration_version",
        "classifier_sha256",
        "regressor_sha256",
    )
    gated = {key: IDENTITY[key] for key in gated_fields}

    passed = gates.latency_gate(contract, evidence, gated)
    other = gates.latency_gate(contract, evidence, gated | {"regressor_sha256": "f" * 64})

    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["steps_measured"] == report["steps"] >= gates.MIN_LATENCY_STEPS
    assert other["outcome"] == "not_evaluated"


def test_a_report_naming_the_kept_v5_contract_counts_for_a_v5_calibration_only(
    tmp_path: Path,
) -> None:
    """A split-v5 pair is calibrated under evaluation-contract-v5.toml, so its session names v5."""
    gates = pytest.importorskip("agentwatch_model.evidence_gates")
    contract_module = pytest.importorskip("agentwatch_model.contract")
    v5 = contract_module.load_contract(V5_CONTRACT)
    live = contract_module.load_contract(contract_module.DEFAULT_CONTRACT)
    assert (v5.version, live.version) == ("eval-contract-v5", "eval-contract-v7")
    gated = {
        key: IDENTITY[key]
        for key in ("training_version", "calibration_version", "classifier_sha256")
    }

    def judged(report: dict, contract) -> dict:
        path = tmp_path / f"{len(list(tmp_path.iterdir()))}.json"
        path.write_text(json.dumps(report, indent=2))
        evidence = gates.LatencyEvidence(path, hashlib.sha256(path.read_bytes()).hexdigest())
        return gates.latency_gate(contract, evidence, gated)

    kept = measure(
        StubLiveApi(),
        FakeLauncher(),
        limit=load_latency_limit(V5_CONTRACT),
        runs_per_task=RUNS_FOR_GATE,
    )
    default = measure(StubLiveApi(), FakeLauncher(), runs_per_task=RUNS_FOR_GATE)

    assert "(eval-contract-v5)" in kept["limit_source"]
    assert "(eval-contract-v7)" in default["limit_source"]
    passed = judged(kept, v5)
    assert passed["outcome"] == "pass", passed.get("reason")
    for report, contract in ((kept, live), (default, v5)):
        refused = judged(report, contract)
        assert refused["outcome"] == "not_evaluated"
        assert f"does not name {contract.version}" in refused["reason"]


def test_a_step_never_visible_is_counted_and_makes_the_result_inconclusive() -> None:
    stub = StubLiveApi(hidden=frozenset({"tool-1-read_file"}))
    clock = FakeClock()

    report = measure(stub, FakeLauncher(), clock, runs_per_task=1, tasks=("fix-mean-empty",))

    assert report["status"] == "completed"
    never = report["steps_never_visible"]
    assert never["count"] == 1 and never["step_ids"][0].endswith("/tool-1-read_file")
    assert report["steps"] == 2
    assert report["client_latency_seconds"]["count"] == 1
    assert report["p95_within_limit"] is None
    hidden = [step for step in report["per_step"] if step["step_id"] == "tool-1-read_file"]
    assert hidden[0]["visible"] is False and hidden[0]["client_latency_seconds"] is None
    # The session waited out the visible timeout before finishing.
    assert clock.now - 100.0 >= 60.0


class StubWithUnsentRow(StubLiveApi):
    """Also shows, in every run, a row for a step whose terminal event never went through the
    proxy, as if the worker had attributed a step the tool could not see sent."""

    def __call__(self, method: str, path: str, payload: bytes | None) -> bytes:
        attributions = ATTRIBUTIONS.fullmatch(path.split("?", 1)[0])
        if attributions:
            run_id = attributions.group(1)
            if all(row["record"]["step_id"] != "unsent-step" for row in self.rows[run_id]):
                row = self.row(run_id, "unsent-step", "completed", len(self.rows[run_id]) + 1)
                self.rows[run_id].append(row)
        return super().__call__(method, path, payload)


def test_a_row_for_a_step_never_seen_sent_makes_the_result_inconclusive() -> None:
    report = measure(StubWithUnsentRow(), FakeLauncher(), runs_per_task=1)

    assert report["status"] == "completed"
    run_ids = [run["run_ids"][0] for run in report["agent_runs"]]
    assert report["rows_without_terminal_sent"] == sorted(f"{run}/unsent-step" for run in run_ids)
    # Every step the proxy saw was visible, but a step may be missing from the p95.
    assert report["steps_never_visible"]["count"] == 0
    assert report["client_latency_seconds"]["p95"] is not None
    assert report["p95_within_limit"] is None


class LauncherWithUnreadableBatch(FakeLauncher):
    """Each agent also sends one records body the proxy cannot parse, before closing its run."""

    def __call__(self, index: int, task: str, api_url: str) -> FakeAgent:
        agent = super().__call__(index, task, api_url)

        def unreadable() -> None:
            path = f"/v1/live/runs/{agent.run_id}/records"
            assert agent.proxy.handle("POST", path, b"{not json").status == 422

        agent.actions.insert(len(agent.actions) - 1, unreadable)
        return agent


def test_a_body_the_proxy_cannot_parse_makes_the_result_inconclusive() -> None:
    report = measure(StubLiveApi(), LauncherWithUnreadableBatch(), runs_per_task=1)

    assert report["status"] == "completed"
    assert report["proxy"]["unparsed_bodies"] == 2
    assert report["rows_without_terminal_sent"] == []
    assert report["steps_never_visible"]["count"] == 0
    assert report["p95_within_limit"] is None


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ({"exit_code": 3}, "exited with code 3"),
        ({"exits": False}, "outlived its 720 s timeout"),
        ({"register": False}, "registered no live run"),
    ],
)
def test_an_agent_run_that_does_not_deliver_stops_the_session_and_is_reported_failed(
    script: dict, message: str
) -> None:
    launcher = FakeLauncher({1: script})

    with pytest.raises(MeasurementAborted) as aborted:
        measure(StubLiveApi(), launcher)

    report = aborted.value.report
    assert report["status"] == "failed"
    assert report["error"]["type"] == "AgentRunFailed"
    assert message in report["error"]["message"]
    assert report["p95_within_limit"] is None
    # The failed run is the last one started; the first run's steps are kept.
    assert [index for index, _, _ in launcher.started] == [0, 1]
    assert len(report["agent_runs"]) == 2
    [first_run] = report["agent_runs"][0]["run_ids"]
    kept = [step for step in report["per_step"] if step["run_id"] == first_run]
    assert len(kept) == 2 and all(step["visible"] for step in kept)
    assert report["steps_completed"] >= 2
    assert len(report["per_step"]) == report["steps"]
    if script == {"exits": False}:
        assert launcher.agents[1].stopped
        assert report["agent_runs"][1]["timed_out"] is True


def test_a_failed_poll_is_retried_at_the_next_tick_and_counted() -> None:
    stub = StubLiveApi()
    launcher = FakeLauncher()
    clock = FakeClock()
    failed: list[str] = []

    def read_failing_once(method: str, path: str, payload: bytes | None) -> bytes:
        # The read that would first show the first terminal step fails, once.
        if "/attributions" in path and any(stub.terminal.values()) and not failed:
            failed.append(path)
            raise ConnectionResetError("worker restarted")
        return stub(method, path, payload)

    report = measure_agent_runs(
        settings(runs_per_task=1, tasks=("fix-mean-empty",)),
        dict(PAIR),
        dict(IDENTITY),
        api=read_failing_once,
        forward=stub.forward,
        launch=launcher,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
        serve=launcher.serve,
    )

    assert report["status"] == "completed"
    assert report["failed_polls"]["count"] == 1
    assert report["failed_polls"]["first"][0]["type"] == "ConnectionResetError"
    first = report["per_step"][0]
    # The missed tick costs one more interval: the next poll showed it.
    assert 3.99 <= first["client_latency_seconds"] <= 4.03
    assert report["steps_never_visible"]["count"] == 0


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (model_status(IDENTITY | {"classifier_sha256": "f" * 64}), "classifier_sha256"),
        (model_status(None, state="not_configured"), "serves no model pair"),
        (model_status(IDENTITY, state="not_promoted_refused"), "serves no model pair"),
    ],
)
def test_the_preflight_refuses_a_worker_serving_another_pair_or_none(
    status: dict, message: str
) -> None:
    launcher = FakeLauncher()

    with pytest.raises(NotStarted, match=message):
        measure(StubLiveApi(status=status), launcher)

    assert launcher.started == [] and launcher.proxy is None


def test_the_proxy_keeps_the_first_forwarding_time_of_a_retried_terminal_event() -> None:
    stub = StubLiveApi()
    clock = FakeClock()
    attempts: list[int] = []

    def forward_failing_once(method: str, path: str, body: bytes | None) -> Forwarded:
        if "/records" in path and not attempts:
            attempts.append(1)
            raise ConnectionRefusedError("worker restarting")
        return stub.forward(method, path, body)

    proxy = RecordingProxy(forward_failing_once, clock)
    run_id = json.loads(proxy.handle("POST", "/v1/live/runs", b"{}").body)["run_id"]
    batch = json.dumps({"records": [step_event(run_id, "model-call-1", 2, "completed")]}).encode()

    refused = proxy.handle("POST", f"/v1/live/runs/{run_id}/records", batch)
    first = proxy.terminal_sends()[(run_id, "model-call-1")]
    clock.sleep(1.0)
    delivered = proxy.handle("POST", f"/v1/live/runs/{run_id}/records", batch)

    assert refused.status == 502 and "could not reach" in json.loads(refused.body)["detail"]
    assert delivered.status == 200
    send = proxy.terminal_sends()[(run_id, "model-call-1")]
    assert send.sent_at == first.sent_at
    assert send.disposition == "applied"
    assert proxy.upstream_errors == 1
    assert proxy.registered_runs() == [run_id]


def test_the_proxy_forwards_refusals_and_unreadable_bodies_unchanged() -> None:
    stub = StubLiveApi()
    proxy = RecordingProxy(stub.forward, FakeClock())
    unknown = str(uuid4())
    batch = json.dumps({"records": [step_event(unknown, "step", 2, "completed")]}).encode()

    refused = proxy.handle("POST", f"/v1/live/runs/{unknown}/records", batch)

    assert refused.status == 404 and json.loads(refused.body) == {"detail": "Unknown run"}
    # Noted as sent (it was), but never acknowledged.
    assert proxy.terminal_sends()[(unknown, "step")].disposition is None
    registered = json.loads(proxy.handle("POST", "/v1/live/runs", b"{}").body)["run_id"]
    invalid = proxy.handle("POST", f"/v1/live/runs/{registered}/records", b"not json")
    assert invalid.status == 422
    assert proxy.unparsed_bodies == 1
    assert proxy.upstream_errors == 0


def test_the_proxy_server_relays_status_and_body_over_loopback() -> None:
    answers = {
        "/v1/live/runs": reply({"detail": "Conflicting registration"}, 409),
        "/v1/policies/concurrency/coding-agent": reply({"version": 0}),
    }
    seen: list[tuple[str, str, bytes | None]] = []

    def forward(method: str, path: str, body: bytes | None) -> Forwarded:
        seen.append((method, path, body))
        return answers[path]

    with serve_proxy(RecordingProxy(forward, FakeClock())) as url:
        with urlopen(f"{url}/v1/policies/concurrency/coding-agent", timeout=5) as response:
            assert (response.status, json.loads(response.read())) == (200, {"version": 0})
        request = Request(f"{url}/v1/live/runs", data=b'{"a": 1}', method="POST")
        with pytest.raises(HTTPError) as refused:
            urlopen(request, timeout=5)
        assert refused.value.code == 409
        assert json.loads(refused.value.read()) == {"detail": "Conflicting registration"}
        refused.value.close()

    assert seen == [
        ("GET", "/v1/policies/concurrency/coding-agent", None),
        ("POST", "/v1/live/runs", b'{"a": 1}'),
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"tasks": ()},
        {"tasks": ("Fix Mean",)},
        {"tasks": ("fix-mean-empty", "fix-mean-empty")},
        {"runs_per_task": 0},
        {"runs_per_task": 51},
        {"poll_interval_seconds": 0.0},
        {"visible_timeout_seconds": float("inf")},
        {"agent_timeout_seconds": -1.0},
        {"agent_command": ()},
        {"base_url": "http://user:secret@stub.invalid"},
    ],
)
def test_invalid_settings_are_refused_before_any_request(changes: dict) -> None:
    launcher = FakeLauncher()

    with pytest.raises(ValueError):
        measure(StubLiveApi(), launcher, **changes)

    assert launcher.started == []


def main_arguments(tmp_path: Path, *command: str) -> list[str]:
    return [
        "--base-url=http://127.0.0.1:9",
        f"--candidates-dir={tmp_path / 'candidates'}",
        f"--calibration-dir={tmp_path / 'calibration'}",
        "--task=fix-mean-empty",
        "--runs-per-task=1",
        "--poll-interval-seconds=2.0",
        "--visible-timeout-seconds=60",
        "--agent-timeout-seconds=720",
        f"--output={tmp_path / 'report.json'}",
        f"--agent-log-dir={tmp_path / 'logs'}",
        "--",
        *command,
    ]


def test_main_refuses_before_any_request_and_writes_no_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_command = main_arguments(tmp_path, "agentwatch-no-such-agent-command")
    assert agent_run_latency.main(missing_command) == 2
    assert "was not found" in capsys.readouterr().err

    (tmp_path / "report.json").write_text("{}")
    assert agent_run_latency.main(main_arguments(tmp_path, "python")) == 2
    assert "Refusing to overwrite" in capsys.readouterr().err
    assert (tmp_path / "report.json").read_text() == "{}"
    assert not (tmp_path / "logs").exists()


def test_the_pair_identity_comes_from_the_worker_loader(tmp_path: Path) -> None:
    pair_fixtures = pytest.importorskip("pair_fixtures")
    served_model = pytest.importorskip("agentwatch_attribution.served_model")
    candidates, calibration = pair_fixtures.write_synthetic_pair(tmp_path)

    identity = pair_identity(candidates, calibration)

    loaded = served_model.load_served_model(candidates, calibration).identity
    assert identity == {name: getattr(loaded, name) for name in identity}
    assert set(identity) == set(agent_run_latency.PAIR_IDENTITY_FIELDS)
    with pytest.raises(NotStarted, match="cannot be loaded"):
        pair_identity(tmp_path / "missing", calibration)


def test_an_exit_code_alone_does_not_prove_delivery() -> None:
    # Exit 1 after the API accepted the run's close and applied every terminal event: measured.
    closed = measure(
        StubLiveApi(),
        FakeLauncher({0: {"exit_code": 1, "close_state": "failed"}}),
        runs_per_task=1,
        tasks=("fix-mean-empty",),
    )
    assert closed["status"] == "completed"
    assert closed["agent_runs"][0]["exit_code"] == 1

    # Exit 1 (or 0) without an accepted close: the session stops, as for exit 3 or 5.
    for exit_code in (1, 0):
        launcher = FakeLauncher({0: {"exit_code": exit_code, "close_state": None}})
        with pytest.raises(MeasurementAborted) as unclosed:
            measure(StubLiveApi(), launcher, runs_per_task=1, tasks=("fix-mean-empty",))
        report = unclosed.value.report
        assert report["status"] == "failed"
        assert "saw no accepted close" in report["error"]["message"]

    # Closed, but a terminal event was held `pending` and never applied.
    with pytest.raises(MeasurementAborted) as held:
        measure(
            StubLiveApi(pending=frozenset({"tool-1-read_file"})),
            FakeLauncher({0: {"exit_code": 1, "close_state": "failed"}}),
            runs_per_task=1,
            tasks=("fix-mean-empty",),
        )
    message = held.value.report["error"]["message"]
    assert "not acknowledged applied" in message and "tool-1-read_file" in message


def test_a_cut_off_response_is_a_refusal_a_502_or_a_counted_poll_never_a_traceback() -> None:
    def cut_off(method: str, path: str, payload: bytes | None) -> bytes:
        raise http.client.IncompleteRead(b"{")

    # Before measuring: refused, nothing started.
    launcher = FakeLauncher()
    with pytest.raises(NotStarted, match="IncompleteRead"):
        measure_agent_runs(
            settings(),
            dict(PAIR),
            dict(IDENTITY),
            api=cut_off,
            forward=StubLiveApi().forward,
            launch=launcher,
            serve=launcher.serve,
        )
    assert launcher.started == []

    # Through the proxy: the agent gets a 502 it retries, and the count says so.
    def forward_cut_off(method: str, path: str, body: bytes | None) -> Forwarded:
        raise http.client.IncompleteRead(b"{")

    proxy = RecordingProxy(forward_cut_off, FakeClock())
    assert proxy.handle("POST", "/v1/live/runs", b"{}").status == 502
    assert proxy.upstream_errors == 1

    # While polling: retried at the next tick and counted.
    stub = StubLiveApi()
    cuts: list[str] = []

    def poll_cut_off_once(method: str, path: str, payload: bytes | None) -> bytes:
        if "/attributions" in path and any(stub.terminal.values()) and not cuts:
            cuts.append(path)
            raise http.client.IncompleteRead(b"{")
        return stub(method, path, payload)

    launcher = FakeLauncher()
    clock = FakeClock()
    report = measure_agent_runs(
        settings(runs_per_task=1, tasks=("fix-mean-empty",)),
        dict(PAIR),
        dict(IDENTITY),
        api=poll_cut_off_once,
        forward=stub.forward,
        launch=launcher,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
        serve=launcher.serve,
    )
    assert report["status"] == "completed"
    assert report["failed_polls"]["count"] == 1
    assert report["failed_polls"]["first"][0]["type"] == "IncompleteRead"


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_sigterm_stops_the_current_agent_and_writes_a_failed_report() -> None:
    launcher = FakeLauncher({0: {"interrupt": True}})
    before = signal.getsignal(signal.SIGTERM)

    with stop_signals_raise(), pytest.raises(MeasurementAborted) as aborted:
        measure(StubLiveApi(), launcher)

    report = aborted.value.report
    assert report["status"] == "failed"
    assert report["error"] == {
        "type": "SessionInterrupted",
        "message": "Stopped by SIGTERM",
        "notes": [],
    }
    assert launcher.agents[0].stopped
    assert report["agent_runs"][0]["exit_code"] == -15
    assert [index for index, _, _ in launcher.started] == [0]
    assert signal.getsignal(signal.SIGTERM) == before


def signal_during_revision() -> dict[str, object]:
    """The report's git revision, read while a stop signal arrives (the terminal closing)."""
    os.kill(os.getpid(), signal.SIGTERM)
    return dict(REVISION)


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_a_stop_signal_while_the_completed_report_is_built_does_not_lose_it() -> None:
    stub, launcher, clock = StubLiveApi(), FakeLauncher(), FakeClock()

    with stop_signals_raise() as stop_signals:
        report = measure_agent_runs(
            settings(runs_per_task=1, tasks=("fix-mean-empty",)),
            dict(PAIR),
            dict(IDENTITY),
            api=stub,
            forward=stub.forward,
            launch=launcher,
            clock=clock,
            sleep=clock.sleep,
            revision=signal_during_revision,
            serve=launcher.serve,
            hold_stop_signals=stop_signals.hold,
        )

    assert report["status"] == "completed"
    assert report["code_revision"] == REVISION


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_a_stop_signal_while_a_failed_report_is_built_keeps_the_first_error() -> None:
    stub, launcher, clock = StubLiveApi(), FakeLauncher({0: {"exit_code": 2}}), FakeClock()

    with stop_signals_raise() as stop_signals, pytest.raises(MeasurementAborted) as aborted:
        measure_agent_runs(
            settings(runs_per_task=1, tasks=("fix-mean-empty",)),
            dict(PAIR),
            dict(IDENTITY),
            api=stub,
            forward=stub.forward,
            launch=launcher,
            clock=clock,
            sleep=clock.sleep,
            revision=signal_during_revision,
            serve=launcher.serve,
            hold_stop_signals=stop_signals.hold,
        )

    report = aborted.value.report
    assert report["status"] == "failed"
    assert report["error"]["type"] == "AgentRunFailed"
    assert report["code_revision"] == REVISION


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_only_the_first_stop_signal_interrupts_and_later_ones_are_ignored() -> None:
    before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGHUP)}

    with stop_signals_raise() as stop_signals:
        with pytest.raises(agent_run_latency.SessionInterrupted):
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(5)  # the handler interrupts this at once
        # While the agent is being stopped and the report written, more stop signals arrive.
        os.kill(os.getpid(), signal.SIGTERM)
        os.kill(os.getpid(), signal.SIGHUP)
        assert stop_signals.held

    assert {number: signal.getsignal(number) for number in before} == before


# A process that interrupts on the first stop signal, then takes a while to "write its report"
# while the rest of its process group's signals arrive, as when a terminal closes (SIGHUP to the
# group) and the wrapper also passes a signal on.
GROUP_CHILD = """
import sys, time
from agentwatch_worker.agent_run_latency import SessionInterrupted, stop_signals_raise

with stop_signals_raise():
    try:
        print("ready", flush=True)
        while True:
            time.sleep(0.01)
    except SessionInterrupted as stopped:
        time.sleep(0.5)
        print(f"report written after {stopped}", flush=True)
        sys.exit(1)
"""


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_a_process_group_signalled_twice_still_writes_its_report() -> None:
    child = subprocess.Popen(
        [sys.executable, "-c", GROUP_CHILD],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"
        os.killpg(child.pid, signal.SIGHUP)
        os.killpg(child.pid, signal.SIGTERM)
        os.killpg(child.pid, signal.SIGTERM)
        out, err = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate()

    assert child.returncode == 1, err
    assert "report written after Stopped by SIG" in out


def test_pages_read_before_a_failed_page_are_kept() -> None:
    stub = StubLiveApi()
    reads: list[str] = []

    def second_page_fails(method: str, path: str, payload: bytes | None) -> bytes:
        body = stub(method, path, payload)
        if "/attributions" not in path:
            return body
        page = json.loads(body)
        if page["attributions"] and not reads:
            # The first page with a row claims there is more; the read of the next page fails.
            reads.append("first")
            page["next_cursor"] = page["attributions"][-1]["sequence"]
            return json.dumps(page).encode()
        if reads == ["first"]:
            reads.append("failed")
            raise ConnectionResetError("worker restarted")
        return body

    launcher = FakeLauncher()
    clock = FakeClock()
    report = measure_agent_runs(
        settings(runs_per_task=1, tasks=("fix-mean-empty",)),
        dict(PAIR),
        dict(IDENTITY),
        api=second_page_fails,
        forward=stub.forward,
        launch=launcher,
        clock=clock,
        sleep=clock.sleep,
        revision=lambda: dict(REVISION),
        serve=launcher.serve,
    )

    assert report["failed_polls"]["count"] == 1
    first = report["per_step"][0]
    # Visible from the page that arrived before the failure, one interval after its request.
    assert 1.99 <= first["client_latency_seconds"] <= 2.02


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (
            f"/v1/live/runs/{uuid4()}/records",
            json.dumps(
                {"records": [{"record_type": "step_event", "state": ["completed"], "step_id": "s"}]}
            ).encode(),
        ),
        ("/v1/live/runs/" + "-" * 36 + "/records", json.dumps({"records": []}).encode()),
    ],
)
def test_an_unreadable_batch_is_counted_and_still_forwarded(path: str, body: bytes) -> None:
    forwarded: list[str] = []

    def refuse(method: str, request_path: str, request_body: bytes | None) -> Forwarded:
        forwarded.append(request_path)
        return reply({"detail": "Invalid"}, 422)

    proxy = RecordingProxy(refuse, FakeClock())

    answer = proxy.handle("POST", path, body)

    assert answer.status == 422
    assert forwarded == [path]
    assert proxy.unparsed_bodies == 1 and proxy.upstream_errors == 0
    assert proxy.terminal_sends() == {}


def test_a_run_registered_while_the_agent_starts_belongs_to_that_agent() -> None:
    launcher = FakeLauncher({0: {"register_at_start": True}})

    report = measure(StubLiveApi(), launcher, runs_per_task=1, tasks=("fix-mean-empty",))

    assert report["status"] == "completed"
    assert report["agent_runs"][0]["run_ids"] == [launcher.agents[0].run_id]
    assert report["steps"] == 2


def test_the_preflight_takes_an_18_20_or_57_input_pair_and_refuses_a_14_input_one(
    tmp_path: Path,
) -> None:
    pair_fixtures = pytest.importorskip("pair_fixtures")
    inputs = pytest.importorskip("agentwatch_attribution.inputs")
    served_inputs = {
        "v2": inputs.MODEL_INPUTS_V2,
        "v3": inputs.MODEL_INPUTS_V3,
        "v5": inputs.MODEL_INPUTS_V5,
    }
    assert {version: len(served) for version, served in served_inputs.items()} == {
        "v2": 18,
        "v3": 20,
        "v5": 57,
    }
    for version, served in served_inputs.items():
        current = pair_fixtures.write_synthetic_pair(tmp_path / version, inputs=served)
        preprocessing = json.loads((current[0] / "preprocessing.json").read_text())
        assert preprocessing["features"] == list(served)
        assert set(pair_identity(*current)) == set(agent_run_latency.PAIR_IDENTITY_FIELDS)

    older = pair_fixtures.write_synthetic_pair(tmp_path / "v1", inputs=inputs.MODEL_INPUTS_V2[:-4])
    with pytest.raises(NotStarted, match="features_mismatch"):
        pair_identity(*older)
