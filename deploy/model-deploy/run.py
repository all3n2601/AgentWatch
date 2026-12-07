"""Drive one lane's automated model deploy: pick the registry version, build, deploy, verify.

Usage: python deploy/model-deploy/run.py --lane candidate|production [--version V] [--unpin]
           [--manual [--rebuild]] [--dry-run] --output-dir DIR
Run from the repository root with GCP_PROJECT_ID and GCP_LOCATION set, plus
AGENTWATCH_DEPLOY_CHECK_TOKEN (the bearer for the worker's model status route) for a real deploy.
RUN_URL and GITHUB_RUN_ID are optional and only label the record.

The flow follows docs/superpowers/specs/2026-12-07-automated-model-deploy-design.md: decide from
the registry package and the service's labels, build the image with `worker.yaml`, deploy a
revision with no traffic, check its tagged URL, shift traffic, check the service URL, and send
traffic back to the previous revision if that last check fails. `--rebuild` (manual runs only)
runs the same flow for the version that is already serving, so a worker code change can reach it:
the revision tag moves to the new revision, traffic is shifted and rolled back by revision name,
and the revision that was serving stays available. gcloud cannot hold traffic back
for a service it is creating (candidate lane only), so there the first revision serves before its
check; if a check fails the new service is deleted rather than left serving an unchecked model. A skip, a dry run or a pin never
builds or deploys. It writes result.json, summary.md and slack.json into --output-dir and exits 0
for deployed or skipped, 1 for failed or rolled back.

`gcloud` runs through an injected `Runner` (argument lists, never a shell). The check token goes
only to `check_model_status` and is scrubbed from every outcome text before it is returned.
"""

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

# The sibling modules live in a hyphenated folder that is not a package. Running this file puts
# the folder on sys.path already; loading it by path (the tests) does not.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from decide import PACKAGES, Decision, Lane, RegistryVersion, Serving, decide
from smoke import (
    ExpectedModel,
    Fetch,
    check_model_status,
    default_fetch,
    expected_from_registration,
)

Runner = Callable[[Sequence[str]], str]
Outcome = Literal["deployed", "skipped", "rolled_back", "failed"]

MODEL_REPOSITORY = "agentwatch-models"
IMAGE_REPOSITORY = "agentwatch-images"
CLOUD_SQL_INSTANCE = "agentwatch-db"
BUILD_CONFIG = "deploy/cloudbuild/worker.yaml"
# The project's existing Cloud Build bucket is `<project>_cloudbuild`. The driver always names the
# staging directory itself: without --gcs-source-staging-dir, gcloud also lists the project's
# buckets to prove it owns the default one, a project-level permission the deploy account lacks.
BUILD_SOURCE_BUCKET_SUFFIX = "_cloudbuild"
BUILD_SOURCE_PREFIX = "source"
UNPROMOTED_FLAG = "AGENTWATCH_ALLOW_UNPROMOTED_MODEL"
CHECK_TOKEN_ENV = "AGENTWATCH_DEPLOY_CHECK_TOKEN"
COMMAND_TIMEOUT_SECONDS = 300.0
BUILD_TIMEOUT_SECONDS = 1800.0
CHECK_TIMEOUT_SECONDS = 60.0  # the first request may wait for a cold start and the migration
# A new public Cloud Run service answers 401 from its front door to every request that carries an
# Authorization header until its public-access policy takes effect: a probe on 2026-12-07 saw 401
# from t+0 to t+71 s and 200 from t+81 s, and the candidate run
# https://github.com/all3n2601/AgentWatch/actions/runs/47779895705 failed its first check about
# 25 s after the policy was applied. 12 attempts 15 s apart wait up to 165 s, well past 80 s.
CREATED_SERVICE_CHECK_ATTEMPTS = 12
CREATED_SERVICE_CHECK_DELAY_SECONDS = 15.0
ERROR_TEXT_LIMIT = 500
ALL_TRAFFIC_PERCENT = 100
# Cloud Run rejects a tag when the service name plus the tag exceeds this, which also keeps the
# tagged hostname label under DNS's 63 characters. `agentwatch-worker-candidate` (27) plus `v-` and
# 12 hex digits (14) is 41; a longer tag would fail the deploy after a full build.
MAX_SERVICE_AND_TAG_CHARACTERS = 46
TAG_PATTERN = re.compile(r"[a-z][a-z0-9-]*")
LABEL_VALUE_PATTERN = re.compile(r"[a-z0-9_-]{0,63}")  # a Cloud Run label value
SHA256_HEX_DIGITS = 64


@dataclass(frozen=True)
class LaneDeployment:
    service: str
    image: str  # a lane-specific image so the candidate build never moves production's :latest
    database_secret: str
    token_secret: str
    allows_unpromoted_model: bool


LANE_DEPLOYMENTS: Mapping[Lane, LaneDeployment] = {
    "candidate": LaneDeployment(
        service="agentwatch-worker-candidate",
        image="worker-candidate",
        database_secret="agentwatch-candidate-database-url",
        token_secret="agentwatch-candidate-worker-service-token",
        allows_unpromoted_model=True,
    ),
    "production": LaneDeployment(
        service="agentwatch-worker",
        image="worker",
        database_secret="agentwatch-database-url",
        token_secret="agentwatch-worker-service-token",
        allows_unpromoted_model=False,
    ),
}


class GcloudError(RuntimeError):
    """A gcloud command exited non-zero, timed out or could not start."""


class DeployError(RuntimeError):
    """The deploy cannot continue for a reason that is not a failed command."""


EXPECTED_FAILURES = (GcloudError, DeployError, ValueError)


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    lane: Lane
    version: str | None
    reason: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Gcp:
    runner: Runner
    project: str
    region: str


def gcloud_runner(command: Sequence[str]) -> str:
    """Run one command without a shell and bounded in time; return stdout."""
    building = list(command[1:3]) == ["builds", "submit"]
    timeout = BUILD_TIMEOUT_SECONDS if building else COMMAND_TIMEOUT_SECONDS
    label = " ".join(command[1:3])
    try:
        completed = subprocess.run(
            list(command), capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise GcloudError(f"{label} timed out after {timeout:g} seconds") from error
    except OSError as error:
        raise GcloudError(f"could not start {command[0]}: {type(error).__name__}") from error
    if completed.returncode != 0:
        detail = completed.stderr.strip()[-ERROR_TEXT_LIMIT:]
        raise GcloudError(f"{label} failed (exit {completed.returncode}): {detail}")
    return completed.stdout


# gcloud prints `<status>: <message>` for an API error (api_lib/util/exceptions.py): the API's own
# status ("NOT_FOUND") or the HTTP reason ("Not Found"). Matching the status form, not any "not
# found" text, keeps an unrelated error from reading as a missing resource (and, on the candidate
# lane, a missing service that would be created and later deleted).
MISSING_STATUS = re.compile(r"\b(NOT_FOUND|Not Found):")
MISSING_SERVICE_TEXT = "Cannot find service"


def _is_missing(error: GcloudError, *, service: bool = False) -> bool:
    text = str(error)
    return bool(MISSING_STATUS.search(text)) or (service and MISSING_SERVICE_TEXT in text)


def _json_value(text: str, what: str, kind: type) -> object:
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ValueError(f"{what} is not valid JSON") from error
    if not isinstance(value, kind):
        raise DeployError(f"{what} is not a JSON {kind.__name__}")
    return value


def normalise_created(raw: object) -> str:
    """An RFC 3339 timestamp as one fixed-width UTC string, which sorts chronologically."""
    if not isinstance(raw, str):
        raise DeployError("a registry version has no createTime")
    try:
        created = datetime.fromisoformat(raw)
    except ValueError as error:
        raise ValueError(f"createTime {raw!r} is not an RFC 3339 timestamp") from error
    if created.tzinfo is None:
        raise ValueError(f"createTime {raw!r} has no timezone")
    return created.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _registry_args(gcp: Gcp, lane: Lane) -> list[str]:
    return [
        f"--package={PACKAGES[lane]}",
        f"--repository={MODEL_REPOSITORY}",
        f"--location={gcp.region}",
        f"--project={gcp.project}",
    ]


def confirm_model_repository(gcp: Gcp, missing_package: str) -> None:
    """Fail unless the model repository exists, so a missing package is not a misconfiguration."""
    try:
        gcp.runner(
            [
                "gcloud",
                "artifacts",
                "repositories",
                "describe",
                MODEL_REPOSITORY,
                f"--location={gcp.region}",
                f"--project={gcp.project}",
                "--format=json",
            ]
        )
    except GcloudError as error:
        raise DeployError(
            f"{missing_package} was not found and the {MODEL_REPOSITORY} repository could not be "
            f"confirmed in {gcp.project}/{gcp.region}; check GCP_PROJECT_ID, GCP_LOCATION and "
            f"the repository name: {error}"
        ) from error


def list_registry_versions(gcp: Gcp, lane: Lane) -> list[RegistryVersion]:
    """The lane's package versions; a package missing from an existing repository has none."""
    command = ["gcloud", "artifacts", "versions", "list", *_registry_args(gcp, lane)]
    try:
        output = gcp.runner([*command, "--format=json"])
    except GcloudError as error:
        if _is_missing(error):
            confirm_model_repository(gcp, PACKAGES[lane])
            return []
        raise
    rows = _json_value(output, "the registry version list", list)
    versions = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise DeployError("a registry version row has no name")
        name = unquote(row["name"].rpartition("/")[2])
        versions.append(RegistryVersion(name, normalise_created(row.get("createTime"))))
    return versions


def describe_service(gcp: Gcp, service: str) -> dict | None:
    """The Cloud Run service as JSON, or None when it does not exist yet."""
    command = [
        "gcloud",
        "run",
        "services",
        "describe",
        service,
        f"--project={gcp.project}",
        f"--region={gcp.region}",
        "--format=json",
    ]
    try:
        output = gcp.runner(command)
    except GcloudError as error:
        if _is_missing(error, service=True):
            return None
        raise
    return _json_value(output, "the service description", dict)


def _mapping(parent: object, key: str) -> dict:
    value = parent.get(key) if isinstance(parent, dict) else None
    return value if isinstance(value, dict) else {}


def _traffic(service: dict) -> list[dict]:
    traffic = _mapping(service, "status").get("traffic")
    return (
        [entry for entry in traffic if isinstance(entry, dict)] if isinstance(traffic, list) else []
    )


def serving_state(revision: dict | None) -> Serving:
    """The model version and pin a revision carries in its labels."""
    labels = _mapping(_mapping(revision, "metadata"), "labels")
    version = labels.get("model-version")
    return Serving(
        version if isinstance(version, str) and version else None, labels.get("pinned") == "true"
    )


def serving_revision(service: dict | None) -> str | None:
    """The revision receiving the most traffic, which is where a rollback sends it back."""
    live = [e for e in _traffic(service or {}) if isinstance(e.get("revisionName"), str)]
    live = [e for e in live if isinstance(e.get("percent"), int) and e["percent"] > 0]
    return max(live, key=lambda entry: entry["percent"])["revisionName"] if live else None


def describe_revision(gcp: Gcp, revision: str) -> dict:
    output = gcp.runner(
        [
            "gcloud",
            "run",
            "revisions",
            "describe",
            revision,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            "--format=json",
        ]
    )
    return _json_value(output, "the revision description", dict)


def _download(gcp: Gcp, lane: Lane, version: str, name: str, directory: Path) -> Path:
    destination = directory / Path(name).parent
    gcp.runner(
        [
            "gcloud",
            "artifacts",
            "generic",
            "download",
            *_registry_args(gcp, lane),
            f"--version={version}",
            f"--name={name}",
            f"--destination={destination}",
        ]
    )
    path = destination / Path(name).name
    if not path.is_file():
        raise DeployError(f"registry version {version} has no {name}")
    return path


def _metadata_sha256(files_json: str, version: str) -> str | None:
    """The calibration file's SHA-256 from the registry's own file metadata, when it records one."""
    for row in _json_value(files_json, "the registry file list", list):
        name = unquote(str(row.get("name", ""))) if isinstance(row, dict) else ""
        if not name.endswith(":calibration/calibration.json"):
            continue
        for entry in row.get("hashes") or []:
            if not isinstance(entry, dict) or entry.get("type") != "SHA256":
                continue
            if isinstance(entry.get("value"), str):
                return _as_hex_digest(entry["value"], version)
    return None


def _as_hex_digest(value: str, version: str) -> str:
    """Registry metadata gives the digest as base64 bytes; accept hex as well."""
    if len(value) == SHA256_HEX_DIGITS and all(c in "0123456789abcdef" for c in value.lower()):
        return value.lower()
    try:
        return base64.b64decode(value, validate=True).hex()
    except (binascii.Error, ValueError) as error:
        raise ValueError(
            f"the registry's calibration hash for {version} is not readable"
        ) from error


def calibration_sha256(gcp: Gcp, lane: Lane, version: str, directory: Path) -> tuple[str, bool]:
    """The hash that pins calibration.json in the build, and whether the registry recorded it."""
    listing = gcp.runner(
        [
            "gcloud",
            "artifacts",
            "files",
            "list",
            *_registry_args(gcp, lane),
            f"--version={version}",
            "--format=json",
        ]
    )
    recorded = _metadata_sha256(listing, version)
    if recorded is not None:
        return recorded, True
    downloaded = _download(gcp, lane, version, "calibration/calibration.json", directory)
    return hashlib.sha256(downloaded.read_bytes()).hexdigest(), False


def _image_repository(gcp: Gcp, deployment: LaneDeployment) -> str:
    return f"{gcp.region}-docker.pkg.dev/{gcp.project}/{IMAGE_REPOSITORY}/{deployment.image}"


def build_source_staging_dir(project: str) -> str:
    return f"gs://{project}{BUILD_SOURCE_BUCKET_SUFFIX}/{BUILD_SOURCE_PREFIX}"


def build_image(gcp: Gcp, lane: Lane, version: str, sha256: str) -> str:
    """Build the worker image for the version and return its tagged name."""
    image = _image_repository(gcp, LANE_DEPLOYMENTS[lane])
    substitutions = {
        "_IMAGE": image,
        "_LANE": lane,
        "_MODEL_VERSION": version,
        "_MODEL_PACKAGE": PACKAGES[lane],
        "_CALIBRATION_SHA256": sha256,
        "_MODEL_REPOSITORY": MODEL_REPOSITORY,
        "_LOCATION": gcp.region,
    }
    output = gcp.runner(
        [
            "gcloud",
            "builds",
            "submit",
            f"--config={BUILD_CONFIG}",
            f"--project={gcp.project}",
            f"--gcs-source-staging-dir={build_source_staging_dir(gcp.project)}",
            # The build logs to Cloud Logging only, which the deploy account cannot read, and the
            # driver needs just the build id. gcloud still waits for the build to finish.
            "--suppress-logs",
            "--substitutions=" + ",".join(f"{key}={value}" for key, value in substitutions.items()),
            "--format=value(id)",
            ".",
        ]
    )
    build_id = output.strip()
    if not build_id or not build_id.replace("-", "").isalnum():
        raise DeployError("the build did not report a usable build id")
    return f"{image}:{build_id}"


def revision_tag(version: str) -> str:
    return f"v-{version.removeprefix('m-')}"


def revision_labels(lane: Lane, version: str, pinned: bool, run_id: str) -> dict[str, str]:
    return {
        "model-package": PACKAGES[lane],
        "model-version": version,
        "deploy-run": run_id or "local",
        "pinned": "true" if pinned else "false",
    }


def validate_revision_names(service: str, tag: str, labels: Mapping[str, str]) -> None:
    """Reject a tag or label Cloud Run would refuse, before a long build is spent on it."""
    if not TAG_PATTERN.fullmatch(tag) or len(service) + len(tag) > MAX_SERVICE_AND_TAG_CHARACTERS:
        raise DeployError(
            f"revision tag {tag!r} is not usable with service {service}: it must be lowercase "
            f"letters, digits and hyphens, and service plus tag at most "
            f"{MAX_SERVICE_AND_TAG_CHARACTERS} characters"
        )
    for key, value in labels.items():
        if not LABEL_VALUE_PATTERN.fullmatch(value):
            raise DeployError(
                f"label {key}={value!r} is not a valid Cloud Run label value: use at most 63 "
                "lowercase letters, digits, hyphens and underscores"
            )


def deploy_revision(
    gcp: Gcp,
    lane: Lane,
    image: str,
    tag: str,
    labels: Mapping[str, str],
    *,
    creating_service: bool,
) -> None:
    """Deploy a revision reachable at its tag.

    It takes no traffic, except when the service is being created: gcloud refuses `--no-traffic`
    for a new service, so that first revision serves before its check.
    """
    deployment = LANE_DEPLOYMENTS[lane]
    secrets = {
        "DATABASE_URL": deployment.database_secret,
        "AGENTWATCH_SERVICE_TOKEN": deployment.token_secret,
    }
    environment = (
        [f"--set-env-vars={UNPROMOTED_FLAG}=1"]
        if deployment.allows_unpromoted_model
        else [f"--remove-env-vars={UNPROMOTED_FLAG}"]
    )
    gcp.runner(
        [
            "gcloud",
            "run",
            "deploy",
            deployment.service,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            f"--image={image}",
            f"--service-account=agentwatch-run@{gcp.project}.iam.gserviceaccount.com",
            f"--add-cloudsql-instances={gcp.project}:{gcp.region}:{CLOUD_SQL_INSTANCE}",
            "--set-secrets="
            + ",".join(f"{name}={secret}:latest" for name, secret in secrets.items()),
            *environment,
            "--labels=" + ",".join(f"{key}={value}" for key, value in labels.items()),
            "--cpu=1",
            "--memory=1Gi",
            "--cpu-boost",
            "--min-instances=0",
            "--max-instances=2",
            "--allow-unauthenticated",
            *([] if creating_service else ["--no-traffic"]),
            f"--tag={tag}",
        ]
    )


def delete_service(gcp: Gcp, service: str) -> None:
    gcp.runner(
        [
            "gcloud",
            "run",
            "services",
            "delete",
            service,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            "--quiet",
        ]
    )


def discard_created_service(
    gcp: Gcp, service: str, lane: Lane, version: str, failure: str, notes: tuple[str, ...]
) -> Result:
    """Delete the service this run created after anything failed between its deploy and its check.

    The first revision of a new service takes all traffic and carries the version label, so left
    in place the next run would read it as serving that version and skip it for good. Deleting
    restores the state before this run, so the next run creates the service again and checks it
    afresh.
    """
    try:
        delete_service(gcp, service)
    except GcloudError as error:
        if _is_missing(error, service=True):
            reason = f"{failure}; {service} does not exist, so there was nothing to delete"
        else:
            reason = (
                f"{failure}; deleting the unchecked {service} also failed, so it may still "
                f"serve: {error}"
            )
    else:
        reason = (
            f"{failure}; {service} was created by this run and its first revision may already "
            f"take traffic, so it was deleted and the next run will create it again"
        )
    return Result("failed", lane, version, reason, notes)


def shift_traffic(gcp: Gcp, service: str, target: str) -> None:
    gcp.runner(
        [
            "gcloud",
            "run",
            "services",
            "update-traffic",
            service,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            target,
        ]
    )


@dataclass(frozen=True)
class DeployedRevision:
    name: str
    tagged_url: str
    service_url: str


def read_deployed(service: dict, tag: str) -> DeployedRevision:
    """The tagged revision and the service URL, from a description taken after the deploy."""
    base = _mapping(service, "status").get("url")
    entry = next((e for e in _traffic(service) if e.get("tag") == tag), {})
    name, tagged = entry.get("revisionName"), entry.get("url")
    if not all(isinstance(value, str) for value in (base, name, tagged)):
        raise DeployError(f"the deployed service reports no revision or URL for tag {tag}")
    return DeployedRevision(str(name), str(tagged), str(base))


@dataclass(frozen=True)
class Prepared:
    """What the read-only steps learned about a version: nothing here changes any resource."""

    expected: ExpectedModel
    sha256: str
    sha256_recorded: bool
    tag: str
    labels: Mapping[str, str]
    notes: tuple[str, ...]


def candidate_skip_reason(
    version: str, registration: Mapping, expected: ExpectedModel
) -> str | None:
    """Why the candidate lane leaves a version alone, if it does.

    `expected` comes from `expected_from_registration`, so the registration is already known to
    carry a boolean `blocks_promotion`; this adds the `eligible` flag's own check. A skip is only
    ever a ruling on a consistent registration: an `eligible` that is not a boolean, or an
    eligible model that blocks promotion (the model pipeline never registers one), raises
    `ValueError` so the run fails instead of passing over a registry it cannot trust.

    The model pipeline pushes an eligible model to both packages as the same version, and the
    production lane deploys it. Its calibration does not block promotion, which `verify_model.py`
    refuses for the candidate lane, so the build would fail on every run. A model that is not
    eligible but does not block promotion is pushed only to the candidate package, so no lane
    deploys it.
    """
    model = registration.get("model")
    eligible = model.get("eligible") if isinstance(model, Mapping) else None
    if eligible is not None and not isinstance(eligible, bool):
        raise ValueError(f"{version}'s registration model.eligible is not true or false")
    if eligible and expected.blocks_promotion:
        raise ValueError(
            f"{version}'s registration contradicts itself: model.eligible is true and "
            "model.blocks_promotion is true"
        )
    if eligible:
        return f"candidate {version} is eligible; the production lane deploys it"
    if not expected.blocks_promotion:
        return (
            f"candidate {version} does not block promotion, and the candidate lane serves only "
            "models that block promotion; this version is therefore not deployed by any lane"
        )
    return None


def prepare(
    gcp: Gcp, lane: Lane, version: str, pinned: bool, env: Mapping[str, str]
) -> Prepared | Result:
    """The read-only checks before any build: names, registration, calibration hash.

    Returns a skipped `Result` when the lane leaves this version to the other lane. A dry run
    stops after this, so everything that can be known without deploying is known.
    """
    tag = revision_tag(version)
    labels = revision_labels(lane, version, pinned, env.get("GITHUB_RUN_ID", ""))
    validate_revision_names(LANE_DEPLOYMENTS[lane].service, tag, labels)
    with tempfile.TemporaryDirectory() as workdir:
        registration = _json_value(
            _download(gcp, lane, version, "registration.json", Path(workdir)).read_text(
                encoding="utf-8"
            ),
            f"{version}'s registration.json",
            dict,
        )
        expected = expected_from_registration(registration, lane)  # ValueError: nothing is built
        if lane == "candidate" and (
            reason := candidate_skip_reason(version, registration, expected)
        ):
            return Result("skipped", lane, version, reason)
        sha256, recorded = calibration_sha256(gcp, lane, version, Path(workdir))
    notes = ()
    if not recorded:
        self_consistency = (
            "The registry records no hash for calibration.json, so its SHA-256 was computed from "
            "the downloaded file: the build's calibration check is self-consistency only."
        )
        notes = (self_consistency,)
    return Prepared(expected, sha256, recorded, tag, labels, notes)


def dry_run_result(
    lane: Lane, decision: Decision, prepared: Prepared, *, rebuilding: bool
) -> Result:
    source = "the registry's file metadata" if prepared.sha256_recorded else "the downloaded file"
    checked = (
        f"Read-only checks passed: registration.json is valid for the {lane} lane, the calibration "
        f"SHA-256 came from {source}, and revision tag {prepared.tag} and the labels are valid."
    )
    verb = "rebuild" if rebuilding else "deploy"
    reason = f"dry run, nothing changed; would {verb} {decision.version}: {decision.reason}"
    return Result("skipped", lane, decision.version, reason, (checked, *prepared.notes))


TrafficState = Literal["shifted", "not shifted", "unknown"]


def traffic_state(gcp: Gcp, service: str, revision: str) -> TrafficState:
    """Where traffic is after a failed or timed-out shift, read back from the service."""
    try:
        described = describe_service(gcp, service)
    except EXPECTED_FAILURES:
        return "unknown"
    shares: dict[str, int] = {}
    for entry in _traffic(described or {}):
        name, percent = entry.get("revisionName"), entry.get("percent")
        if isinstance(name, str) and isinstance(percent, int):
            shares[name] = shares.get(name, 0) + percent
    if shares.get(revision) == ALL_TRAFFIC_PERCENT:
        return "shifted"
    if shares.get(revision) == 0 and ALL_TRAFFIC_PERCENT in shares.values():
        return "not shifted"
    return "unknown"


def shift_to_checked_revision(
    gcp: Gcp, lane: Lane, version: str, service: str, revision: str, notes: tuple[str, ...]
) -> tuple[Result | None, tuple[str, ...]]:
    """Send all traffic to the revision that passed its check, never to "whatever is latest".

    Returns a failed `Result` when traffic did not move or its state cannot be known, else None;
    the notes gain a line when gcloud reported an error but the service shows the shift happened.
    """
    try:
        shift_traffic(gcp, service, f"--to-revisions={revision}={ALL_TRAFFIC_PERCENT}")
    except GcloudError as error:
        state = traffic_state(gcp, service, revision)
        if state == "shifted":
            note = (
                f"update-traffic reported an error, but {service} shows revision {revision} taking "
                "all traffic, so the post-shift check went ahead."
            )
            return None, (*notes, note)
        if state == "not shifted":
            reason = (
                f"shifting traffic to {revision} failed and traffic is still where it was: {error}"
            )
        else:
            reason = (
                f"traffic state unknown: shifting traffic to revision {revision} failed and "
                f"{service} could not be read back, so check it by hand: {error}"
            )
        return Result("failed", lane, version, reason, notes), notes
    return None, notes


def check_created_service(
    fetch: Fetch,
    url: str,
    token: str,
    expected: ExpectedModel,
    sleep: Callable[[float], None],
) -> tuple[list[str], int]:
    """First model check of a service this run created, retried while public access settles.

    Any problem retries, because the front door's 401 page is not worth parsing; the last
    attempt's problems are returned with the number of attempts made.
    """
    problems: list[str] = []
    for attempt in range(1, CREATED_SERVICE_CHECK_ATTEMPTS + 1):
        problems = check_model_status(fetch, url, token, expected, CHECK_TIMEOUT_SECONDS)
        if not problems:
            return problems, attempt
        if attempt < CREATED_SERVICE_CHECK_ATTEMPTS:
            sleep(CREATED_SERVICE_CHECK_DELAY_SECONDS)
    return problems, CREATED_SERVICE_CHECK_ATTEMPTS


def verify_and_shift(
    gcp: Gcp,
    lane: Lane,
    fetch: Fetch,
    token: str,
    decision: Decision,
    prepared: Prepared,
    previous: str | None,
    notes: tuple[str, ...],
    *,
    creating_service: bool,
    sleep: Callable[[float], None],
) -> Result:
    """Check the tagged revision, move traffic to it, check the service, roll back on failure."""
    service_name = LANE_DEPLOYMENTS[lane].service
    version = str(decision.version)
    service = describe_service(gcp, service_name)
    if service is None:
        raise DeployError(f"{service_name} does not exist after its deploy")
    deployed = read_deployed(service, prepared.tag)

    if creating_service:
        problems, attempts = check_created_service(
            fetch, deployed.tagged_url, token, prepared.expected, sleep
        )
        waited_minutes = round((attempts - 1) * CREATED_SERVICE_CHECK_DELAY_SECONDS / 60)
        if problems:
            failure = (
                f"the tagged revision failed its model check after {attempts} attempts over "
                f"about {waited_minutes} minutes: {'; '.join(problems)}"
            )
            return discard_created_service(gcp, service_name, lane, version, failure, notes)
        if attempts > 1:
            retry_note = (
                f"the first model check passed on attempt {attempts}: a newly created public "
                "service answers 401 to bearer requests while its access policy takes effect."
            )
            notes = (*notes, retry_note)
    else:
        problems = check_model_status(
            fetch, deployed.tagged_url, token, prepared.expected, CHECK_TIMEOUT_SECONDS
        )
        if problems:
            failure = f"the tagged revision failed its model check: {'; '.join(problems)}"
            return Result("failed", lane, version, f"{failure}; traffic was not moved", notes)

    if not creating_service:  # a new service's first revision already takes all traffic
        failed, notes = shift_to_checked_revision(
            gcp, lane, version, service_name, deployed.name, notes
        )
        if failed is not None:
            return failed
    problems = check_model_status(
        fetch, deployed.service_url, token, prepared.expected, CHECK_TIMEOUT_SECONDS
    )
    if not problems:
        return Result("deployed", lane, version, decision.reason, notes)
    failure = f"the service failed its model check after traffic moved: {'; '.join(problems)}"
    if creating_service:
        return discard_created_service(gcp, service_name, lane, version, failure, notes)
    if previous is None:
        reason = f"{failure}; there was no previous revision to roll back to"
        return Result("failed", lane, version, reason, notes)
    try:
        shift_traffic(gcp, service_name, f"--to-revisions={previous}={ALL_TRAFFIC_PERCENT}")
    except GcloudError as error:
        reason = f"{failure}; rolling back to {previous} also failed: {error}"
        return Result("failed", lane, version, reason, notes)
    return Result("rolled_back", lane, version, f"{failure}; traffic is back on {previous}", notes)


def deploy(
    gcp: Gcp,
    lane: Lane,
    fetch: Fetch,
    token: str,
    decision: Decision,
    prepared: Prepared,
    previous: str | None,
    *,
    creating_service: bool,
    sleep: Callable[[float], None],
) -> Result:
    service_name = LANE_DEPLOYMENTS[lane].service
    version = str(decision.version)
    notes = prepared.notes
    if creating_service:
        created_note = (
            f"{service_name} did not exist, so this deploy created it: gcloud cannot hold traffic "
            "back for a new service, and the first revision served before its check (it is "
            "deleted if anything fails before the check passes)."
        )
        notes = (*notes, created_note)
    image = build_image(gcp, lane, version, prepared.sha256)
    try:
        deploy_revision(
            gcp, lane, image, prepared.tag, prepared.labels, creating_service=creating_service
        )
        return verify_and_shift(
            gcp,
            lane,
            fetch,
            token,
            decision,
            prepared,
            previous,
            notes,
            creating_service=creating_service,
            sleep=sleep,
        )
    except BaseException as error:
        # Not only expected failures: an unexpected exception, a cancel or a timeout between the
        # deploy and the check must not leave the new service serving an unchecked model.
        if not creating_service:
            raise
        expected = isinstance(error, EXPECTED_FAILURES)
        failure = (
            str(error) if expected else f"the deploy was interrupted by {type(error).__name__}"
        )
        discarded = discard_created_service(gcp, service_name, lane, version, failure, notes)
        if expected:
            return discarded
        print(f"{service_name}: {discarded.reason}", file=sys.stderr)
        raise


def _run(
    lane: Lane,
    gcp: Gcp,
    fetch: Fetch,
    env: Mapping[str, str],
    requested: str | None,
    unpin: bool,
    manual: bool,
    rebuild: bool,
    dry_run: bool,
    sleep: Callable[[float], None],
) -> Result:
    deployment = LANE_DEPLOYMENTS[lane]
    versions = list_registry_versions(gcp, lane)
    # What serves is the revision taking traffic: a no-traffic deploy changes the service's own
    # labels at once, so after a failed check they would claim a version that never served.
    service = describe_service(gcp, deployment.service)
    live_revision = serving_revision(service)
    serving = (
        serving_state(describe_revision(gcp, live_revision))
        if live_revision
        else Serving(None, False)
    )
    decision = decide(lane, versions, serving, requested, unpin, manual, rebuild=rebuild)
    if decision.action == "skip":
        return Result("skipped", lane, decision.version, decision.reason)
    if service is None and lane == "production":
        reason = (
            f"{deployment.service} does not exist; the production lane never creates its service "
            "because a first deploy cannot hold traffic back until the check passes. Create it "
            "from docs/cloud-run-deployment.md first"
        )
        return Result("failed", lane, decision.version, reason)
    token = env.get(CHECK_TOKEN_ENV, "")
    if not dry_run and not token:
        return Result("failed", lane, decision.version, f"{CHECK_TOKEN_ENV} is not set")
    try:
        prepared = prepare(gcp, lane, str(decision.version), decision.pin, env)
        if isinstance(prepared, Result):
            return prepared
        if dry_run:
            rebuilding = rebuild and decision.version == serving.version
            return dry_run_result(lane, decision, prepared, rebuilding=rebuilding)
        return deploy(
            gcp,
            lane,
            fetch,
            token,
            decision,
            prepared,
            live_revision,
            creating_service=service is None,
            sleep=sleep,
        )
    except EXPECTED_FAILURES as error:
        return Result("failed", lane, decision.version, str(error))


def run(
    lane: Lane,
    *,
    runner: Runner,
    fetch: Fetch,
    env: Mapping[str, str],
    requested: str | None,
    unpin: bool,
    manual: bool,
    rebuild: bool = False,
    dry_run: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> Result:
    """Run one lane's deploy and return what happened; expected failures become `failed`."""
    missing = [name for name in ("GCP_PROJECT_ID", "GCP_LOCATION") if not env.get(name)]
    if missing:
        return Result("failed", lane, requested, f"{', '.join(missing)} is not set")
    gcp = Gcp(runner, env["GCP_PROJECT_ID"], env["GCP_LOCATION"])
    try:
        result = _run(lane, gcp, fetch, env, requested, unpin, manual, rebuild, dry_run, sleep)
    except EXPECTED_FAILURES as error:
        result = Result("failed", lane, requested, str(error))
    token = env.get(CHECK_TOKEN_ENV)
    if token:
        result = replace(
            result,
            reason=result.reason.replace(token, "[redacted]"),
            notes=tuple(note.replace(token, "[redacted]") for note in result.notes),
        )
    return result


def write_outputs(result: Result, run_url: str, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "result.json").write_text(
        json.dumps(asdict(result), indent=2) + "\n", encoding="utf-8"
    )
    version = result.version or "none"
    lines = [
        f"## Model deploy: {result.lane}",
        "",
        f"- Outcome: {result.outcome}",
        f"- Version: {version}",
        f"- Reason: {result.reason}",
        f"- Run: {run_url or 'not available'}",
        *(f"- Note: {note}" for note in result.notes),
    ]
    (output_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    text = f"AgentWatch model deploy, {result.lane} lane: {result.outcome}. Version {version}. {result.reason}"
    if run_url:
        text += f" {run_url}"
    (output_dir / "slack.json").write_text(json.dumps({"text": text}) + "\n", encoding="utf-8")


def main(
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    runner: Runner = gcloud_runner,
    fetch: Fetch = default_fetch,
) -> int:
    parser = argparse.ArgumentParser(prog="run.py", description="Deploy a model version to a lane.")
    parser.add_argument("--lane", required=True, choices=tuple(PACKAGES))
    parser.add_argument("--version", help="registry version to deploy; only used with --manual")
    parser.add_argument("--unpin", action="store_true", help="do not pin an older version")
    parser.add_argument("--manual", action="store_true", help="a person started this run")
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="with --manual, redeploy the target version even if it is already serving",
    )
    parser.add_argument("--dry-run", action="store_true", help="decide only, change nothing")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.rebuild and not args.manual:
        parser.error("--rebuild is only valid with --manual")
    result = run(
        args.lane,
        runner=runner,
        fetch=fetch,
        env=env,
        requested=args.version,
        unpin=args.unpin,
        manual=args.manual,
        rebuild=args.rebuild,
        dry_run=args.dry_run,
    )
    write_outputs(result, env.get("RUN_URL", ""), args.output_dir)
    print(f"{result.lane}: {result.outcome}: {result.reason}")
    return 1 if result.outcome in ("failed", "rolled_back") else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], os.environ))
