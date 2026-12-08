"""Drive the automated deploy of the web app (Cloud Run service `agentwatch-web`).

Usage: python deploy/web-deploy/run.py --commit SHA --output-dir DIR [--dry-run] [--force]
Run from the repository root at the commit to deploy, with GCP_PROJECT_ID and GCP_LOCATION set.
RUN_URL and GITHUB_RUN_ID are optional and only label the record.

The flow mirrors deploy/model-deploy/run.py for one existing service: read the commit the live
traffic revision carries in its `git-sha` label and skip when it is the requested one (unless
`--force`); build the image with `deploy/cloudbuild/web.yaml`; deploy a new revision with no
traffic and a `w-<12 hex>` tag, which keeps the service's environment, secrets, scaling and
service account because only the image and labels change; check the tagged URL; shift all traffic
to that revision by name; check the service URL; and send traffic back to the previous revision
by name if that last check fails. A dry run reads the service and decides, and builds and deploys
nothing. It writes result.json, summary.md and slack.json into --output-dir and exits 0 for
deployed or skipped, 1 for failed or rolled back.

The web service must already exist: this driver never creates it (see docs/cloud-run-deployment.md).
`gcloud` runs through an injected `Runner` (argument lists, never a shell). The checks need no
credential, and no response body, environment value or exception text reaches an output; text
that gcloud itself reports is scrubbed of credential-shaped values before it is written.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

# This folder is not a package. Running this file puts it on sys.path already; loading it by path
# (the tests) does not.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe import (
    AuthMode,
    Fetch,
    check_with_retries,
    default_fetch,
    is_checkable_url,
)

Runner = Callable[[Sequence[str]], str]
Outcome = Literal["deployed", "skipped", "rolled_back", "failed"]

SERVICE = "agentwatch-web"
IMAGE_REPOSITORY = "agentwatch-images"
IMAGE_NAME = "web"
BUILD_CONFIG = "deploy/cloudbuild/web.yaml"
# The project's existing Cloud Build bucket is `<project>_cloudbuild`. The driver always names the
# staging directory itself: without --gcs-source-staging-dir, gcloud also lists the project's
# buckets to prove it owns the default one, a project-level permission the deploy account lacks.
BUILD_SOURCE_BUCKET_SUFFIX = "_cloudbuild"
BUILD_SOURCE_PREFIX = "source"
AUTH_ENV_VAR = "AGENTWATCH_WEB_AUTH"
COMMIT_LABEL = "git-sha"
RUN_LABEL = "deploy-run"
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
SHA_LENGTH = 12
COMMAND_TIMEOUT_SECONDS = 300.0
BUILD_TIMEOUT_SECONDS = 1800.0
ERROR_TEXT_LIMIT = 500
ALL_TRAFFIC_PERCENT = 100
# Cloud Run rejects a tag when the service name plus the tag exceeds this (it also keeps the
# tagged hostname label under DNS's 63 characters). `agentwatch-web` (14) plus `w-` and 12 hex
# digits (14) is 28.
MAX_SERVICE_AND_TAG_CHARACTERS = 46
TAG_PATTERN = re.compile(r"[a-z][a-z0-9-]*")
LABEL_VALUE_PATTERN = re.compile(r"[a-z0-9_-]{0,63}")  # a Cloud Run label value
BUILD_ID_PATTERN = re.compile(r"[A-Za-z0-9-]+")
IMAGE_DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")


class GcloudError(RuntimeError):
    """A gcloud command exited non-zero, timed out or could not start."""


class DeployError(RuntimeError):
    """The deploy cannot continue for a reason that is not a failed command."""


EXPECTED_FAILURES = (GcloudError, DeployError, ValueError)


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    service: str
    commit: str
    reason: str
    notes: tuple[str, ...] = ()
    revision: str | None = None
    previous_revision: str | None = None
    digest: str | None = None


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


# Credential shapes that must not survive into a file, a Slack message or the log, whatever
# produced them. The driver never prints response bodies or environment values, so this only
# guards text gcloud reports (an API error can quote a request).
_REDACTED = "[redacted]"
_CREDENTIAL_PATTERNS = (
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.DOTALL
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\bya29\.[A-Za-z0-9._-]+"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"https://hooks\.slack\.com/\S+"),
)
_ASSIGNED_SECRET = re.compile(
    r"(?i)((?:token|secret|password|passwd|api[_-]?key|authorization|credential)s?[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&]+"
)


def scrub(text: str) -> str:
    for pattern in _CREDENTIAL_PATTERNS:
        text = pattern.sub(_REDACTED, text)
    return _ASSIGNED_SECRET.sub(lambda match: match.group(1) + _REDACTED, text)


def _json_value(text: str, what: str, kind: type) -> object:
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ValueError(f"{what} is not valid JSON") from error
    if not isinstance(value, kind):
        raise DeployError(f"{what} is not a JSON {kind.__name__}")
    return value


# gcloud prints `<status>: <message>` for an API error: the API's own status ("NOT_FOUND") or the
# HTTP reason ("Not Found"). Matching that form keeps an unrelated error from reading as a missing
# service.
MISSING_STATUS = re.compile(r"\b(NOT_FOUND|Not Found):")
MISSING_SERVICE_TEXT = "Cannot find service"


def _is_missing(error: GcloudError) -> bool:
    text = str(error)
    return bool(MISSING_STATUS.search(text)) or MISSING_SERVICE_TEXT in text


def _mapping(parent: object, key: str) -> dict:
    value = parent.get(key) if isinstance(parent, dict) else None
    return value if isinstance(value, dict) else {}


def describe_service(gcp: Gcp, service: str) -> dict | None:
    """The Cloud Run service as JSON, or None when it does not exist."""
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
        if _is_missing(error):
            return None
        raise
    return _json_value(output, "the service description", dict)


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


def _traffic(service: dict) -> list[dict]:
    traffic = _mapping(service, "status").get("traffic")
    return (
        [entry for entry in traffic if isinstance(entry, dict)] if isinstance(traffic, list) else []
    )


def serving_revision(service: dict) -> str | None:
    """The revision receiving the most traffic, which is where a rollback sends it back."""
    live = [e for e in _traffic(service) if isinstance(e.get("revisionName"), str)]
    live = [e for e in live if isinstance(e.get("percent"), int) and e["percent"] > 0]
    return max(live, key=lambda entry: entry["percent"])["revisionName"] if live else None


def revision_labels_of(revision: dict) -> dict[str, str]:
    labels = _mapping(_mapping(revision, "metadata"), "labels")
    return {key: value for key, value in labels.items() if isinstance(value, str)}


def expected_auth_mode(service: dict) -> tuple[AuthMode, tuple[str, ...]]:
    """The sign-in mode the live service runs with, and notes worth recording.

    Mirrors apps/web/lib/web-auth.ts: unset or empty means `required`; `off` is local-development
    only; anything else makes the app throw at start-up, so the deploy is refused before a build.
    """
    template = _mapping(_mapping(_mapping(service, "spec"), "template"), "spec")
    containers = template.get("containers")
    container = containers[0] if isinstance(containers, list) and containers else {}
    entries = container.get("env") if isinstance(container, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or entry.get("name") != AUTH_ENV_VAR:
            continue
        value = entry.get("value")
        if not isinstance(value, str):
            raise DeployError(
                f"{AUTH_ENV_VAR} on {SERVICE} is not a plain value, so the sign-in check cannot "
                "know what to expect"
            )
        value = value.strip()
        if value in ("", "required"):
            return "required", ()
        if value == "off":
            warning = (
                f"{SERVICE} runs with {AUTH_ENV_VAR}=off, so the root page was expected to answer "
                "200 with the app instead of the landing page, and no page was expected to "
                "redirect to /login. Sign-in off is for local development only; "
                "remove it from the service."
            )
            return "off", (warning,)
        raise DeployError(f'{AUTH_ENV_VAR} on {SERVICE} must be "required" or "off"')
    return "required", ()


def image_repository(gcp: Gcp) -> str:
    return f"{gcp.region}-docker.pkg.dev/{gcp.project}/{IMAGE_REPOSITORY}/{IMAGE_NAME}"


def build_source_staging_dir(project: str) -> str:
    return f"gs://{project}{BUILD_SOURCE_BUCKET_SUFFIX}/{BUILD_SOURCE_PREFIX}"


def revision_tag(sha: str) -> str:
    return f"w-{sha}"


def revision_labels(sha: str, run_id: str) -> dict[str, str]:
    return {COMMIT_LABEL: sha, RUN_LABEL: run_id or "local"}


def validate_revision_names(tag: str, labels: Mapping[str, str]) -> None:
    """Reject a tag or label Cloud Run would refuse, before a long build is spent on it."""
    if not TAG_PATTERN.fullmatch(tag) or len(SERVICE) + len(tag) > MAX_SERVICE_AND_TAG_CHARACTERS:
        raise DeployError(
            f"revision tag {tag!r} is not usable with service {SERVICE}: it must be lowercase "
            f"letters, digits and hyphens, and service plus tag at most "
            f"{MAX_SERVICE_AND_TAG_CHARACTERS} characters"
        )
    for key, value in labels.items():
        if not LABEL_VALUE_PATTERN.fullmatch(value):
            raise DeployError(
                f"label {key}={value!r} is not a valid Cloud Run label value: use at most 63 "
                "lowercase letters, digits, hyphens and underscores"
            )


@dataclass(frozen=True)
class BuiltImage:
    reference: str  # what the deploy uses: the digest when the build reported one
    digest: str | None
    notes: tuple[str, ...]


def build_image(gcp: Gcp, sha: str) -> BuiltImage:
    """Build the web image tagged with the commit and return what to deploy."""
    repository = image_repository(gcp)
    output = gcp.runner(
        [
            "gcloud",
            "builds",
            "submit",
            f"--config={BUILD_CONFIG}",
            f"--project={gcp.project}",
            f"--gcs-source-staging-dir={build_source_staging_dir(gcp.project)}",
            # The build logs to Cloud Logging only, which the deploy account cannot read, and the
            # driver needs just the build report. gcloud still waits for the build to finish.
            "--suppress-logs",
            f"--substitutions=_IMAGE={repository},_GIT_SHA={sha}",
            "--format=json",
            ".",
        ]
    )
    build = _json_value(output, "the build report", dict)
    build_id = build.get("id")
    if not isinstance(build_id, str) or not BUILD_ID_PATTERN.fullmatch(build_id):
        raise DeployError("the build did not report a usable build id")
    if build.get("status", "SUCCESS") != "SUCCESS":
        raise DeployError(f"build {build_id} did not succeed")
    tagged = f"{repository}:{sha}"
    images = _mapping(build, "results").get("images")
    for image in images if isinstance(images, list) else []:
        digest = image.get("digest") if isinstance(image, dict) else None
        reported = isinstance(digest, str) and IMAGE_DIGEST_PATTERN.fullmatch(digest)
        if image.get("name") == tagged and reported:
            return BuiltImage(f"{repository}@{digest}", digest, ())
    note = (
        f"The build report named no digest for {tagged}, so the revision was deployed by that tag "
        "and the image digest is not recorded."
    )
    return BuiltImage(tagged, None, (note,))


def deploy_revision(gcp: Gcp, image: str, tag: str, labels: Mapping[str, str]) -> None:
    """Deploy a new revision of the existing service: tagged, labelled, and taking no traffic.

    Only the image and the labels are set. `gcloud run deploy` on an existing service starts from
    its current template, so environment variables, secrets, scaling, the service account and
    the Cloud SQL connection stay as they are.
    """
    gcp.runner(
        [
            "gcloud",
            "run",
            "deploy",
            SERVICE,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            f"--image={image}",
            "--no-traffic",
            f"--tag={tag}",
            "--update-labels=" + ",".join(f"{key}={value}" for key, value in labels.items()),
        ]
    )


def shift_traffic(gcp: Gcp, revision: str) -> None:
    gcp.runner(
        [
            "gcloud",
            "run",
            "services",
            "update-traffic",
            SERVICE,
            f"--project={gcp.project}",
            f"--region={gcp.region}",
            f"--to-revisions={revision}={ALL_TRAFFIC_PERCENT}",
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
    for url in (str(base), str(tagged)):
        if not is_checkable_url(url):
            raise DeployError(
                "the deployed service reports a URL that is not an https Cloud Run address"
            )
    return DeployedRevision(str(name), str(tagged), str(base))


TrafficState = Literal["shifted", "not shifted", "unknown"]


def traffic_state(gcp: Gcp, revision: str) -> TrafficState:
    """Where traffic is after a failed or timed-out shift, read back from the service."""
    try:
        described = describe_service(gcp, SERVICE)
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


@dataclass(frozen=True)
class Context:
    """What one run is deploying, so the steps can build a `Result` without long argument lists."""

    commit: str
    previous: str | None
    digest: str | None = None
    revision: str | None = None

    def result(self, outcome: Outcome, reason: str, notes: tuple[str, ...] = ()) -> Result:
        return Result(
            outcome,
            SERVICE,
            self.commit,
            reason,
            notes,
            revision=self.revision,
            previous_revision=self.previous,
            digest=self.digest,
        )


def shift_to_checked_revision(
    gcp: Gcp, context: Context, revision: str, notes: tuple[str, ...]
) -> tuple[Result | None, tuple[str, ...]]:
    """Send all traffic to the revision that passed its check, never to "whatever is latest".

    Returns a failed `Result` when traffic did not move or its state cannot be known, else None;
    the notes gain a line when gcloud reported an error but the service shows the shift happened.
    """
    try:
        shift_traffic(gcp, revision)
    except GcloudError as error:
        state = traffic_state(gcp, revision)
        if state == "shifted":
            note = (
                f"update-traffic reported an error, but {SERVICE} shows revision {revision} taking "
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
                f"{SERVICE} could not be read back, so check it by hand: {error}"
            )
        return context.result("failed", reason, notes), notes
    return None, notes


def verify_and_shift(
    gcp: Gcp,
    fetch: Fetch,
    context: Context,
    tag: str,
    auth_mode: AuthMode,
    notes: tuple[str, ...],
    sleep: Callable[[float], None],
) -> Result:
    """Check the tagged revision, move traffic to it, check the service, roll back on failure."""
    service = describe_service(gcp, SERVICE)
    if service is None:
        raise DeployError(f"{SERVICE} does not exist after its deploy")
    deployed = read_deployed(service, tag)
    context = replace(context, revision=deployed.name)

    problems, attempts = check_with_retries(fetch, deployed.tagged_url, auth_mode, sleep)
    if problems:
        failure = (
            f"the tagged revision failed its web check after {attempts} attempts: "
            f"{'; '.join(problems)}"
        )
        return context.result("failed", f"{failure}; traffic was not moved", notes)
    if attempts > 1:
        notes = (
            *notes,
            f"the pre-traffic check passed on attempt {attempts}: the revision was still starting.",
        )

    failed, notes = shift_to_checked_revision(gcp, context, deployed.name, notes)
    if failed is not None:
        return failed

    problems, attempts = check_with_retries(fetch, deployed.service_url, auth_mode, sleep)
    if not problems:
        return context.result(
            "deployed", f"{context.commit[:SHA_LENGTH]} now serves all traffic", notes
        )
    failure = (
        f"the service failed its web check after traffic moved ({attempts} attempts): "
        f"{'; '.join(problems)}"
    )
    if context.previous is None:
        return context.result(
            "failed", f"{failure}; there was no previous revision to roll back to", notes
        )
    try:
        shift_traffic(gcp, context.previous)
    except GcloudError as error:
        reason = f"{failure}; rolling back to {context.previous} also failed: {error}"
        return context.result("failed", reason, notes)
    return context.result("rolled_back", f"{failure}; traffic is back on {context.previous}", notes)


def _run(
    gcp: Gcp,
    fetch: Fetch,
    env: Mapping[str, str],
    commit: str,
    dry_run: bool,
    force: bool,
    sleep: Callable[[float], None],
) -> Result:
    sha = commit[:SHA_LENGTH]
    service = describe_service(gcp, SERVICE)
    if service is None:
        reason = (
            f"{SERVICE} does not exist; this workflow only updates it and never creates it. "
            "Create it from docs/cloud-run-deployment.md first"
        )
        return Result("failed", SERVICE, commit, reason)
    auth_mode, notes = expected_auth_mode(service)
    previous = serving_revision(service)
    serving_commit = None
    if previous:
        serving_commit = revision_labels_of(describe_revision(gcp, previous)).get(COMMIT_LABEL)
    context = Context(commit, previous)
    if serving_commit == sha and not force:
        reason = f"revision {previous} already serves commit {sha}; use force to redeploy it"
        return context.result("skipped", reason, notes)
    run_id = env.get("GITHUB_RUN_ID", "")
    validate_revision_names(revision_tag(sha), revision_labels(sha, run_id))
    if dry_run:
        serving = f"commit {serving_commit}" if serving_commit else "no recorded commit"
        reason = (
            f"dry run, nothing changed; would deploy commit {sha} (revision {previous or 'none'} "
            f"serves {serving}) and expect sign-in {auth_mode}"
        )
        return context.result("skipped", reason, notes)
    return deploy(gcp, fetch, context, auth_mode, notes, run_id, sleep)


def deploy(
    gcp: Gcp,
    fetch: Fetch,
    context: Context,
    auth_mode: AuthMode,
    notes: tuple[str, ...],
    run_id: str,
    sleep: Callable[[float], None],
) -> Result:
    sha = context.commit[:SHA_LENGTH]
    tag = revision_tag(sha)
    built = build_image(gcp, sha)
    context = replace(context, digest=built.digest)
    deploy_revision(gcp, built.reference, tag, revision_labels(sha, run_id))
    return verify_and_shift(gcp, fetch, context, tag, auth_mode, (*notes, *built.notes), sleep)


def run(
    *,
    commit: str,
    runner: Runner,
    fetch: Fetch,
    env: Mapping[str, str],
    dry_run: bool,
    force: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> Result:
    """Run the deploy and return what happened; expected failures become `failed`."""
    missing = [name for name in ("GCP_PROJECT_ID", "GCP_LOCATION") if not env.get(name)]
    if missing:
        result = Result("failed", SERVICE, commit, f"{', '.join(missing)} is not set")
    elif not COMMIT_PATTERN.fullmatch(commit):
        result = Result(
            "failed", SERVICE, commit, "--commit must be a full 40-digit lowercase hex SHA"
        )
    else:
        gcp = Gcp(runner, env["GCP_PROJECT_ID"], env["GCP_LOCATION"])
        try:
            result = _run(gcp, fetch, env, commit, dry_run, force, sleep)
        except EXPECTED_FAILURES as error:
            result = Result("failed", SERVICE, commit, str(error))
    return replace(
        result,
        commit=scrub(result.commit),
        reason=scrub(result.reason),
        notes=tuple(scrub(note) for note in result.notes),
    )


def write_outputs(result: Result, run_url: str, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "result.json").write_text(
        json.dumps(asdict(result), indent=2) + "\n", encoding="utf-8"
    )
    short = result.commit[:SHA_LENGTH]
    lines = [
        "## Web deploy",
        "",
        f"- Outcome: {result.outcome}",
        f"- Commit: {short}",
        f"- Reason: {result.reason}",
        f"- Revision: {result.revision or 'none'} (previous: {result.previous_revision or 'none'})",
        f"- Image digest: {result.digest or 'not recorded'}",
        f"- Run: {run_url or 'not available'}",
        *(f"- Note: {note}" for note in result.notes),
    ]
    (output_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    text = f"AgentWatch web deploy: {result.outcome}. Commit {short}. {result.reason}"
    if run_url:
        text += f" {run_url}"
    (output_dir / "slack.json").write_text(json.dumps({"text": text}) + "\n", encoding="utf-8")


def main(
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    runner: Runner = gcloud_runner,
    fetch: Fetch = default_fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(prog="run.py", description="Deploy the web app to Cloud Run.")
    parser.add_argument("--commit", required=True, help="the full commit SHA checked out here")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true", help="decide only, change nothing")
    parser.add_argument(
        "--force", action="store_true", help="redeploy even if the commit is already serving"
    )
    args = parser.parse_args(argv)
    result = run(
        commit=args.commit,
        runner=runner,
        fetch=fetch,
        env=env,
        dry_run=args.dry_run,
        force=args.force,
        sleep=sleep,
    )
    write_outputs(result, env.get("RUN_URL", ""), args.output_dir)
    print(f"{result.service}: {result.outcome}: {result.reason}")
    return 1 if result.outcome in ("failed", "rolled_back") else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], os.environ))
