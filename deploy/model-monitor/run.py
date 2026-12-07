"""Run one lane's model drift check and write the versioned verdict files.

Usage: python deploy/model-monitor/run.py --lane candidate|production --output-dir DIR
           [--previous PATH] [--dry-run]
Run from the repository root with GCP_PROJECT_ID, GCP_LOCATION and AGENTWATCH_DEPLOY_CHECK_TOKEN
(the platform bearer for the worker). GCP_ARTIFACT_REPOSITORY names the model repository (default
`agentwatch-models`); RUN_URL is optional and only labels the record.

The flow follows docs/superpowers/specs/2026-12-07-model-drift-monitoring-design.md: read the model
version the lane's Cloud Run revision serves, download the training reference registered under that
version, ask the worker to count the live rows into the reference's bins (`POST /v1/live/drift`),
check that the worker serves the model the reference describes, and decide the verdict with
`decide.py` and the declared thresholds (`drift-v2.toml`, which leaves out the inputs the worker
never serves live and lists them as `unscored` in the verdict). It writes drift-verdict.json
(`drift-verdict-v1`), metrics.json and summary.md into --output-dir (a dry run's verdict carries
`"dry_run": true` and is ignored as a previous verdict), plus slack.json when an alert is due and
this is not a dry run, and exits 0 for every verdict including `breach` (a breach is a result, not a job
failure) and 1 for a setup or transport error.

`gcloud` runs through an injected `Runner` and the worker call through an injected `Post`. The
bearer token goes only into the worker call's Authorization header and is scrubbed from every text
this driver returns or writes.
"""

import argparse
import importlib.util
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Load a sibling module by path under its own name.

    The deploy and monitor folders each hold a `decide.py` and neither folder is a package, so
    neither may go on sys.path: the second `import decide` would silently get the first.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_decide = _load_by_path("model_monitor_decide", HERE / "decide.py")
_smoke = _load_by_path("model_monitor_smoke", HERE.parent / "model-deploy" / "smoke.py")
_alert = _load_by_path("model_monitor_alert", HERE / "alert.py")
_registry = _load_by_path("model_monitor_registry", HERE / "registry.py")
load_thresholds = _decide.load_thresholds
decide = _decide.decide
Thresholds = _decide.Thresholds
Verdict = _decide.Verdict
NoRedirect = _smoke.NoRedirect
MAX_BODY_BYTES: int = _smoke.MAX_BODY_BYTES
# Re-exported: the names the tests and the workflow use.
should_alert = _alert.should_alert
metric_points = _alert.metric_points
slack_payload = _alert.slack_payload
summary_markdown = _alert.summary_markdown
markdown_text = _alert.markdown_text
carried_alerted_at = _alert.carried_alerted_at
usable_previous = _alert.usable_previous
isoformat = _alert.isoformat
VERDICT_VERSION = _alert.VERDICT_VERSION
GcloudError = _registry.GcloudError
MonitorError = _registry.MonitorError
Serving = _registry.Serving
Lane = _registry.Lane
Runner = _registry.Runner
SERVICES = _registry.SERVICES
VERSION_LABEL = _registry.VERSION_LABEL
DEFAULT_REPOSITORY = _registry.DEFAULT_REPOSITORY
gcloud_runner = _registry.gcloud_runner
read_serving = _registry.read_serving
fetch_reference = _registry.fetch_reference
mapping_field = _registry.mapping_field

# (url, headers, JSON body, timeout seconds) -> (HTTP status, body text)
Post = Callable[[str, Mapping[str, str], Mapping[str, Any], float], tuple[int, str]]

DRIFT_PATH = "/v1/live/drift"
THRESHOLDS_FILE = HERE / "drift-v2.toml"
TOKEN_ENV = "AGENTWATCH_DEPLOY_CHECK_TOKEN"
WORKER_TIMEOUT_SECONDS = 30.0
REASON_LIMIT = 300
TRUNCATION_REASONS = ("max_runs", "deadline")  # the worker's `truncated_by` values


@dataclass(frozen=True)
class Outcome:
    document: dict[str, Any]
    alert: str | None  # "changed", "reminder" or None


def post_json(
    url: str, headers: Mapping[str, str], body: Mapping[str, Any], timeout: float
) -> tuple[int, str]:
    """POST `body` as JSON without following redirects; read at most MAX_BODY_BYTES back."""
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BODY_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_BODY_BYTES).decode("utf-8", "replace")


def scrub(text: str, token: str) -> str:
    return text.replace(token, "[redacted]") if token else text


def drift_request(reference: Mapping[str, Any], thresholds: Thresholds) -> dict[str, Any]:
    """The worker's request: each feature's bins from the reference, the window from thresholds."""
    features = []
    for name, feature in reference["features"].items():
        bins_key = "edges" if feature["kind"] == "numeric" else "categories"
        features.append({"name": name, "kind": feature["kind"], bins_key: feature[bins_key]})
    return {
        "feature_version": reference["feature_version"],
        "window_hours": thresholds.window_hours,
        "max_runs": thresholds.max_runs,
        "features": features,
    }


def call_drift(
    base_url: str, token: str, body: Mapping[str, Any], post: Post
) -> tuple[int, dict[str, Any]]:
    """POST the request to the worker; (status, JSON object), where a non-200 body may be empty."""
    url = base_url.rstrip("/") + DRIFT_PATH
    try:
        status, text = post(url, {"Authorization": f"Bearer {token}"}, body, WORKER_TIMEOUT_SECONDS)
    except Exception as error:  # noqa: BLE001 - any transport failure is a MonitorError
        # The type only: the message may quote the request, headers included.
        raise MonitorError(f"the drift request failed: {type(error).__name__}") from None
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        parsed = None
    if status == 200 and not isinstance(parsed, dict):
        raise MonitorError("the drift response is not a JSON object")
    return status, parsed if isinstance(parsed, dict) else {}


def _conflict_reason(body: Mapping[str, Any], token: str) -> str:
    detail = body.get("detail")
    text = detail if isinstance(detail, str) and detail else "the worker refused to count"
    return scrub(text, token)[:REASON_LIMIT]


def verdict_document(
    *,
    lane: Lane,
    serving: Serving,
    reference: Mapping[str, Any] | None,
    thresholds: Thresholds,
    verdict: Verdict,
    generated_at: datetime,
    run_url: str,
    alerted_at: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The `drift-verdict-v1` document: the decision and where it came from, never a count.

    A dry run adds `"dry_run": true` (the key is absent otherwise): nothing was sent for it, so a
    later run ignores it as a previous verdict. `truncated_by` is informational and comes from the
    worker through `decide` unchecked, so anything but the two known reasons is recorded as null.
    """
    truncated_by = verdict.truncated_by if verdict.truncated_by in TRUNCATION_REASONS else None
    document = {
        "version": VERDICT_VERSION,
        "lane": lane,
        "model_package": serving.package,
        "model_version": serving.version,
        "reference_version": (
            f"{reference['version']}+{serving.version}" if reference is not None else None
        ),
        "thresholds_version": thresholds.version,
        "window_hours": thresholds.window_hours,
        "steps": verdict.steps,
        "runs": verdict.runs,
        "truncated": truncated_by is not None,
        "truncated_by": truncated_by,
        "status": verdict.status,
        "reason": verdict.reason,
        "features": {
            name: {"psi": feature.psi, "status": feature.status}
            for name, feature in verdict.features.items()
        },
        "unscored": list(verdict.unscored),
        "generated_at": isoformat(generated_at),
        "run_url": run_url,
        "alerted_at": alerted_at,
    }
    if dry_run:
        document["dry_run"] = True
    return document


def run_monitor(
    lane: Lane,
    env: Mapping[str, str],
    *,
    runner: Runner,
    post: Post,
    now: datetime,
    workdir: Path,
    previous: object,
    dry_run: bool = False,
) -> Outcome:
    """Run the check and return the verdict document and the alert due; MonitorError on failure.

    A dry run still decides whether an alert is due but does not record it as sent: `alerted_at`
    keeps the previous alert's time.
    """
    token = env.get(TOKEN_ENV, "")
    try:
        return _check(lane, env, runner, post, now, workdir, previous, dry_run)
    except MonitorError as error:
        raise MonitorError(scrub(str(error), token)) from None


def _check(
    lane: Lane,
    env: Mapping[str, str],
    runner: Runner,
    post: Post,
    now: datetime,
    workdir: Path,
    previous: object,
    dry_run: bool,
) -> Outcome:
    missing = [n for n in ("GCP_PROJECT_ID", "GCP_LOCATION", TOKEN_ENV) if not env.get(n)]
    if missing:
        raise MonitorError(f"{', '.join(missing)} is not set")
    project, region, token = env["GCP_PROJECT_ID"], env["GCP_LOCATION"], env[TOKEN_ENV]
    try:
        thresholds = load_thresholds(THRESHOLDS_FILE)
    except (OSError, ValueError, TypeError) as error:  # TOMLDecodeError is a ValueError
        raise MonitorError(
            f"the thresholds file {THRESHOLDS_FILE.name} is unusable: {error}"
        ) from error
    serving = read_serving(lane, project=project, region=region, runner=runner)
    reference: dict | None = None
    verdict: Verdict
    if serving.version is None:
        reason = f"the serving revision of {SERVICES[lane]} carries no {VERSION_LABEL} label"
        verdict = Verdict("no_reference", 0, 0, {}, reason)
    else:
        reference = fetch_reference(
            serving.version,
            repository=env.get("GCP_ARTIFACT_REPOSITORY") or DEFAULT_REPOSITORY,
            location=region,
            project=project,
            run=runner,
            workdir=workdir,
        )
        if reference is None:
            reason = f"no training reference is registered for model version {serving.version}"
            verdict = Verdict("no_reference", 0, 0, {}, reason)
        else:
            verdict = _drift_verdict(serving, reference, thresholds, token, post)
    document = verdict_document(
        lane=lane,
        serving=serving,
        reference=reference if verdict.status != "no_reference" else None,
        thresholds=thresholds,
        verdict=verdict,
        generated_at=now,
        run_url=env.get("RUN_URL", ""),
        dry_run=dry_run,
    )
    alert = should_alert(previous, document, now=now)
    usable = usable_previous(previous, document)
    if alert is not None and not dry_run:
        document["alerted_at"] = isoformat(now)
    else:
        document["alerted_at"] = carried_alerted_at(usable, now)
    return Outcome(document, alert)


def _drift_verdict(
    serving: Serving, reference: dict, thresholds: Thresholds, token: str, post: Post
) -> Verdict:
    status, counts = call_drift(serving.url, token, drift_request(reference, thresholds), post)
    if status == 409:
        return Verdict("no_reference", 0, 0, {}, _conflict_reason(counts, token))
    if status != 200:
        raise MonitorError(f"the worker's drift route returned HTTP {status}, expected 200")
    served = mapping_field(counts, "identity").get("classifier_sha256")
    if served != reference["classifier_sha256"]:
        return Verdict("no_reference", 0, 0, {}, "reference does not belong to the serving model")
    _require_counts_shape(counts, thresholds.unscored_features)
    try:
        return decide(reference, counts, thresholds)
    except (ValueError, KeyError, TypeError) as error:
        raise MonitorError(f"the drift counts were refused: {error}") from error


def _require_counts_shape(counts: Mapping[str, Any], unscored: Sequence[str] = ()) -> None:
    """Refuse a 200 body that is not the documented response before `decide` reads it.

    The worker's contract is features: name -> {counts: list, missing: int}; `decide` checks the
    numbers, this checks the containers it indexes into. Unscored features are not read by
    `decide`, so what the worker sent for them is not checked.
    """
    features = counts.get("features")
    if not isinstance(features, dict):
        raise MonitorError("the drift response has no features mapping")
    for name, feature in features.items():
        if name in unscored:
            continue
        if not isinstance(feature, dict) or not isinstance(feature.get("counts"), list):
            raise MonitorError(f"the drift response's feature {name!r} has no counts list")
        if "missing" not in feature:
            raise MonitorError(f"the drift response's feature {name!r} has no missing count")


def write_atomic(path: Path, text: str) -> None:
    """Write then replace, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _json_text(value: object) -> str:
    return json.dumps(value, indent=2, allow_nan=False) + "\n"


def read_previous(path: Path | None) -> object:
    """The previous verdict, or None when absent or unreadable (a first run, not an error)."""
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_outputs(outcome: Outcome, output_dir: Path, token: str, *, dry_run: bool) -> None:
    document = outcome.document
    run_url = document["run_url"]
    files = {
        "drift-verdict.json": _json_text(document),
        "metrics.json": _json_text(metric_points(document)),
        "summary.md": summary_markdown(document, outcome.alert),
    }
    if outcome.alert is not None and not dry_run:
        files["slack.json"] = _json_text(slack_payload(document, outcome.alert, run_url))
    for name, text in files.items():
        write_atomic(output_dir / name, scrub(text, token))
    if "slack.json" not in files:  # an alert file from an earlier run must not be posted again
        (output_dir / "slack.json").unlink(missing_ok=True)


def _failure_text(error: Exception) -> str:
    if isinstance(error, MonitorError):
        return str(error)
    return f"could not write the outputs: {type(error).__name__}: {error}"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _record_failure(output_dir: Path, lane: str, message: str) -> None:
    """Best effort: a failed check leaves a summary line and no alert to post.

    An unwritable directory is the likely reason this runs at all, so a second failure here must
    not replace the error being reported.
    """
    try:
        (output_dir / "slack.json").unlink(missing_ok=True)
        write_atomic(
            output_dir / "summary.md",
            f"## Model drift: {lane}\n\n- The drift check failed: {markdown_text(message)}\n",
        )
    except OSError:
        pass


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    runner: Runner = gcloud_runner,
    post: Post = post_json,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    workdir: Path | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="run.py", description="Check a lane for model drift.")
    parser.add_argument("--lane", required=True, choices=tuple(SERVICES))
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--previous", type=Path, help="the previous drift-verdict.json, if any")
    parser.add_argument("--dry-run", action="store_true", help="write no slack.json")
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    token = env.get(TOKEN_ENV, "")
    try:
        with tempfile.TemporaryDirectory() as scratch:
            outcome = run_monitor(
                args.lane,
                env,
                runner=runner,
                post=post,
                now=clock(),
                workdir=workdir or Path(scratch),
                previous=read_previous(args.previous),
                dry_run=args.dry_run,
            )
        write_outputs(outcome, args.output_dir, token, dry_run=args.dry_run)
    except (MonitorError, OSError) as error:
        message = _one_line(scrub(_failure_text(error), token))
        _record_failure(args.output_dir, args.lane, message)
        print(f"{args.lane}: drift check failed: {message}", file=sys.stderr)
        return 1
    print(f"{args.lane}: {outcome.document['status']} (alert: {outcome.alert or 'none'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
