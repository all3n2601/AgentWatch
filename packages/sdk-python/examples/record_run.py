"""Record one small run with the AgentWatch Python SDK: register, one step, finish.

    AGENTWATCH_API_URL=https://agentwatch.example.com AGENTWATCH_API_KEY=aw_live_... \
        python record_run.py --model qwen3:1.7b

The key comes from Settings > SDK keys. Before recording, the example prints which enterprise
the key records into (whoami). The step does a small real computation and records its
queue delay, wall time and process CPU time from the clocks below; it records no resource samples,
so the run has no resource-saturation evidence. The --model option is an optional label that is
recorded with the run's registration; Home groups your runs by it. Leave it out and the run is
registered with no model, and Home lists it as "No model recorded".
"""

import argparse
import os
import sys
import time
from datetime import UTC, datetime
from uuid import uuid4

from agentwatch_sdk import (
    AgentWatchAuthError,
    LiveBatch,
    LiveClient,
    RunChange,
    RunCreate,
    StepEvent,
)

CLOCK_ID = "example-monotonic-clock"
TASK_ID = "sdk-example-v1"
STEP_ID = "sum-of-squares"


def build_step_event(run_id, trace_id, span_id, sequence, state, **ticks) -> StepEvent:
    return StepEvent(
        contract_version="live-contracts-v1",
        record_type="step_event",
        run_id=run_id,
        task_id=TASK_ID,
        event_id=uuid4(),
        step_id=STEP_ID,
        step_type="other",
        parent_step_id=None,
        trace_id=trace_id,
        span_id=span_id,
        resource_id=None,
        service_id=None,
        sequence=sequence,
        state=state,
        observed_at=datetime.now(UTC),
        clock_id=CLOCK_ID,
        submitted_tick_ns=ticks["submitted"],
        started_tick_ns=ticks.get("started"),
        finished_tick_ns=ticks.get("finished"),
        cpu_seconds=ticks.get("cpu_seconds"),
        cpu_scope="process" if ticks.get("cpu_seconds") is not None else None,
        reason=None,
    )


def record_run(client: LiveClient, model: str | None) -> str:
    registration = RunCreate(
        contract_version="live-contracts-v1",
        request_id=uuid4(),  # Keep it to retry an uncertain registration with the same identity.
        task_id=TASK_ID,
        configuration_digest="0" * 64,  # A real producer hashes its settings; this has none.
        clock_ids=[CLOCK_ID],
        resources=[],
        model=model,
    )
    run_id = client.create_run(registration).run_id
    client.change_state(
        run_id,
        RunChange(change_id=uuid4(), expected_revision=0, state="running", reason=None),
    )

    # Ticks are nanoseconds on one monotonic clock, relative to when the run began.
    origin = time.monotonic_ns()
    trace_id, span_id = uuid4().hex, uuid4().hex[:16]
    submitted = time.monotonic_ns() - origin
    client.ingest(
        run_id,
        LiveBatch(
            records=[build_step_event(run_id, trace_id, span_id, 0, "queued", submitted=submitted)]
        ),
    )
    started = time.monotonic_ns() - origin
    cpu_before = time.process_time()
    sum(number * number for number in range(1_000_000))
    cpu_seconds = time.process_time() - cpu_before
    finished = time.monotonic_ns() - origin
    client.ingest(
        run_id,
        LiveBatch(
            records=[
                build_step_event(
                    run_id, trace_id, span_id, 1, "running", submitted=submitted, started=started
                ),
                build_step_event(
                    run_id,
                    trace_id,
                    span_id,
                    2,
                    "completed",
                    submitted=submitted,
                    started=started,
                    finished=finished,
                    cpu_seconds=cpu_seconds,
                ),
            ]
        ),
    )
    client.change_state(
        run_id,
        RunChange(change_id=uuid4(), expected_revision=1, state="completed", reason=None),
    )
    return str(run_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="optional model label recorded with the run")
    arguments = parser.parse_args()
    base_url = os.environ.get("AGENTWATCH_API_URL")
    if not base_url:
        print("Set AGENTWATCH_API_URL to your AgentWatch API address.", file=sys.stderr)
        return 2
    try:
        # With no api_key argument, LiveClient reads AGENTWATCH_API_KEY.
        client = LiveClient(base_url)
        identity = client.whoami()
        enterprise = (
            identity.enterprise.name if identity.enterprise else "none (runs are unassigned)"
        )
        print(f"Recording as {identity.kind}, enterprise {enterprise}")
        run_id = record_run(client, arguments.model)
    except AgentWatchAuthError as error:
        print(error, file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Invalid setting: {error}", file=sys.stderr)
        return 2
    print(f"Recorded run {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
