"""Tests for deploy/diagnostics/verify_inference.py, the submission guide's inference check.

The script talks to a live worker; these tests replace the client with a recording fake, so they
need no network, worker or database. The records the script builds are real SDK models, so a
contract violation fails here rather than against a deployed service.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from agentwatch_sdk import LiveBatch, ResourceSample, RunChange, RunCreate, StepEvent

SCRIPT = Path(__file__).resolve().parents[1] / "verify_inference.py"
spec = importlib.util.spec_from_file_location("verify_inference", SCRIPT)
verify_inference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_inference)

STEPS = verify_inference.STEPS


class RecordingClient:
    """Stands in for GuideClient: records writes, answers reads from canned outcomes."""

    def __init__(self, outcomes: list[str] | None = None) -> None:
        self.run_id = uuid4()
        self.registrations: list[RunCreate] = []
        self.changes: list[RunChange] = []
        self.batches: list[LiveBatch] = []
        self.outcomes = outcomes if outcomes is not None else ["predicted"] * STEPS
        self.attribution_calls = 0

    def whoami(self) -> SimpleNamespace:
        return SimpleNamespace(kind="platform_service")

    def model_status(self) -> SimpleNamespace:
        return SimpleNamespace(
            state="ready_not_promoted",
            feature_version="step-features-v2",
            identity=SimpleNamespace(classifier_sha256="ab" * 32),
            not_promoted=True,
        )

    def create_run(self, registration: RunCreate) -> SimpleNamespace:
        self.registrations.append(registration)
        return SimpleNamespace(run_id=self.run_id)

    def change_state(self, run_id: UUID, change: RunChange) -> None:
        assert run_id == self.run_id
        self.changes.append(change)

    def ingest(self, run_id: UUID, batch: LiveBatch) -> None:
        assert run_id == self.run_id
        self.batches.append(batch)

    def attributions(self, run_id: UUID, after: int = 0) -> SimpleNamespace:
        self.attribution_calls += 1
        items = [
            SimpleNamespace(
                sequence=index + 1,
                record=SimpleNamespace(
                    step_id=f"guide-step-{index}",
                    rules=SimpleNamespace(verdict="none"),
                    missing_inputs=["a"],
                    model=SimpleNamespace(
                        outcome=outcome,
                        predicted_class="retrieval" if outcome == "predicted" else None,
                        confidence=0.9 if outcome == "predicted" else None,
                        state="ready_not_promoted",
                    ),
                ),
            )
            for index, outcome in enumerate(self.outcomes)
            if index + 1 > after
        ]
        return SimpleNamespace(attributions=items)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sampling and polling sleeps would make each test take seconds; the logic does not need them.
    monkeypatch.setattr(verify_inference.time, "sleep", lambda _seconds: None)


@pytest.fixture
def worker_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTWATCH_API_URL", "http://127.0.0.1:8090")


def test_missing_url_exits_2_before_any_request(monkeypatch, capsys) -> None:
    monkeypatch.delenv("AGENTWATCH_API_URL", raising=False)

    def never_called() -> RecordingClient:
        raise AssertionError("no client may be built without a worker address")

    assert verify_inference.main(never_called) == 2
    assert "Set AGENTWATCH_API_URL" in capsys.readouterr().err


def test_blank_url_counts_as_missing(monkeypatch) -> None:
    monkeypatch.setenv("AGENTWATCH_API_URL", "   ")
    assert verify_inference.main(RecordingClient) == 2


def test_run_is_marked_synthetic_and_follows_the_lifecycle(worker_url) -> None:
    client = RecordingClient()
    assert verify_inference.main(lambda: client) == 0

    (registration,) = client.registrations
    assert registration.task_id == registration.model == "submission-guide-synthetic"
    assert [change.state for change in client.changes] == ["running", "completed"]
    assert [change.expected_revision for change in client.changes] == [0, 1]

    events = [r for b in client.batches for r in b.records if isinstance(r, StepEvent)]
    samples = [r for b in client.batches for r in b.records if isinstance(r, ResourceSample)]
    assert len(events) == 3 * STEPS
    assert len(samples) == 2 * verify_inference.SAMPLES_PER_STEP * STEPS
    assert all(record.task_id == "submission-guide-synthetic" for record in events + samples)
    assert all(record.run_id == client.run_id for record in events + samples)


def test_each_step_is_queued_running_completed_on_one_ordered_clock(worker_url) -> None:
    client = RecordingClient()
    verify_inference.main(lambda: client)
    events = [r for b in client.batches for r in b.records if isinstance(r, StepEvent)]

    for index in range(STEPS):
        step = [event for event in events if event.step_id == f"guide-step-{index}"]
        assert [event.state for event in step] == ["queued", "running", "completed"]
        assert [event.sequence for event in step] == [0, 1, 2]
        assert len({(event.trace_id, event.span_id) for event in step}) == 1
        done = step[-1]
        assert done.submitted_tick_ns <= done.started_tick_ns <= done.finished_tick_ns
    assert {event.clock_id for event in events} == {verify_inference.CLOCK}


def test_samples_are_measured_and_throttling_is_cumulative(worker_url) -> None:
    client = RecordingClient()
    verify_inference.main(lambda: client)
    samples = [r for b in client.batches for r in b.records if isinstance(r, ResourceSample)]

    assert {sample.availability for sample in samples} == {"measured"}
    throttled = [s.value for s in samples if s.metric == "cpu.cgroup.throttled_usec.v1"]
    assert throttled == sorted(throttled)
    ticks = [sample.tick_ns for sample in samples]
    assert ticks == sorted(ticks)


def test_every_step_scored_prints_ok(worker_url, capsys) -> None:
    assert verify_inference.main(RecordingClient) == 0
    out = capsys.readouterr().out
    assert "caller: platform_service; model state: ready_not_promoted" in out
    assert out.count("model=predicted") == STEPS
    assert out.rstrip().endswith("OK: the served model scored every step")


def test_an_abstention_still_counts_as_scored(worker_url) -> None:
    client = RecordingClient(outcomes=["predicted", "abstained", "predicted"])
    assert verify_inference.main(lambda: client) == 0


def test_a_step_without_a_model_outcome_exits_1(worker_url, capsys) -> None:
    client = RecordingClient(outcomes=["predicted", "unavailable", "predicted"])
    assert verify_inference.main(lambda: client) == 1
    assert "FAILED: 2 of 3 steps have a model outcome" in capsys.readouterr().err


def test_steps_that_never_appear_exit_1_after_the_timeout(worker_url, monkeypatch) -> None:
    client = RecordingClient(outcomes=["predicted"])  # only one of three steps ever shows up
    clock = iter(range(0, 10_000, 10))
    monkeypatch.setattr(verify_inference.time, "monotonic", lambda: float(next(clock)))
    assert verify_inference.main(lambda: client) == 1
    assert client.attribution_calls >= 1


def test_guide_client_reads_the_two_routes_through_the_sdk(monkeypatch) -> None:
    calls: list[tuple[str, type]] = []
    client = verify_inference.GuideClient(base_url="http://127.0.0.1:8090")
    monkeypatch.setattr(client, "_request", lambda path, model: calls.append((path, model)))
    run_id = uuid4()

    client.model_status()
    client.attributions(run_id, after=7)

    assert calls == [
        ("/v1/live/attribution/model", verify_inference.ModelStatusView),
        (f"/v1/live/runs/{run_id}/attributions?after=7&limit=50", verify_inference.AttributionPage),
    ]
