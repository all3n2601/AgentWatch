"""Record one small synthetic run through the live API and print the model's attributions.

Run from the repository root, with the SDK installed on the fly:

    AGENTWATCH_API_URL=http://127.0.0.1:8090 \
      uv run --no-project --python 3.13 --with ./packages/sdk-python \
      python deploy/diagnostics/verify_inference.py

Against a worker in `required` mode (every deployed worker), put the worker's service token in
AGENTWATCH_API_KEY first; the SDK sends it as the bearer and never prints it. The token is never
accepted on the command line.

The run is synthetic: task and model label `submission-guide-synthetic`, made-up CPU readings. It
demonstrates the scoring path of a deployed worker and is not evidence about any real system. Use
the candidate service or a local worker: a run posted to the production worker becomes permanent
history in the production database and is counted by its drift window.

Exit codes: 0 when every step has a model outcome (`predicted` or `abstained`), 1 when a step has
none within VISIBLE_TIMEOUT_SECONDS, 2 when AGENTWATCH_API_URL is not set.
"""

import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from agentwatch_sdk import LiveBatch, LiveClient, ResourceSample, RunChange, RunCreate, StepEvent
from agentwatch_sdk.attribution import AttributionPage, ModelStatusView
from agentwatch_sdk.live import ResourceRegistration

TASK = "submission-guide-synthetic"  # marks the run as made up, never evidence
CLOCK, RESOURCE, SERVICE = "guide-clock", "guide-cpu", "guide-service"
STEPS, STEP_SECONDS, SAMPLES_PER_STEP = 3, 0.4, 4
POLL_SECONDS, VISIBLE_TIMEOUT_SECONDS = 1.0, 30.0
CLIENT_TIMEOUT_SECONDS = 60
# Outcomes that mean the served model scored the step; anything else is a missing outcome.
SCORED_OUTCOMES = ("predicted", "abstained")


class GuideClient(LiveClient):
    """The SDK client plus the two read routes it has no method for (same auth and size bounds)."""

    def model_status(self) -> ModelStatusView:
        return self._request("/v1/live/attribution/model", ModelStatusView)

    def attributions(self, run_id: UUID, after: int = 0) -> AttributionPage:
        return self._request(
            f"/v1/live/runs/{run_id}/attributions?after={after}&limit=50", AttributionPage
        )


def step_event(
    run_id: UUID,
    step_id: str,
    trace: str,
    span: str,
    sequence: int,
    state: str,
    submitted: int,
    started: int | None = None,
    finished: int | None = None,
) -> StepEvent:
    return StepEvent(
        contract_version="live-contracts-v1",
        record_type="step_event",
        run_id=run_id,
        task_id=TASK,
        event_id=uuid4(),
        step_id=step_id,
        step_type="tool",
        parent_step_id=None,
        trace_id=trace,
        span_id=span,
        resource_id=RESOURCE,
        service_id=SERVICE,
        sequence=sequence,
        state=state,
        observed_at=datetime.now(UTC),
        clock_id=CLOCK,
        submitted_tick_ns=submitted,
        started_tick_ns=started,
        finished_tick_ns=finished,
        cpu_seconds=None,
        cpu_scope=None,
        reason=None,
    )


def sample(run_id: UUID, metric: str, unit: str, tick: int, value: float) -> ResourceSample:
    return ResourceSample(
        contract_version="live-contracts-v1",
        record_type="resource_sample",
        run_id=run_id,
        task_id=TASK,
        sample_id=uuid4(),
        resource_id=RESOURCE,
        service_id=SERVICE,
        resource_class="cpu_sandbox",
        observed_at=datetime.now(UTC),
        clock_id=CLOCK,
        tick_ns=tick,
        metric=metric,
        unit=unit,
        value=value,
        availability="measured",
        reason=None,
    )


def record_run(client: GuideClient) -> UUID:
    """Register, run and complete one synthetic run of STEPS steps; return its id."""
    registration = RunCreate(
        contract_version="live-contracts-v1",
        request_id=uuid4(),
        task_id=TASK,
        configuration_digest="0" * 64,
        clock_ids=[CLOCK],
        model=TASK,
        resources=[
            ResourceRegistration(
                resource_id=RESOURCE, service_id=SERVICE, resource_class="cpu_sandbox"
            )
        ],
        sampling_interval_seconds=STEP_SECONDS / SAMPLES_PER_STEP,
    )
    run_id = client.create_run(registration).run_id
    client.change_state(
        run_id, RunChange(change_id=uuid4(), expected_revision=0, state="running", reason=None)
    )
    origin_ns = time.monotonic_ns()

    def now() -> int:
        # One monotonic clock, relative to the run's start, for every tick of the run.
        return time.monotonic_ns() - origin_ns

    for index in range(STEPS):
        step_id, trace, span = f"guide-step-{index}", uuid4().hex, uuid4().hex[:16]
        submitted = now()
        queued = step_event(run_id, step_id, trace, span, 0, "queued", submitted)
        client.ingest(run_id, LiveBatch(records=[queued]))
        started = now()
        running = step_event(run_id, step_id, trace, span, 1, "running", submitted, started)
        client.ingest(run_id, LiveBatch(records=[running]))
        readings = []
        for reading in range(SAMPLES_PER_STEP):
            time.sleep(STEP_SECONDS / SAMPLES_PER_STEP)
            tick = now()
            throttled_usec = 100.0 * (index * SAMPLES_PER_STEP + reading)
            readings.append(sample(run_id, "cpu.psi.some.avg10.v1", "percent", tick, 5.0))
            readings.append(
                sample(run_id, "cpu.cgroup.throttled_usec.v1", "microseconds", tick, throttled_usec)
            )
        finished = now()
        client.ingest(run_id, LiveBatch(records=readings))
        completed = step_event(
            run_id, step_id, trace, span, 2, "completed", submitted, started, finished
        )
        client.ingest(run_id, LiveBatch(records=[completed]))
    client.change_state(
        run_id, RunChange(change_id=uuid4(), expected_revision=1, state="completed", reason=None)
    )
    return run_id


def main(client_factory: Callable[[], GuideClient] | None = None) -> int:
    if not os.environ.get("AGENTWATCH_API_URL", "").strip():
        print("Set AGENTWATCH_API_URL to the worker address.", file=sys.stderr)
        return 2
    # The default client reads AGENTWATCH_API_URL, and AGENTWATCH_API_KEY if set.
    client = (client_factory or (lambda: GuideClient(timeout_seconds=CLIENT_TIMEOUT_SECONDS)))()
    identity = client.whoami()
    status = client.model_status()
    print(
        f"caller: {identity.kind}; model state: {status.state}; features: {status.feature_version}"
    )
    if status.identity is not None:
        print(
            f"classifier sha256: {status.identity.classifier_sha256[:16]}...  "
            f"not_promoted: {status.not_promoted}"
        )
    run_id = record_run(client)
    print(f"recorded run {run_id} ({STEPS} synthetic steps)")
    deadline, rows, cursor = time.monotonic() + VISIBLE_TIMEOUT_SECONDS, {}, 0
    while len(rows) < STEPS and time.monotonic() < deadline:
        page = client.attributions(run_id, cursor)
        for item in page.attributions:
            rows[item.record.step_id] = item
            cursor = max(cursor, item.sequence)
        if len(rows) < STEPS:
            time.sleep(POLL_SECONDS)
    for step_id, item in sorted(rows.items()):
        model = item.record.model
        print(
            f"{step_id}: rules={item.record.rules.verdict} model={model.outcome} "
            f"class={model.predicted_class} confidence={model.confidence} "
            f"missing_inputs={len(item.record.missing_inputs)} state={model.state}"
        )
    scored = [row for row in rows.values() if row.record.model.outcome in SCORED_OUTCOMES]
    if len(scored) < STEPS:
        print(f"FAILED: {len(scored)} of {STEPS} steps have a model outcome", file=sys.stderr)
        return 1
    print("OK: the served model scored every step")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
