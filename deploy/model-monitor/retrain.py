"""Decide whether a drift or decay breach starts the Model pipeline workflow, at most once a day.

Usage: python deploy/model-monitor/retrain.py --verdict PATH --runs PATH --output-dir DIR
           [--allow-candidate] [--already-dispatched]
Run from the repository root. --verdict is the lane's drift-verdict.json (`drift-verdict-v1`) or the
decay check's retrain-input.json (decay.py writes it; `kind` "decay", `lane` "production") and
--runs the JSON of
`gh run list --workflow model.yaml --event workflow_dispatch --json createdAt,event,status`. RUN_URL is
optional and only labels the Slack message.

A retrain is requested only by a `breach` of a real (not dry) run on the `production` lane (the
candidate lane sees synthetic demo traffic, so it counts only with --allow-candidate), and not
while a Model pipeline `workflow_dispatch` run created within the cooldown exists, whatever its
status; that list is `gh run list --workflow model.yaml --event workflow_dispatch`. A dispatch whose
creation time cannot be trusted blocks (fail closed). The cooldown stops a retrain on every
6-hourly check while a breach persists, and is shared by drift and decay: either kind's dispatch
blocks the other's. A document without `kind` is a drift verdict; a decay document is decided only
for the production lane, never the candidate lane (decay is evaluated for production only, so
--allow-candidate does not widen it), and a `kind` that is neither is refused.

A second command, `redeploy-message --outcome OUTCOME [--pipeline-run-id ID]
[--cause drift|decay] --output FILE`, writes
the Slack message that ends the chain after the dispatch (see `redeploy_slack_payload`).

It writes retrain.json (`{"trigger", "reason"}`) always and retrain-slack.json only when the
workflow should be dispatched (a stale one is removed), prints `trigger=true` or `trigger=false` for
$GITHUB_OUTPUT, and exits 0 for every decision and 1 when an input cannot be read. It dispatches
nothing itself and sends nothing: the workflow runs `gh workflow run` and posts the Slack file.
"""

import argparse
import importlib.util
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Load a sibling module by path under its own name (the folder is not a package and must not
    go on sys.path: the deploy and monitor folders each hold a `decide.py`)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_alert = _load_by_path("model_monitor_alert", HERE / "alert.py")
_run = _load_by_path("model_monitor_run", HERE / "run.py")
trusted_moment = _alert.trusted_moment
write_atomic = _run.write_atomic

COOLDOWN_HOURS = 24
DISPATCH_EVENT = "workflow_dispatch"  # how this workflow starts a retrain; only these runs count
DRIFT_KIND = "drift"  # a document without `kind` is a drift verdict
DECAY_KIND = "decay"
KINDS = (DRIFT_KIND, DECAY_KIND)
RETRAIN_LANES = ("production",)  # the lanes whose breach starts a retrain by default
CANDIDATE_LANE = "candidate"  # sees synthetic demo traffic, so it retrains only when allowed
CANDIDATE_REFUSAL = (
    "candidate lane breaches are reported but never start a retrain "
    "unless retrain_on_candidate is set"
)
DECAY_LANE = "production"
DECAY_LANE_REFUSAL = "decay is evaluated for the production lane only; this lane never retrains"
ALREADY_DISPATCHED = "a retrain was already dispatched in this run"
LANE_LIMIT = 64
RESULT_FILE = "retrain.json"
SLACK_FILE = "retrain-slack.json"
REDEPLOY_COMMAND = "redeploy-message"
# Outcomes of the chain after the dispatch that are not a GitHub conclusion; any other outcome is
# the Model pipeline run's own conclusion (`failure`, `cancelled`, `skipped`, ...).
OUTCOME_SUCCESS = "success"
OUTCOME_NOT_FOUND = "not_found"
OUTCOME_POLL_TIMEOUT = "poll_timeout"
OUTCOME_DEPLOY_DISPATCH_FAILED = "deploy_dispatch_failed"
OUTCOME_LIMIT = 64
# What started the retrain, for the end-of-chain message: the 6-hourly drift check or the weekly
# decay check.
DEFAULT_CAUSE = "drift"
CAUSES = (DEFAULT_CAUSE, "decay")


@dataclass(frozen=True)
class RetrainDecision:
    trigger: bool
    reason: str


def _blocking_dispatch(
    recent_runs: Sequence[object], now: datetime, cooldown: timedelta
) -> str | None:
    """Why a recent dispatch of the Model pipeline workflow blocks a retrain, or None.

    Only `workflow_dispatch` runs count (a push, a pull request or a schedule run is a different
    activity and says nothing about retraining), whatever their status. A dispatch whose time cannot
    be trusted fails closed: it may be a recent one, and the cooldown exists to stop repeats.
    """
    for entry in recent_runs:
        if not isinstance(entry, Mapping) or entry.get("event") != DISPATCH_EVENT:
            continue
        created = trusted_moment(entry.get("createdAt"), now)
        if created is None:
            return (
                "a Model pipeline dispatch has an unreadable creation time, so it counts as recent"
            )
        if now - created < cooldown:
            return f"a Model pipeline dispatch was created at {_alert.isoformat(created)}"
    return None


def retrain_decision(
    document: Mapping[str, object],
    recent_runs: Sequence[object],
    *,
    now: datetime,
    cooldown_hours: int = COOLDOWN_HOURS,
    allow_candidate: bool = False,
    already_dispatched: bool = False,
) -> RetrainDecision:
    """Whether to dispatch the Model pipeline workflow for this verdict.

    Only a breach of a real (not dry) run on a known lane retrains; the candidate lane only with
    `allow_candidate` and only for drift (a decay document is for the production lane alone), and
    then at most one dispatch per `cooldown_hours`, whichever kind dispatched last. With
    `already_dispatched` (an earlier lane of the same run dispatched), no further one is started. `recent_runs` are the
    Model pipeline `workflow_dispatch` runs as `gh run list` reports them.
    """
    status = document.get("status")
    if status != "breach":
        return RetrainDecision(False, f"the verdict is {status!r}; only a breach retrains")
    if document.get("dry_run"):
        return RetrainDecision(False, "the verdict is from a dry run; a dry run starts nothing")
    kind = document.get("kind", DRIFT_KIND)
    if kind not in KINDS:
        return RetrainDecision(False, f"the verdict kind {str(kind)[:LANE_LIMIT]!r} is not known")
    lane = document.get("lane")
    if kind == DECAY_KIND and lane != DECAY_LANE:
        return RetrainDecision(False, DECAY_LANE_REFUSAL)
    if lane == CANDIDATE_LANE:
        if not allow_candidate:
            return RetrainDecision(False, CANDIDATE_REFUSAL)
    elif lane not in RETRAIN_LANES:
        return RetrainDecision(False, f"the lane {str(lane)[:LANE_LIMIT]!r} is not a known lane")
    if already_dispatched:
        return RetrainDecision(False, ALREADY_DISPATCHED)
    blocking = _blocking_dispatch(recent_runs, now, timedelta(hours=cooldown_hours))
    if blocking is not None:
        return RetrainDecision(
            False, f"{blocking}; at most one retrain starts per {cooldown_hours} hours"
        )
    return RetrainDecision(
        True, f"the {kind} verdict is a breach and no recent Model pipeline dispatch"
    )


def _escape(value: object) -> str:
    return " ".join(str(value).split()).translate(_alert.SLACK_ESCAPES)


def slack_payload(document: Mapping[str, object], run_url: str) -> dict[str, str]:
    """The Slack message for a dispatched retrain; names the run and never a credential."""
    lane = str(document.get("lane"))[:LANE_LIMIT]
    demo = " This is a candidate-lane (demo traffic) breach." if lane == CANDIDATE_LANE else ""
    kind = "decay" if document.get("kind") == DECAY_KIND else "drift"
    lines = [
        (
            f"AgentWatch model {kind} breach on the {lane} lane: retraining was dispatched through"
            f" the Model pipeline workflow on main.{demo}"
        ),
        "The deploy workflow deploys the result only if the pipeline's gates admit it.",
        f"Run: {run_url or 'not available'}",
    ]
    return {"text": "\n".join(_escape(line) for line in lines)}


def redeploy_slack_payload(
    outcome: str, pipeline_run_id: str, run_url: str, cause: str = DEFAULT_CAUSE
) -> dict[str, str]:
    """The Slack message that makes the end of the retrain chain visible.

    `outcome` is `success` (the Model pipeline run succeeded and the deploys were dispatched),
    `not_found` (the run the retrain started never appeared), `poll_timeout` (it did not finish in
    time), `deploy_dispatch_failed` (it succeeded but a deploy could not be dispatched) or the
    run's own conclusion (`failure`, `cancelled`, ...). Every outcome but `success` and
    `deploy_dispatch_failed` says plainly that no deploy was dispatched.
    """
    outcome = outcome[:OUTCOME_LIMIT]
    pipeline = (
        f"Model pipeline run {pipeline_run_id[:OUTCOME_LIMIT]}"
        if pipeline_run_id
        else "the Model pipeline run"
    )
    prefix = f"AgentWatch model {cause[:OUTCOME_LIMIT]} retrain:"
    if outcome == OUTCOME_SUCCESS:
        lines = [
            (
                f"{prefix} {pipeline} succeeded, so the deploy workflow was dispatched for the"
                " candidate lane, then the production lane."
            ),
            (
                "Each deploy skips a lane that is pinned or already serves the newest version, so"
                " a skipped deploy is expected when the pipeline's gates admitted no new model."
            ),
        ]
    elif outcome == OUTCOME_NOT_FOUND:
        lines = [
            (
                f"{prefix} could not find the Model pipeline run that retraining started within"
                " two minutes, so no deploy was dispatched."
            )
        ]
    elif outcome == OUTCOME_POLL_TIMEOUT:
        lines = [
            (
                f"{prefix} {pipeline} did not finish within 50 minutes, so no deploy was"
                " dispatched. Check the run and deploy by hand if it pushed a model."
            )
        ]
    elif outcome == OUTCOME_DEPLOY_DISPATCH_FAILED:
        lines = [
            (
                f"{prefix} {pipeline} succeeded, but the workflow could not dispatch a deploy."
                " Check the Deploy model runs and deploy by hand if a lane is missing."
            )
        ]
    else:
        lines = [f"{prefix} {pipeline} ended with {outcome}, so no deploy was dispatched."]
    lines.append(f"Run: {run_url or 'not available'}")
    return {"text": "\n".join(_escape(line) for line in lines)}


class InputError(Exception):
    """An input file that cannot be used; the message is one line and quotes no file content."""


def _read_json(path: Path, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise InputError(
            f"cannot read the {label} file {path.name}: {type(error).__name__}"
        ) from None
    except (ValueError, RecursionError):
        raise InputError(f"the {label} file {path.name} is not valid JSON") from None


def _read_inputs(verdict_path: Path, runs_path: Path) -> tuple[Mapping[str, object], list]:
    document = _read_json(verdict_path, "verdict")
    if not isinstance(document, dict):
        raise InputError(f"the verdict file {verdict_path.name} is not a JSON object")
    runs = _read_json(runs_path, "runs")
    if not isinstance(runs, list):
        raise InputError(f"the runs file {runs_path.name} is not a JSON list")
    return document, runs


def _json_text(value: object) -> str:
    return json.dumps(value, indent=2, allow_nan=False) + "\n"


def _clear_outputs(output_dir: Path) -> None:
    """Remove both files, so a result from an earlier run is never mistaken for this one's."""
    for name in (RESULT_FILE, SLACK_FILE):
        (output_dir / name).unlink(missing_ok=True)


def _redeploy_message_main(argv: Sequence[str], env: Mapping[str, str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"retrain.py {REDEPLOY_COMMAND}",
        description="Write the Slack message for the end of the retrain chain.",
    )
    parser.add_argument("--outcome", required=True)
    parser.add_argument("--pipeline-run-id", default="")
    parser.add_argument("--cause", choices=CAUSES, default=DEFAULT_CAUSE)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if not args.outcome.strip():
        print("retrain: could not write the message: the outcome is empty", file=sys.stderr)
        return 1
    payload = redeploy_slack_payload(
        args.outcome, args.pipeline_run_id, env.get("RUN_URL", ""), args.cause
    )
    try:
        write_atomic(args.output, _json_text(payload))
    except OSError as error:
        print(f"retrain: could not write the message: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments and arguments[0] == REDEPLOY_COMMAND:
        return _redeploy_message_main(arguments[1:], os.environ if env is None else env)
    parser = argparse.ArgumentParser(
        prog="retrain.py", description="Decide whether a drift or decay breach retrains the model."
    )
    parser.add_argument("--verdict", required=True, type=Path)
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--already-dispatched",
        action="store_true",
        help="an earlier lane of this run already dispatched, so record this lane as not triggering",
    )
    parser.add_argument(
        "--allow-candidate",
        action="store_true",
        help="let a candidate-lane breach start a retrain (its traffic is synthetic demo traffic)",
    )
    args = parser.parse_args(arguments)
    run_url = (os.environ if env is None else env).get("RUN_URL", "")
    try:
        _clear_outputs(args.output_dir)
        document, runs = _read_inputs(args.verdict, args.runs)
        decision = retrain_decision(
            document,
            runs,
            now=clock(),
            allow_candidate=args.allow_candidate,
            already_dispatched=args.already_dispatched,
        )
        write_atomic(
            args.output_dir / RESULT_FILE,
            _json_text({"trigger": decision.trigger, "reason": decision.reason}),
        )
        if decision.trigger:
            write_atomic(args.output_dir / SLACK_FILE, _json_text(slack_payload(document, run_url)))
    except (InputError, OSError) as error:
        message = " ".join(str(error).split()) or type(error).__name__
        print(f"retrain: could not decide: {message}", file=sys.stderr)
        return 1
    print(f"trigger={'true' if decision.trigger else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
