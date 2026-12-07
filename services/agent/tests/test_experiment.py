"""Replay experiments with test-double injectors, a scripted model and the in-memory live server.

Nothing here applies real contention or produces experiment evidence; the real injectors are
tested in services/injectors/tests.
"""

import json
import math
import tomllib
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from agent_test_doubles import SOLVE_MEAN, ScriptedModel
from agentwatch_agent import cli
from agentwatch_agent.experiment import (
    DEFAULT_PREFILL_CONCURRENCY,
    DEFAULT_PREFILL_PROMPT_TOKENS,
    MANIFEST_FILE,
    MIN_PREFILL_PROMPT_TOKENS,
    PREFILL_TEST_TASK_GROUPS,
    ExperimentSettings,
    ReplayExperiment,
    _prompt_size_reached,
    baseline_variability,
    build_injectors,
    compare_with_baseline,
    injection_active,
    method_options,
    variability,
)
from agentwatch_agent.replay import ReplayRunner, load_replay_plan
from agentwatch_agent.runner import EVIDENCE_FILE
from agentwatch_injectors.base import BoundedInjector, InjectorCleanupError
from agentwatch_injectors.cpu import CpuSpinInjector
from agentwatch_injectors.inference import CompetingInferenceInjector
from agentwatch_injectors.retrieval import IndexQueryFloodInjector
from test_replay import record_source, runner_settings


def sustained_activity(kind: str, work: int) -> dict:
    """Activity shaped like each real injector's report after `work` units of load."""
    if kind == "cpu":
        return {
            "workers_started": 1,
            "workers_reported": 1,
            "workers_stopped_by_backstop": 0,
            "hash_rounds": work,
        }
    if kind == "inference":
        return {
            "report": "received",
            "stopped_by_backstop": False,
            "requests_failed": 0,
            "requests_abandoned_in_flight": 0,
            "requests_completed": work,
        }
    return {
        "threads_started": 1,
        "threads_running_at_stop": 1,
        "search_errors": [],
        "searches": work,
    }


class FakeInjector(BoundedInjector):
    """Test double: applies no load; reports one unit of its kind's activity."""

    method = "test-double"
    resource_class = "test"

    def __init__(self, clock, bound_seconds, kind, confirm=True, active=True):
        super().__init__(clock, bound_seconds)
        self.kind = kind
        self.confirm = confirm
        self.active = active

    def bounds(self):
        return {}

    def target(self):
        return {}

    def _launch(self):
        pass

    def _halt(self):
        return sustained_activity(self.kind, int(self.active)), {"confirmed": self.confirm}


@pytest.fixture
def plan(mean_task, server, tmp_path):
    source, _ = record_source(mean_task, server, tmp_path)
    return load_replay_plan(source, mean_task)


def make_experiment(mean_task, server, plan, tmp_path, settings=None, injector=FakeInjector):
    calls = []

    def make_injectors(kinds, clock, bound_seconds):
        calls.append((tuple(kinds), bound_seconds))
        return [injector(clock, bound_seconds, kind) for kind in kinds]

    def make_runner(replay_dir, clock):
        model = ScriptedModel(SOLVE_MEAN)
        settings = runner_settings(mean_task, server, model, replay_dir)
        return ReplayRunner(plan=plan, clock=clock, **settings)

    experiment = ReplayExperiment(
        plan=plan,
        settings=settings
        or ExperimentSettings(
            baseline_replays=3,
            warmup_replays=1,
            conditions=("cpu", "mixed"),
            ramp_seconds=0,
            cpu_workers=1,
        ),
        output_dir=tmp_path / "experiment",
        run_timeout_seconds=60,
        make_runner=make_runner,
        make_injectors=make_injectors,
        source={"run_id": plan.source_run_id},
    )
    return experiment, calls


def read(path):
    return json.loads(path.read_text())


def test_experiment_runs_the_declared_schedule(mean_task, server, plan, tmp_path):
    experiment, calls = make_experiment(mean_task, server, plan, tmp_path)
    manifest = experiment.run()
    assert manifest["status"] == "completed"
    assert [(r["role"], r["condition"]) for r in manifest["replays"]] == [
        ("warmup", "clean"),
        ("baseline", "clean"),
        ("baseline", "clean"),
        ("baseline", "clean"),
        ("contended", "cpu"),
        ("clean_control", "clean"),
        ("contended", "mixed"),
        ("clean_control", "clean"),
    ]
    # Clean replays get an empty injector set; each injector is bounded by the run limit.
    assert [kinds for kinds, _ in calls if kinds] == [("cpu",), ("cpu", "inference")]
    assert {bound for _, bound in calls} == {60 + 0 + 30}
    assert all(r["state"] == "completed" and r["task_passed"] for r in manifest["replays"])
    checks = manifest["checks"]
    assert {name for name, passed in checks.items() if not passed} <= {"stable_baseline"}
    assert isinstance(checks["stable_baseline"], bool)
    assert manifest["passed"] == all(checks.values())
    assert manifest["protocol"]["version"] == "agent-replay-experiment-v1"
    assert manifest["plan"]["plan_sha256"] == plan.sha256()
    assert read(tmp_path / "experiment" / MANIFEST_FILE) == json.loads(json.dumps(manifest))


def test_baseline_variability_and_comparisons_are_reported(mean_task, server, plan, tmp_path):
    manifest = make_experiment(mean_task, server, plan, tmp_path)[0].run()
    root = manifest["baseline_variability"]["agent-run"]
    assert root["count"] == 3
    assert root["stdev_seconds"] is not None and root["cv"] is not None
    assert root["min_seconds"] <= root["mean_seconds"] <= root["max_seconds"]
    assert "tool-1-search_docs" in manifest["baseline_variability"]
    for entry in manifest["replays"]:
        compared = entry.get("comparison_with_baseline")
        if entry["role"] in ("contended", "clean_control"):
            assert set(compared) == set(manifest["baseline_variability"])
            assert compared["agent-run"]["status"] == "completed"
        else:
            assert compared is None
        assert entry["model_outputs_matching_source"] == entry["model_outputs"] == 5


def test_conditions_stay_out_of_replay_evidence(mean_task, server, plan, tmp_path):
    manifest = make_experiment(mean_task, server, plan, tmp_path)[0].run()
    root = tmp_path / "experiment"
    digests = set()
    for entry in manifest["replays"]:
        assert entry["evidence_dir"] == f"replays/{entry['index']:02d}"
        evidence_text = (root / entry["evidence_dir"] / EVIDENCE_FILE).read_text()
        for leaked in ("injection", "contended", "clean_control", "baseline"):
            assert leaked not in evidence_text
        digests.add(json.loads(evidence_text)["configuration_digest"])
        run = server.runs[UUID(entry["run_id"])]
        assert run.registration.configuration_digest in digests
    # Clean and contended replays register one workload digest.
    assert len(digests) == 1


def test_injection_logs_share_the_replays_clock(mean_task, server, plan, tmp_path):
    manifest = make_experiment(mean_task, server, plan, tmp_path)[0].run()
    root = tmp_path / "experiment"
    contended = [r for r in manifest["replays"] if r["role"] == "contended"]
    assert [r["injection_log"] for r in contended] == ["injections/04.json", "injections/06.json"]
    assert all(r["injection_log"] is None for r in manifest["replays"] if r not in contended)
    assert sorted(p.name for p in (root / "injections").iterdir()) == ["04.json", "06.json"]
    for entry in contended:
        log = read(root / entry["injection_log"])
        evidence = read(root / entry["evidence_dir"] / EVIDENCE_FILE)
        assert log["clock_id"] == evidence["clock_id"]
        assert {i["clock_id"] for i in log["injections"]} == {evidence["clock_id"]}
        assert log["cleanup_confirmed"] is True and entry["injection_active"] is True
    assert read(root / "injections/06.json")["injectors"] == ["cpu", "inference"]


def test_unconfirmed_cleanup_stops_the_experiment(mean_task, server, plan, tmp_path):
    def leaky(clock, bound, kind):
        return FakeInjector(clock, bound, kind, confirm=False)

    experiment, _ = make_experiment(mean_task, server, plan, tmp_path, injector=leaky)
    with pytest.raises(InjectorCleanupError):
        experiment.run()
    manifest = read(tmp_path / "experiment" / MANIFEST_FILE)
    assert manifest["status"] == "stopped_injector_cleanup_unconfirmed"
    # The contended replay itself is kept; nothing ran after it.
    assert len(manifest["replays"]) == 5
    last = manifest["replays"][-1]
    # The alarming state survives; the run's own state is kept beside it.
    assert (last["role"], last["state"], last["run_state"]) == (
        "contended",
        "injector_cleanup_unconfirmed",
        "completed",
    )
    assert last["injection_cleanup_confirmed"] is False
    assert manifest["checks"]["contended_replays_complete"] is False
    assert "cleanup was not confirmed" in last["error"]
    assert read(tmp_path / "experiment/injections/04.json")["cleanup_confirmed"] is False
    assert manifest["passed"] is False


def test_inactive_injectors_fail_their_check(mean_task, server, plan, tmp_path):
    def idle(clock, bound, kind):
        return FakeInjector(clock, bound, kind, active=False)

    experiment, _ = make_experiment(mean_task, server, plan, tmp_path, injector=idle)
    manifest = experiment.run()
    assert manifest["checks"]["injectors_active"] is False
    assert manifest["passed"] is False


def test_cancellation_during_a_ramp_ends_the_experiment(mean_task, server, plan, tmp_path):
    settings = ExperimentSettings(
        baseline_replays=3, warmup_replays=0, conditions=("cpu",), ramp_seconds=30, cpu_workers=1
    )
    holder = {}

    def cancelling(clock, bound, kind):
        holder["experiment"].request_cancel_from_signal("signal", "Cancelled by test")
        return FakeInjector(clock, bound, kind)

    experiment, _ = make_experiment(
        mean_task, server, plan, tmp_path, settings=settings, injector=cancelling
    )
    holder["experiment"] = experiment
    manifest = experiment.run()
    assert manifest["status"] == "cancelled"
    assert [r["state"] for r in manifest["replays"]] == ["completed"] * 3 + ["cancelled"]
    assert read(tmp_path / "experiment/injections/03.json")["injections"][0]["stop_reason"] == (
        "cancelled"
    )


def test_an_unreachable_live_api_stops_before_more_replays(mean_task, server, plan, tmp_path):
    server.down = True
    manifest = make_experiment(mean_task, server, plan, tmp_path)[0].run()
    assert manifest["status"] == "stopped_replay_not_started"
    assert [r["state"] for r in manifest["replays"]] == ["not_started"]
    assert manifest["passed"] is False


def test_real_injectors_are_built_with_the_replays_settings(mean_task, plan):
    from agentwatch_agent.clock import MonotonicClock

    clock = MonotonicClock()
    settings = ExperimentSettings(cpu_workers=1, inference_concurrency=3, retrieval_threads=4)
    cpu, inference, retrieval = build_injectors(
        ("cpu", "inference", "retrieval"),
        clock,
        90.0,
        settings=settings,
        plan=plan,
        task=mean_task,
        model_url="http://127.0.0.1:11435",
        model_backend="ollama",
    )
    assert isinstance(cpu, CpuSpinInjector) and cpu.workers == 1
    assert isinstance(inference, CompetingInferenceInjector)
    assert (inference.model, inference.num_ctx, inference.concurrency) == (
        plan.model,
        plan.chat_options["num_ctx"],
        3,
    )
    assert isinstance(retrieval, IndexQueryFloodInjector)
    assert retrieval.queries == ("mean of an empty input",) and retrieval.threads == 4
    assert retrieval.search("mean of an empty input")  # the task's own index answers it
    assert {i.max_duration_seconds for i in (cpu, inference, retrieval)} == {90.0}
    assert all(i.clock is clock for i in (cpu, inference, retrieval))
    with pytest.raises(ValueError, match="loopback"):
        build_injectors(
            ("inference",),
            clock,
            90.0,
            settings=settings,
            plan=plan,
            task=mean_task,
            model_url="http://192.168.1.20:11434",
            model_backend="ollama",
        )


@pytest.mark.parametrize(
    "settings",
    [
        {"baseline_replays": 2},
        {"warmup_replays": -1},
        {"conditions": ("cpu", "cpu")},
        {"conditions": ("gpu",)},
        {"mixed": ("cpu",)},
        {"mixed": ("cpu", "mixed")},
        {"cpu_workers": 0},
        {"inference_concurrency": 5},
        {"retrieval_threads": 5},
        {"ramp_seconds": math.inf},
        {"inference_method": "other"},
        {"prefill_concurrency": 5},
        {"prefill_prompt_tokens": 3073},
        {"prefill_prompt_tokens": 0},
        {"prefill_prompt_tokens": 511},
    ],
)
def test_invalid_settings_are_refused_before_anything_runs(settings):
    with pytest.raises(ValueError):
        ExperimentSettings(**({"cpu_workers": 1} | settings))


def test_the_injection_bound_must_fit_under_the_hard_cap():
    settings = ExperimentSettings(cpu_workers=1)
    assert settings.injection_bound_seconds(900) == 932
    with pytest.raises(ValueError, match="cap"):
        settings.injection_bound_seconds(1790)


def test_variability_statistics():
    stats = variability([1.0, 2.0, 3.0])
    assert stats["mean_seconds"] == 2.0
    assert stats["stdev_seconds"] == 1.0
    assert stats["cv"] == 0.5
    assert variability([2.0])["cv"] is None


def test_comparisons_mark_missing_steps_and_zero_spread():
    baseline = {
        "a": {"mean_seconds": 1.0, "stdev_seconds": 0.0},
        "b": {"mean_seconds": 1.0, "stdev_seconds": 0.5},
    }
    steps = {"b": {"state": "completed", "total_seconds": 2.0}}
    comparison = compare_with_baseline(steps, baseline)
    assert comparison["a"] == {"status": "missing"}
    assert comparison["b"]["difference_seconds"] == 1.0
    assert comparison["b"]["baseline_stdevs"] == 2.0
    assert comparison["b"]["ratio"] == 2.0
    unstable = compare_with_baseline({"a": {"state": "completed", "total_seconds": 2.0}}, baseline)
    assert unstable["a"]["baseline_stdevs"] is None


def test_baseline_variability_uses_steps_completed_in_every_baseline():
    completed = {"state": "completed", "total_seconds": 1.0}
    baselines = [
        {"steps": {"a": completed, "b": completed}},
        {"steps": {"a": completed, "b": completed | {"state": "failed"}}},
    ]
    assert sorted(baseline_variability(baselines)) == ["a"]
    assert baseline_variability([]) == {}


def injection(kind, stop_reason="requested", **activity):
    return {
        "injector": kind,
        "stop_reason": stop_reason,
        "activity": sustained_activity(kind, 4) | activity,
    }


@pytest.mark.parametrize("kind", ["cpu", "inference", "retrieval"])
def test_sustained_measured_load_counts_as_active(kind):
    assert injection_active({"injections": [injection(kind)]}) is True


@pytest.mark.parametrize(
    "unsound",
    [
        injection("cpu", workers_reported=0),  # 15 of 16 missing must not pass either
        injection("cpu", workers_started=16, workers_reported=15),
        injection("cpu", workers_stopped_by_backstop=1),
        injection("cpu", hash_rounds=0),
        injection("inference", report="missing"),
        injection("inference", stopped_by_backstop=True),
        injection("inference", requests_completed=0),
        injection("inference", requests_failed=1),
        injection("retrieval", search_errors=["KeyError: 'x'"]),
        injection("retrieval", threads_started=2, threads_running_at_stop=1),
        injection("retrieval", searches=0),
        injection("cpu", stop_reason="duration_bound"),
        {"injector": "gpu", "stop_reason": "requested", "activity": {"work": 1}},
    ],
    ids=[
        "cpu-no-reports",
        "cpu-missing-report",
        "cpu-backstop",
        "cpu-no-work",
        "inference-no-report",
        "inference-backstop",
        "inference-no-completions",
        "inference-failed-request",
        "retrieval-errors",
        "retrieval-thread-died",
        "retrieval-no-searches",
        "stopped-by-bound",
        "unknown-kind",
    ],
)
def test_partial_or_early_ending_load_is_not_active(unsound):
    assert injection_active({"injections": [unsound]}) is False
    mixed = {"injections": [injection("inference"), unsound]}
    assert injection_active(mixed) is False


def test_requests_still_generating_at_stop_count_as_load():
    slow = injection("inference", requests_completed=0, requests_abandoned_in_flight=2)
    assert injection_active({"injections": [slow]}) is True


def replay_entry(index, role, steps=("agent-run", "model-call-1"), **overrides):
    timing = {"state": "completed", "total_seconds": 1.0 + index / 100}
    entry = {
        "index": index,
        "role": role,
        "condition": "cpu" if role == "contended" else "clean",
        "run_id": f"run-{index}",
        "state": "completed",
        "task_passed": True,
        "delivery_complete": True,
        "steps": {step: dict(timing) for step in steps} if steps is not None else None,
    }
    if role == "contended":
        entry |= {"injection_cleanup_confirmed": True, "injection_active": True}
    return entry | overrides


def summarized(mean_task, server, plan, tmp_path, replays):
    settings = ExperimentSettings(
        baseline_replays=3, warmup_replays=0, conditions=("cpu",), ramp_seconds=0, cpu_workers=1
    )
    experiment, _ = make_experiment(mean_task, server, plan, tmp_path, settings=settings)
    experiment.manifest = {"status": "completed", "replays": replays}
    experiment._summarize()
    return experiment.manifest


def healthy_replays():
    return [
        replay_entry(0, "baseline"),
        replay_entry(1, "baseline"),
        replay_entry(2, "baseline"),
        replay_entry(3, "contended"),
        replay_entry(4, "clean_control"),
    ]


def test_a_complete_schedule_passes_the_summary(mean_task, server, plan, tmp_path):
    manifest = summarized(mean_task, server, plan, tmp_path, healthy_replays())
    assert manifest["passed"] is True, manifest["checks"]


def test_a_failed_clean_control_fails_the_experiment(mean_task, server, plan, tmp_path):
    # Regression: a failed drift control once left every check true.
    replays = healthy_replays()
    replays[4] |= {"state": "failed", "task_passed": False}
    manifest = summarized(mean_task, server, plan, tmp_path, replays)
    assert manifest["checks"]["clean_controls_complete"] is False
    assert manifest["passed"] is False


def test_a_missing_clean_control_fails_the_experiment(mean_task, server, plan, tmp_path):
    manifest = summarized(mean_task, server, plan, tmp_path, healthy_replays()[:4])
    assert manifest["checks"]["clean_controls_complete"] is False
    assert manifest["passed"] is False


@pytest.mark.parametrize(
    "index", [0, 2, 3, 4], ids=["first-baseline", "baseline", "contended", "control"]
)
def test_unreadable_steps_in_any_gated_replay_fail_the_experiment(
    mean_task, server, plan, tmp_path, index
):
    # Regression: replays whose journal could not be read were once skipped by the check.
    replays = healthy_replays()
    replays[index] |= {"steps": None, "steps_error": "CoverageError: conflicting records"}
    manifest = summarized(mean_task, server, plan, tmp_path, replays)
    assert manifest["checks"]["same_steps_every_replay"] is False
    assert manifest["passed"] is False


def test_a_baseline_missing_a_step_fails_the_experiment(mean_task, server, plan, tmp_path):
    replays = healthy_replays()
    replays[1] = replay_entry(1, "baseline", steps=("agent-run",))
    manifest = summarized(mean_task, server, plan, tmp_path, replays)
    assert manifest["checks"]["same_steps_every_replay"] is False
    assert manifest["passed"] is False


def test_the_baseline_gate_needs_every_baseline(mean_task, server, plan, tmp_path):
    replays = healthy_replays()
    replays[2] |= {"steps": None}
    manifest = summarized(mean_task, server, plan, tmp_path, replays)
    assert manifest["baseline_variability"]["agent-run"]["count"] == 2
    assert manifest["checks"]["stable_baseline"] is False


def test_a_failed_warmup_is_recorded_not_gated(mean_task, server, plan, tmp_path):
    replays = [replay_entry(9, "warmup", state="failed", task_passed=False), *healthy_replays()]
    manifest = summarized(mean_task, server, plan, tmp_path, replays)
    assert manifest["passed"] is True
    protocol = ExperimentSettings(cpu_workers=1).protocol(60)
    assert protocol["gated_roles"] == ["baseline", "contended", "clean_control"]
    assert "never gated" in protocol["warmup"]


def test_an_empty_injection_set_is_not_active():
    assert injection_active({"injections": []}) is False


def test_experiment_cli_refuses_invalid_settings(tmp_path, capsys):
    base = ["experiment", "--task", "fix-mean-empty", "--output-dir", str(tmp_path)]
    assert cli.main([*base, "--baseline-replays", "2"]) == 2
    assert "baseline_replays" in capsys.readouterr().err
    assert cli.main([*base, "--run-timeout", "1790"]) == 2
    assert "cap" in capsys.readouterr().err
    assert cli.main([*base, "--source", str(tmp_path / "missing")]) == 2
    assert "Cannot read source evidence" in capsys.readouterr().err
    assert cli.main([*base, "--ollama-url", "http://192.168.1.20:11434"]) == 2
    assert "loopback" in capsys.readouterr().err
    remote_without_inference = [*base, "--ollama-url", "http://192.168.1.20:11434"]
    remote_without_inference += ["--conditions", "cpu", "--source", str(tmp_path / "missing")]
    assert cli.main(remote_without_inference) == 2
    assert "Cannot read source evidence" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exit_info:
        cli.main([*base, "--conditions", "cpu,gpu"])
    assert exit_info.value.code == 2
    assert list(tmp_path.iterdir()) == []


def prefill_injection(**activity: object) -> dict:
    return {
        "injector": "prefill",
        "stop_reason": "requested",
        "activity": {
            "report": "received",
            "stopped_by_backstop": False,
            "requests_failed": 0,
            "requests_completed": 3,
            "requests_abandoned_in_flight": 0,
            "prompt_tokens_target": 2048,
            "prompt_tokens": {"count": 3, "min": 2082, "median": 2083, "max": 2083},
            **activity,
        },
    }


def test_a_sustained_prefill_flood_is_active():
    assert injection_active({"injections": [prefill_injection()]}) is True


@pytest.mark.parametrize(
    "change",
    [
        {"requests_completed": 0},
        {"requests_completed": 0, "requests_abandoned_in_flight": 4},
        {"requests_failed": 1},
        {"report": "missing"},
        {"stopped_by_backstop": True},
    ],
)
def test_a_prefill_flood_with_gaps_is_not_active(change):
    assert injection_active({"injections": [prefill_injection(**change)]}) is False


def test_a_prefill_flood_must_reach_its_declared_prompt_size():
    ok = prefill_injection(
        prompt_tokens_target=2048,
        prompt_tokens={"count": 10, "min": 2080, "median": 2083, "max": 2083},
    )
    assert injection_active({"injections": [ok]}) is True


@pytest.mark.parametrize(
    "prompt_tokens,target",
    [
        (None, 2048),  # no completion reported a count
        ({"count": 3, "min": 900, "median": 1000, "max": 1000}, 2048),  # truncated context
        ({"count": 3, "min": 2400, "median": 2400, "max": 2400}, 2048),  # above +15%
        ({"count": 3, "min": 2083, "max": 2083}, 2048),  # no median
        ({"count": 3, "min": 2083, "median": None, "max": 2083}, 2048),
        ({"count": 3, "min": 2083, "median": "2083", "max": 2083}, 2048),
        ({"count": 3, "min": 2083, "median": float("nan"), "max": 2083}, 2048),
        ({"count": 3, "min": 2083, "median": 2083, "max": 2083}, None),  # no target
        ({"count": 3, "min": 2083, "median": 2083, "max": 2083}, 0),
    ],
)
def test_a_prefill_flood_off_its_prompt_size_is_not_active(prompt_tokens, target):
    injection = prefill_injection(prompt_tokens=prompt_tokens, prompt_tokens_target=target)
    assert injection_active({"injections": [injection]}) is False


@pytest.mark.parametrize(
    "median,expected",
    [(2355, True), (2356, False), (1741, True), (1740, False)],
)
def test_the_prompt_size_tolerance_boundary_is_inclusive(median, expected):
    # 2048 * 1.15 = 2355.2 and 2048 * 0.85 = 1740.8
    injection = prefill_injection(
        prompt_tokens={"count": 3, "min": median, "median": median, "max": median}
    )
    assert injection_active({"injections": [injection]}) is expected


@pytest.mark.parametrize("missing", [None, "3"])
def test_a_prefill_flood_without_a_numeric_completion_count_is_not_active(missing):
    # A count that is absent or malformed is unknown, never a TypeError and never active.
    injection = prefill_injection(requests_completed=missing)
    assert injection_active({"injections": [injection]}) is False


VLLM_URL = "http://127.0.0.1:8000"


def test_a_prefill_flood_replaces_the_competing_injector_on_vllm(mean_task, plan):
    from agentwatch_agent.clock import MonotonicClock
    from agentwatch_injectors.prefill import PREFILL_METHOD, PrefillFloodInjector

    clock = MonotonicClock()
    settings = ExperimentSettings(
        cpu_workers=1,
        inference_method="prefill-flood",
        prefill_concurrency=3,
        prefill_prompt_tokens=1024,
    )
    cpu, inference = build_injectors(
        ("cpu", "inference"),
        clock,
        90.0,
        settings=settings,
        plan=replace(plan, task_id="fix-title-sort-r1"),
        task=mean_task,
        model_url=VLLM_URL,
        model_backend="vllm",
    )
    assert isinstance(cpu, CpuSpinInjector)
    assert isinstance(inference, PrefillFloodInjector)
    assert inference.method == PREFILL_METHOD and inference.resource_class == "inference"
    assert (inference.model, inference.concurrency, inference.prompt_tokens) == (
        plan.model,
        3,
        1024,
    )
    assert inference.max_duration_seconds == 90.0 and inference.clock is clock


def test_a_prefill_flood_is_refused_on_any_backend_but_vllm(mean_task, plan):
    from agentwatch_agent.clock import MonotonicClock

    settings = ExperimentSettings(cpu_workers=1, inference_method="prefill-flood")
    with pytest.raises(ValueError, match="needs the vllm model backend"):
        settings.require_backend("ollama")
    with pytest.raises(ValueError, match="needs the vllm model backend"):
        build_injectors(
            ("inference",),
            MonotonicClock(),
            90.0,
            settings=settings,
            plan=plan,
            task=mean_task,
            model_url="http://127.0.0.1:11435",
            model_backend="ollama",
        )
    # Without an inference condition the method injects nothing, so any backend is accepted.
    no_inference = ExperimentSettings(
        cpu_workers=1,
        inference_method="prefill-flood",
        conditions=("cpu",),
        mixed=("cpu", "retrieval"),
    )
    no_inference.require_backend("ollama")


def test_the_competing_protocol_is_unchanged_and_prefill_is_recorded():
    competing = ExperimentSettings(cpu_workers=1).protocol(300)["injectors"]["inference"]
    # Recorded experiments keep this exact form; a new key would change their protocol.
    assert competing == {"concurrency": 2, "num_predict": 128}
    prefill = ExperimentSettings(cpu_workers=1, inference_method="prefill-flood").protocol(300)
    # The versioned method ID, as the injection logs and dataset rows name it.
    assert prefill["injectors"]["inference"] == {
        "method": "prefill-flood-openai-chat-v1",
        "concurrency": 2,
        "prompt_tokens": 2048,
    }


def test_experiment_cli_refuses_a_prefill_flood_on_ollama(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("AGENTWATCH_MODEL_BACKEND", raising=False)
    base = ["experiment", "--task", "fix-title-sort", "--output-dir", str(tmp_path)]
    assert cli.main([*base, "--inference-method", "prefill-flood"]) == 2
    assert "needs the vllm model backend" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exit_info:
        cli.main([*base, "--inference-method", "generate"])
    assert exit_info.value.code == 2
    assert list(tmp_path.iterdir()) == []


REPOSITORY = Path(__file__).resolve().parents[3]


# The contract whose split new runs are recorded for (split-v10, ADR 0026).
RECORDING_CONTRACT = REPOSITORY / "pipelines" / "model" / "evaluation-contract-v10.toml"


def recording_test_task_groups() -> list[str]:
    """The test task groups of the assignment the recording contract selects."""
    contract = tomllib.loads(RECORDING_CONTRACT.read_text(encoding="utf-8"))
    assignment = (RECORDING_CONTRACT.parent / contract["splits"]["assignment"]).resolve()
    return tomllib.loads(assignment.read_text(encoding="utf-8"))["test_task_groups"]


def test_the_prefill_task_groups_are_the_split_v10_test_task_groups():
    assert list(PREFILL_TEST_TASK_GROUPS) == recording_test_task_groups()


@pytest.mark.parametrize(
    "task_id", ["fix-festival-days-r1", "fix-title-sort-r2", "fix-timeout-units-r1"]
)
def test_a_prefill_flood_is_allowed_on_a_declared_test_task(task_id):
    ExperimentSettings(cpu_workers=1, inference_method="prefill-flood").require_task(task_id)


@pytest.mark.parametrize("task_id", ["fix-median-even-r1", "fix-page-offset-r1"])
def test_a_prefill_flood_is_refused_on_a_retired_test_task(task_id):
    # split-v10 leaves a retired group's rows out of every split, so a flood there adds nothing.
    settings = ExperimentSettings(cpu_workers=1, inference_method="prefill-flood")
    with pytest.raises(ValueError, match="test task groups .* not 'fix-"):
        settings.require_task(task_id)


def test_a_prefill_flood_is_refused_on_a_training_task(mean_task, plan):
    from agentwatch_agent.clock import MonotonicClock

    settings = ExperimentSettings(cpu_workers=1, inference_method="prefill-flood")
    with pytest.raises(ValueError, match="test task groups .* not 'fix-mean-empty'"):
        settings.require_task("fix-mean-empty-r1")
    with pytest.raises(ValueError, match="not 'fix-mean-empty'"):
        build_injectors(
            ("inference",),
            MonotonicClock(),
            90.0,
            settings=settings,
            plan=plan,
            task=mean_task,
            model_url=VLLM_URL,
            model_backend="vllm",
        )
    # The competing method, or a flood with no inference condition, may run on any task.
    ExperimentSettings(cpu_workers=1).require_task("fix-mean-empty-r1")
    ExperimentSettings(
        cpu_workers=1,
        inference_method="prefill-flood",
        conditions=("cpu",),
        mixed=("cpu", "retrieval"),
    ).require_task("fix-mean-empty-r1")


def test_experiment_cli_refuses_a_prefill_flood_on_a_training_task(tmp_path, capsys):
    base = ["experiment", "--task", "fix-mean-empty", "--output-dir", str(tmp_path)]
    assert cli.main([*base, "--inference-method", "prefill-flood"]) == 2
    assert "not 'fix-mean-empty'" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("method", "option", "refused"),
    [
        ("competing", ["--prefill-concurrency", "3"], "--prefill-concurrency"),
        ("competing", ["--prefill-prompt-tokens", "1024"], "--prefill-prompt-tokens"),
        ("prefill-flood", ["--inference-concurrency", "3"], "--inference-concurrency"),
        ("prefill-flood", ["--inference-num-predict", "64"], "--inference-num-predict"),
    ],
)
def test_experiment_cli_refuses_the_other_methods_settings(
    tmp_path, capsys, method, option, refused
):
    base = ["experiment", "--task", "fix-median-even", "--output-dir", str(tmp_path)]
    assert cli.main([*base, "--inference-method", method, *option]) == 2
    assert f"{refused} do not apply to --inference-method {method}" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_method_options_keep_only_the_given_settings_of_the_chosen_method():
    given = {"prefill_concurrency": None, "prefill_prompt_tokens": 1024}
    given |= {"inference_concurrency": None, "inference_num_predict": None}
    assert method_options("prefill-flood", given) == {"prefill_prompt_tokens": 1024}
    with pytest.raises(ValueError, match="--prefill-prompt-tokens"):
        method_options("competing", given)


def test_the_prefill_defaults_are_the_a06_sweep_settings():
    from agentwatch_agent.sweep_protocol import INJECTOR_CONCURRENCY, INJECTOR_PROMPT_TOKENS

    assert (DEFAULT_PREFILL_CONCURRENCY, DEFAULT_PREFILL_PROMPT_TOKENS) == (
        INJECTOR_CONCURRENCY,
        INJECTOR_PROMPT_TOKENS,
    )


def test_the_minimum_prefill_prompt_can_reach_its_size_check():
    """At the minimum, the expected server-side prompt size is within the 15% the check allows.

    Expected size: whole filler lines plus 30 tokens of chat template and nonce, the overhead
    measured at 2,048 (median 2,082 against 108 lines of 19 tokens, ADR 0011). A much shorter
    prompt would miss the check on that overhead alone.
    """
    from agentwatch_injectors.prefill import FILLER_TOKENS_PER_LINE

    def expected_median(target: int) -> int:
        return math.ceil(target / FILLER_TOKENS_PER_LINE) * FILLER_TOKENS_PER_LINE + 30

    assert expected_median(2048) == 2082

    def reached(target: int) -> bool:
        activity = {
            "prompt_tokens_target": target,
            "prompt_tokens": {"median": expected_median(target)},
        }
        return _prompt_size_reached(activity)

    assert MIN_PREFILL_PROMPT_TOKENS == 512 and reached(MIN_PREFILL_PROMPT_TOKENS)
    assert not reached(128)
    ExperimentSettings(cpu_workers=1, prefill_prompt_tokens=MIN_PREFILL_PROMPT_TOKENS)
