"""Clean and contended replays of one recorded run, under a protocol declared before measuring.

Protocol `agent-replay-experiment-v1` (see `ExperimentSettings.protocol`): discarded warm-up
replays, then clean baseline replays, then each contention condition followed by a clean control
replay, so drift between conditions shows up in the controls. Every replay is a live run of the
same replay plan (`replay.py`). A condition's injectors start before the replay (and ramp up),
stop after it, and are bounded to the replay's run limit plus a margin.

Outputs, under one experiment directory:

- `experiment.json`: the declared protocol, the source run, one entry per replay (role,
  condition, live run ID, state, step timings), clean-baseline variability, descriptive
  per-step comparisons with the baseline, and checks. It is rewritten after every replay, so
  an interrupted experiment keeps what it measured.
- `replays/<NN>/`: each replay's `agent-evidence.json` and `live-journal.jsonl`. Directory
  names carry the order only, never the condition.
- `injections/<NN>.json`: the injection-set log of each contended replay.

Conditions and injection logs are labeling metadata. They are kept out of the replays' evidence
and live records, and must never become model features. The comparisons are observations, not
labels: labeling rules belong to the dataset pipeline, and a slowdown under an uncontrolled
host is not proof that the injector caused it.
"""

import functools
import math
import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from agentwatch_injectors.base import (
    MAX_INJECTION_SECONDS,
    BoundedInjector,
    InjectorCleanupError,
    require_count,
)
from agentwatch_injectors.cpu import CpuSpinInjector, available_cpus
from agentwatch_injectors.inference import (
    MAX_CONCURRENCY,
    MAX_NUM_PREDICT,
    CompetingInferenceInjector,
)
from agentwatch_injectors.injection_set import InjectionCancelled, InjectionSet
from agentwatch_injectors.prefill import (
    MAX_PREFILL_CONCURRENCY,
    MAX_PROMPT_TOKENS,
    PREFILL_METHOD,
    PrefillFloodInjector,
)
from agentwatch_injectors.retrieval import (
    MAX_QUERIES,
    MAX_QUERY_CHARS,
    MAX_THREADS,
    IndexQueryFloodInjector,
)

from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.coverage import CoverageError, read_journal
from agentwatch_agent.errors import RunNotStarted
from agentwatch_agent.replay import ReplayPlan, ReplayRunner
from agentwatch_agent.retrieval import DocumentIndex
from agentwatch_agent.runner import JOURNAL_FILE, RunOutcome, write_json_atomic
from agentwatch_agent.session import CancellationState
from agentwatch_agent.tasks import Task
from agentwatch_agent.tools import SEARCH_RESULTS

PROTOCOL_VERSION = "agent-replay-experiment-v1"
MANIFEST_FILE = "experiment.json"
INJECTOR_KINDS = ("cpu", "inference", "retrieval")
CONDITIONS = (*INJECTOR_KINDS, "mixed")
# How the `inference` injector loads the model server. `competing` (the default) runs
# generation-heavy requests; `prefill-flood` runs long-prompt, one-token requests
# (prefill-flood-openai-chat-v1, ADR 0011), the held-out method, which needs the vLLM backend.
COMPETING, PREFILL_FLOOD = "competing", "prefill-flood"
INFERENCE_METHODS = (COMPETING, PREFILL_FLOOD)
PREFILL_BACKEND = "vllm"
# Each method's own injector settings; the other method's are refused rather than ignored.
METHOD_OPTIONS = {
    COMPETING: ("inference_concurrency", "inference_num_predict"),
    PREFILL_FLOOD: ("prefill_concurrency", "prefill_prompt_tokens"),
}
# The A06 capacity sweeps' prefill-flood settings (sweep_protocol.INJECTOR_CONCURRENCY and
# INJECTOR_PROMPT_TOKENS). sweep_protocol imports this module, so they are repeated here and a
# test pins them equal.
DEFAULT_PREFILL_CONCURRENCY = 2
DEFAULT_PREFILL_PROMPT_TOKENS = 2048
# Below this, the chat template, nonce line and whole filler lines (about 30 to 50 tokens) could
# put the server's prompt size outside PREFILL_PROMPT_TOKENS_TOLERANCE of the target, and the
# flood would never count as active.
MIN_PREFILL_PROMPT_TOKENS = 512
# The test task groups of the split new runs are recorded for
# (pipelines/data/src/agentwatch_data/split-assignment-v10.toml, test_task_groups; ADR 0026).
# split-v10 refuses a release with a held-out-method row on a task that is neither a test task
# nor retired, and an experiment added to the immutable evidence store cannot be taken out, so
# the flood is refused on other tasks before anything runs. split-v10 retires split-v9's five test
# task groups, so a flood on one of them would add rows no split uses. Earlier splits declare
# other test tasks: split-v9 and before do not declare these five, so a flood recorded on one of
# them rules out a split-v9 (or earlier) split of any release that holds it, as split-v5 was ruled
# out for floods on split-v6's new tasks (ADR 0021). The agent does not depend on agentwatch_data,
# so the groups are repeated here and a test pins them to the assignment of
# evaluation-contract-v10.toml.
PREFILL_TEST_TASK_GROUPS = (
    "fix-festival-days",
    "fix-title-sort",
    "fix-basket-default",
    "fix-phone-digits",
    "fix-timeout-units",
)
# A task ID is its group plus `-r<revision>` (agentwatch_data.replay_labels.task_group).
REVISION_SUFFIX = re.compile(r"-r[0-9]+\Z")
MIN_BASELINE_REPLAYS = 3
MAX_REPLAYS_PER_ROLE = 20
# Declared before measuring: the implementation plan's 10-15% clean-replay variability target,
# taking its upper end, as the CPU demo's stable-baseline check does.
STABLE_CV_MAX = 0.15
ROOT_STEP = "agent-run"
# Every replay of these roles must succeed with readable, matching steps for a pass.
MEASURED_ROLES = ("baseline", "contended", "clean_control")
ReplayRunnerFactory = Callable[[Path, MonotonicClock], ReplayRunner]
InjectorFactory = Callable[[Sequence[str], MonotonicClock, float], list[BoundedInjector]]


@dataclass(frozen=True)
class ExperimentSettings:
    baseline_replays: int = 5
    warmup_replays: int = 1
    conditions: tuple[str, ...] = CONDITIONS
    # The injectors a `mixed` replay runs together.
    mixed: tuple[str, ...] = ("cpu", "inference")
    ramp_seconds: float = 2.0
    # Each injector's hard bound is the replay's run limit plus ramp plus this margin.
    injection_margin_seconds: float = 30.0
    cpu_workers: int = field(default_factory=available_cpus)
    inference_concurrency: int = 2
    inference_num_predict: int = 128
    retrieval_threads: int = 2
    inference_method: str = COMPETING
    prefill_concurrency: int = DEFAULT_PREFILL_CONCURRENCY
    prefill_prompt_tokens: int = DEFAULT_PREFILL_PROMPT_TOKENS

    def __post_init__(self):
        if not MIN_BASELINE_REPLAYS <= self.baseline_replays <= MAX_REPLAYS_PER_ROLE:
            raise ValueError(
                f"baseline_replays must be from {MIN_BASELINE_REPLAYS} to {MAX_REPLAYS_PER_ROLE}"
            )
        if not 0 <= self.warmup_replays <= MAX_REPLAYS_PER_ROLE:
            raise ValueError(f"warmup_replays must be from 0 to {MAX_REPLAYS_PER_ROLE}")
        if len(set(self.conditions)) != len(self.conditions) or not set(self.conditions) <= set(
            CONDITIONS
        ):
            raise ValueError(f"conditions must be distinct values of {CONDITIONS}")
        if len(set(self.mixed)) < 2 or not set(self.mixed) <= set(INJECTOR_KINDS):
            raise ValueError(f"mixed must name at least two distinct injectors of {INJECTOR_KINDS}")
        # The injectors' own hard bounds, checked before anything runs.
        require_count("cpu_workers", self.cpu_workers, available_cpus())
        require_count("inference_concurrency", self.inference_concurrency, MAX_CONCURRENCY)
        require_count("inference_num_predict", self.inference_num_predict, MAX_NUM_PREDICT)
        require_count("retrieval_threads", self.retrieval_threads, MAX_THREADS)
        if self.inference_method not in INFERENCE_METHODS:
            raise ValueError(f"inference_method must be one of {INFERENCE_METHODS}")
        require_count("prefill_concurrency", self.prefill_concurrency, MAX_PREFILL_CONCURRENCY)
        require_count("prefill_prompt_tokens", self.prefill_prompt_tokens, MAX_PROMPT_TOKENS)
        if self.prefill_prompt_tokens < MIN_PREFILL_PROMPT_TOKENS:
            raise ValueError(f"prefill_prompt_tokens must be at least {MIN_PREFILL_PROMPT_TOKENS}")
        for name in ("ramp_seconds", "injection_margin_seconds"):
            value = getattr(self, name)
            if not (math.isfinite(value) and value >= 0):
                raise ValueError(f"{name} must be finite and nonnegative")

    def injects_inference(self) -> bool:
        return any("inference" in self.kinds(condition) for condition in self.conditions)

    def require_backend(self, model_backend: str) -> None:
        """Refuse a prefill flood against any server but vLLM, before anything runs."""
        if (
            self.inference_method == PREFILL_FLOOD
            and self.injects_inference()
            and model_backend != PREFILL_BACKEND
        ):
            raise ValueError(
                f"inference_method {PREFILL_FLOOD!r} needs the {PREFILL_BACKEND} model backend, "
                f"not {model_backend!r}"
            )

    def require_task(self, task_id: str) -> None:
        """Refuse a prefill flood on a task the split assignment does not declare as test."""
        group = REVISION_SUFFIX.sub("", task_id)
        if (
            self.inference_method == PREFILL_FLOOD
            and self.injects_inference()
            and group not in PREFILL_TEST_TASK_GROUPS
        ):
            raise ValueError(
                f"inference_method {PREFILL_FLOOD!r} is the held-out method, allowed only on the "
                f"split's test task groups {list(PREFILL_TEST_TASK_GROUPS)}, not {group!r}: on "
                "any other task its rows would block the split or be left out of it"
            )

    def inference_protocol(self) -> dict:
        # The default protocol is unchanged, so its experiments keep their recorded form.
        if self.inference_method == COMPETING:
            return {
                "concurrency": self.inference_concurrency,
                "num_predict": self.inference_num_predict,
            }
        return {
            "method": PREFILL_METHOD,
            "concurrency": self.prefill_concurrency,
            "prompt_tokens": self.prefill_prompt_tokens,
        }

    def kinds(self, condition: str) -> tuple[str, ...]:
        if condition == "clean":
            return ()
        return self.mixed if condition == "mixed" else (condition,)

    def schedule(self) -> list[tuple[str, str]]:
        """(role, condition) for every replay, in run order."""
        order = [("warmup", "clean")] * self.warmup_replays
        order += [("baseline", "clean")] * self.baseline_replays
        for condition in self.conditions:
            order += [("contended", condition), ("clean_control", "clean")]
        return order

    def injection_bound_seconds(self, run_timeout_seconds: float) -> float:
        bound = run_timeout_seconds + self.ramp_seconds + self.injection_margin_seconds
        if bound > MAX_INJECTION_SECONDS:
            raise ValueError(
                f"A {run_timeout_seconds:g} s replay needs a {bound:g} s injection bound, above "
                f"the {MAX_INJECTION_SECONDS:g} s cap; lower the run limit"
            )
        return bound

    def protocol(self, run_timeout_seconds: float) -> dict:
        return {
            "version": PROTOCOL_VERSION,
            "workload": "replay of one recorded, verified agent run (agent-replay-v1)",
            "warmup_replays": self.warmup_replays,
            "baseline_replays": self.baseline_replays,
            "conditions": list(self.conditions),
            "mixed": list(self.mixed),
            "order": (
                "warm-up (discarded), clean baselines, then each condition followed by a clean "
                "control"
            ),
            "gated_roles": list(MEASURED_ROLES),
            "warmup": "recorded but never gated: a failed warm-up fails no check",
            "ramp_seconds": self.ramp_seconds,
            "run_timeout_seconds": run_timeout_seconds,
            "injection_bound_seconds": self.injection_bound_seconds(run_timeout_seconds),
            "injectors": {
                "cpu": {"workers": self.cpu_workers},
                "inference": self.inference_protocol(),
                "retrieval": {"threads": self.retrieval_threads},
            },
            "variability": {
                "statistic": (
                    "coefficient of variation (sample stdev / mean) of each step's total duration "
                    "(submission to finish) across baseline replays"
                ),
                "gate": f"root step ({ROOT_STEP}) coefficient of variation <= {STABLE_CV_MAX}",
            },
            "comparison": "descriptive: each step's duration against its baseline mean and stdev",
            "threshold": None,
        }


def build_injectors(
    kinds: Sequence[str],
    clock: MonotonicClock,
    bound_seconds: float,
    *,
    settings: ExperimentSettings,
    plan: ReplayPlan,
    task: Task,
    model_url: str,
    model_backend: str,
) -> list[BoundedInjector]:
    """The real injectors for one condition, all recording ticks in the replay's clock."""
    injectors: list[BoundedInjector] = []
    settings.require_backend(model_backend)
    settings.require_task(plan.task_id)
    for kind in kinds:
        if kind == "cpu":
            injectors.append(CpuSpinInjector(clock, bound_seconds, settings.cpu_workers))
        elif kind == "inference" and settings.inference_method == PREFILL_FLOOD:
            injectors.append(
                PrefillFloodInjector(
                    clock,
                    bound_seconds,
                    url=model_url,
                    model=plan.model,
                    concurrency=settings.prefill_concurrency,
                    prompt_tokens=settings.prefill_prompt_tokens,
                )
            )
        elif kind == "inference":
            injectors.append(
                CompetingInferenceInjector(
                    clock,
                    bound_seconds,
                    url=model_url,
                    model=plan.model,
                    # The run's own context size, so Ollama never reloads the model for it;
                    # vLLM fixed its context at startup.
                    num_ctx=plan.chat_options.get("num_ctx") if model_backend == "ollama" else None,
                    concurrency=settings.inference_concurrency,
                    num_predict=settings.inference_num_predict,
                    server=model_backend,
                )
            )
        elif kind == "retrieval":
            index = DocumentIndex.from_directory(task.docs_dir)
            queries = plan.search_queries() or [passage.heading for passage in index.passages]
            queries = list(dict.fromkeys(q[:MAX_QUERY_CHARS] for q in queries if q.strip()))
            injectors.append(
                IndexQueryFloodInjector(
                    clock,
                    bound_seconds,
                    search=functools.partial(index.search, limit=SEARCH_RESULTS),
                    queries=queries[:MAX_QUERIES],
                    threads=settings.retrieval_threads,
                )
            )
        else:
            raise ValueError(f"Unknown injector {kind!r}")
    return injectors


def method_options(inference_method: str, given: dict[str, int | None]) -> dict[str, int]:
    """The injector settings given for the chosen inference method, by setting name.

    `given` maps each method's setting names to a value, or None when it was not given. A value
    given for the other method's injector is refused: it would be silently ignored.
    """
    if inference_method not in METHOD_OPTIONS:
        raise ValueError(f"inference_method must be one of {INFERENCE_METHODS}")
    unused = [
        name
        for method, names in METHOD_OPTIONS.items()
        if method != inference_method
        for name in names
        if given.get(name) is not None
    ]
    if unused:
        options = ", ".join(f"--{name.replace('_', '-')}" for name in unused)
        raise ValueError(f"{options} do not apply to --inference-method {inference_method}")
    return {name: value for name, value in given.items() if value is not None}


def step_timings(run_dir: Path) -> dict[str, dict]:
    """Each journaled step's final state and its durations in seconds, from its own ticks."""
    _registration, records, _unusable = read_journal(run_dir / JOURNAL_FILE)
    latest: dict[str, dict] = {}
    for record in records:
        if record.get("record_type") != "step_event":
            continue
        current = latest.get(record["step_id"])
        if current is None or record["sequence"] > current["sequence"]:
            latest[record["step_id"]] = record
    timings = {}
    for step_id, event in latest.items():
        submitted, started, finished = (
            event["submitted_tick_ns"],
            event["started_tick_ns"],
            event["finished_tick_ns"],
        )
        timings[step_id] = {
            "step_type": event["step_type"],
            "state": event["state"],
            "total_seconds": (finished - submitted) / 1e9 if finished is not None else None,
            "queue_seconds": (started - submitted) / 1e9 if started is not None else None,
            "execution_seconds": (
                (finished - started) / 1e9 if None not in (started, finished) else None
            ),
        }
    return timings


def variability(durations: list[float]) -> dict:
    mean = statistics.fmean(durations)
    stdev = statistics.stdev(durations) if len(durations) > 1 else None
    return {
        "count": len(durations),
        "mean_seconds": mean,
        "stdev_seconds": stdev,
        "cv": stdev / mean if stdev is not None and mean > 0 else None,
        "min_seconds": min(durations),
        "max_seconds": max(durations),
    }


def baseline_variability(baselines: list[dict]) -> dict[str, dict]:
    """Per step completed in every baseline replay: the spread of its total duration."""
    usable = [entry["steps"] for entry in baselines if entry.get("steps")]
    if not usable:
        return {}
    common = set.intersection(
        *({step for step, t in steps.items() if t["state"] == "completed"} for steps in usable)
    )
    return {
        step: variability([steps[step]["total_seconds"] for steps in usable])
        for step in sorted(common)
    }


def compare_with_baseline(steps: dict[str, dict], baseline: dict[str, dict]) -> dict[str, dict]:
    """Descriptive per-step difference from the clean baseline; never a label."""
    comparison = {}
    for step, reference in baseline.items():
        timing = steps.get(step)
        if timing is None or timing["total_seconds"] is None:
            comparison[step] = {"status": "missing"}
            continue
        difference = timing["total_seconds"] - reference["mean_seconds"]
        stdev = reference["stdev_seconds"]
        comparison[step] = {
            "status": timing["state"],
            "total_seconds": timing["total_seconds"],
            "difference_seconds": difference,
            "ratio": timing["total_seconds"] / reference["mean_seconds"]
            if reference["mean_seconds"] > 0
            else None,
            "baseline_stdevs": difference / stdev if stdev else None,
        }
    return comparison


# Declared before any sweep: the same +-15% bound PR #64's real-vLLM check used (measured
# medians 2,082-2,083 against 2,048, +1.7%: chat template 12 tokens plus the nonce line).
PREFILL_PROMPT_TOKENS_TOLERANCE = 0.15


def _prompt_size_reached(activity: dict) -> bool:
    """Whether the server-reported median prompt size is within tolerance of the target.

    A server whose context limit is below the prompt passes the start check but never
    prefills the declared size, so a missing target or median never counts as reached.
    """
    target = activity.get("prompt_tokens_target")
    prompt_tokens = activity.get("prompt_tokens")
    median = prompt_tokens.get("median") if isinstance(prompt_tokens, dict) else None
    if not _is_number(target) or target <= 0 or not _is_number(median):
        return False
    return abs(median - target) <= PREFILL_PROMPT_TOKENS_TOLERANCE * target


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _sustained(injection: dict) -> bool:
    """Whether one injector measurably applied load until the replay asked it to stop.

    Every worker must have reported, none may have ended early (backstop, error or its own
    bound), and it must have done measurable work: a missing or partial report never counts.
    """
    activity = injection.get("activity") or {}
    if injection.get("stop_reason") != "requested":
        return False  # stopped by its duration bound or a failure, not after the replay
    kind = injection.get("injector")
    if kind == "cpu":
        started = activity.get("workers_started", 0)
        return (
            started > 0
            and activity.get("workers_reported") == started
            and activity.get("workers_stopped_by_backstop") == 0
            and activity.get("hash_rounds", 0) > 0
        )
    if kind == "inference":
        # A request still generating at the stop request loaded the server too, so a slow or
        # cold server is not mistaken for idle; any failed request means load had gaps.
        loaded = activity.get("requests_completed", 0) + activity.get(
            "requests_abandoned_in_flight", 0
        )
        return (
            activity.get("report") == "received"
            and activity.get("stopped_by_backstop") is False
            and activity.get("requests_failed") == 0
            and loaded > 0
        )
    if kind == "prefill":
        # Only completions prove load: with max_tokens=1 a request abandoned in flight never
        # finished its prefill, so unlike inference it does not count.
        return (
            activity.get("report") == "received"
            and activity.get("stopped_by_backstop") is False
            and activity.get("requests_failed") == 0
            and _is_number(activity.get("requests_completed"))
            and activity["requests_completed"] > 0
            and _prompt_size_reached(activity)
        )
    if kind == "retrieval":
        started = activity.get("threads_started", 0)
        return (
            started > 0
            and activity.get("threads_running_at_stop") == started
            and activity.get("search_errors") == []
            and activity.get("searches", 0) > 0
        )
    return False


def injection_active(log: dict) -> bool:
    """Whether every injector of a set applied sustained, measured load (see `_sustained`)."""
    injections = log.get("injections") or []
    return bool(injections) and all(_sustained(injection) for injection in injections)


class ReplayExperiment:
    def __init__(
        self,
        *,
        plan: ReplayPlan,
        settings: ExperimentSettings,
        output_dir: Path,
        run_timeout_seconds: float,
        make_runner: ReplayRunnerFactory,
        make_injectors: InjectorFactory,
        source: dict,
    ):
        self.plan = plan
        self.settings = settings
        self.output_dir = output_dir
        self.run_timeout_seconds = run_timeout_seconds
        self.injection_bound_seconds = settings.injection_bound_seconds(run_timeout_seconds)
        self.make_runner = make_runner
        self.make_injectors = make_injectors
        self.source = source
        self.cancellation = CancellationState()
        self._runner: ReplayRunner | None = None
        self.manifest: dict = {}

    def request_cancel_from_signal(self, source: str, reason: str) -> None:
        """Signal-safe: stop the current replay and any ramp, and run nothing further."""
        self.cancellation.cancel_from_signal(source, reason)
        runner = self._runner
        if runner is not None:
            runner.request_cancel_from_signal(source, reason)

    def run(self) -> dict:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.manifest = {
            "protocol": self.settings.protocol(self.run_timeout_seconds),
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "source": self.source,
            "plan": {
                "plan_sha256": self.plan.sha256(),
                "model": self.plan.model,
                "chat_options": self.plan.chat_options,
                "task_id": self.plan.task_id,
                "model_calls": len(self.plan.turns),
                "tool_calls": self.plan.tool_call_count,
            },
            "replays": [],
            "limitations": LIMITATIONS,
        }
        self._save()
        try:
            for index, (role, condition) in enumerate(self.settings.schedule()):
                if self.cancellation.event.is_set():
                    self.manifest["status"] = "cancelled"
                    break
                entry, cleanup_error = self._replay(index, role, condition)
                self.manifest["replays"].append(entry)
                self._summarize()
                self._save()
                if cleanup_error is not None:
                    raise cleanup_error
                if entry["state"] == "not_started":
                    self.manifest["status"] = "stopped_replay_not_started"
                    break
                if entry["state"] == "cancelled" or self.cancellation.event.is_set():
                    self.manifest["status"] = "cancelled"
                    break
            else:
                self.manifest["status"] = "completed"
        except InjectorCleanupError as error:
            # Contention may still be running: stop the experiment and say so loudly.
            self.manifest["status"] = "stopped_injector_cleanup_unconfirmed"
            self.manifest["error"] = f"{type(error).__name__}: {error}"[:1000]
            raise
        except BaseException as error:
            self.manifest["status"] = "failed"
            self.manifest["error"] = f"{type(error).__name__}: {error}"[:1000]
            raise
        finally:
            self.manifest["finished_at"] = datetime.now(UTC).isoformat()
            self._summarize()
            self._save()
        return self.manifest

    def _replay(
        self, index: int, role: str, condition: str
    ) -> tuple[dict, InjectorCleanupError | None]:
        """Run one replay; return its entry and any unconfirmed injector cleanup to raise."""
        name = f"{index:02d}"
        replay_dir = self.output_dir / "replays" / name
        clock = MonotonicClock()
        kinds = self.settings.kinds(condition)
        injection = InjectionSet(
            clock,
            self.make_injectors(kinds, clock, self.injection_bound_seconds),
            ramp_seconds=self.settings.ramp_seconds if kinds else 0.0,
            cancel=self.cancellation.event,
        )
        entry: dict = {
            "index": index,
            "role": role,
            "condition": condition,
            "evidence_dir": f"replays/{name}",
            "injection_log": f"injections/{name}.json" if kinds else None,
        }
        runner = self.make_runner(replay_dir, clock)
        self._runner = runner
        outcome: RunOutcome | None = None
        cleanup_error: InjectorCleanupError | None = None
        try:
            with injection:
                if self.cancellation.event.is_set():
                    raise InjectionCancelled("Cancelled before the replay started")
                outcome = runner.run()
        except InjectionCancelled:
            entry["state"] = "cancelled"
        except RunNotStarted as error:
            entry |= {"state": "not_started", "error": f"{error.stage}: {error}"[:500]}
        except InjectorCleanupError as error:
            # Raised by the caller once this replay's entry is saved.
            cleanup_error = error
            entry |= {"state": "injector_cleanup_unconfirmed", "error": str(error)[:500]}
        finally:
            self._runner = None
            if kinds:
                (self.output_dir / "injections").mkdir(parents=True, exist_ok=True)
                write_json_atomic(self.output_dir / "injections" / f"{name}.json", injection.log())
                entry["injection_cleanup_confirmed"] = injection.log()["cleanup_confirmed"]
                entry["injection_active"] = injection_active(injection.log())
        if outcome is None:
            return entry, cleanup_error
        entry |= {
            "run_id": str(outcome.run_id),
            "state": outcome.state,
            "task_passed": outcome.task_passed,
            "delivery_complete": outcome.delivery_complete,
            "resend_needed": outcome.resend_needed,
            "records_refused": outcome.records_refused,
        }
        if cleanup_error is not None:
            # The run's own state is kept, but the replay's state must stay the alarming one.
            entry |= {"run_state": outcome.state, "state": "injector_cleanup_unconfirmed"}
        try:
            entry["steps"] = step_timings(replay_dir)
        except (CoverageError, OSError) as error:
            entry["steps"] = None
            entry["steps_error"] = f"{type(error).__name__}: {error}"[:500]
        replay = runner.evidence.get("replay") or {}
        outputs = replay.get("model_outputs") or []
        entry["model_outputs_matching_source"] = sum(1 for o in outputs if o["matches_source"])
        entry["model_outputs"] = len(outputs)
        return entry, cleanup_error

    def _summarize(self) -> None:
        replays = self.manifest["replays"]
        baselines = [r for r in replays if r["role"] == "baseline"]
        reference = baseline_variability(baselines)
        self.manifest["baseline_variability"] = reference
        root = reference.get(ROOT_STEP, {})
        for entry in replays:
            if entry["role"] in ("contended", "clean_control") and entry.get("steps"):
                entry["comparison_with_baseline"] = compare_with_baseline(entry["steps"], reference)
        contended = [r for r in replays if r["role"] == "contended"]
        controls = [r for r in replays if r["role"] == "clean_control"]
        measured = [r for r in replays if r["role"] in MEASURED_ROLES]
        # The first baseline defines the workload; a missing or unreadable one fails the check.
        expected_steps = (
            sorted(baselines[0]["steps"]) if baselines and baselines[0].get("steps") else None
        )
        conditions = len(self.settings.conditions)
        self.manifest["checks"] = {
            "baseline_replays_complete": len(baselines) == self.settings.baseline_replays
            and all(_succeeded(r) for r in baselines),
            # Every baseline must contribute to the statistic, not just enough of them.
            "stable_baseline": root.get("cv") is not None
            and root["count"] == self.settings.baseline_replays
            and root["cv"] <= STABLE_CV_MAX,
            "contended_replays_complete": len(contended) == conditions
            and all(_succeeded(r) for r in contended),
            "clean_controls_complete": len(controls) == conditions
            and all(_succeeded(r) for r in controls),
            # Every gated replay needs readable steps equal to the first baseline's.
            "same_steps_every_replay": expected_steps is not None
            and all(r.get("steps") and sorted(r["steps"]) == expected_steps for r in measured),
            "injectors_cleaned_up": all(
                r.get("injection_cleanup_confirmed") is True for r in contended
            ),
            "injectors_active": bool(contended)
            and all(r.get("injection_active") is True for r in contended),
            "evidence_delivered": all(
                r.get("delivery_complete") is True for r in replays if "run_id" in r
            ),
        }
        self.manifest["passed"] = self.manifest["status"] == "completed" and all(
            self.manifest["checks"].values()
        )

    def _save(self) -> None:
        write_json_atomic(self.output_dir / MANIFEST_FILE, self.manifest)


def _succeeded(entry: dict) -> bool:
    return entry.get("state") == "completed" and entry.get("task_passed") is True


LIMITATIONS = [
    "Comparisons are observations on one host; they are not labels or causal claims",
    (
        "CPU contention is host-wide: in WSL2 it loads the whole VM, including the model "
        "server's container, so it can also slow inference"
    ),
    (
        "Retrieval contention floods an identical in-process index in the runner's own process; "
        "it slows every runner thread, not only retrieval, and is not a networked retrieval "
        "service"
    ),
    (
        "Inference contention shares the model server's request slots and device; Ollama reports "
        "no queue wait, so waiting inside it is not directly observed, while vLLM measures each "
        "request's queue wait in its trace span"
    ),
    "Temperature 0 does not guarantee identical model output; mismatches are counted per replay",
]
