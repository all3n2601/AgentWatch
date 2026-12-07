"""The weekly decay check's glue around `agentwatch_model.decay_rescore` (decay-v1).

Three subcommands, run from the repository root with the standard library only:

    python deploy/model-monitor/decay.py serving --project P --region R
    python deploy/model-monitor/decay.py resolve --candidates DIR --contracts-dir DIR --schemas-dir DIR
    python deploy/model-monitor/decay.py report --verdict FILE --exit-code N --model-version V
        --output-dir DIR [--previous FILE] [--run-url URL] [--dry-run]

`serving` reads which model version the production Cloud Run service serves (its revision's
`model-version` label, through registry.read_serving) and prints `model_version=` and
`model_package=` for $GITHUB_OUTPUT. It refuses a service that serves no version or a package
other than `attribution-champion`: decay is only ever evaluated for the production lane.

`resolve` prints `contract=` and `schema=` for the decay command: the contract file whose
`version` is the one the pair's own candidates report names (decay_rescore then checks the hash,
so a changed file under the same version is refused there), and the newest frozen validation
schema (`steps-v<major>.<minor>.pbtxt`). That schema is a convention, not a lookup: the re-score
refuses an evidence release validated against another schema, which fails the job loudly instead
of judging on an unvalidated release.

`report` reads the verdict the decay command wrote and turns it into what the workflow needs:
`metrics.json` (the points for publish_metrics.py), `summary.md`, `slack.json` (only when a
message is due and this is not a dry run) and `retrain-input.json` (`kind` "decay", `lane`
"production"; the document retrain.py decides on). It prints `status=` and `alert=` for
$GITHUB_OUTPUT and exits 0 for every valid verdict, `no_new_evidence` and `breach` included,
and 1 when the verdict cannot be trusted.

What counts as trusted (decay_rescore's own contract: read `status` from the file, whatever the
exit status): the file exists and is a `decay-verdict-v1` object with a known status, and the
command's exit code agrees with it (0 for ok or no_new_evidence, 1 for breach). Exit 2 (not
re-scored), any other code, a missing or unreadable file, or a code that contradicts the status
(for example the import-failure exit 1 beside a leftover ok) is an error, never a verdict.

Only measured values become metrics: `no_new_evidence` publishes nothing, because the macro F1
drop was not measured and an absent point is not a zero. Slack is told of a `breach`, and once
of a return to `ok` after a `breach`; `no_new_evidence` and a first `ok` are quiet.
"""

import argparse
import importlib.util
import json
import math
import os
import re
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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


_registry = _load_by_path("model_monitor_decay_registry", HERE / "registry.py")
_alert = _load_by_path("model_monitor_decay_alert", HERE / "alert.py")
_run = _load_by_path("model_monitor_decay_run", HERE / "run.py")
Runner = _registry.Runner
gcloud_runner = _registry.gcloud_runner
GcloudError = _registry.GcloudError
MonitorError = _registry.MonitorError
write_atomic = _run.write_atomic
markdown_text = _alert.markdown_text
SLACK_ESCAPES = _alert.SLACK_ESCAPES

LANE = "production"
KIND = "decay"
CHAMPION_PACKAGE = "attribution-champion"  # must match PACKAGES["production"] in model-deploy
VERDICT_SCHEMA = "decay-verdict-v1"  # must match decay_rescore.SCHEMA
OK, BREACH, NO_NEW_EVIDENCE = "ok", "breach", "no_new_evidence"
STATUSES = (OK, BREACH, NO_NEW_EVIDENCE)
# decay_rescore's exit status for each verdict; 2 (not re-scored) is never a verdict.
EXIT_FOR_STATUS: Mapping[str, int] = {OK: 0, NO_NEW_EVIDENCE: 0, BREACH: 1}
METRIC_NAME = "agentwatch/decay/macro_f1_drop"
MODEL_VERSION = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")  # a Cloud Run label value
SCHEMA_FILE = re.compile(r"steps-v(\d+)\.(\d+)\.pbtxt")
CONTRACT_GLOB = "evaluation-contract*.toml"
MAX_JSON_BYTES = 32 * 1024 * 1024  # a candidates report or a verdict; far above either in practice
VERDICT_TEXT_LIMIT = 1500
METRICS_FILE = "metrics.json"
SUMMARY_FILE = "summary.md"
SLACK_FILE = "slack.json"
RETRAIN_INPUT_FILE = "retrain-input.json"
OUTPUT_FILES = (METRICS_FILE, SUMMARY_FILE, SLACK_FILE, RETRAIN_INPUT_FILE)
UNMEASURED = "not measured"


class DecayCheckError(Exception):
    """The check cannot continue; the message is one line and quotes no file content."""


def _read_json_object(path: Path, label: str) -> dict:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_JSON_BYTES + 1)
    except OSError as error:
        raise DecayCheckError(
            f"cannot read the {label} {path.name}: {type(error).__name__}"
        ) from None
    if len(raw) > MAX_JSON_BYTES:
        raise DecayCheckError(f"the {label} {path.name} is larger than {MAX_JSON_BYTES} bytes")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise DecayCheckError(f"the {label} {path.name} is not valid JSON") from None
    if not isinstance(value, dict):
        raise DecayCheckError(f"the {label} {path.name} is not a JSON object")
    return value


# --- serving -------------------------------------------------------------------------------------


def serving_version(*, project: str, region: str, runner: Runner) -> str:
    """The model version the production service's serving revision carries."""
    try:
        serving = _registry.read_serving(
            "production", project=project, region=region, runner=runner
        )
    except MonitorError as error:
        raise DecayCheckError(f"cannot read the production service: {error}") from None
    if serving.version is None:
        raise DecayCheckError("the production service serves no model version label")
    if serving.package != CHAMPION_PACKAGE:
        raise DecayCheckError(
            f"the production revision's model package is {serving.package!r}, "
            f"not {CHAMPION_PACKAGE!r}"
        )
    return serving.version


# --- resolve -------------------------------------------------------------------------------------


def resolve_contract(candidates_dir: Path, contracts_dir: Path) -> Path:
    """The contract file the pair was evaluated under, by the version its report names."""
    report = _read_json_object(candidates_dir / "report.json", "candidates report")
    contract = report.get("contract")
    version = contract.get("version") if isinstance(contract, dict) else None
    if not isinstance(version, str) or not version:
        raise DecayCheckError("the candidates report names no contract version")
    matches = []
    for path in sorted(contracts_dir.glob(CONTRACT_GLOB)):
        try:
            parsed = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise DecayCheckError(f"cannot read the contract file {path.name}") from None
        if parsed.get("version") == version:
            matches.append(path)
    if len(matches) != 1:
        raise DecayCheckError(
            f"{len(matches)} contract files in {contracts_dir} have version {version!r}; need 1"
        )
    return matches[0]


def newest_schema(schemas_dir: Path) -> Path:
    """The frozen validation schema with the highest `steps-v<major>.<minor>` version."""
    versioned = []
    for path in schemas_dir.iterdir() if schemas_dir.is_dir() else []:
        match = SCHEMA_FILE.fullmatch(path.name)
        if match:
            versioned.append(((int(match[1]), int(match[2])), path))
    if not versioned:
        raise DecayCheckError(f"{schemas_dir} holds no steps-v<major>.<minor>.pbtxt schema")
    return max(versioned)[1]


# --- report --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measurement:
    """What the re-score measured, for the messages; every field may be None (not measured)."""

    macro_f1: float | None
    registered_macro_f1: float | None
    labelled_steps: int | None
    experiments: int | None
    max_drop: float | None


@dataclass(frozen=True)
class Outputs:
    status: str
    alert: str | None
    files: Mapping[str, str]


def _finite(value: object) -> float | None:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else None  # type: ignore[arg-type]


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _path(document: Mapping[str, object], *keys: str) -> object:
    value: object = document
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def read_verdict(path: Path) -> dict:
    """The verdict document, validated for what this driver reads."""
    document = _read_json_object(path, "decay verdict")
    if document.get("schema") != VERDICT_SCHEMA:
        raise DecayCheckError(f"the decay verdict is not a {VERDICT_SCHEMA} document")
    status = document.get("status")
    if status not in STATUSES:
        raise DecayCheckError("the decay verdict has no known status")
    if not isinstance(document.get("verdict"), str):
        raise DecayCheckError("the decay verdict has no verdict text")
    drop = document.get("macro_f1_drop")
    if status == NO_NEW_EVIDENCE:
        if drop is not None:
            raise DecayCheckError("a no_new_evidence verdict must not carry a macro F1 drop")
    elif _finite(drop) is None:
        raise DecayCheckError(f"a {status} verdict needs a finite macro F1 drop")
    return document


def read_previous_status(path: Path | None) -> str | None:
    """The previous verdict's status, or None (a first run or an unusable file is not an error)."""
    if path is None:
        return None
    try:
        status = read_verdict(path)["status"]
    except DecayCheckError:
        return None
    return status


def check_exit_code(status: str, exit_code: int) -> None:
    expected = EXIT_FOR_STATUS[status]
    if exit_code != expected:
        raise DecayCheckError(
            f"the re-score exited {exit_code} but its verdict is {status} (expected {expected}); "
            "the verdict is not trusted"
        )


def measurement(document: Mapping[str, object]) -> Measurement:
    return Measurement(
        macro_f1=_finite(_path(document, "rescored", "unseen_task_groups", "macro_f1")),
        registered_macro_f1=_finite(_path(document, "registered", "macro_f1")),
        labelled_steps=_count(_path(document, "rescored", "unseen_task_groups", "labelled_steps")),
        experiments=_count(_path(document, "rescored", "unseen_task_groups", "experiments")),
        max_drop=_finite(_path(document, "thresholds", "max_macro_f1_drop")),
    )


def metric_points(document: Mapping[str, object], model_version: str) -> list[dict]:
    """The decay metric for a measured verdict; nothing for no_new_evidence (not a zero)."""
    if document["status"] == NO_NEW_EVIDENCE:
        return []
    labels = {"lane": LANE, "model_version": model_version}
    return [{"metric": METRIC_NAME, "value": _finite(document["macro_f1_drop"]), "labels": labels}]


def alert_kind(status: str, previous_status: str | None, *, dry_run: bool) -> str | None:
    """`breach` on a breach, `recovered` on the first ok after one; never on no_new_evidence."""
    if dry_run:
        return None
    if status == BREACH:
        return "breach"
    if status == OK and previous_status == BREACH:
        return "recovered"
    return None


def retrain_input(document: Mapping[str, object], model_version: str, *, dry_run: bool) -> dict:
    return {
        "kind": KIND,
        "lane": LANE,
        "status": document["status"],
        "model_version": model_version,
        "dry_run": dry_run,
    }


def _number(value: float | None, digits: int = 4) -> str:
    return UNMEASURED if value is None else f"{value:.{digits}f}"


def _one_line(text: object, limit: int = VERDICT_TEXT_LIMIT) -> str:
    return " ".join(str(text).split())[:limit]


def _escape(value: object) -> str:
    return _one_line(value).translate(SLACK_ESCAPES)


def slack_payload(
    document: Mapping[str, object], alert: str, model_version: str, run_url: str
) -> dict[str, str]:
    seen = measurement(document)
    run_line = f"Run: {run_url or 'not available'}"
    if alert == "recovered":
        lines = [
            f"AgentWatch model decay, {LANE} lane: back to ok after an earlier breach.",
            (
                f"Model {model_version}: macro F1 {_number(seen.macro_f1)} on newer recorded "
                f"evidence against the registered {_number(seen.registered_macro_f1)}."
            ),
            run_line,
        ]
    else:
        lines = [
            f"AgentWatch model decay, {LANE} lane: breach.",
            (
                f"Model {model_version}: macro F1 {_number(seen.macro_f1)} on "
                f"{seen.labelled_steps} labelled steps from {seen.experiments} newer experiments "
                f"of task groups it never trained on, against the registered "
                f"{_number(seen.registered_macro_f1)} (limit: a drop of {_number(seen.max_drop, 2)})."
            ),
            (
                "This is observed on newer recorded evidence, not a measured cause. The retrain "
                "check decides next whether to dispatch the Model pipeline workflow."
            ),
            run_line,
        ]
    return {"text": "\n".join(_escape(line) for line in lines)}


def summary_markdown(
    document: Mapping[str, object],
    model_version: str,
    alert: str | None,
    previous_status: str | None,
    run_url: str,
) -> str:
    seen = measurement(document)
    status = str(document["status"])
    quiet_note = (
        "- No Slack message, metric or retrain: no newer labelled evidence could be judged, "
        "and that is not a measurement."
    )
    quiet = [quiet_note] if status == NO_NEW_EVIDENCE else []
    drop = _number(_finite(document.get("macro_f1_drop")))
    judged = f"{_number(seen.labelled_steps, 0)} labelled steps from {_number(seen.experiments, 0)}"
    lines = [
        f"## Model decay: {LANE}",
        "",
        f"- Verdict: {status}",
        f"- Model: {markdown_text(model_version)}",
        f"- Registered test macro F1: {_number(seen.registered_macro_f1)}",
        f"- Re-scored macro F1 (unseen task groups): {_number(seen.macro_f1)}",
        f"- Macro F1 drop: {drop} (limit {_number(seen.max_drop, 2)})",
        f"- Newer evidence judged: {judged} experiments",
        f"- Previous verdict: {previous_status or 'none found'}",
        f"- Alert: {alert or 'none'}",
        f"- Run: {markdown_text(run_url or 'not available')}",
        *quiet,
        "",
        markdown_text(_one_line(document["verdict"])),
    ]
    return "\n".join(lines) + "\n"


def _json_text(value: object) -> str:
    return json.dumps(value, indent=2, allow_nan=False) + "\n"


def build_outputs(
    document: Mapping[str, object],
    *,
    model_version: str,
    previous_status: str | None,
    dry_run: bool,
    run_url: str,
) -> Outputs:
    status = str(document["status"])
    alert = alert_kind(status, previous_status, dry_run=dry_run)
    files = {
        METRICS_FILE: _json_text(metric_points(document, model_version)),
        SUMMARY_FILE: summary_markdown(document, model_version, alert, previous_status, run_url),
        RETRAIN_INPUT_FILE: _json_text(retrain_input(document, model_version, dry_run=dry_run)),
    }
    if alert is not None:
        files[SLACK_FILE] = _json_text(slack_payload(document, alert, model_version, run_url))
    return Outputs(status, alert, files)


def report(
    verdict_path: Path,
    exit_code: int,
    *,
    model_version: str,
    output_dir: Path,
    previous_path: Path | None,
    dry_run: bool,
    run_url: str,
) -> Outputs:
    """Validate the verdict and its exit code, then write the files.

    The four output files are removed first, so after an error none of them exists and the
    workflow can tell a validated verdict (retrain-input.json exists) from a broken check.
    """
    for name in OUTPUT_FILES:  # a result from an earlier run is never mistaken for this one's
        (output_dir / name).unlink(missing_ok=True)
    if not MODEL_VERSION.fullmatch(model_version):
        raise DecayCheckError("the model version is not a usable version label")
    document = read_verdict(verdict_path)
    check_exit_code(str(document["status"]), exit_code)
    outputs = build_outputs(
        document,
        model_version=model_version,
        previous_status=read_previous_status(previous_path),
        dry_run=dry_run,
        run_url=run_url,
    )
    for name, text in outputs.files.items():
        write_atomic(output_dir / name, text)
    return outputs


# --- command line --------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="decay.py", description="Glue for the weekly decay check."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    serving = commands.add_parser("serving", help="the model version production serves")
    serving.add_argument("--project", required=True)
    serving.add_argument("--region", required=True)
    resolve = commands.add_parser("resolve", help="the contract and schema the re-score needs")
    resolve.add_argument("--candidates", required=True, type=Path)
    resolve.add_argument("--contracts-dir", required=True, type=Path)
    resolve.add_argument("--schemas-dir", required=True, type=Path)
    report_parser = commands.add_parser("report", help="turn the verdict into the job's files")
    report_parser.add_argument("--verdict", required=True, type=Path)
    report_parser.add_argument("--exit-code", required=True, type=int)
    report_parser.add_argument("--model-version", required=True)
    report_parser.add_argument("--output-dir", required=True, type=Path)
    report_parser.add_argument("--previous", type=Path, help="the previous decay-verdict.json")
    report_parser.add_argument("--run-url", default="")
    report_parser.add_argument("--dry-run", action="store_true", help="write no slack.json")
    return parser


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    runner: Runner = gcloud_runner,
) -> int:
    args = _parser().parse_args(argv)
    run_url = args.run_url if args.command == "report" else ""
    run_url = run_url or (os.environ if env is None else env).get("RUN_URL", "")
    try:
        if args.command == "serving":
            version = serving_version(project=args.project, region=args.region, runner=runner)
            print(f"model_version={version}")
            print(f"model_package={CHAMPION_PACKAGE}")
        elif args.command == "resolve":
            print(f"contract={resolve_contract(args.candidates, args.contracts_dir)}")
            print(f"schema={newest_schema(args.schemas_dir)}")
        else:
            outputs = report(
                args.verdict,
                args.exit_code,
                model_version=args.model_version,
                output_dir=args.output_dir,
                previous_path=args.previous,
                dry_run=args.dry_run,
                run_url=run_url,
            )
            print(f"status={outputs.status}")
            print(f"alert={outputs.alert or 'none'}")
    except (DecayCheckError, GcloudError, OSError) as error:
        print(f"decay: {_one_line(error) or type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
