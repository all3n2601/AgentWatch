"""Coverage report over synthetic journals and a test-double run; never recorded evidence."""

import json
from uuid import uuid4

import pytest
from agent_test_doubles import SOLVE_MEAN, FakeGpu, ScriptedModel
from agentwatch_agent.config import RunLimits
from agentwatch_agent.coverage import CoverageError, coverage_report
from agentwatch_agent.runner import AgentRunner
from agentwatch_agent.sampling_limits import LIMITS, MET, NOT_EVALUATED, NOT_MET
from agentwatch_sdk.live import ResourceSample, StepEvent

RUN_ID = uuid4()
CLOCK = "fixture-clock"
MS = 1_000_000
GPU_UTIL = "gpu.nvml.utilization.gpu.v1"
THROTTLED = "cpu.cgroup.throttled_usec.v1"
QUEUE_TOTAL = "inference.vllm.request_queue.seconds_total.v1"
SAMPLED = {"gpu-1": "fixture device", "host-1": "fixture host"}


def step(
    step_id,
    sequence,
    state,
    submitted,
    started=None,
    finished=None,
    *,
    clock_id=CLOCK,
    resource_id="model-server-1",
    step_type="model_call",
    run_id=RUN_ID,
):
    return StepEvent(
        contract_version="live-contracts-v1",
        record_type="step_event",
        run_id=run_id,
        task_id="fixture-r1",
        event_id=uuid4(),
        step_id=step_id,
        step_type=step_type,
        parent_step_id=None,
        trace_id="a" * 32,
        span_id="b" * 16,
        resource_id=resource_id,
        service_id=None if resource_id is None else "fixture",
        sequence=sequence,
        state=state,
        observed_at="2026-10-24T00:00:00Z",
        clock_id=clock_id,
        submitted_tick_ns=submitted,
        started_tick_ns=started,
        finished_tick_ns=finished,
        cpu_seconds=None,
        cpu_scope=None,
        reason="Rejected" if state == "failed" else None,
    )


def executed(step_id, submitted, started, finished, **fields):
    return [
        step(step_id, 0, "queued", submitted, **fields),
        step(step_id, 1, "running", submitted, started, **fields),
        step(step_id, 2, "completed", submitted, started, finished, **fields),
    ]


def sample(
    tick,
    metric,
    value,
    *,
    resource="gpu-1",
    service="fixture",
    clock_id=CLOCK,
    availability="measured",
):
    unit, resource_class = {
        GPU_UTIL: ("percent", "inference"),
        THROTTLED: ("microseconds", "cpu_sandbox"),
        QUEUE_TOTAL: ("seconds", "inference"),
    }[metric]
    return ResourceSample(
        contract_version="live-contracts-v1",
        record_type="resource_sample",
        run_id=RUN_ID,
        task_id="fixture-r1",
        sample_id=uuid4(),
        resource_id=resource,
        service_id=service,
        resource_class=resource_class,
        observed_at="2026-10-24T00:00:00Z",
        clock_id=clock_id,
        tick_ns=tick,
        metric=metric,
        unit=unit,
        value=value if availability == "measured" else None,
        availability=availability,
        reason=None if availability == "measured" else "Not available in this fixture",
    )


def write_run(tmp_path, records, interval=0.1, extra_lines=(), evidence_extra=None, clocks=None):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    evidence = {
        "run_id": str(RUN_ID),
        "status": "completed",
        "task": {"task_id": "fixture-r1"},
        "configuration": {"sampling_interval_seconds": interval},
        "resource_sampling": {
            "resources": [{"resource_id": rid, "scope": scope} for rid, scope in SAMPLED.items()]
        },
    } | (evidence_extra or {})
    (run_dir / "agent-evidence.json").write_text(json.dumps(evidence))
    registration = {"clock_ids": clocks or [CLOCK], "resources": []}
    lines = [json.dumps({"kind": "registration", "payload": registration})]
    lines += [json.dumps({"kind": "record", "payload": r.model_dump(mode="json")}) for r in records]
    (run_dir / "live-journal.jsonl").write_text("\n".join([*lines, *extra_lines]) + "\n")
    return run_dir


def steps_by_id(report):
    return {entry["step_id"]: entry for entry in report["steps"]}


def only(entries, resource_id, **identity):
    """The single entry for resource_id (and any other identity fields given)."""
    matches = [
        entry
        for entry in entries
        if entry["resource_id"] == resource_id
        and all(entry[key] == value for key, value in identity.items())
    ]
    assert len(matches) == 1, matches
    return matches[0]


def test_window_includes_start_and_excludes_finish(tmp_path):
    records = [
        *executed("model-call-1", 0, 100 * MS, 400 * MS),
        sample(100 * MS, GPU_UTIL, 10),  # at start: inside
        sample(250 * MS, GPU_UTIL, 90),
        sample(400 * MS, GPU_UTIL, 50),  # at finish: outside
    ]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["model-call-1"]
    assert (entry["duration_seconds"], entry["expected_rounds"]) == (pytest.approx(0.3), 3)
    gpu = only(entry["context"], "gpu-1")
    assert (gpu["status"], gpu["rounds_in_window"]) == ("present", 2)
    assert gpu["coverage"] == pytest.approx(2 / 3)
    assert gpu["scope"] == "fixture device"
    assert gpu["measured"][GPU_UTIL] == {"measured": 2, "min": 10, "mean": 50, "max": 90}


def test_a_step_joins_only_its_own_resource(tmp_path):
    # The model server has no sample stream (its telemetry is empty, as in the service join),
    # and the GPU readings during the call are context, not a measurement of the call.
    records = [*executed("model-call-1", 0, 0, 300 * MS), sample(100 * MS, GPU_UTIL, 40)]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["model-call-1"]
    assert entry["own"] == {
        "resource_id": "model-server-1",
        "service_id": "fixture",
        "status": "empty",
    }
    assert entry["status"] == "empty"
    assert only(entry["context"], "gpu-1")["status"] == "present"


def test_the_join_needs_the_same_service_as_well_as_resource(tmp_path):
    records = [
        *executed("gpu-step", 0, 0, 300 * MS, resource_id="gpu-1"),
        sample(100 * MS, GPU_UTIL, 40, service="another-service"),
    ]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["gpu-step"]
    assert entry["own"]["status"] == "empty"
    assert only(entry["context"], "gpu-1")["service_id"] == "another-service"


def test_own_resource_status_vocabulary(tmp_path):
    records = [
        *executed("on-host", 0, 0, 300 * MS, resource_id="host-1", step_type="tool"),
        *executed("gpu-step", 400 * MS, 400 * MS, 700 * MS, resource_id="gpu-1"),
        *executed("root", 0, 0, 800 * MS, resource_id=None, step_type="other"),
        sample(100 * MS, GPU_UTIL, 5),
    ]
    by_id = steps_by_id(coverage_report(write_run(tmp_path, records)))
    # host-1 has no sample stream in this run.
    assert by_id["on-host"]["own"]["status"] == "empty"
    # gpu-1 has rounds in the domain, but none inside this window.
    assert by_id["gpu-step"]["own"]["status"] == "no_overlap"
    assert by_id["gpu-step"]["own"]["coverage"] == 0
    # A step without a resource has nothing to join: missing, as in the service join.
    assert by_id["root"]["own"] == {"status": "missing"}


def test_a_resource_under_two_services_stays_two_entries(tmp_path):
    records = [
        *executed("root", 0, 0, 300 * MS, resource_id=None, step_type="other"),
        sample(100 * MS, GPU_UTIL, 10, service="service-a"),
        sample(100 * MS, GPU_UTIL, 90, service="service-b"),
    ]
    report = coverage_report(write_run(tmp_path, records))
    context = steps_by_id(report)["root"]["context"]
    assert only(context, "gpu-1", service_id="service-a")["measured"][GPU_UTIL]["max"] == 10
    assert only(context, "gpu-1", service_id="service-b")["measured"][GPU_UTIL]["max"] == 90
    assert len(report["sampling"]) == 2


def test_intervals_are_summarized_per_clock_domain(tmp_path):
    # Ticks of two clock domains are never compared, even for one resource.
    records = [
        sample(0, GPU_UTIL, 1),
        sample(100 * MS, GPU_UTIL, 1),
        sample(5 * MS, GPU_UTIL, 1, clock_id="other-clock"),
        sample(105 * MS, GPU_UTIL, 1, clock_id="other-clock"),
    ]
    report = coverage_report(write_run(tmp_path, records, clocks=[CLOCK, "other-clock"]))
    for clock_id in (CLOCK, "other-clock"):
        entry = only(report["sampling"], "gpu-1", clock_id=clock_id)
        assert entry["sample_rounds"] == 2
        assert entry["observed_interval_max_seconds"] == pytest.approx(0.1)


def test_samples_in_another_domain_are_unaligned(tmp_path):
    records = [
        *executed("model-call-1", 0, 0, 300 * MS, resource_id="gpu-1"),
        sample(100 * MS, GPU_UTIL, 99, clock_id="other-clock"),
    ]
    run_dir = write_run(tmp_path, records, clocks=[CLOCK, "other-clock"])
    entry = steps_by_id(coverage_report(run_dir))["model-call-1"]
    assert entry["own"]["status"] == "unaligned"


def test_unregistered_clock_records_are_excluded_and_counted(tmp_path):
    records = [
        *executed("model-call-1", 0, 0, 300 * MS, resource_id="gpu-1"),
        sample(100 * MS, GPU_UTIL, 99, clock_id="never-registered"),
    ]
    report = coverage_report(write_run(tmp_path, records))
    assert report["unregistered_clock_records"] == 1
    assert steps_by_id(report)["model-call-1"]["own"]["status"] == "empty"


def test_records_of_another_run_are_refused(tmp_path):
    records = [*executed("a", 0, 0, 100 * MS, run_id=uuid4())]
    with pytest.raises(CoverageError, match="other run"):
        coverage_report(write_run(tmp_path, records))


def test_unavailable_readings_count_but_do_not_aggregate(tmp_path):
    records = [
        *executed("model-call-1", 0, 0, 300 * MS),
        sample(0, GPU_UTIL, None, availability="unsupported"),
        sample(100 * MS, GPU_UTIL, None, availability="unsupported"),
    ]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["model-call-1"]
    gpu = only(entry["context"], "gpu-1")
    assert gpu["availability"] == {GPU_UTIL: {"unsupported": 2}}
    # Never presented as an idle GPU.
    assert gpu["measured"] == {GPU_UTIL: {"measured": 0}}
    assert gpu["coverage"] == pytest.approx(2 / 3)


def test_counter_reports_increase_and_null_after_reset(tmp_path):
    records = [
        *executed("a", 0, 0, 300 * MS, resource_id="host-1", step_type="tool"),
        *executed("b", 300 * MS, 300 * MS, 600 * MS, resource_id="host-1", step_type="tool"),
        sample(0, THROTTLED, 100, resource="host-1"),
        sample(200 * MS, THROTTLED, 160, resource="host-1"),
        sample(300 * MS, THROTTLED, 500, resource="host-1"),
        sample(500 * MS, THROTTLED, 20, resource="host-1"),
    ]
    by_id = steps_by_id(coverage_report(write_run(tmp_path, records)))
    counter = by_id["a"]["own"]["measured"][THROTTLED]
    assert (counter["increase"], counter["increase_span_seconds"]) == (60, pytest.approx(0.2))
    assert by_id["b"]["own"]["measured"][THROTTLED]["increase"] is None


def test_one_counter_reading_has_no_increase_rather_than_zero(tmp_path):
    records = [
        *executed("short-tool", 0, 0, 300 * MS, resource_id="host-1", step_type="tool"),
        sample(100 * MS, THROTTLED, 5_000, resource="host-1"),
    ]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["short-tool"]
    assert entry["own"]["measured"][THROTTLED] == {
        "measured": 1,
        "increase": None,
        "increase_span_seconds": None,
    }


def test_counter_reset_inside_the_window_has_no_increase(tmp_path):
    records = [
        *executed("a", 0, 0, 400 * MS, resource_id="host-1", step_type="tool"),
        sample(0, THROTTLED, 100, resource="host-1"),
        sample(100 * MS, THROTTLED, 5, resource="host-1"),  # reset
        sample(200 * MS, THROTTLED, 300, resource="host-1"),  # climbs back above the first
    ]
    entry = steps_by_id(coverage_report(write_run(tmp_path, records)))["a"]
    assert entry["own"]["measured"][THROTTLED]["increase"] is None


def test_conflicting_records_under_one_identity_are_refused(tmp_path):
    original = sample(0, GPU_UTIL, 10)
    changed = original.model_copy(update={"value": 90.0})
    with pytest.raises(CoverageError, match="conflicting records"):
        coverage_report(write_run(tmp_path, [original, changed]))


def test_short_unexecuted_and_unsampled_steps_are_distinguished(tmp_path):
    records = [
        *executed("short", 0, 0, 50 * MS),
        step("rejected", 0, "queued", 60 * MS, resource_id=None, step_type="tool"),
        step("rejected", 1, "failed", 60 * MS, None, 60 * MS, resource_id=None, step_type="tool"),
        *executed("long", 100 * MS, 100 * MS, 900 * MS),
        sample(950 * MS, GPU_UTIL, 5),
    ]
    by_id = steps_by_id(coverage_report(write_run(tmp_path, records)))
    assert by_id["short"]["shorter_than_interval"] is True
    assert only(by_id["short"]["context"], "gpu-1")["coverage"] is None
    assert (by_id["rejected"]["status"], by_id["rejected"]["window"]) == ("missing", None)
    assert by_id["long"]["shorter_than_interval"] is False
    assert only(by_id["long"]["context"], "gpu-1")["status"] == "no_overlap"


def test_queue_is_kept_apart_from_service_time(tmp_path):
    records = [
        *executed(
            "tool-1-search_docs", 0, 2 * MS, 5 * MS, resource_id="docs-1", step_type="retrieval"
        ),
        *executed("model-call-1", 10 * MS, 11 * MS, 511 * MS),
    ]
    timings = {
        "tool_calls": [
            {
                "step_id": "tool-1-search_docs",
                "evidence": {
                    "timing": {
                        "method": "retrieval-timing-v1",
                        "service_wall_seconds": 0.001,
                        "index_queue_availability": "unsupported",
                        "index_queue_reason": "In-process synchronous index",
                    }
                },
            }
        ],
        "model_calls": [
            {
                "step_id": "model-call-1",
                "timing": {
                    "method": "ollama-request-timing-v1",
                    "server_total_seconds": 0.49,
                    "observed_queue_seconds": None,
                    "observed_queue_availability": "unavailable",
                    "observed_queue_reason": "Ollama reports no request queue wait",
                },
            }
        ],
    }
    by_id = steps_by_id(coverage_report(write_run(tmp_path, records, evidence_extra=timings)))
    search = by_id["tool-1-search_docs"]["timing"]
    assert search["dispatch_queue_seconds"] == pytest.approx(0.002)
    assert search["execution_seconds"] == pytest.approx(0.003)
    assert (search["service_seconds"], search["service_queue_seconds"]) == (0.001, None)
    assert search["service_queue_availability"] == "unsupported"
    assert search["outside_service_seconds"] == pytest.approx(0.002)
    model = by_id["model-call-1"]["timing"]
    assert model["service_queue_availability"] == "unavailable"
    assert model["outside_service_seconds"] == pytest.approx(0.01)


def admission_record(
    step_id, arrived, admitted, *, clock_id=CLOCK, outcome="admitted", span_id="b" * 16
):
    return {
        "method": "runner-admission-v1",
        "step_id": step_id,
        "span_id": span_id,
        "clock_id": clock_id,
        "outcome": outcome,
        "arrived_tick_ns": arrived,
        "admitted_tick_ns": admitted,
        "policy_version": 7,
        "limit": 1,
        "enforced": True,
    }


def admission_timing(tmp_path, admissions, configured=True, required=("model-call-1",)):
    records = executed("model-call-1", 0, 40 * MS, 90 * MS)
    extra = {
        "model_calls": [{"step_id": step_id} for step_id in required],
        "admissions": admissions,
    }
    if configured is not None:
        extra["admission"] = {"status": "configured" if configured else "not_configured"}
    report = coverage_report(write_run(tmp_path, records, evidence_extra=extra))
    return steps_by_id(report)["model-call-1"]["timing"]


def test_the_queue_splits_into_admission_wait_and_dispatch(tmp_path):
    timing = admission_timing(tmp_path, [admission_record("model-call-1", 1 * MS, 31 * MS)])
    assert timing["admission"] == "admitted"
    assert timing["queue_seconds"] == pytest.approx(0.04)
    assert timing["admission_wait_seconds"] == pytest.approx(0.03)
    assert timing["dispatch_queue_seconds"] == pytest.approx(0.01)
    assert (timing["admission_policy_version"], timing["admission_limit"]) == (7, 1)


@pytest.mark.parametrize(
    ("record", "configured", "admission", "dispatch"),
    [
        # Before agent-runner-v4 no admission existed: the whole queue is dispatch.
        (None, None, "not_recorded", 0.04),
        (None, False, "not_configured", 0.04),
        # A step that needed a permit has no record: unknown, never a zero wait.
        (None, True, "missing", None),
        # Ticks of another clock, or an impossible order, are never subtracted.
        (
            admission_record("model-call-1", 1 * MS, 2 * MS, clock_id="other"),
            True,
            "inconsistent",
            None,
        ),
        (admission_record("model-call-1", 30 * MS, 50 * MS), True, "inconsistent", None),
        # The step ID matches but the record belongs to another span: never joined.
        (
            admission_record("model-call-1", 1 * MS, 31 * MS, span_id="c" * 16),
            True,
            "inconsistent",
            None,
        ),
        (
            admission_record("model-call-1", 1 * MS, 2 * MS, outcome="cancelled"),
            True,
            "inconsistent",
            None,
        ),
    ],
)
def test_admission_evidence_that_cannot_split_the_queue_says_why(
    tmp_path, record, configured, admission, dispatch
):
    timing = admission_timing(tmp_path, [record] if record else [], configured)
    assert (timing["admission"], timing["admission_wait_seconds"]) == (admission, None)
    assert timing["dispatch_queue_seconds"] == (
        pytest.approx(dispatch) if dispatch is not None else None
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_admission_records_for_one_step_are_unusable_in_either_order(tmp_path, reverse):
    records = [
        admission_record("model-call-1", 1 * MS, 31 * MS),
        admission_record("model-call-1", 2 * MS, 10 * MS),
    ]
    timing = admission_timing(tmp_path, records[::-1] if reverse else records)
    assert (timing["admission"], timing["admission_wait_seconds"]) == ("inconsistent", None)
    assert timing["dispatch_queue_seconds"] is None


def test_a_step_that_needs_no_permit_keeps_its_whole_queue_as_dispatch(tmp_path):
    timing = admission_timing(tmp_path, [], required=())
    assert timing["admission"] == "not_required"
    assert timing["dispatch_queue_seconds"] == pytest.approx(0.04)


def test_run_level_intervals_and_unusable_lines(tmp_path):
    ticks = [0, 100, 200, 500, 600]
    records = [sample(t * MS, GPU_UTIL, 1) for t in ticks]
    # A duplicated journal line is one observation, not two.
    duplicate = json.dumps({"kind": "record", "payload": records[0].model_dump(mode="json")})
    invalid = json.dumps({"kind": "record", "payload": {"record_type": "resource_sample"}})
    run_dir = write_run(tmp_path, records, extra_lines=(duplicate, invalid, "{not json"))
    report = coverage_report(run_dir)
    gpu = only(report["sampling"], "gpu-1")
    assert gpu["sample_rounds"] == 5
    assert gpu["observed_interval_max_seconds"] == pytest.approx(0.3)
    assert (gpu["late_rounds"], gpu["missed_rounds"]) == (1, 2)
    assert report["unusable_journal_lines"] == 2


@pytest.mark.parametrize(
    "evidence",
    [
        None,
        {"configuration": {}},
        {"configuration": {"sampling_interval_seconds": 0}},
        {"configuration": {"sampling_interval_seconds": 0.1}},  # never registered: no run ID
    ],
)
def test_unusable_evidence_is_refused(tmp_path, evidence):
    run_dir = write_run(tmp_path, [])
    if evidence is None:
        (run_dir / "agent-evidence.json").unlink()
    else:
        (run_dir / "agent-evidence.json").write_text(json.dumps(evidence))
    with pytest.raises(CoverageError):
        coverage_report(run_dir)


def test_journal_without_registration_is_refused(tmp_path):
    run_dir = write_run(tmp_path, [])
    (run_dir / "live-journal.jsonl").write_text("")
    with pytest.raises(CoverageError, match="registration"):
        coverage_report(run_dir)


def test_report_covers_a_test_double_runner_run(mean_task, server, tmp_path):
    outcome = AgentRunner(
        task=mean_task,
        model=ScriptedModel(SOLVE_MEAN),
        transport=server,
        output_dir=tmp_path / "run",
        limits=RunLimits(run_timeout_seconds=60),
        sampling_interval_seconds=0.02,
        flush_interval_seconds=0.05,
        proc=tmp_path / "no-procfs",
        open_gpu=FakeGpu,
    ).run()
    report = coverage_report(outcome.evidence_path.parent)
    assert report["method"] == "coverage-v7"
    assert report["run_id"] == str(outcome.run_id)
    # Every sampled resource's final round comes at or after the last step's finish.
    assert report["final_round_evidence"] == "expected"
    last_finish = max(
        entry["window"]["finished_tick_ns"] for entry in report["steps"] if entry["window"]
    )
    assert all(entry["final_round"]["tick_ns"] >= last_finish for entry in report["sampling"])
    # Thread timing is not deterministic, so the run's length, and with it the number of
    # sampling gaps, varies by machine. Fewer gaps than the declared minimum is `not_evaluated`
    # by design (an unsampled resource is `not_met` regardless); otherwise the run is judged.
    limits = report["sampling_limits"]
    if limits["unsampled_resources"] or limits["measured_gaps"] >= LIMITS["min_measured_gaps"]:
        assert limits["verdict"] in (MET, NOT_MET)
    else:
        assert limits["verdict"] == NOT_EVALUATED
    assert report["short_steps"]["executed"] == len(
        [entry for entry in report["steps"] if entry["window"] is not None]
    )
    registered = server.only_run().registration.resources
    sampled_services = {"agentwatch-agent-runner", "nvidia-nvml"}
    assert {(e["resource_id"], e["service_id"]) for e in report["sampling"]} == {
        (r.resource_id, r.service_id) for r in registered if r.service_id in sampled_services
    }
    by_id = steps_by_id(report)
    root = by_id["agent-run"]
    assert root["window"]["clock_id"] == json.loads(outcome.evidence_path.read_text())["clock_id"]
    assert root["own"] == {"status": "missing"}
    assert all(entry["status"] == "present" for entry in root["context"])
    # Model calls run on the unsampled model server; retrieval on the unsampled docs index.
    assert by_id["model-call-1"]["own"]["status"] == "empty"
    search = by_id["tool-1-search_docs"]
    assert search["own"]["status"] == "empty"
    assert search["timing"]["service_method"] == "retrieval-timing-v1"
    assert search["timing"]["service_queue_availability"] == "unsupported"
    assert search["timing"]["service_seconds"] > 0


def test_vllm_counters_report_increases_and_its_span_supplies_the_queue(tmp_path):
    records = [
        *executed("model-call-1", 0, 0, 500 * MS, resource_id="model-server-1"),
        sample(0, QUEUE_TOTAL, 1.0, resource="model-server-1"),
        sample(400 * MS, QUEUE_TOTAL, 1.25, resource="model-server-1"),
    ]
    extra = {
        "service_sampling": {"resources": [{"resource_id": "model-server-1", "scope": "vLLM"}]},
        "model_calls": [
            {
                "step_id": "model-call-1",
                "timing": {
                    "method": "vllm-request-trace-v1",
                    "server_total_seconds": 0.45,
                    "observed_queue_seconds": 0.02,
                    "observed_queue_availability": "measured",
                    "observed_queue_reason": None,
                },
            }
        ],
    }
    report = coverage_report(write_run(tmp_path, records, evidence_extra=extra))
    entry = steps_by_id(report)["model-call-1"]
    # Server-wide: the increase covers every request finished in the window.
    assert entry["own"]["measured"][QUEUE_TOTAL]["increase"] == pytest.approx(0.25)
    assert entry["timing"]["service_queue_seconds"] == 0.02
    assert entry["timing"]["service_queue_availability"] == "measured"
    assert entry["timing"]["outside_service_seconds"] == pytest.approx(0.05)


def test_sampling_is_judged_against_the_declared_coverage_limits(tmp_path):
    on_cadence = [sample(tick * 100 * MS, GPU_UTIL, 1) for tick in range(11)] + [
        sample(tick * 100 * MS, THROTTLED, tick, resource="host-1") for tick in range(11)
    ]
    records = [
        *executed("long", 0, 0, 1000 * MS, resource_id="gpu-1", step_type="model_call"),
        *executed("short", 0, 0, 50 * MS, resource_id="gpu-1", step_type="tool"),
        step("never-ran", 0, "queued", 0),
        *on_cadence,
    ]
    report = coverage_report(write_run(tmp_path, records, interval=0.1))
    assert report["method"] == "coverage-v7"
    limits = report["sampling_limits"]
    assert limits["verdict"] == "met"
    assert limits["samplers"] == len(report["sampling"]) == 2
    assert limits["measured_gaps"] == 20 and limits["unsampled_resources"] == []
    assert limits["checks"]["interval_median"]["value"] == pytest.approx(0.1)
    assert report["short_steps"] == {"executed": 2, "shorter_than_interval": 1, "share": 0.5}
    # The fixture records no runner version, so whether a final round was due is unknown.
    assert report["final_round_evidence"] == "unknown"
    assert [entry["final_round"] for entry in report["sampling"]] == [None, None]


def v5_configuration(interval=0.1, version="agent-runner-v5"):
    return {"sampling_interval_seconds": interval, "runner_version": version}


@pytest.mark.parametrize(
    ("version", "expectation"),
    [
        ("agent-runner-v5", "expected"),
        ("agent-runner-v12", "expected"),
        ("agent-runner-v4", "not_expected"),
        ("not-a-runner", "unknown"),
    ],
)
def test_final_round_evidence_follows_the_runner_version_not_the_keys(
    tmp_path, version, expectation
):
    # A run that failed before its sampler was built has no sampling summary at all; a v5 run
    # like that must not look like one from an earlier runner.
    extra = {"configuration": v5_configuration(version=version), "resource_sampling": None}
    report = coverage_report(write_run(tmp_path, [], evidence_extra=extra))
    assert report["final_round_evidence"] == expectation


def final_tick(resource_id, tick):
    return {"resource_id": resource_id, "service_id": "fixture", "clock_id": CLOCK, "tick_ns": tick}


def test_a_final_round_is_reported_apart_from_the_sampling_cadence(tmp_path):
    on_cadence = [sample(tick * 100 * MS, GPU_UTIL, 1) for tick in range(11)] + [
        sample(tick * 100 * MS, THROTTLED, tick, resource="host-1") for tick in range(11)
    ]
    # Each sampler's final round, taken when it stopped after the last step finished.
    final = [
        sample(1030 * MS, GPU_UTIL, 1),
        sample(1040 * MS, THROTTLED, 11, resource="host-1", availability="unavailable"),
    ]
    records = [*executed("long", 0, 0, 1020 * MS, resource_id="gpu-1"), *on_cadence, *final]
    resources = [{"resource_id": rid, "scope": scope} for rid, scope in SAMPLED.items()]
    sampling = {
        "resources": resources,
        "final_round": {
            "status": "taken",
            "ticks": [final_tick("host-1", 1040 * MS), final_tick("gpu-1", 1030 * MS)],
        },
    }
    extra = {"configuration": v5_configuration(), "resource_sampling": sampling}
    report = coverage_report(write_run(tmp_path, records, evidence_extra=extra))
    assert report["final_round_evidence"] == "expected"
    gpu, host = only(report["sampling"], "gpu-1"), only(report["sampling"], "host-1")
    # Counted on the cadence, the 30 and 40 ms gaps would be early rounds.
    for entry in (gpu, host):
        assert (entry["sample_rounds"], entry["early_rounds"], entry["missed_rounds"]) == (11, 0, 0)
        assert entry["observed_interval_median_seconds"] == pytest.approx(0.1)
    assert gpu["final_round"] == {
        "tick_ns": 1030 * MS,
        "seconds_after_last_scheduled_round": pytest.approx(0.03),
    }
    assert host["final_round"]["tick_ns"] == 1040 * MS
    assert report["sampling_limits"]["verdict"] == "met"
    assert report["sampling_limits"]["measured_gaps"] == 20
    # The final reading is an ordinary reading: outside the step's [started, finished) window,
    # it is the step's first reading at or after its finish.
    assert steps_by_id(report)["long"]["own"]["rounds_in_window"] == 11


def test_a_gap_in_sampling_is_reported_as_not_met(tmp_path):
    ticks = [*range(10), *range(15, 30)]
    gapped = [sample(tick * 100 * MS, GPU_UTIL, 1) for tick in ticks] + [
        sample(tick * 100 * MS, THROTTLED, tick, resource="host-1") for tick in range(30)
    ]
    report = coverage_report(write_run(tmp_path, gapped, interval=0.1))
    limits = report["sampling_limits"]
    assert limits["verdict"] == "not_met"
    assert set(limits["failed_checks"]) == {"interval_max", "missed_fraction"}


def test_a_run_that_configured_no_probe_has_no_coverage_verdict(tmp_path):
    records = executed("long", 0, 0, 1000 * MS, resource_id="gpu-1")
    report = coverage_report(
        write_run(tmp_path, records, evidence_extra={"resource_sampling": None})
    )
    assert report["sampling_limits"]["verdict"] == "not_evaluated"


def test_a_configured_probe_that_never_sampled_makes_coverage_not_met(tmp_path):
    # Regression: only resources with samples were judged, so a silent GPU probe passed.
    host_only = [sample(tick * 100 * MS, THROTTLED, tick, resource="host-1") for tick in range(30)]
    report = coverage_report(write_run(tmp_path, host_only, interval=0.1))
    limits = report["sampling_limits"]
    assert limits["verdict"] == "not_met"
    assert limits["unsampled_resources"] == ["gpu-1"]
    assert limits["checks"]["interval_median"]["met"]
