"""Rules of the run analyses (M11 slow runs, M8 paths) on records built in memory."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from agentwatch_sdk.analysis import PathComparison, SlowRunReport
from agentwatch_worker.run_analysis import (
    MIN_GROUP_RUNS,
    NANOSECONDS_PER_SECOND,
    RunRecord,
    StepRecord,
    align_paths,
    model_queue_estimate_ns,
    model_server,
    path_comparison,
    percentile,
    run_timing,
    server_outcomes,
    slow_run_report,
    step_name,
)
from agentwatch_worker.run_analysis_store import limit_setting

SECOND = NANOSECONDS_PER_SECOND
START = datetime(2026, 12, 1, tzinfo=UTC)


def step(step_id, step_type="tool", *, submitted, started, finished, state="completed", **changes):
    values = {
        "step_id": step_id,
        "step_type": step_type,
        "state": state,
        "parent_step_id": "agent-run",
        "clock_id": "clock",
        "service_id": "vllm" if step_type == "model_call" else "runner",
        "submitted_tick_ns": submitted,
        "started_tick_ns": started,
        "finished_tick_ns": finished,
        "reason": None,
    }
    return StepRecord(**(values | changes))


def timed_steps(model_s=1.0, queue_s=0.0, tool_s=0.5, retrieval_s=0.25, gap_s=0.25):
    """A top-level step over one model call, one retrieval and one tool, in that order."""
    ticks = 1_000 * SECOND
    model = step(
        "model-call-1",
        "model_call",
        submitted=ticks,
        started=ticks + int(queue_s * SECOND),
        finished=ticks + int((queue_s + model_s) * SECOND),
    )
    after_model = model.finished_tick_ns
    retrieval = step(
        "tool-1-search_docs",
        "retrieval",
        submitted=after_model,
        started=after_model,
        finished=after_model + int(retrieval_s * SECOND),
    )
    tool = step(
        "tool-2-read_file",
        submitted=retrieval.finished_tick_ns,
        started=retrieval.finished_tick_ns,
        finished=retrieval.finished_tick_ns + int(tool_s * SECOND),
    )
    root = step(
        "agent-run",
        "other",
        submitted=ticks,
        started=ticks,
        finished=tool.finished_tick_ns + int(gap_s * SECOND),
        parent_step_id=None,
        service_id=None,
    )
    return (root, model, retrieval, tool)


def run(steps, *, task="fix-a", state="completed", limit="No limit set", day=0, counters=None):
    return RunRecord(
        run_id=uuid4(),
        task_id=task,
        state=state,
        created_at=START + timedelta(days=day),
        limit_setting=limit,
        steps=tuple(steps),
        vllm_queue_counters=counters,
    )


def report(runs):
    return SlowRunReport.model_validate(
        slow_run_report(runs, run_limit=100, truncated=False, listed_limit=50, small_group_limit=5)
    )


def test_percentile_interpolates_like_percentile_cont():
    values = list(range(1, 21))
    assert percentile(values, 0.95) == pytest.approx(19.05)
    assert percentile(values, 0.5) == pytest.approx(10.5)
    assert percentile([7], 0.95) == 7
    with pytest.raises(ValueError):
        percentile([], 0.5)


def test_parts_are_measured_from_ticks_and_add_up_to_the_run_time():
    timing = run_timing(timed_steps(model_s=2, queue_s=0.5, tool_s=0.5, retrieval_s=0.25))
    assert not isinstance(timing, str)
    assert timing.run_ns == int(3.5 * SECOND)
    assert timing.parts_ns == {
        "queue": SECOND // 2,
        "model": 2 * SECOND,
        "tools": SECOND // 2,
        "retrieval": SECOND // 4,
        "other": SECOND // 4,
    }
    assert sum(timing.parts_ns.values()) == timing.run_ns
    assert timing.model_calls == 1


def test_a_refused_step_that_never_started_counts_as_other_time():
    root, model, retrieval, tool = timed_steps()
    refused = step(
        "tool-3-rejected",
        submitted=tool.finished_tick_ns,
        started=None,
        finished=tool.finished_tick_ns + SECOND // 10,
        state="failed",
        reason="Rejected tool call",
    )
    timing = run_timing((root, model, retrieval, tool, refused))
    assert not isinstance(timing, str)
    assert timing.parts_ns["other"] == SECOND // 4
    assert timing.steps_ns["tool-3-rejected"] == ("tool", SECOND // 10)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r, m, x, t: (replace(r, finished_tick_ns=None), m, x, t), "no_single_top_step"),
        (lambda r, m, x, t: (r, m, x, t, replace(r, step_id="second-root")), "no_single_top_step"),
        (
            lambda r, m, x, t: (r, m, x, replace(t, state="running", finished_tick_ns=None)),
            "missing_ticks",
        ),
        (lambda r, m, x, t: (r, m, x, replace(t, clock_id="other-clock")), "several_clocks"),
        (
            lambda r, m, x, t: (r, m, x, replace(t, finished_tick_ns=t.finished_tick_ns + SECOND)),
            "overlapping_steps",
        ),
    ],
)
def test_runs_that_cannot_be_timed_say_why_instead_of_counting_zero(change, reason):
    assert run_timing(change(*timed_steps())) == reason


def slow_group(count=MIN_GROUP_RUNS, slow_model_s=None, task="fix-a", limit="No limit set"):
    """`count` runs of 2 s, the last with `slow_model_s` of model time instead of 1 s."""
    runs = [run(timed_steps(), task=task, limit=limit, day=i) for i in range(count - 1)]
    runs.append(run(timed_steps(model_s=slow_model_s or 1.0), task=task, limit=limit))
    return runs


def test_a_run_above_the_95th_percentile_and_twice_the_median_is_unusually_slow():
    runs = slow_group(slow_model_s=9.0)
    body = report(runs)

    assert body.slow_run_count == 1
    assert body.judged_runs == MIN_GROUP_RUNS
    slow = body.runs[0]
    assert slow.run_id == runs[-1].run_id
    assert slow.run_seconds == pytest.approx(10.0)
    assert slow.typical_seconds == pytest.approx(2.0)
    assert slow.extra_seconds == pytest.approx(8.0)
    assert {p.part: p.extra_seconds for p in slow.parts} == pytest.approx(
        {"queue": 0, "model": 8.0, "tools": 0, "retrieval": 0, "other": 0}
    )
    assert slow.group.model_dump() == {
        "task_id": "fix-a",
        "model_server": "vllm",
        "limit_setting": "No limit set",
        "runs": MIN_GROUP_RUNS,
        "baseline_runs": MIN_GROUP_RUNS,
    }
    assert slow.slowest_step is not None
    assert slow.slowest_step.step_id == "model-call-1"
    assert slow.slowest_step.typical_seconds == pytest.approx(1.0)
    assert {p.part: p.extra_seconds for p in body.extra_by_part}["model"] == pytest.approx(8.0)


def test_a_run_above_the_95th_percentile_but_under_twice_the_median_is_not_slow():
    # 3.5 s against a 2 s median: above every other run, but not more than twice the median.
    body = report(slow_group(slow_model_s=2.5))
    assert body.slow_run_count == 0
    assert body.runs == []


def test_groups_below_the_minimum_are_too_small_to_judge():
    body = report(slow_group(count=MIN_GROUP_RUNS - 1, slow_model_s=50.0))

    assert body.slow_run_count == 0
    assert body.judged_runs == 0
    assert body.small_group_runs == MIN_GROUP_RUNS - 1
    assert [g.runs for g in body.small_groups] == [MIN_GROUP_RUNS - 1]


def quick_failures(count, task="fix-a"):
    """`count` failed runs of 0.25 s, such as runs that gave up early."""
    steps = timed_steps(model_s=0.1, tool_s=0.05, retrieval_s=0.05, gap_s=0.05)
    return [run(steps, task=task, state="failed", day=i) for i in range(count)]


def test_quick_failures_do_not_lower_the_baseline_that_completed_runs_are_judged_against():
    # 3.5 s against completed runs of 2 s is not twice their median. With the 20 quick
    # failures in the baseline the median would be 1.125 s, and this run would be called slow.
    runs = slow_group(slow_model_s=2.5) + quick_failures(MIN_GROUP_RUNS)
    body = report(runs)

    assert body.slow_run_count == 0
    assert body.judged_runs == 2 * MIN_GROUP_RUNS
    assert body.judged_groups == 1


def test_a_failed_run_is_judged_against_the_completed_runs_of_its_group():
    slow_failure = run(timed_steps(model_s=9.0), state="failed")
    body = report(slow_group() + quick_failures(5) + [slow_failure])

    assert body.slow_run_count == 1
    slow = body.runs[0]
    assert (slow.run_id, slow.state) == (slow_failure.run_id, "failed")
    assert slow.group_median_seconds == pytest.approx(2.0)
    assert slow.typical_seconds == pytest.approx(2.0)
    assert (slow.group.runs, slow.group.baseline_runs) == (MIN_GROUP_RUNS + 6, MIN_GROUP_RUNS)


def test_a_group_needs_the_minimum_of_completed_runs_however_many_failed():
    runs = slow_group(count=MIN_GROUP_RUNS - 1, slow_model_s=50.0) + quick_failures(10)
    body = report(runs)

    assert body.judged_runs == 0
    assert body.small_group_runs == MIN_GROUP_RUNS - 1 + 10
    assert [(g.runs, g.baseline_runs) for g in body.small_groups] == [
        (MIN_GROUP_RUNS + 9, MIN_GROUP_RUNS - 1)
    ]


def test_cancelled_runs_are_not_given_to_the_slow_run_report():
    with pytest.raises(ValueError, match="cancelled"):
        report(slow_group() + [run(timed_steps(), state="cancelled")])


def test_groups_split_by_limit_setting_and_unrecorded_settings_group_by_task():
    runs = slow_group(slow_model_s=9.0, limit=None) + slow_group(count=5, limit="Limits turned off")
    body = report(runs)

    assert body.slow_run_count == 1
    assert body.runs[0].group.limit_setting is None
    assert [g.limit_setting for g in body.small_groups] == ["Limits turned off"]


def test_untimed_runs_are_counted_by_reason_and_never_judged():
    root, model, retrieval, tool = timed_steps()
    unfinished = replace(tool, state="running", finished_tick_ns=None)
    runs = slow_group(slow_model_s=9.0) + [
        run((root, model, retrieval, unfinished), state="failed")
    ]
    body = report(runs)

    assert body.untimed_runs["missing_ticks"] == 1
    assert body.analysed_runs == MIN_GROUP_RUNS + 1
    assert body.judged_runs == MIN_GROUP_RUNS


def test_an_empty_scope_reports_nothing_slow():
    body = report([])
    assert body.slow_run_count == 0
    assert body.extra_seconds == 0
    assert body.estimated_model_queue is None
    assert body.runs == []


def test_the_vllm_queue_estimate_is_capped_at_model_time_and_absent_without_counters():
    runs = slow_group(slow_model_s=9.0)
    counted = [replace(r, vllm_queue_counters=(2.0, 4.0)) for r in runs[:-1]]
    counted.append(replace(runs[-1], vllm_queue_counters=(100.0, 1.0)))
    body = report(counted)

    estimate = body.runs[0].estimated_model_queue
    assert estimate is not None
    assert estimate.seconds == pytest.approx(9.0)  # 100 s per request, capped at 9 s of model time
    assert estimate.typical_seconds == pytest.approx(0.5)
    assert body.estimated_model_queue is not None
    assert body.estimated_model_queue.runs == 1
    assert report(runs).runs[0].estimated_model_queue is None
    timing = run_timing(timed_steps())
    assert not isinstance(timing, str)
    assert model_queue_estimate_ns(runs[0], timing) is None


def test_model_server_comes_from_the_model_calls():
    steps = timed_steps()
    assert model_server(steps) == "vllm"
    assert model_server(steps[:1] + steps[2:]) is None


@pytest.mark.parametrize(
    ("policies", "label"),
    [
        ([], None),
        ([{"version": 0, "action": None, "limits": None}], "No limit set"),
        ([{"version": 3, "action": "disable", "limits": {}}], "Limits turned off"),
        (
            [{"version": 4, "action": "set", "limits": {"inference_requests": 1}}],
            "Inference requests limited to 1",
        ),
        (
            [
                {"version": 1, "action": "set", "limits": {}},
                {"version": 2, "action": "disable", "limits": {}},
            ],
            "Limit changed while the run was open",
        ),
    ],
)
def test_limit_settings_in_plain_words(policies, label):
    assert limit_setting(policies) == label


# ------------------------------------------------------------------------------ paths (M8)


def path_run(names, *, state="completed", server="vllm", failed=(), day=0, reason="Refused"):
    """A run whose top-level step holds one model call then `names` in order."""
    ticks = 1_000 * SECOND
    steps = [
        step(
            "agent-run",
            "other",
            submitted=ticks,
            started=ticks,
            finished=ticks + 100 * SECOND,
            parent_step_id=None,
            service_id=None,
        ),
        step(
            "model-call-1",
            "model_call",
            submitted=ticks,
            started=ticks,
            finished=ticks + SECOND,
            service_id=server,
        ),
    ]
    for index, name in enumerate(names, start=1):
        at = ticks + (index + 1) * SECOND
        is_failed = index in failed
        steps.append(
            step(
                name if name.startswith("verify") else f"tool-{index}-{name}",
                "retrieval" if name == "search_docs" else "tool",
                submitted=at,
                started=None if is_failed else at,
                finished=at + 1,
                state="failed" if is_failed else "completed",
                reason=reason if is_failed else None,
            )
        )
    return run(steps, task="fix-window-count", state=state, day=day)


def compare(runs, server=None):
    body = path_comparison("fix-window-count", runs, 10, server)
    return None if body is None else PathComparison.model_validate(body)


def test_step_names_come_from_the_tool_or_the_step_id():
    assert step_name("tool-12-read_file") == "read_file"
    assert step_name("verify-tests") == "verify-tests"
    assert step_name("model-call-3") == "model-call"


def test_alignment_puts_the_same_step_on_the_same_row_and_marks_skips():
    a = [
        ("search", "retrieval", False),
        ("read", "tool", False),
        ("read", "tool", False),
        ("patch", "tool", False),
    ]
    b = [
        ("search", "retrieval", False),
        ("read", "tool", False),
        ("patch", "tool", False),
        ("test", "tool", False),
    ]
    assert align_paths(a, b) == [(0, 0), (1, 1), (2, None), (3, 2), (None, 3)]
    assert align_paths([], b[:1]) == [(None, 0)]


def test_most_common_passed_and_failed_paths_are_aligned_with_their_differences():
    passed = ["search_docs", "read_file", "read_file", "apply_patch", "verify-tests"]
    failed = ["search_docs", "read_file", "apply_patch", "run_tests", "verify-tests"]
    runs = [path_run(passed, day=i) for i in range(3)]
    runs += [path_run(failed, state="failed", server="ollama", day=5 + i) for i in range(2)]
    runs += [path_run(failed[:-1], state="failed", server="ollama")]  # a rarer failed variant
    runs += [path_run(passed, state="cancelled")]  # not an outcome
    body = compare(runs)

    assert body is not None
    assert (body.passed_runs, body.failed_runs) == (3, 3)
    assert body.passed_path.runs == 3
    assert body.failed_path.runs == 2
    assert [(s.name, s.occurrence) for s in body.passed_path.steps][1:3] == [
        ("read_file", 1),
        ("read_file", 2),
    ]
    assert [(r.passed, r.failed) for r in body.rows] == [
        (0, 0),
        (1, 1),
        (2, None),
        (3, 2),
        (None, 3),
        (4, 4),
    ]
    assert body.difference_rows == [2, 4]
    assert body.passed_path.model_servers == {"vllm": 3}
    assert body.failed_path.model_servers == {"ollama": 2}
    assert body.failed_path.first_created_at == START + timedelta(days=5)
    assert [p.runs for p in body.other_failed_paths] == [1]
    assert body.other_passed_paths == []


def test_failed_steps_are_marked_with_their_most_common_reason():
    path = ["search_docs", "read_file", "apply_patch", "apply_patch"]
    runs = [path_run(path[:3])]
    runs += [
        path_run(path, state="failed", failed=(4,), reason="Only one patch allowed")
        for _ in range(2)
    ]
    runs += [path_run(path, state="failed", failed=(4,), reason="Another reason")]
    body = compare(runs)

    assert body is not None
    refused = body.failed_path.steps[3]
    assert (refused.name, refused.occurrence, refused.failed) == ("apply_patch", 2, True)
    assert refused.reason == "Only one patch allowed"
    assert all(s.reason is None for s in body.failed_path.steps[:3])
    # A refused step is a different step from one that went through.
    assert body.difference_rows == [3]


def test_identical_paths_have_no_difference_row():
    path = ["search_docs", "read_file", "apply_patch"]
    body = compare([path_run(path), path_run(path, state="failed")])
    assert body is not None
    assert body.difference_rows == []


def test_nothing_to_compare_without_a_passed_and_a_failed_run():
    path = ["read_file"]
    assert compare([path_run(path), path_run(path)]) is None
    assert compare([path_run(path, state="failed")]) is None
    assert compare([]) is None


def test_runs_on_several_clocks_are_left_out_of_paths():
    good = path_run(["read_file"], state="failed")
    mixed = path_run(["read_file"])
    moved = replace(mixed, steps=(*mixed.steps[:-1], replace(mixed.steps[-1], clock_id="another")))
    body = compare([good, moved, path_run(["read_file"])])
    assert body is not None
    assert body.unordered_runs == 1
    assert body.passed_runs == 1


def test_a_model_server_filter_compares_runs_on_that_server_only():
    path = ["read_file"]
    runs = [path_run(path, server="ollama"), path_run(path, state="failed", server="vllm")]
    runs.append(path_run(path + ["run_tests"], server="vllm"))
    assert compare(runs, "ollama") is None
    body = compare(runs, "vllm")
    assert body is not None
    assert body.model_server == "vllm"
    assert (body.passed_runs, body.failed_runs) == (1, 1)
    assert server_outcomes(runs) == [
        {"model_server": "ollama", "passed": 1, "failed": 0},
        {"model_server": "vllm", "passed": 1, "failed": 1},
    ]


def test_runs_without_a_model_call_count_as_not_recorded():
    bare = path_run(["read_file"])
    without_model = replace(bare, steps=tuple(s for s in bare.steps if s.step_type != "model_call"))
    assert server_outcomes([without_model]) == [
        {"model_server": "not recorded", "passed": 1, "failed": 0}
    ]
