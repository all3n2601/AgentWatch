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
`decide.py` and the declared thresholds. It writes drift-verdict.json (`drift-verdict-v1`),
metrics.json and summary.md into --output-dir, plus slack.json when an alert is due and this is not
a dry run, and exits 0 for every verdict including `breach` (a breach is a result, not a job
failure) and 1 for a setup or transport error.

`gcloud` runs through an injected `Runner` and the worker call through an injected `Post`. The
bearer token goes only into the worker call's Authorization header and is scrubbed from every text
this driver returns or writes.
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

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
load_thresholds = _decide.load_thresholds
decide = _decide.decide
Thresholds = _decide.Thresholds
Verdict = _decide.Verdict
NoRedirect = _smoke.NoRedirect
MAX_BODY_BYTES: int = _smoke.MAX_BODY_BYTES

Lane = Literal["candidate", "production"]
Runner = Callable[[Sequence[str]], str]
# (url, headers, JSON body, timeout seconds) -> (HTTP status, body text)
Post = Callable[[str, Mapping[str, str], Mapping[str, Any], float], tuple[int, str]]

# Cloud Run service per lane and the labels its revisions carry: both are written by
# deploy/model-deploy/run.py (LANE_DEPLOYMENTS and revision_labels), which is their source.
SERVICES: Mapping[Lane, str] = {
    "candidate": "agentwatch-worker-candidate",
    "production": "agentwatch-worker",
}
PACKAGE_LABEL = "model-package"
VERSION_LABEL = "model-version"

DEFAULT_REPOSITORY = "agentwatch-models"  # the model deploy driver's MODEL_REPOSITORY
REFERENCE_PACKAGE = "attribution-reference"  # must match ci_report.REFERENCE_PACKAGE
REFERENCE_FILE = "reference-stats.json"
REFERENCE_VERSION = "reference-stats-v1"
VERDICT_VERSION = "drift-verdict-v1"
DRIFT_PATH = "/v1/live/drift"
THRESHOLDS_FILE = HERE / "drift-v1.toml"
TOKEN_ENV = "AGENTWATCH_DEPLOY_CHECK_TOKEN"
COMMAND_TIMEOUT_SECONDS = 300.0
WORKER_TIMEOUT_SECONDS = 30.0
ERROR_TEXT_LIMIT = 500
REASON_LIMIT = 300
REMINDER_INTERVAL = timedelta(hours=24)
TOP_FEATURES = 3
ALERTING = ("warn", "breach")
QUIET = ("insufficient_data", "no_reference")
STATUSES = ("ok", *ALERTING, *QUIET)
VERSION_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")  # a Cloud Run label value
SLACK_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})
# gcloud prints `<status>: <message>` for an API error: matching that form, not any "not found"
# text, keeps an unrelated error from reading as a missing package (same rule as the deploy driver).
MISSING_STATUS = re.compile(r"\b(NOT_FOUND|Not Found):")


class MonitorError(RuntimeError):
    """The check cannot produce a verdict (setup, gcloud, transport or malformed data)."""


class GcloudError(RuntimeError):
    """A gcloud command exited non-zero, timed out or could not start."""


@dataclass(frozen=True)
class Serving:
    """What a lane's service serves: the traffic revision's model labels and the service URL."""

    package: str | None
    version: str | None
    url: str


@dataclass(frozen=True)
class Outcome:
    document: dict[str, Any]
    alert: str | None  # "changed", "reminder" or None


def gcloud_runner(command: Sequence[str]) -> str:
    """Run one command without a shell and bounded in time; return stdout."""
    label = " ".join(command[1:3])
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise GcloudError(f"{label} timed out after {COMMAND_TIMEOUT_SECONDS:g} seconds") from error
    except OSError as error:
        raise GcloudError(f"could not start {command[0]}: {type(error).__name__}") from error
    if completed.returncode != 0:
        detail = completed.stderr.strip()[-ERROR_TEXT_LIMIT:]
        raise GcloudError(f"{label} failed (exit {completed.returncode}): {detail}")
    return completed.stdout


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


def _mapping(parent: object, key: str) -> dict:
    value = parent.get(key) if isinstance(parent, dict) else None
    return value if isinstance(value, dict) else {}


def _json_object(text: str, what: str) -> dict:
    try:
        value = json.loads(text)
    except ValueError as error:
        raise MonitorError(f"{what} is not valid JSON") from error
    if not isinstance(value, dict):
        raise MonitorError(f"{what} is not a JSON object")
    return value


def _gcloud_json(runner: Runner, command: Sequence[str], what: str) -> dict:
    try:
        return _json_object(runner(command), what)
    except GcloudError as error:
        raise MonitorError(str(error)) from error


def read_serving(lane: Lane, *, project: str, region: str, runner: Runner) -> Serving:
    """The model labels of the revision taking the most traffic, and the service URL.

    A no-traffic deploy changes the service's own labels at once, so the service is only read for
    its traffic split and URL; the labels come from the revision that is actually serving.
    """
    where = [f"--project={project}", f"--region={region}", "--format=json"]
    service = _gcloud_json(
        runner, ["gcloud", "run", "services", "describe", SERVICES[lane], *where], "the service"
    )
    url = _mapping(service, "status").get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise MonitorError(f"{SERVICES[lane]} reports no https URL")
    traffic = _mapping(service, "status").get("traffic")
    live = [
        entry
        for entry in (traffic if isinstance(traffic, list) else [])
        if isinstance(entry, dict)
        and isinstance(entry.get("revisionName"), str)
        and isinstance(entry.get("percent"), int)
        and entry["percent"] > 0
    ]
    if not live:
        return Serving(None, None, url)
    revision_name = max(live, key=lambda entry: entry["percent"])["revisionName"]
    revision = _gcloud_json(
        runner,
        ["gcloud", "run", "revisions", "describe", revision_name, *where],
        "the revision",
    )
    labels = _mapping(_mapping(revision, "metadata"), "labels")
    version, package = labels.get(VERSION_LABEL), labels.get(PACKAGE_LABEL)
    if version is not None and not (
        isinstance(version, str) and VERSION_PATTERN.fullmatch(version)
    ):
        raise MonitorError(f"the serving revision's {VERSION_LABEL} label is not a usable version")
    return Serving(package if isinstance(package, str) else None, version or None, url)


def _validated_reference(document: object) -> dict:
    """The reference with the fields this driver reads checked; the decision checks the shares."""
    if not isinstance(document, dict) or document.get("version") != REFERENCE_VERSION:
        raise MonitorError(f"the reference is not a {REFERENCE_VERSION} object")
    for key in ("feature_version", "classifier_sha256"):
        if not isinstance(document.get(key), str) or not document[key]:
            raise MonitorError(f"the reference has no {key}")
    features = document.get("features")
    if not isinstance(features, dict) or not features:
        raise MonitorError("the reference has no features")
    for name, feature in features.items():
        kind = feature.get("kind") if isinstance(feature, dict) else None
        bins_key = {"numeric": "edges", "category": "categories"}.get(kind)
        if bins_key is None or not isinstance(feature.get(bins_key), list):
            raise MonitorError(f"reference feature {name!r} has no usable {kind} bins")
    return document


def fetch_reference(
    version: str,
    *,
    repository: str,
    location: str,
    project: str,
    run: Runner,
    workdir: Path,
) -> dict | None:
    """The training reference registered under the model version; None when there is none.

    A missing package or version is an expected state (a model from before references existed), so
    it is not an error, but only once the repository itself is confirmed to exist: a wrong
    repository name must not read as "no reference".
    """
    where = [f"--repository={repository}", f"--location={location}", f"--project={project}"]
    with tempfile.TemporaryDirectory(dir=workdir) as directory:
        try:
            run(
                [
                    "gcloud",
                    "artifacts",
                    "generic",
                    "download",
                    f"--package={REFERENCE_PACKAGE}",
                    f"--version={version}",
                    f"--name={REFERENCE_FILE}",
                    f"--destination={directory}",
                    *where,
                ]
            )
        except GcloudError as error:
            if not MISSING_STATUS.search(str(error)):
                raise MonitorError(str(error)) from error
            _confirm_repository(run, repository, location, project, version)
            return None
        path = Path(directory) / REFERENCE_FILE
        if not path.is_file():
            raise MonitorError(f"registry version {version} has no {REFERENCE_FILE}")
        try:
            return _validated_reference(json.loads(path.read_text(encoding="utf-8")))
        except ValueError as error:  # includes the JSON and Unicode decode errors
            raise MonitorError(f"the reference for {version} is not valid JSON") from error


def _confirm_repository(
    run: Runner, repository: str, location: str, project: str, version: str
) -> None:
    try:
        run(
            [
                "gcloud",
                "artifacts",
                "repositories",
                "describe",
                repository,
                f"--location={location}",
                f"--project={project}",
                "--format=json",
            ]
        )
    except GcloudError as error:
        raise MonitorError(
            f"no {REFERENCE_PACKAGE} {version} was found and the {repository} repository could "
            f"not be confirmed in {project}/{location}; check GCP_PROJECT_ID, GCP_LOCATION and "
            f"GCP_ARTIFACT_REPOSITORY: {error}"
        ) from error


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


def _isoformat(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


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
) -> dict[str, Any]:
    """The `drift-verdict-v1` document: the decision and where it came from, never a count."""
    return {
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
        "truncated": verdict.truncated_by is not None,
        "truncated_by": verdict.truncated_by,
        "status": verdict.status,
        "reason": verdict.reason,
        "features": {
            name: {"psi": feature.psi, "status": feature.status}
            for name, feature in verdict.features.items()
        },
        "generated_at": _isoformat(generated_at),
        "run_url": run_url,
        "alerted_at": alerted_at,
    }


def _usable_previous(previous: object, current: Mapping[str, Any]) -> dict | None:
    """The previous verdict when it is a well-formed one for the same lane and model."""
    if not isinstance(previous, dict) or previous.get("version") != VERDICT_VERSION:
        return None
    if previous.get("status") not in STATUSES:
        return None
    same = all(previous.get(key) == current.get(key) for key in ("lane", "model_version"))
    return previous if same else None


def _alerted_at(previous: Mapping[str, Any]) -> datetime | None:
    raw = previous.get("alerted_at")
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def should_alert(
    previous: Mapping[str, Any] | None, current: Mapping[str, Any], *, now: datetime
) -> str | None:
    """ "changed", "reminder" or None.

    `insufficient_data` and `no_reference` are not an alert state: they never alert, and a
    previous one counts as no previous. A first run alerts only on warn or breach; afterwards a
    different status alerts (return to ok included) and an unchanged warn or breach reminds once
    24 hours have passed since the last alert (`alerted_at`; an unreadable one counts as due).
    """
    status = current.get("status")
    if status in QUIET:
        return None
    usable = _usable_previous(previous, current)
    if usable is not None and usable["status"] in QUIET:
        usable = None
    if usable is None:
        return "changed" if status in ALERTING else None
    if usable["status"] != status:
        return "changed"
    if status not in ALERTING:
        return None
    alerted = _alerted_at(usable)
    return "reminder" if alerted is None or now - alerted >= REMINDER_INTERVAL else None


def metric_points(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Custom metric points (the workflow adds the `custom.googleapis.com/` prefix)."""
    labels = {"lane": document["lane"], "model_version": str(document["model_version"])}
    features = document["features"]
    points: list[dict[str, Any]] = []
    if features:
        value = max(feature["psi"] for feature in features.values())
        points.append({"metric": "agentwatch/drift/psi_max", "value": value, "labels": labels})
    breached = sum(1 for feature in features.values() if feature["status"] == "breach")
    points.append(
        {"metric": "agentwatch/drift/breached_features", "value": breached, "labels": labels}
    )
    points.append({"metric": "agentwatch/drift/rows", "value": document["steps"], "labels": labels})
    return points


def _escape(value: object) -> str:
    return str(value).translate(SLACK_ESCAPES)


def _top_features(document: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    return sorted(document["features"].items(), key=lambda item: -item[1]["psi"])[:TOP_FEATURES]


def slack_payload(document: Mapping[str, Any], reason: str, run_url: str) -> dict[str, str]:
    """The Slack message for an alert, in the shape of the deploy driver's slack.json."""
    breached = sum(1 for f in document["features"].values() if f["status"] == "breach")
    lines = [
        f"AgentWatch model drift, {document['lane']} lane ({reason}): {document['status']}.",
        f"Model {document['model_version']}, {breached} features breaching.",
        *(
            f"{name} PSI {feature['psi']:.3f} ({feature['status']})"
            for name, feature in _top_features(document)
        ),
        f"Run: {run_url or 'not available'}",
    ]
    return {"text": "\n".join(_escape(line) for line in lines)}


def summary_markdown(document: Mapping[str, Any], alert: str | None) -> str:
    lines = [
        f"## Model drift: {document['lane']}",
        "",
        f"- Verdict: {document['status']}",
        f"- Model: {document['model_version']} ({document['model_package']})",
        f"- Live rows: {document['steps']} steps from {document['runs']} runs"
        f" in the last {document['window_hours']} h"
        + (f", read stopped early ({document['truncated_by']})" if document["truncated"] else ""),
        *([f"- Reason: {document['reason']}"] if document["reason"] else []),
        f"- Alert: {alert or 'none'}",
        f"- Run: {document['run_url'] or 'not available'}",
        *(
            f"- {name}: PSI {feature['psi']:.3f} ({feature['status']})"
            for name, feature in _top_features(document)
        ),
    ]
    return "\n".join(lines) + "\n"


def run_monitor(
    lane: Lane,
    env: Mapping[str, str],
    *,
    runner: Runner,
    post: Post,
    now: datetime,
    workdir: Path,
    previous: object,
) -> Outcome:
    """Run the check and return the verdict document and the alert due; MonitorError on failure."""
    token = env.get(TOKEN_ENV, "")
    try:
        return _check(lane, env, runner, post, now, workdir, previous)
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
) -> Outcome:
    missing = [n for n in ("GCP_PROJECT_ID", "GCP_LOCATION", TOKEN_ENV) if not env.get(n)]
    if missing:
        raise MonitorError(f"{', '.join(missing)} is not set")
    project, region, token = env["GCP_PROJECT_ID"], env["GCP_LOCATION"], env[TOKEN_ENV]
    thresholds = load_thresholds(THRESHOLDS_FILE)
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
    )
    alert = should_alert(previous, document, now=now)
    usable = _usable_previous(previous, document)
    if alert is not None:
        document["alerted_at"] = _isoformat(now)
    elif usable is not None:
        document["alerted_at"] = usable.get("alerted_at")
    return Outcome(document, alert)


def _drift_verdict(
    serving: Serving, reference: dict, thresholds: Thresholds, token: str, post: Post
) -> Verdict:
    status, counts = call_drift(serving.url, token, drift_request(reference, thresholds), post)
    if status == 409:
        return Verdict("no_reference", 0, 0, {}, _conflict_reason(counts, token))
    if status != 200:
        raise MonitorError(f"the worker's drift route returned HTTP {status}, expected 200")
    served = _mapping(counts, "identity").get("classifier_sha256")
    if served != reference["classifier_sha256"]:
        return Verdict("no_reference", 0, 0, {}, "reference does not belong to the serving model")
    try:
        return decide(reference, counts, thresholds)
    except (ValueError, KeyError, TypeError) as error:
        raise MonitorError(f"the drift counts were refused: {error}") from error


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
            )
        write_outputs(outcome, args.output_dir, token, dry_run=args.dry_run)
    except MonitorError as error:
        message = scrub(str(error), token)
        write_atomic(
            args.output_dir / "summary.md",
            f"## Model drift: {args.lane}\n\n- The drift check failed: {message}\n",
        )
        print(f"{args.lane}: drift check failed: {message}", file=sys.stderr)
        return 1
    print(f"{args.lane}: {outcome.document['status']} (alert: {outcome.alert or 'none'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
