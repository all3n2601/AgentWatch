"""`GET /v1/live/analysis/slow-runs` and `/paths` over runs recorded through the live API.

These need PostgreSQL (`AGENTWATCH_TEST_DATABASE_URL`); each test gets its own schema.
"""

from uuid import uuid4

from agentwatch_sdk.analysis import PathReport, SlowRunReport
from agentwatch_sdk.policy import RUNNER_SERVICE_ID
from agentwatch_worker.run_analysis import MIN_GROUP_RUNS
from test_tenancy_live import RUNS, bearer

SLOW = "/v1/live/analysis/slow-runs"
PATHS = "/v1/live/analysis/paths"
SECOND = 1_000_000_000
CLOCK = "runner-clock"


def registration(task_id, model="vllm"):
    return {
        "contract_version": "live-contracts-v1",
        "request_id": str(uuid4()),
        "task_id": task_id,
        "configuration_digest": "b" * 64,
        "clock_ids": [CLOCK],
        "resources": [
            {
                "resource_id": "runner",
                "service_id": RUNNER_SERVICE_ID,
                "resource_class": "cpu_sandbox",
            },
            {"resource_id": "model", "service_id": model, "resource_class": "inference"},
        ],
    }


def revisions(
    run_id,
    task_id,
    step_id,
    step_type,
    parent,
    service,
    submitted,
    started,
    finished,
    *,
    state="completed",
    reason=None,
):
    """The queued, running and terminal revisions of one step, as a producer records them."""
    base = {
        "contract_version": "live-contracts-v1",
        "record_type": "step_event",
        "run_id": run_id,
        "task_id": task_id,
        "step_id": step_id,
        "step_type": step_type,
        "parent_step_id": parent,
        "trace_id": "c" * 32,
        "span_id": "d" * 16,
        "resource_id": None,
        "service_id": service,
        "observed_at": "2026-12-01T00:00:00Z",
        "clock_id": CLOCK,
        "submitted_tick_ns": submitted,
        "cpu_seconds": None,
        "cpu_scope": None,
    }
    queued = base | {
        "event_id": str(uuid4()),
        "sequence": 0,
        "state": "queued",
        "started_tick_ns": None,
        "finished_tick_ns": None,
        "reason": None,
    }
    if started is None:
        return [
            queued,
            base
            | {
                "event_id": str(uuid4()),
                "sequence": 1,
                "state": state,
                "started_tick_ns": None,
                "finished_tick_ns": finished,
                "reason": reason,
            },
        ]
    running = base | {
        "event_id": str(uuid4()),
        "sequence": 1,
        "state": "running",
        "started_tick_ns": started,
        "finished_tick_ns": None,
        "reason": None,
    }
    if finished is None:
        return [queued, running]
    done = base | {
        "event_id": str(uuid4()),
        "sequence": 2,
        "state": state,
        "started_tick_ns": started,
        "finished_tick_ns": finished,
        "reason": reason,
    }
    return [queued, running, done]


def record_run(
    client,
    token,
    task_id,
    *,
    model_s=1.0,
    tools=("read_file",),
    state="completed",
    model="vllm",
    refused=(),
    samples=(),
    unfinished=False,
):
    """Register a run, record a top-level step over one model call and `tools`, and close it.

    `refused` holds 1-based tool positions that fail without starting (a refused call).
    `unfinished` leaves the last tool running, so the run can only end failed.
    """
    response = client.post(RUNS, json=registration(task_id, model), headers=bearer(token))
    assert response.status_code == 201, response.text
    run_id = response.json()["run_id"]
    tick = 10 * SECOND
    records = revisions(
        run_id,
        task_id,
        "model-call-1",
        "model_call",
        "agent-run",
        model,
        tick,
        tick,
        tick + int(model_s * SECOND),
    )
    tick += int(model_s * SECOND)
    for index, name in enumerate(tools, start=1):
        is_refused = index in refused
        last = index == len(tools)
        records += revisions(
            run_id,
            task_id,
            f"tool-{index}-{name}",
            "tool",
            "agent-run",
            RUNNER_SERVICE_ID,
            tick,
            None if is_refused else tick,
            None if unfinished and last else tick + SECOND // 2,
            state="failed" if is_refused else "completed",
            reason="Rejected tool call: only one patch per file" if is_refused else None,
        )
        tick += SECOND // 2
    records += revisions(
        run_id,
        task_id,
        "agent-run",
        "other",
        None,
        None,
        10 * SECOND,
        10 * SECOND,
        None if unfinished else tick,
    )
    records += list(samples(run_id, task_id) if callable(samples) else samples)
    response = client.post(
        f"{RUNS}/{run_id}/records", json={"records": records}, headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    for revision, next_state in enumerate(("running", state)):
        change = {
            "change_id": str(uuid4()),
            "state": next_state,
            "expected_revision": revision,
            "reason": "Fixture failure" if next_state in ("failed", "cancelled") else None,
        }
        response = client.post(f"{RUNS}/{run_id}/state", json=change, headers=bearer(token))
        assert response.status_code == 200, response.text
    return run_id


def queue_counters(queue_seconds, requests):
    """vLLM queue counter readings at the start and end of a run (the server's totals)."""
    return counter_readings([(10 * SECOND, 0.0, 0.0), (12 * SECOND, queue_seconds, requests)])


def counter_readings(points):
    """vLLM queue counter readings at `(tick, queue seconds total, requests total)` points."""

    def build(run_id, task_id):
        readings = []
        for tick, seconds, count in points:
            for metric, value in (("seconds_total", seconds), ("requests_total", count)):
                readings.append(
                    {
                        "contract_version": "live-contracts-v1",
                        "record_type": "resource_sample",
                        "run_id": run_id,
                        "task_id": task_id,
                        "sample_id": str(uuid4()),
                        "resource_id": "model",
                        "service_id": "vllm",
                        "resource_class": "inference",
                        "observed_at": "2026-12-01T00:00:00Z",
                        "clock_id": CLOCK,
                        "tick_ns": tick,
                        "metric": f"inference.vllm.request_queue.{metric}.v1",
                        "unit": "seconds" if metric == "seconds_total" else "requests",
                        "value": value,
                        "availability": "measured",
                        "reason": None,
                    }
                )
        return readings

    return build


def get(client, path, token, **params):
    response = client.get(path, params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return response.json()


def record_group(client, token, task_id, count, slow_model_s=None, **options):
    ids = [record_run(client, token, task_id, **options) for _ in range(count - 1)]
    ids.append(record_run(client, token, task_id, model_s=slow_model_s or 1.0, **options))
    return ids


def test_slow_runs_are_judged_per_group_with_parts_from_ticks(auth_client, tenants):
    token = tenants.first.member_token
    ids = record_group(
        auth_client,
        token,
        "fix-a",
        MIN_GROUP_RUNS,
        slow_model_s=9.0,
        samples=queue_counters(1.0, 4.0),
    )
    record_group(auth_client, token, "fix-small", 3, slow_model_s=30.0)

    body = SlowRunReport.model_validate(get(auth_client, SLOW, token))

    assert body.rule.model_dump() == {
        "percentile": 0.95,
        "median_multiple": 2.0,
        "min_group_runs": MIN_GROUP_RUNS,
    }
    assert body.analysed_runs == MIN_GROUP_RUNS + 3
    assert body.slow_run_count == 1
    slow = body.runs[0]
    assert str(slow.run_id) == ids[-1]
    assert slow.group.task_id == "fix-a"
    assert slow.group.model_server == "vllm"
    assert slow.group.limit_setting == "No limit set"
    assert slow.run_seconds == 9.5
    assert slow.typical_seconds == 1.5
    parts = {p.part: p for p in slow.parts}
    assert parts["model"].extra_seconds == 8.0
    assert parts["tools"].seconds == 0.5
    assert slow.slowest_step is not None and slow.slowest_step.step_id == "model-call-1"
    # 1 s of queue over 4 requests, times one model call: an estimate, not a measurement.
    assert slow.estimated_model_queue is not None
    assert slow.estimated_model_queue.seconds == 0.25
    assert [(g.task_id, g.runs) for g in body.small_groups] == [("fix-small", 3)]
    assert body.small_group_runs == 3


def test_cancelled_runs_are_not_read_and_failed_runs_do_not_set_the_baseline(auth_client, tenants):
    token = tenants.first.member_token
    # Completed runs of 1.5 s; quick failures and slow cancellations around them.
    record_group(auth_client, token, "fix-a", MIN_GROUP_RUNS)
    for _ in range(3):
        record_run(auth_client, token, "fix-a", model_s=0.1, state="failed")
    record_run(auth_client, token, "fix-a", model_s=30.0, state="cancelled")
    slow_failure = record_run(auth_client, token, "fix-a", model_s=9.0, state="failed")

    body = SlowRunReport.model_validate(get(auth_client, SLOW, token))

    assert body.analysed_runs == MIN_GROUP_RUNS + 4  # the cancelled run is not read
    assert [str(run.run_id) for run in body.runs] == [slow_failure]
    assert body.runs[0].group_median_seconds == 1.5
    assert (body.runs[0].group.runs, body.runs[0].group.baseline_runs) == (
        MIN_GROUP_RUNS + 4,
        MIN_GROUP_RUNS,
    )


def test_a_queue_counter_that_went_down_during_the_run_gives_no_estimate(auth_client, tenants):
    token = tenants.first.member_token
    record_group(auth_client, token, "fix-a", MIN_GROUP_RUNS, samples=queue_counters(1.0, 4.0))
    # The server restarted between the first and last reading, so its totals began again; last
    # minus first (20 s over 15 requests) would look like a valid estimate.
    restarted = counter_readings(
        [(10 * SECOND, 10.0, 5.0), (11 * SECOND, 0.5, 1.0), (12 * SECOND, 30.0, 20.0)]
    )
    slow = record_run(auth_client, token, "fix-a", model_s=9.0, samples=restarted)

    body = SlowRunReport.model_validate(get(auth_client, SLOW, token))

    assert [str(run.run_id) for run in body.runs] == [slow]
    assert body.runs[0].estimated_model_queue is None
    assert body.estimated_model_queue is None


def test_unfinished_steps_are_untimed_not_zero(auth_client, tenants):
    token = tenants.first.member_token
    record_run(
        auth_client,
        token,
        "fix-a",
        tools=("read_file", "apply_patch"),
        state="failed",
        unfinished=True,
    )

    body = SlowRunReport.model_validate(get(auth_client, SLOW, token))

    assert body.analysed_runs == 1
    assert body.untimed_runs["no_single_top_step"] == 1
    assert body.judged_runs == 0


def test_an_empty_scope_has_no_slow_runs_and_nothing_to_compare(auth_client, tenants):
    token = tenants.second.member_token
    slow = SlowRunReport.model_validate(get(auth_client, SLOW, token))
    assert (slow.analysed_runs, slow.slow_run_count, slow.runs, slow.small_groups) == (0, 0, [], [])
    paths = PathReport.model_validate(get(auth_client, PATHS, token, task="fix-a"))
    assert paths.tasks == []
    assert paths.comparable is False
    assert paths.comparison is None


def test_members_read_only_their_enterprise_whatever_enterprise_says(auth_client, tenants):
    first = tenants.first
    record_group(auth_client, first.member_token, "fix-a", MIN_GROUP_RUNS, slow_model_s=9.0)
    record_run(auth_client, first.member_token, "fix-a", state="failed")
    forged = {"enterprise": str(first.enterprise_id)}

    for token in (tenants.second.member_token, tenants.second.key_token):
        assert get(auth_client, SLOW, token, **forged)["analysed_runs"] == 0
        assert get(auth_client, PATHS, token, task="fix-a", **forged)["tasks"] == []
    assert (
        get(auth_client, SLOW, first.member_token, enterprise="unassigned")["slow_run_count"] == 1
    )
    admin = tenants.admin_token
    assert get(auth_client, SLOW, admin, **forged)["slow_run_count"] == 1
    assert (
        get(auth_client, SLOW, admin, enterprise=str(tenants.second.enterprise_id))["analysed_runs"]
        == 0
    )
    assert get(auth_client, SLOW, admin, enterprise="unassigned")["analysed_runs"] == 0
    assert get(auth_client, PATHS, admin, task="fix-a", **forged)["comparable"] is True
    response = auth_client.get(SLOW, params={"enterprise": "not-a-uuid"}, headers=bearer(admin))
    assert response.status_code == 422


def test_analyses_need_a_credential(auth_client, tenants):
    assert auth_client.get(SLOW).status_code == 401
    assert auth_client.get(PATHS).status_code == 401


def test_paths_align_passed_and_failed_runs_and_mark_refused_steps(auth_client, tenants):
    token = tenants.first.member_token
    passed = ("search_docs", "read_file", "read_file", "apply_patch")
    failed = ("search_docs", "read_file", "apply_patch", "apply_patch")
    for _ in range(3):
        record_run(auth_client, token, "fix-b", tools=passed, model="ollama")
    for _ in range(2):
        record_run(auth_client, token, "fix-b", tools=failed, state="failed", refused=(4,))
    record_run(auth_client, token, "fix-only-passed")

    body = PathReport.model_validate(get(auth_client, PATHS, token, task="fix-b"))

    assert [(t.task_id, t.passed, t.failed) for t in body.tasks] == [
        ("fix-b", 3, 2),
        ("fix-only-passed", 1, 0),
    ]
    assert [s.model_dump() for s in body.server_outcomes] == [
        {"model_server": "ollama", "passed": 3, "failed": 0},
        {"model_server": "vllm", "passed": 0, "failed": 2},
    ]
    comparison = body.comparison
    assert comparison is not None
    assert (comparison.passed_path.runs, comparison.failed_path.runs) == (3, 2)
    refused = comparison.failed_path.steps[-1]
    assert (refused.name, refused.occurrence, refused.failed) == ("apply_patch", 2, True)
    assert refused.reason == "Rejected tool call: only one patch per file"
    assert [(r.passed, r.failed) for r in comparison.rows] == [
        (0, 0),
        (1, 1),
        (2, None),
        (3, 2),
        (None, 3),
    ]
    assert comparison.difference_rows == [2, 4]
    assert comparison.passed_path.model_servers == {"ollama": 3}
    assert comparison.failed_path.limit_settings == {"No limit set": 2}

    on_vllm = PathReport.model_validate(
        get(auth_client, PATHS, token, task="fix-b", model_server="vllm")
    )
    assert on_vllm.model_server == "vllm"
    assert on_vllm.comparable is False
    single = PathReport.model_validate(get(auth_client, PATHS, token, task="fix-only-passed"))
    assert single.comparable is False and single.comparison is None
    listing = PathReport.model_validate(get(auth_client, PATHS, token))
    assert listing.task_id is None and listing.comparison is None and len(listing.tasks) == 2


def test_path_parameters_are_validated(auth_client, tenants):
    token = tenants.first.member_token
    for params in ({"task": ""}, {"task": "x" * 129}, {"task": " "}, {"model_server": "a\x00b"}):
        response = auth_client.get(PATHS, params=params, headers=bearer(token))
        assert response.status_code == 422, params
