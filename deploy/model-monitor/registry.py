"""Read what a lane serves and fetch the training reference registered for it.

Everything that talks to gcloud: the Cloud Run service and revision (which model version serves)
and the Artifact Registry `attribution-reference` package. gcloud runs through an injected
`Runner` (argument lists, never a shell).
"""

import json
import re
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Lane = Literal["candidate", "production"]
Runner = Callable[[Sequence[str]], str]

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
COMMAND_TIMEOUT_SECONDS = 300.0
ERROR_TEXT_LIMIT = 500
# Same bound as the worker response (smoke.MAX_BODY_BYTES; a test keeps the two equal).
MAX_REFERENCE_BYTES = 1_000_000
VERSION_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")  # a Cloud Run label value
# gcloud prints `<status>: <message>` for an API error: matching that form, not any "not found"
# text, keeps an unrelated error from reading as a missing package (same rule as the deploy driver).
MISSING_STATUS = re.compile(r"\b(NOT_FOUND|Not Found):")


class GcloudError(RuntimeError):
    """A gcloud command exited non-zero, timed out or could not start."""


class MonitorError(RuntimeError):
    """The check cannot produce a verdict (setup, gcloud, transport or malformed data)."""


@dataclass(frozen=True)
class Serving:
    """What a lane's service serves: the traffic revision's model labels and the service URL."""

    package: str | None
    version: str | None
    url: str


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


def mapping_field(parent: object, key: str) -> dict:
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
    url = mapping_field(service, "status").get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise MonitorError(f"{SERVICES[lane]} reports no https URL")
    traffic = mapping_field(service, "status").get("traffic")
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
    labels = mapping_field(mapping_field(revision, "metadata"), "labels")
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
        if path.is_symlink():
            raise MonitorError(f"the {REFERENCE_FILE} for {version} is a symbolic link")
        if not path.is_file():
            raise MonitorError(f"registry version {version} has no {REFERENCE_FILE}")
        with path.open("rb") as stream:
            raw = stream.read(MAX_REFERENCE_BYTES + 1)
        if len(raw) > MAX_REFERENCE_BYTES:
            raise MonitorError(
                f"the {REFERENCE_FILE} for {version} is larger than {MAX_REFERENCE_BYTES} bytes"
            )
        try:
            return _validated_reference(json.loads(raw.decode("utf-8")))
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
