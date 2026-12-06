"""Optional per-step timings on terminal step events (ADR 0024): the contract, their ingestion
and the evidence mapping the runner and the dataset backfill share."""

import json
import math
from uuid import uuid4

import pytest
from agentwatch_sdk.evidence_timings import (
    DERIVED_TOLERANCE_SECONDS,
    model_call_timing,
    project_test_run_timing,
    reported_test_seconds,
    retrieval_timing,
)
from agentwatch_sdk.live import LiveBatch, StepEvent, StepEventSnapshot
from agentwatch_worker.ollama import TIMING_TOLERANCE_SECONDS, request_timing
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from test_live_api import event, post, sample, snapshot

MODEL_TIMING = {
    "prompt_tokens": 412,
    "output_tokens": 37,
    "prompt_eval_seconds": 0.21,
    "output_eval_seconds": 0.74,
    "server_load_seconds": 0.01,
    "server_total_seconds": 1.0,
    "server_unattributed_seconds": 0.04,
    "client_wall_seconds": 1.05,
    "client_outside_server_seconds": 0.05,
    "request_tick_ns": 12,
    "time_to_first_output_seconds": 0.3,
    "time_to_last_chunk_seconds": 1.02,
}
TEST_TIMING = {"subprocess_wall_seconds": 0.9, "reported_test_seconds": 0.004}
RETRIEVAL_TIMING = {"service_wall_seconds": 0.002, "service_thread_cpu_seconds": 0.0019}


def model_event(run_id, sequence=2, state="completed", **changes):
    return event(run_id, sequence, state, step_id="model-call-1", step_type="model_call") | changes


def completed_with(run_id, step_type, field, timing):
    return event(run_id, 2, "completed", step_type=step_type, **{field: timing})


@pytest.mark.parametrize(
    ("step_type", "field", "timing"),
    [
        ("model_call", "model_call_timing", MODEL_TIMING),
        ("tool", "test_run_timing", TEST_TIMING),
        ("retrieval", "retrieval_timing", RETRIEVAL_TIMING),
    ],
)
def test_each_timing_is_accepted_on_its_own_step_types_terminal_event(step_type, field, timing):
    record = completed_with(str(uuid4()), step_type, field, timing)
    parsed = StepEvent.model_validate(record)
    assert parsed.model_dump(mode="json")[field] == timing
    # A failed step that started may carry what was measured before it failed.
    failed = record | {"sequence": 2, "state": "failed", "reason": "Fixture failure"}
    assert StepEvent.model_validate(failed).model_dump(mode="json")[field] == timing


def test_an_event_without_timings_serializes_exactly_as_before():
    record = event(str(uuid4()), 2, "completed")
    dumped = StepEvent.model_validate(record).model_dump(mode="json")
    assert dumped == record
    for field in ("model_call_timing", "test_run_timing", "retrieval_timing"):
        assert field not in dumped
        assert StepEvent.model_validate(record | {field: None}).model_dump(mode="json") == record


@pytest.mark.parametrize(
    "record",
    [
        # Only a terminal event of an executed step carries a timing.
        lambda run: event(run, 1, "running", test_run_timing=TEST_TIMING),
        lambda run: event(run, 0, "queued", test_run_timing=TEST_TIMING),
        lambda run: event(run, 1, "failed", test_run_timing=TEST_TIMING),
        # Each timing only on its own step type.
        lambda run: event(run, 2, "completed", model_call_timing=MODEL_TIMING),
        lambda run: event(run, 2, "completed", step_type="retrieval", test_run_timing=TEST_TIMING),
        lambda run: event(run, 2, "completed", retrieval_timing=RETRIEVAL_TIMING),
        # The request tick is on the step's clock, inside its execution (ticks 10 to 20).
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"request_tick_ns": 9}),
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"request_tick_ns": 21}),
        # Every key is required (null when not measured), none may be added.
        lambda run: model_event(
            run, model_call_timing={k: v for k, v in MODEL_TIMING.items() if k != "output_tokens"}
        ),
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"queue_seconds": 0.1}),
        # Strict numbers: no negatives, non-finite values, booleans, strings or fractional counts.
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"output_tokens": -1}),
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"output_tokens": 1.5}),
        lambda run: model_event(run, model_call_timing=MODEL_TIMING | {"output_tokens": True}),
        lambda run: model_event(
            run, model_call_timing=MODEL_TIMING | {"server_load_seconds": float("nan")}
        ),
        lambda run: model_event(
            run, model_call_timing=MODEL_TIMING | {"client_wall_seconds": -0.1}
        ),
        lambda run: model_event(
            run, model_call_timing=MODEL_TIMING | {"time_to_first_output_seconds": "0.3"}
        ),
    ],
)
def test_misplaced_or_malformed_timings_are_rejected(record):
    with pytest.raises(ValidationError):
        StepEvent.model_validate(record(str(uuid4())))


def test_unmeasured_values_are_null_not_zero():
    unmeasured = dict.fromkeys(MODEL_TIMING)
    parsed = StepEvent.model_validate(model_event(str(uuid4()), model_call_timing=unmeasured))
    assert parsed.model_dump(mode="json")["model_call_timing"] == unmeasured


def test_ingested_timings_are_stored_and_returned(client, live):
    timed = completed_with(live, "tool", "test_run_timing", TEST_TIMING)
    response = post(client, live, event(live), event(live, 1, "running"), timed)
    assert response.status_code == 200
    view = snapshot(client, live)
    assert view["steps"][0]["event"]["test_run_timing"] == TEST_TIMING
    saved = {r["payload"]["sequence"]: r["payload"] for r in view["records"]}
    assert saved[2]["test_run_timing"] == TEST_TIMING
    assert "test_run_timing" not in saved[1]


def test_timed_terminal_event_retry_is_exact_and_a_changed_timing_conflicts(client, live):
    timed = completed_with(live, "tool", "test_run_timing", TEST_TIMING)
    assert post(client, live, event(live), event(live, 1, "running"), timed).status_code == 200
    # An exact retry is idempotent: nothing is added.
    assert post(client, live, timed).json()["added"] == 0
    # The same record ID with another timing, or without it, is a conflicting identity.
    changed = timed | {"test_run_timing": TEST_TIMING | {"subprocess_wall_seconds": 1.9}}
    assert post(client, live, changed).status_code == 409
    assert post(client, live, timed | {"test_run_timing": None}).status_code == 409
    assert snapshot(client, live)["steps"][0]["event"]["test_run_timing"] == TEST_TIMING


def test_a_rejected_timing_rolls_back_the_whole_batch(client, live):
    misplaced = event(live, 1, "running", test_run_timing=TEST_TIMING)
    assert post(client, live, event(live), sample(live), misplaced).status_code == 422
    assert snapshot(client, live)["records"] == []
    conflicting = completed_with(live, "tool", "test_run_timing", TEST_TIMING)
    assert (
        post(client, live, event(live), event(live, 1, "running"), conflicting).status_code == 200
    )
    # A batch whose second record conflicts adds nothing, the valid sample included.
    retry = conflicting | {"test_run_timing": TEST_TIMING | {"reported_test_seconds": None}}
    assert post(client, live, sample(live), retry).status_code == 409
    assert len(snapshot(client, live)["records"]) == 3


def test_history_stored_before_the_timings_existed_still_reads_and_retries(client, live):
    """No migration is needed (payloads are JSONB); rows written by an older worker, without
    the keys, read back unchanged and an older producer's exact retry stays idempotent."""
    queued, running, completed = event(live), event(live, 1, "running"), event(live, 2, "completed")
    assert post(client, live, queued, running).status_code == 200
    with client.app.state.store.connect() as conn:
        conn.execute(
            "INSERT INTO live_records(record_id,run_id,record_type,step_id,step_revision,"
            "payload,disposition) VALUES (%s,%s,'step_event',%s,2,%s,'applied')",
            (completed["event_id"], live, completed["step_id"], Jsonb(completed)),
        )
    view = snapshot(client, live)
    stored = next(r["payload"] for r in view["records"] if r["payload"]["sequence"] == 2)
    assert stored == completed
    assert StepEventSnapshot.model_validate(stored).test_run_timing is None
    assert post(client, live, completed).json()["added"] == 0


def test_batch_model_accepts_mixed_old_and_timed_events():
    run = str(uuid4())
    batch = LiveBatch.model_validate(
        {
            "records": [
                event(run),
                completed_with(run, "retrieval", "retrieval_timing", RETRIEVAL_TIMING),
            ]
        }
    )
    assert batch.records[1].retrieval_timing.service_wall_seconds == 0.002


# The evidence mapping shared by the runner (live) and the dataset backfill.

OLLAMA_CALL = {
    "request_wall_seconds": 1.05,
    "metrics": {
        "total_duration": 1_000_000_000,
        "load_duration": 10_000_000,
        "prompt_eval_count": 412,
        "prompt_eval_duration": 210_000_000,
        "eval_count": 37,
        "eval_duration": 740_000_000,
        "done_reason": "stop",
    },
    "timing": {
        "method": "ollama-request-timing-v1",
        "client_wall_seconds": 1.05,
        "server_unattributed_seconds": 0.04,
        "client_outside_server_seconds": 0.05,
    },
    "stream_timing": {
        "request_tick_ns": 12,
        "time_to_first_output_seconds": 0.3,
        "time_to_last_chunk_seconds": 1.02,
    },
}


def test_ollama_call_evidence_maps_to_every_timing_value():
    timing = model_call_timing(OLLAMA_CALL)
    assert timing is not None
    assert timing.model_dump() == pytest.approx(MODEL_TIMING)


def test_vllm_and_failed_calls_keep_unknown_server_values_null():
    # vLLM's server breakdown is joined from trace spans after the run, so a live event never
    # has it; the backfill must not use it either. Its usage counts the whole prompt, not the
    # evaluated tokens Ollama counts, so it stays in the evidence only.
    vllm = OLLAMA_CALL | {
        "metrics": {
            "vllm": {"id": "cmpl-1", "usage": {"prompt_tokens": 412, "completion_tokens": 37}}
        },
        "timing": {"method": "vllm-request-timing-v1", "server_total_seconds": 0.9},
    }
    timing = model_call_timing(vllm).model_dump()
    assert timing["server_total_seconds"] is None and timing["prompt_tokens"] is None
    assert timing["client_wall_seconds"] == 1.05 and timing["request_tick_ns"] == 12
    # A failed call has no metrics or timing, only the runner's own wall and stream timing.
    failed = {"request_wall_seconds": 0.4, "stream_timing": {"request_tick_ns": None}}
    timing = model_call_timing(failed).model_dump()
    assert timing["client_wall_seconds"] == 0.4
    assert [k for k, v in timing.items() if v is not None] == ["client_wall_seconds"]
    assert model_call_timing({}) is None


def test_a_request_the_run_stopped_waiting_for_has_no_client_wall_or_last_chunk():
    # The run deadline abandoned the request: the wait so far is a lower bound on the request,
    # so the request's own wall and last chunk are unknown; what was observed stays.
    for started in (True, False):
        abandoned = {
            "request_wall_seconds": 0.3,
            "abandoned_request": started,
            "stream_timing": OLLAMA_CALL["stream_timing"],
        }
        timing = model_call_timing(abandoned).model_dump()
        assert timing["client_wall_seconds"] is None
        assert timing["time_to_last_chunk_seconds"] is None
        assert timing["time_to_first_output_seconds"] == 0.3
        assert timing["request_tick_ns"] == 12


def test_a_consistent_difference_within_the_tolerance_is_zero_not_missing():
    assert DERIVED_TOLERANCE_SECONDS == TIMING_TOLERANCE_SECONDS
    metrics = OLLAMA_CALL["metrics"] | {"total_duration": 960_000_000}  # load+prompt+eval
    wall = 0.96 - TIMING_TOLERANCE_SECONDS / 2  # the server total exceeds it within tolerance
    timing = request_timing(metrics, wall)
    assert timing["status"] == "reported"
    call = OLLAMA_CALL | {"metrics": metrics, "timing": timing, "request_wall_seconds": wall}
    mapped = model_call_timing(call).model_dump()
    assert mapped["client_outside_server_seconds"] == 0.0
    assert mapped["server_unattributed_seconds"] == pytest.approx(0.0, abs=1e-12)
    assert mapped["server_unattributed_seconds"] >= 0
    # Beyond the tolerance the request timing reports it as inconsistent, and it stays missing.
    beyond = request_timing(metrics, 0.96 - 2 * TIMING_TOLERANCE_SECONDS)
    assert beyond["status"] == "inconsistent"
    mapped = model_call_timing(call | {"timing": beyond}).model_dump()
    assert mapped["client_outside_server_seconds"] is None


@pytest.mark.parametrize("bad", [None, -1, True, "12", float("nan"), float("inf")])
def test_malformed_evidence_values_are_missing_not_zero(bad):
    call = json.loads(json.dumps(OLLAMA_CALL))
    call["metrics"]["eval_count"] = bad
    call["timing"]["client_outside_server_seconds"] = bad
    call["stream_timing"]["time_to_first_output_seconds"] = bad
    timing = model_call_timing(call).model_dump()
    assert timing["output_tokens"] is None
    assert timing["client_outside_server_seconds"] is None
    assert timing["time_to_first_output_seconds"] is None
    assert timing["prompt_tokens"] == 412


def test_counts_beyond_the_contracts_bound_or_fractional_are_missing():
    call = json.loads(json.dumps(OLLAMA_CALL))
    call["metrics"]["eval_count"] = 2**60
    call["metrics"]["prompt_eval_count"] = 412.0
    timing = model_call_timing(call).model_dump()
    assert timing["output_tokens"] is None and timing["prompt_tokens"] is None


def test_test_run_evidence_maps_wall_and_the_frameworks_own_elapsed_time():
    output = "....\n----------------------------------------------------------------------\n"
    evidence = {
        "subprocess_wall_seconds": 0.9,
        "output_tail": output + "Ran 5 tests in 0.004s\n\nOK",
    }
    assert project_test_run_timing(evidence).model_dump() == TEST_TIMING
    assert project_test_run_timing(
        {"subprocess_wall_seconds": 0.9, "output_tail": "boom"}
    ).model_dump() == {
        "subprocess_wall_seconds": 0.9,
        "reported_test_seconds": None,
    }
    assert project_test_run_timing({"outcome": "passed"}) is None


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("Ran 1 test in 0.000s\n", 0.0),
        ("Ran 12 tests in 1.5s\nRan 3 tests in 0.25s\n", 0.25),
        ("ran 3 tests in 0.25s", None),
        ("Ran 3 tests in -1s", None),
        ("", None),
        (None, None),
        (7, None),
    ],
)
def test_reported_test_seconds_reads_only_unittests_summary_line(output, expected):
    assert reported_test_seconds(output) == expected


def test_retrieval_evidence_maps_its_service_timing():
    evidence = {"timing": {"service_wall_seconds": 0.002, "service_thread_cpu_seconds": 0.0019}}
    assert retrieval_timing(evidence).model_dump() == RETRIEVAL_TIMING
    assert retrieval_timing({"timing": {"service_wall_seconds": math.inf}}) is None
    assert retrieval_timing({"path": "stats.py"}) is None
