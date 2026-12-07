"""run.py: the model-deploy driver. gcloud and the HTTP check are injected, so no test touches a
network, a gcloud binary or a real project."""

import base64
import hashlib
import importlib.util
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

RUN = Path(__file__).resolve().parents[1] / "run.py"
spec = importlib.util.spec_from_file_location("run_driver", RUN)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)

GcloudError = driver.GcloudError

PROJECT = "agentwatch-test"
REGION = "us-central1"
TOKEN = "tok-deploy-check-0123456789"
CLASSIFIER_SHA = "5f5124fc89b2f9aedaf547e960e12900fdf9b945006f0f6d934cd03dba9c2c25"
CALIBRATION_VERSION = "calibration-v1+08119e78"
CALIBRATION_FILE = b'{"version": "calibration-v1+08119e78"}'
CALIBRATION_SHA = hashlib.sha256(CALIBRATION_FILE).hexdigest()
ENV = {
    "GCP_PROJECT_ID": PROJECT,
    "GCP_LOCATION": REGION,
    "AGENTWATCH_DEPLOY_CHECK_TOKEN": TOKEN,
    "RUN_URL": "https://github.example.test/runs/42",
    "GITHUB_RUN_ID": "42",
}
# gcloud prints `<status>: <message>` for an API error (api_lib/util/exceptions.py): the API's
# status, or the HTTP reason when the response has one.
NOT_FOUND = (
    "artifacts versions failed (exit 1): ERROR: (gcloud.artifacts.versions.list) "
    "{status}: Requested entity was not found."
)
MUTATING = ("builds submit", "run deploy", "run services update-traffic", "run services delete")

OLD = {"name": "m-aaaaaaaaaaaa", "created": "2026-12-01T10:00:00Z"}
NEW = {"name": "m-bbbbbbbbbbbb", "created": "2026-12-05T10:00:00Z"}


def lane_state(lane: str, blocks_promotion: bool) -> str:
    return "ready_not_promoted" if lane == "candidate" else "ready_promoted"


class FakeGcloud:
    """A recording `Runner` that answers like gcloud and applies deploys to its service."""

    def __init__(
        self,
        lane: str,
        *,
        versions: Sequence[Mapping[str, str]] = (NEW, OLD),
        service: dict | None = None,
        registration: dict | None = None,
        metadata_hash: bool = True,
        hex_hash: bool = False,
        fail: Mapping[str, str] | None = None,
        skip_registration_file: bool = False,
        rollback_fails: bool = False,
        shift_fault: str | None = None,
        unreadable_after_shift_fault: bool = False,
        strip_tags: bool = False,
        explode_after_deploy: BaseException | None = None,
    ) -> None:
        self.lane = lane
        self.versions = list(versions)
        self.revision_labels: dict[str, dict] = {}
        if service is not None:
            self.revision_labels = dict(service.pop("revision_labels", {}))
        self.service = service
        self.registration = registration or {
            "model": {
                "classifier_sha256": CLASSIFIER_SHA,
                "calibration_version": CALIBRATION_VERSION,
                "blocks_promotion": lane == "candidate",
            }
        }
        self.metadata_hash = metadata_hash
        self.hex_hash = hex_hash
        self.fail = dict(fail or {})
        self.skip_registration_file = skip_registration_file
        self.rollback_fails = rollback_fails
        self.shift_fault = shift_fault  # "applied": traffic moved but gcloud errored; "not_applied"
        self.unreadable_after_shift_fault = unreadable_after_shift_fault
        self.strip_tags = strip_tags
        self.explode_after_deploy = explode_after_deploy
        self.deployed = False
        self.unreadable = False
        self.shifts = 0
        self.commands: list[list[str]] = []
        self.events: list[str] = []

    def __call__(self, command: Sequence[str]) -> str:
        command = list(command)
        assert command[0] == "gcloud"
        self.commands.append(command)
        key = self.key(command)
        self.events.append(key)
        for fragment, message in self.fail.items():
            if key.startswith(fragment):
                raise GcloudError(message)
        handler = {
            "artifacts versions list": self.list_versions,
            "artifacts repositories describe": lambda _: "{}",
            "artifacts files list": self.list_files,
            "artifacts generic download": self.download,
            "run services describe": self.describe,
            "run revisions describe": self.describe_revision,
            "builds submit": lambda _: "build-123\n",
            "run deploy": self.deploy,
            "run services update-traffic": self.update_traffic,
            "run services delete": self.delete,
        }[key]
        return handler(command)

    @staticmethod
    def key(command: Sequence[str]) -> str:
        words = [word for word in command[1:] if not word.startswith("-")]
        longer = words[0] == "artifacts" or words[:2] in (["run", "services"], ["run", "revisions"])
        return " ".join(words[: 3 if longer else 2])

    def mutations(self) -> list[str]:
        return [event for event in self.events if event in MUTATING]

    def flag(self, command: Sequence[str], name: str) -> str:
        prefix = f"{name}="
        values = [arg[len(prefix) :] for arg in command if arg.startswith(prefix)]
        assert len(values) == 1, f"{name} appears {len(values)} times in {command}"
        return values[0]

    def list_versions(self, command: Sequence[str]) -> str:
        package = "attribution-candidate" if self.lane == "candidate" else "attribution-champion"
        assert self.flag(command, "--package") == package
        return json.dumps(
            [
                {
                    "name": f"projects/p/locations/l/repositories/r/packages/{package}/versions/"
                    f"{version['name']}",
                    "createTime": version["created"],
                }
                for version in self.versions
            ]
        )

    def list_files(self, command: Sequence[str]) -> str:
        digest = (
            CALIBRATION_SHA.upper()
            if self.hex_hash
            else base64.b64encode(bytes.fromhex(CALIBRATION_SHA)).decode()
        )
        hashes = [{"type": "SHA256", "value": digest}] if self.metadata_hash else []
        return json.dumps(
            [
                {"name": "projects/p/files/pkg:v:registration.json", "hashes": []},
                {"name": "projects/p/files/pkg:v:calibration%2Fcalibration.json", "hashes": hashes},
            ]
        )

    def download(self, command: Sequence[str]) -> str:
        name = self.flag(command, "--name")
        destination = Path(self.flag(command, "--destination"))
        destination.mkdir(parents=True, exist_ok=True)
        if name == "registration.json" and not self.skip_registration_file:
            (destination / "registration.json").write_text(json.dumps(self.registration))
        if name == "calibration/calibration.json":
            (destination / "calibration.json").write_bytes(CALIBRATION_FILE)
        return ""

    def describe(self, command: Sequence[str]) -> str:
        if self.service is None:
            raise GcloudError("ERROR: (gcloud.run.services.describe) Cannot find service [x]")
        if self.deployed and self.explode_after_deploy is not None:
            raise self.explode_after_deploy
        if self.unreadable:
            raise GcloudError("describe timed out after 300 seconds")
        described = json.loads(json.dumps(self.service))
        if self.strip_tags:
            for entry in described["status"]["traffic"]:
                entry.pop("tag", None)
        return json.dumps(described)

    def describe_revision(self, command: Sequence[str]) -> str:
        return json.dumps({"metadata": {"labels": self.revision_labels[command[4]]}})

    def deploy(self, command: Sequence[str]) -> str:
        service_name = command[3]
        if self.service is None and "--no-traffic" in command:
            raise GcloudError(
                "run deploy failed (exit 1): ERROR: (gcloud.run.deploy) --no-traffic not "
                "supported when creating a new service."
            )
        labels = dict(pair.split("=") for pair in self.flag(command, "--labels").split(","))
        tag = self.flag(command, "--tag")
        # Like Cloud Run: a tag already on another revision moves to the new one, and a revision
        # left with neither tag nor traffic drops out of the traffic list (it still exists).
        previous = []
        for entry in (self.service or {}).get("status", {}).get("traffic", []):
            if entry.get("tag") == tag:
                entry = {key: value for key, value in entry.items() if key not in ("tag", "url")}
            if entry.get("tag") or entry["percent"] > 0:
                previous.append(entry)
        self.deployed = True
        revision = f"{service_name}-{len(self.revision_labels) + 1:05d}"
        self.revision_labels[revision] = labels
        # Like Cloud Run: the service's own labels change at once, traffic does not move.
        self.service = {
            "metadata": {"labels": labels},
            "status": {
                "url": f"https://{service_name}-abc.a.run.app",
                "traffic": [
                    *previous,
                    {
                        "tag": tag,
                        "revisionName": revision,
                        "percent": 0 if previous else 100,
                        "url": f"https://{tag}---{service_name}-abc.a.run.app",
                    },
                ],
            },
        }
        return ""

    def delete(self, command: Sequence[str]) -> str:
        self.service = None
        self.revision_labels = {}
        return ""

    def update_traffic(self, command: Sequence[str]) -> str:
        assert "--to-latest" not in command, "traffic must go to the checked revision by name"
        traffic = self.service["status"]["traffic"]
        target = self.flag(command, "--to-revisions").split("=")[0]
        self.shifts += 1
        first_shift = self.shifts == 1
        if first_shift and self.shift_fault == "not_applied":
            self.unreadable = self.unreadable_after_shift_fault
            raise GcloudError("update-traffic timed out after 300 seconds")
        if not first_shift and self.rollback_fails:
            raise GcloudError("rollback refused")
        for entry in traffic:
            entry["percent"] = 100 if entry["revisionName"] == target else 0
        if first_shift and self.shift_fault == "applied":
            self.unreadable = self.unreadable_after_shift_fault
            raise GcloudError("update-traffic timed out after 300 seconds")
        return ""


def serving(name: str, version: str, pinned: bool = False, *, tagged: bool = False) -> dict:
    """A service whose only revision takes all traffic and carries the version label.

    `tagged` also gives that revision the `v-<version>` tag a past deploy of it left behind.
    """
    labels = {"model-version": version, "pinned": "true" if pinned else "false"}
    entry = {"revisionName": f"{name}-00001", "percent": 100}
    if tagged:
        tag = f"v-{version.removeprefix('m-')}"
        entry |= {"tag": tag, "url": f"https://{tag}---{name}-abc.a.run.app"}
    return {
        "metadata": {"labels": labels},
        "status": {"url": f"https://{name}-abc.a.run.app", "traffic": [entry]},
        "revision_labels": {f"{name}-00001": labels},
    }


class FakeFetch:
    """Answers the model status route with the lane's expected body, except where told not to."""

    def __init__(
        self,
        lane: str,
        bad_hosts: Sequence[str] = (),
        events: list[str] | None = None,
        *,
        bad_for_first_calls: int | None = None,
    ):
        self.lane = lane
        self.bad_hosts = list(bad_hosts)
        self.events = events
        # With a number, a bad host is bad only for that many requests to it, then healthy.
        self.bad_for_first_calls = bad_for_first_calls
        self.bad_host_calls = 0
        self.calls: list[tuple[str, Mapping[str, str], float]] = []

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
        self.calls.append((url, headers, timeout))
        if self.events is not None:
            self.events.append(f"fetch {url}")
        state = lane_state(self.lane, self.lane == "candidate")
        if any(url.startswith(f"https://{host}") for host in self.bad_hosts):
            self.bad_host_calls += 1
            if self.bad_for_first_calls is None or self.bad_host_calls <= self.bad_for_first_calls:
                state = "not_ready"
        return 200, json.dumps(
            {
                "state": state,
                "identity": {
                    "classifier_sha256": CLASSIFIER_SHA,
                    "calibration_version": CALIBRATION_VERSION,
                    "blocks_promotion": self.lane == "candidate",
                },
            }
        )


def eligible_registration(**model_overrides) -> dict:
    """What the model pipeline registers for an eligible model: pushed to both packages."""
    model = {
        "classifier_sha256": CLASSIFIER_SHA,
        "calibration_version": CALIBRATION_VERSION,
        "eligible": True,
        "blocks_promotion": False,
    }
    return {"model": {**model, **model_overrides}}


def drive(
    lane: str,
    gcloud: FakeGcloud,
    fetch: FakeFetch | None = None,
    *,
    requested: str | None = None,
    unpin: bool = False,
    manual: bool = False,
    rebuild: bool = False,
    dry_run: bool = False,
    env: Mapping[str, str] = ENV,
    sleep: Callable[[float], None] = lambda _seconds: None,
):
    """Run the driver with a no-op sleep, so a retried creation check never really waits."""
    fetch = fetch or FakeFetch(lane, events=gcloud.events)
    result = driver.run(
        lane,
        runner=gcloud,
        fetch=fetch,
        env=env,
        requested=requested,
        unpin=unpin,
        manual=manual,
        rebuild=rebuild,
        dry_run=dry_run,
        sleep=sleep,
    )
    return result, fetch


def deploy_command(gcloud: FakeGcloud) -> list[str]:
    return next(command for command in gcloud.commands if command[1:3] == ["run", "deploy"])


@pytest.mark.parametrize("status", ["NOT_FOUND", "Not Found"])
def test_no_champion_package_skips_and_makes_no_change(status: str) -> None:
    gcloud = FakeGcloud("production", fail={"artifacts versions": NOT_FOUND.format(status=status)})
    result, fetch = drive("production", gcloud)
    assert result.outcome == "skipped"
    assert "no champion" in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []
    # The skip is only trusted once the repository itself is known to exist.
    assert gcloud.events[:2] == ["artifacts versions list", "artifacts repositories describe"]


def test_missing_package_in_a_missing_repository_fails_instead_of_skipping() -> None:
    gcloud = FakeGcloud(
        "production",
        fail={
            "artifacts versions": NOT_FOUND.format(status="NOT_FOUND"),
            "artifacts repositories": "NOT_FOUND: Requested entity was not found.",
        },
    )
    result, _ = drive("production", gcloud)

    assert result.outcome == "failed"
    assert "agentwatch-models" in result.reason
    assert "GCP_LOCATION" in result.reason
    assert gcloud.mutations() == []
    assert not any("no champion" in note for note in result.notes)


def test_candidate_happy_path_builds_deploys_no_traffic_checks_then_shifts() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    result, fetch = drive("candidate", gcloud)

    assert (result.outcome, result.lane, result.version) == ("deployed", "candidate", NEW["name"])
    assert gcloud.mutations() == ["builds submit", "run deploy", "run services update-traffic"]
    tagged = "https://v-bbbbbbbbbbbb---agentwatch-worker-candidate-abc.a.run.app"
    service = "https://agentwatch-worker-candidate-abc.a.run.app"
    # Order: build, deploy without traffic, check the tagged URL, shift, check the service URL.
    assert [event for event in gcloud.events if event != "artifacts generic download"] == [
        "artifacts versions list",
        "run services describe",
        "run revisions describe",
        "artifacts files list",
        "builds submit",
        "run deploy",
        "run services describe",
        f"fetch {tagged}/v1/live/attribution/model",
        "run services update-traffic",
        f"fetch {service}/v1/live/attribution/model",
    ]
    assert [headers for _, headers, _ in fetch.calls] == [{"Authorization": f"Bearer {TOKEN}"}] * 2

    build = next(c for c in gcloud.commands if c[1:3] == ["builds", "submit"])
    substitutions = dict(
        pair.split("=") for pair in gcloud.flag(build, "--substitutions").split(",")
    )
    assert substitutions == {
        "_IMAGE": f"{REGION}-docker.pkg.dev/{PROJECT}/agentwatch-images/worker-candidate",
        "_LANE": "candidate",
        "_MODEL_VERSION": NEW["name"],
        "_MODEL_PACKAGE": "attribution-candidate",
        "_CALIBRATION_SHA256": CALIBRATION_SHA,
        "_MODEL_REPOSITORY": "agentwatch-models",
        "_LOCATION": REGION,
    }
    assert gcloud.flag(build, "--config") == "deploy/cloudbuild/worker.yaml"

    deploy = deploy_command(gcloud)
    assert deploy[3] == "agentwatch-worker-candidate"
    assert "--no-traffic" in deploy
    assert gcloud.flag(deploy, "--tag") == "v-bbbbbbbbbbbb"
    assert gcloud.flag(deploy, "--image") == (
        f"{REGION}-docker.pkg.dev/{PROJECT}/agentwatch-images/worker-candidate:build-123"
    )
    assert gcloud.flag(deploy, "--service-account") == (
        f"agentwatch-run@{PROJECT}.iam.gserviceaccount.com"
    )
    assert gcloud.flag(deploy, "--add-cloudsql-instances") == f"{PROJECT}:{REGION}:agentwatch-db"
    assert gcloud.flag(deploy, "--set-secrets") == (
        "DATABASE_URL=agentwatch-candidate-database-url:latest,"
        "AGENTWATCH_SERVICE_TOKEN=agentwatch-candidate-worker-service-token:latest"
    )
    assert gcloud.flag(deploy, "--set-env-vars") == "AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1"
    assert not any(arg.startswith("--remove-env-vars") for arg in deploy)
    assert gcloud.flag(deploy, "--labels") == (
        f"model-package=attribution-candidate,model-version={NEW['name']},deploy-run=42,"
        "pinned=false"
    )
    for flag in ("--cpu-boost", "--allow-unauthenticated"):
        assert flag in deploy
    assert gcloud.flag(deploy, "--cpu") == "1"
    assert gcloud.flag(deploy, "--memory") == "1Gi"
    assert gcloud.flag(deploy, "--min-instances") == "0"
    assert gcloud.flag(deploy, "--max-instances") == "2"
    shift = gcloud.commands[-1]
    assert shift[1:4] == ["run", "services", "update-traffic"]
    # The shift names the revision that passed the check, never "whatever is latest".
    assert gcloud.flag(shift, "--to-revisions") == "agentwatch-worker-candidate-00002=100"
    assert "--to-latest" not in shift


@pytest.mark.parametrize("lane", ["candidate", "production"])
def test_build_stages_source_in_the_projects_cloud_build_bucket_without_streaming_logs(
    lane: str,
) -> None:
    gcloud = FakeGcloud(lane, service=serving(f"agentwatch-worker-{lane}", OLD["name"]))
    drive(lane, gcloud)

    build = next(c for c in gcloud.commands if c[1:3] == ["builds", "submit"])
    assert gcloud.flag(build, "--gcs-source-staging-dir") == f"gs://{PROJECT}_cloudbuild/source"
    # The build logs only to Cloud Logging, which the deploy account cannot read, and the driver
    # needs nothing but the build id.
    assert "--suppress-logs" in build


def test_build_never_relies_on_gcloud_default_staging_bucket() -> None:
    # Found by the first live run (Actions run 47772165157): without --gcs-source-staging-dir,
    # `gcloud builds submit` verifies the default bucket belongs to the project with a
    # project-wide storage.buckets.list, which the deploy account (bucket-level grants only) does
    # not hold, and fails with "forbidden from accessing the bucket". An explicit directory skips
    # that ownership check.
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    drive("candidate", gcloud)

    builds = [c for c in gcloud.commands if c[1:3] == ["builds", "submit"]]
    assert builds
    for build in builds:
        assert any(arg.startswith("--gcs-source-staging-dir=gs://") for arg in build), build


def test_production_deploy_removes_the_unpromoted_flag_and_uses_production_names() -> None:
    gcloud = FakeGcloud("production", service=serving("agentwatch-worker", OLD["name"]))
    result, _ = drive("production", gcloud)

    assert result.outcome == "deployed"
    deploy = deploy_command(gcloud)
    assert deploy[3] == "agentwatch-worker"
    assert gcloud.flag(deploy, "--remove-env-vars") == "AGENTWATCH_ALLOW_UNPROMOTED_MODEL"
    assert not any("AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1" in arg for arg in deploy)
    assert not any(arg.startswith("--set-env-vars") for arg in deploy)
    assert gcloud.flag(deploy, "--set-secrets") == (
        "DATABASE_URL=agentwatch-database-url:latest,"
        "AGENTWATCH_SERVICE_TOKEN=agentwatch-worker-service-token:latest"
    )
    assert gcloud.flag(deploy, "--image").startswith(
        f"{REGION}-docker.pkg.dev/{PROJECT}/agentwatch-images/worker:"
    )
    build = next(c for c in gcloud.commands if c[1:3] == ["builds", "submit"])
    assert "_MODEL_PACKAGE=attribution-champion" in gcloud.flag(build, "--substitutions")


def test_check_failure_before_shift_leaves_traffic_and_fails() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    fetch = FakeFetch("candidate", bad_hosts=["v-"], events=gcloud.events)
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "failed"
    assert result.version == NEW["name"]
    assert "model state is not ready_not_promoted" in result.reason
    assert "run services update-traffic" not in gcloud.events
    assert len(fetch.calls) == 1


def test_check_failure_after_shift_moves_traffic_back_and_reports_rolled_back() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    fetch = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "rolled_back"
    assert result.version == NEW["name"]
    shifts = [c for c in gcloud.commands if c[1:4] == ["run", "services", "update-traffic"]]
    assert len(shifts) == 2
    assert gcloud.flag(shifts[0], "--to-revisions") == "agentwatch-worker-candidate-00002=100"
    assert gcloud.flag(shifts[1], "--to-revisions") == "agentwatch-worker-candidate-00001=100"


def test_check_failure_after_shift_with_no_previous_revision_fails_not_rolled_back() -> None:
    # An existing service whose revisions take no traffic: nothing to roll back to, nothing to delete.
    idle = serving("agentwatch-worker-candidate", OLD["name"])
    idle["status"]["traffic"][0]["percent"] = 0
    gcloud = FakeGcloud("candidate", service=idle)
    fetch = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "failed"
    assert "no previous revision" in result.reason
    shifts = [c for c in gcloud.commands if c[1:4] == ["run", "services", "update-traffic"]]
    assert len(shifts) == 1
    assert "run services delete" not in gcloud.events


def test_failed_rollback_command_reports_failed() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        rollback_fails=True,
    )
    fetch = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    result, _ = drive("candidate", gcloud, fetch)
    assert result.outcome == "failed"
    assert "rollback refused" in result.reason


def test_failed_check_leaves_service_labels_ahead_so_the_next_run_deploys_again() -> None:
    # Cloud Run updates the service's own labels on a no-traffic deploy; the version that is
    # serving is the one on the revision taking traffic, so a failed check must not look served.
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    failing = FakeFetch("candidate", bad_hosts=["v-"])
    first, _ = drive("candidate", gcloud, failing)
    assert first.outcome == "failed"
    assert gcloud.service["metadata"]["labels"]["model-version"] == NEW["name"]

    second, _ = drive("candidate", gcloud)
    assert (second.outcome, second.version) == ("deployed", NEW["name"])


def test_rolled_back_service_is_not_reported_as_serving_the_failed_version() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    bad = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    assert drive("candidate", gcloud, bad)[0].outcome == "rolled_back"

    again, _ = drive("candidate", gcloud)
    assert (again.outcome, again.version) == ("deployed", NEW["name"])


def test_already_serving_version_skips_without_building() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", NEW["name"]))
    result, fetch = drive("candidate", gcloud)

    assert (result.outcome, result.version) == ("skipped", NEW["name"])
    assert "already serving" in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_pinned_production_skips_automatic_run() -> None:
    gcloud = FakeGcloud(
        "production", service=serving("agentwatch-worker", OLD["name"], pinned=True)
    )
    result, _ = drive("production", gcloud)

    assert result.outcome == "skipped"
    assert "pinned" in result.reason
    assert gcloud.mutations() == []


def test_manual_older_production_version_sets_pinned_label() -> None:
    gcloud = FakeGcloud("production", service=serving("agentwatch-worker", NEW["name"]))
    result, _ = drive("production", gcloud, requested=OLD["name"], manual=True)

    assert (result.outcome, result.version) == ("deployed", OLD["name"])
    labels = gcloud.flag(deploy_command(gcloud), "--labels")
    assert f"model-version={OLD['name']}" in labels
    assert labels.endswith("pinned=true")


def test_dry_run_makes_no_mutating_call_but_runs_the_read_only_checks() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    result, fetch = drive("candidate", gcloud, dry_run=True)

    assert result.outcome == "skipped"
    assert result.version == NEW["name"]
    assert "dry run" in result.reason
    assert gcloud.mutations() == []
    assert gcloud.events == [
        "artifacts versions list",
        "run services describe",
        "run revisions describe",
        "artifacts generic download",  # registration.json, to a temporary directory
        "artifacts files list",  # the calibration hash from the registry's metadata
    ]
    assert fetch.calls == []
    checked = " ".join(result.notes)
    assert "registration.json is valid for the candidate lane" in checked
    assert "the registry's file metadata" in checked
    assert "v-bbbbbbbbbbbb" in checked


def test_dry_run_reports_a_calibration_hash_taken_from_the_file() -> None:
    gcloud = FakeGcloud("candidate", metadata_hash=False, service=None)
    result, _ = drive("candidate", gcloud, dry_run=True)
    assert gcloud.mutations() == []
    assert "the downloaded file" in " ".join(result.notes)
    assert any("self-consistency only" in note for note in result.notes)


@pytest.mark.parametrize(
    "setup",
    ["malformed registration", "missing registration file", "bad label"],
)
def test_dry_run_fails_on_what_a_real_run_would_fail_on(setup: str) -> None:
    env = dict(ENV)
    kwargs: dict = {}
    if setup == "malformed registration":
        kwargs["registration"] = {"model": {"classifier_sha256": "x"}}
    elif setup == "missing registration file":
        kwargs["skip_registration_file"] = True
    else:
        env["GITHUB_RUN_ID"] = "Run 42"
    gcloud = FakeGcloud(
        "candidate", service=serving("agentwatch-worker-candidate", OLD["name"]), **kwargs
    )
    result, _ = drive("candidate", gcloud, dry_run=True, env=env)

    assert result.outcome == "failed"
    assert gcloud.mutations() == []


def test_dry_run_of_an_eligible_candidate_reports_the_skip() -> None:
    gcloud = FakeGcloud("candidate", registration=eligible_registration())
    result, _ = drive("candidate", gcloud, dry_run=True)
    assert result.outcome == "skipped"
    assert "production lane deploys it" in result.reason
    assert gcloud.mutations() == []


def test_dry_run_of_production_without_a_service_still_fails() -> None:
    gcloud = FakeGcloud("production", service=None)
    result, _ = drive("production", gcloud, dry_run=True)
    assert result.outcome == "failed"
    assert "never creates" in result.reason


def test_first_candidate_deploy_creates_the_service_and_says_it_served_unchecked() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    result, _ = drive("candidate", gcloud)

    assert (result.outcome, result.version) == ("deployed", NEW["name"])
    # A new service's first revision already takes all traffic, so there is no shift.
    assert gcloud.mutations() == ["builds submit", "run deploy"]
    # gcloud refuses --no-traffic for a service that does not exist yet.
    assert "--no-traffic" not in deploy_command(gcloud)
    assert gcloud.flag(deploy_command(gcloud), "--tag") == "v-bbbbbbbbbbbb"
    assert any("created it" in note and "before its check" in note for note in result.notes)


def test_failed_check_on_a_created_service_deletes_it_and_fails() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    fetch = FakeFetch("candidate", bad_hosts=["v-"])
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "failed"
    assert "may already take traffic" in result.reason
    assert "was deleted" in result.reason
    assert gcloud.mutations() == ["builds submit", "run deploy", "run services delete"]
    delete = gcloud.commands[-1]
    assert delete[4] == "agentwatch-worker-candidate"
    assert gcloud.service is None


def tagged_fetch(gcloud: FakeGcloud, **kwargs) -> FakeFetch:
    return FakeFetch("candidate", bad_hosts=["v-"], events=gcloud.events, **kwargs)


def tagged_calls(fetch: FakeFetch) -> list[str]:
    return [url for url, _, _ in fetch.calls if url.startswith("https://v-")]


def test_created_service_check_retries_until_public_access_takes_effect() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    fetch = tagged_fetch(gcloud, bad_for_first_calls=2)
    sleeps: list[float] = []
    result, _ = drive("candidate", gcloud, fetch, sleep=sleeps.append)

    assert (result.outcome, result.version) == ("deployed", NEW["name"])
    assert len(tagged_calls(fetch)) == 3
    assert sleeps == [driver.CREATED_SERVICE_CHECK_DELAY_SECONDS] * 2
    assert any("passed on attempt 3" in note and "401" in note for note in result.notes)
    assert "run services delete" not in gcloud.events
    assert TOKEN not in json.dumps(driver.asdict(result))


def test_created_service_check_that_never_passes_fails_after_every_attempt() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    fetch = tagged_fetch(gcloud)
    sleeps: list[float] = []
    result, _ = drive("candidate", gcloud, fetch, sleep=sleeps.append)

    attempts = driver.CREATED_SERVICE_CHECK_ATTEMPTS
    assert result.outcome == "failed"
    assert f"after {attempts} attempts over about 3 minutes" in result.reason
    assert "model state is not ready_not_promoted" in result.reason
    assert "was deleted" in result.reason
    assert gcloud.mutations() == ["builds submit", "run deploy", "run services delete"]
    assert gcloud.service is None
    assert len(tagged_calls(fetch)) == attempts
    assert sleeps == [driver.CREATED_SERVICE_CHECK_DELAY_SECONDS] * (attempts - 1)
    assert TOKEN not in json.dumps(driver.asdict(result))


def test_created_service_that_passes_its_first_check_has_no_retry_note_and_no_sleep() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    sleeps: list[float] = []
    result, fetch = drive("candidate", gcloud, sleep=sleeps.append)

    assert result.outcome == "deployed"
    assert sleeps == []
    assert len(tagged_calls(fetch)) == 1
    assert not any("attempt" in note for note in result.notes)


def test_existing_service_failed_check_is_not_retried() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    fetch = tagged_fetch(gcloud)
    sleeps: list[float] = []
    result, _ = drive("candidate", gcloud, fetch, sleep=sleeps.append)

    assert result.outcome == "failed"
    assert "attempts" not in result.reason
    assert len(fetch.calls) == 1
    assert sleeps == []


def test_failed_post_shift_check_on_a_created_service_deletes_it_and_fails() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    fetch = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "failed"
    assert "was deleted" in result.reason
    assert gcloud.mutations()[-1] == "run services delete"
    assert gcloud.service is None


def test_failed_delete_of_a_created_service_is_part_of_the_failure() -> None:
    gcloud = FakeGcloud("candidate", service=None, fail={"run services delete": "denied"})
    fetch = FakeFetch("candidate", bad_hosts=["v-"])
    result, _ = drive("candidate", gcloud, fetch)

    assert result.outcome == "failed"
    assert "deleting the unchecked agentwatch-worker-candidate also failed" in result.reason
    assert "denied" in result.reason


@pytest.mark.parametrize("bad_host", ["v-", "agentwatch-worker-candidate-abc"])
@pytest.mark.parametrize("follow_up", ["automatic", "manual", "manual-version", "manual-unpin"])
def test_version_that_failed_its_check_on_creation_is_deployed_again(
    bad_host: str, follow_up: str
) -> None:
    gcloud = FakeGcloud("candidate", service=None)
    first, _ = drive("candidate", gcloud, FakeFetch("candidate", bad_hosts=[bad_host]))
    assert first.outcome == "failed"

    options = {
        "automatic": {},
        "manual": {"manual": True},
        "manual-version": {"manual": True, "requested": NEW["name"]},
        "manual-unpin": {"manual": True, "unpin": True},
    }[follow_up]
    second, _ = drive("candidate", gcloud, **options)

    assert (second.outcome, second.version) == ("deployed", NEW["name"])
    assert gcloud.service["metadata"]["labels"]["model-version"] == NEW["name"]


def test_successful_creation_is_recorded_as_serving() -> None:
    gcloud = FakeGcloud("candidate", service=None)
    first, _ = drive("candidate", gcloud)
    assert first.outcome == "deployed"
    assert "run services delete" not in gcloud.events

    mutations_before = len(gcloud.mutations())
    second, _ = drive("candidate", gcloud)
    assert second.outcome == "skipped"
    assert "already serving" in second.reason
    assert len(gcloud.mutations()) == mutations_before


def test_production_never_creates_its_service() -> None:
    gcloud = FakeGcloud("production", service=None)
    result, fetch = drive("production", gcloud)

    assert result.outcome == "failed"
    assert result.version == NEW["name"]
    assert "agentwatch-worker does not exist" in result.reason
    assert "never creates" in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_fractional_second_timestamps_pick_the_truly_newest_version() -> None:
    older = {"name": "m-aaaaaaaaaaaa", "created": "2026-12-05T10:00:00Z"}
    newer = {"name": "m-bbbbbbbbbbbb", "created": "2026-12-05T10:00:00.250000000Z"}
    gcloud = FakeGcloud("candidate", versions=[older, newer])
    result, _ = drive("candidate", gcloud)
    assert (result.outcome, result.version) == ("deployed", "m-bbbbbbbbbbbb")


def test_timestamp_without_a_timezone_fails_the_run() -> None:
    bad = {"name": "m-bbbbbbbbbbbb", "created": "2026-12-05T10:00:00"}
    gcloud = FakeGcloud("candidate", versions=[bad])
    result, _ = drive("candidate", gcloud)
    assert result.outcome == "failed"
    assert gcloud.mutations() == []


def test_unknown_requested_version_fails_without_changes() -> None:
    gcloud = FakeGcloud("production", service=serving("agentwatch-worker", NEW["name"]))
    result, _ = drive("production", gcloud, requested="m-cccccccccccc", manual=True)
    assert result.outcome == "failed"
    assert "m-cccccccccccc" in result.reason
    assert gcloud.mutations() == []


@pytest.mark.parametrize("how", ["download error", "missing file"])
def test_registry_version_without_files_fails_before_building(how: str) -> None:
    if how == "download error":
        gcloud = FakeGcloud("candidate", fail={"artifacts generic": "NOT_FOUND: no such file"})
    else:
        gcloud = FakeGcloud("candidate", skip_registration_file=True)
    result, _ = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert result.version == NEW["name"]
    assert gcloud.mutations() == []


@pytest.mark.parametrize(
    ("version", "run_id", "problem"),
    [
        ("m-" + "a" * 40, "42", "service plus tag at most"),  # tag too long for the service name
        ("m-BBBBBBBBBBBB", "42", "revision tag"),  # a tag must be lowercase
        ("m-bbbbbbbbbbbb", "Run 42", "deploy-run"),  # not a valid label value
        ("m-bbbbbbbbbbbb", "9" * 64, "deploy-run"),  # label value over 63 characters
    ],
)
def test_unusable_tag_or_label_fails_before_any_build(
    version: str, run_id: str, problem: str
) -> None:
    gcloud = FakeGcloud(
        "candidate",
        versions=[{"name": version, "created": NEW["created"]}],
        service=serving("agentwatch-worker-candidate", OLD["name"]),
    )
    result, _ = drive("candidate", gcloud, env={**ENV, "GITHUB_RUN_ID": run_id})

    assert result.outcome == "failed"
    assert problem in result.reason
    assert gcloud.mutations() == []
    assert not any(event.startswith("artifacts generic") for event in gcloud.events)


def test_the_real_candidate_tagged_hostname_label_fits_dns() -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    drive("candidate", gcloud)
    tag = gcloud.flag(deploy_command(gcloud), "--tag")
    assert len("agentwatch-worker-candidate") + len(tag) <= 46
    assert len(f"{tag}---agentwatch-worker-candidate") <= 63


def test_malformed_registration_fails_before_building() -> None:
    gcloud = FakeGcloud("candidate", registration={"model": {"classifier_sha256": "x"}})
    result, _ = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert "calibration_version" in result.reason
    assert gcloud.mutations() == []


def test_build_failure_fails_without_deploying() -> None:
    gcloud = FakeGcloud("candidate", fail={"builds submit": "build step verify-model failed"})
    result, _ = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert "verify-model" in result.reason
    assert gcloud.mutations() == ["builds submit"]


def test_unexpected_service_lookup_error_fails() -> None:
    gcloud = FakeGcloud("candidate", fail={"run services describe": "PERMISSION_DENIED"})
    result, _ = drive("candidate", gcloud)
    assert result.outcome == "failed"
    assert "PERMISSION_DENIED" in result.reason
    assert gcloud.mutations() == []


def test_calibration_hash_comes_from_registry_metadata() -> None:
    gcloud = FakeGcloud(
        "candidate",
        metadata_hash=True,
        service=serving("agentwatch-worker-candidate", OLD["name"]),
    )
    result, _ = drive("candidate", gcloud)
    assert result.notes == ()
    assert not any(
        c[1:3] == ["artifacts", "generic"] and "calibration/calibration.json" in " ".join(c)
        for c in gcloud.commands
    )


def test_calibration_hash_in_hex_metadata_is_accepted() -> None:
    gcloud = FakeGcloud("candidate", hex_hash=True)
    result, _ = drive("candidate", gcloud)
    assert result.outcome == "deployed"
    build = next(c for c in gcloud.commands if c[1:3] == ["builds", "submit"])
    assert f"_CALIBRATION_SHA256={CALIBRATION_SHA}" in gcloud.flag(build, "--substitutions")


def test_calibration_hash_falls_back_to_the_file_and_says_so() -> None:
    gcloud = FakeGcloud("candidate", metadata_hash=False)
    result, _ = drive("candidate", gcloud)

    assert result.outcome == "deployed"
    assert any("self-consistency only" in note for note in result.notes)
    build = next(c for c in gcloud.commands if c[1:3] == ["builds", "submit"])
    assert f"_CALIBRATION_SHA256={CALIBRATION_SHA}" in gcloud.flag(build, "--substitutions")


def test_missing_environment_fails_before_any_command() -> None:
    gcloud = FakeGcloud("candidate")
    env = {key: value for key, value in ENV.items() if key != "GCP_PROJECT_ID"}
    result, _ = drive("candidate", gcloud, env=env)
    assert result.outcome == "failed"
    assert "GCP_PROJECT_ID" in result.reason
    assert gcloud.commands == []


def test_missing_check_token_fails_before_building() -> None:
    gcloud = FakeGcloud("candidate")
    env = {key: value for key, value in ENV.items() if key != "AGENTWATCH_DEPLOY_CHECK_TOKEN"}
    result, _ = drive("candidate", gcloud, env=env)
    assert result.outcome == "failed"
    assert "AGENTWATCH_DEPLOY_CHECK_TOKEN" in result.reason
    assert gcloud.mutations() == []


def test_service_token_never_in_commands_result_or_written_files(tmp_path: Path) -> None:
    leaking = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        fail={"builds submit": f"upstream echoed Bearer {TOKEN} in an error"},
    )
    result, _ = drive("candidate", leaking)
    assert TOKEN not in json.dumps(driver.asdict(result))
    assert "[redacted]" in result.reason

    ok = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    exit_code = driver.main(
        ["--lane", "candidate", "--output-dir", str(tmp_path)],
        ENV,
        runner=ok,
        fetch=FakeFetch("candidate"),
    )
    assert exit_code == 0
    assert TOKEN not in json.dumps(ok.commands)
    for name in ("result.json", "summary.md", "slack.json"):
        assert TOKEN not in (tmp_path / name).read_text()


@pytest.mark.parametrize(
    ("outcome_setup", "expected_exit", "expected_outcome"),
    [("deployed", 0, "deployed"), ("skipped", 0, "skipped"), ("failed", 1, "failed")],
)
def test_main_writes_outputs_and_maps_outcome_to_exit_code(
    tmp_path: Path, outcome_setup: str, expected_exit: int, expected_outcome: str
) -> None:
    service = serving(
        "agentwatch-worker-candidate", NEW["name"] if outcome_setup == "skipped" else OLD["name"]
    )
    gcloud = FakeGcloud(
        "candidate",
        service=service,
        fail={"builds submit": "boom"} if outcome_setup == "failed" else None,
    )
    exit_code = driver.main(
        ["--lane", "candidate", "--output-dir", str(tmp_path / "out")],
        ENV,
        runner=gcloud,
        fetch=FakeFetch("candidate"),
    )

    assert exit_code == expected_exit
    out = tmp_path / "out"
    recorded = json.loads((out / "result.json").read_text())
    assert recorded["outcome"] == expected_outcome
    assert recorded["lane"] == "candidate"
    summary = (out / "summary.md").read_text()
    assert expected_outcome in summary
    assert ENV["RUN_URL"] in summary
    slack = json.loads((out / "slack.json").read_text())
    assert set(slack) == {"text"}
    assert "candidate" in slack["text"] and expected_outcome in slack["text"]
    assert ENV["RUN_URL"] in slack["text"]


def test_main_rolled_back_exits_one(tmp_path: Path) -> None:
    gcloud = FakeGcloud("candidate", service=serving("agentwatch-worker-candidate", OLD["name"]))
    fetch = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    exit_code = driver.main(
        ["--lane", "candidate", "--output-dir", str(tmp_path)], ENV, runner=gcloud, fetch=fetch
    )
    assert exit_code == 1
    assert json.loads((tmp_path / "result.json").read_text())["outcome"] == "rolled_back"


def test_main_passes_manual_pin_unpin_and_dry_run_flags(tmp_path: Path) -> None:
    pinned = FakeGcloud("production", service=serving("agentwatch-worker", NEW["name"]))
    argv = ["--lane", "production", "--version", OLD["name"], "--manual", "--dry-run"]
    exit_code = driver.main(
        [*argv, "--output-dir", str(tmp_path)], ENV, runner=pinned, fetch=FakeFetch("production")
    )
    assert exit_code == 0
    assert "pinning it" in json.loads((tmp_path / "result.json").read_text())["reason"]

    unpinned = FakeGcloud("production", service=serving("agentwatch-worker", OLD["name"], True))
    driver.main(
        ["--lane", "production", "--manual", "--unpin", "--output-dir", str(tmp_path)],
        ENV,
        runner=unpinned,
        fetch=FakeFetch("production"),
    )
    assert f"model-version={NEW['name']}" in unpinned.flag(deploy_command(unpinned), "--labels")
    assert unpinned.flag(deploy_command(unpinned), "--labels").endswith("pinned=false")


def test_main_without_manual_ignores_a_requested_version(tmp_path: Path) -> None:
    gcloud = FakeGcloud("production", service=serving("agentwatch-worker", NEW["name"]))
    exit_code = driver.main(
        ["--lane", "production", "--version", OLD["name"], "--output-dir", str(tmp_path)],
        ENV,
        runner=gcloud,
        fetch=FakeFetch("production"),
    )
    assert exit_code == 0
    assert gcloud.mutations() == []


def test_main_rejects_an_unknown_lane(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        driver.main(["--lane", "staging", "--output-dir", str(tmp_path)], ENV)


def test_gcloud_runner_returns_stdout_and_raises_on_failure() -> None:
    assert driver.gcloud_runner([sys.executable, "-c", "print('ok')"]).strip() == "ok"
    with pytest.raises(GcloudError, match="exit 3.*bad thing"):
        driver.gcloud_runner(
            [sys.executable, "-c", "import sys; sys.stderr.write('bad thing'); sys.exit(3)"]
        )


def test_gcloud_runner_bounds_the_command_with_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(driver, "COMMAND_TIMEOUT_SECONDS", 0.3)
    with pytest.raises(GcloudError, match="timed out"):
        driver.gcloud_runner([sys.executable, "-c", "import time; time.sleep(30)"])


def test_gcloud_runner_reports_a_missing_binary() -> None:
    with pytest.raises(GcloudError, match="could not start"):
        driver.gcloud_runner(["agentwatch-no-such-binary-xyz", "version"])


@pytest.mark.parametrize(
    ("registration", "deployed_by"),
    [
        (eligible_registration(), "production lane deploys it"),  # what the pipeline registers
        # Not eligible but not blocking: pushed only to the candidate package, so no lane serves it.
        (eligible_registration(eligible=False), "not deployed by any lane"),
    ],
    ids=["eligible", "non-blocking"],
)
def test_candidate_lane_skips_a_version_whose_calibration_does_not_block_promotion(
    registration: dict, deployed_by: str
) -> None:
    gcloud = FakeGcloud("candidate", registration=registration)
    result, fetch = drive("candidate", gcloud)

    assert (result.outcome, result.version) == ("skipped", NEW["name"])
    assert deployed_by in result.reason
    assert (f"candidate {NEW['name']} is eligible" in result.reason) == (
        registration["model"]["eligible"] is True
    )
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_skip_of_an_ineligible_candidate_does_not_credit_the_production_lane() -> None:
    gcloud = FakeGcloud("candidate", registration=eligible_registration(eligible=False))
    result, _ = drive("candidate", gcloud)
    assert "candidate lane serves only models that block promotion" in result.reason
    assert "production lane" not in result.reason


@pytest.mark.parametrize(
    ("registration", "named"),
    [
        ({"model": {"eligible": True}}, "calibration_version"),
        (eligible_registration(eligible="true"), "eligible"),
        (eligible_registration(blocks_promotion=True), "blocks_promotion"),
    ],
    ids=["fields-missing", "eligible-not-a-bool", "eligible-but-blocking"],
)
@pytest.mark.parametrize("dry_run", [False, True], ids=["deploy", "dry-run"])
def test_candidate_lane_fails_instead_of_skipping_a_malformed_or_contradictory_registration(
    registration: dict, named: str, dry_run: bool
) -> None:
    gcloud = FakeGcloud("candidate", registration=registration)
    result, fetch = drive("candidate", gcloud, dry_run=dry_run)

    assert (result.outcome, result.version) == ("failed", NEW["name"])
    assert named in result.reason
    if named != "calibration_version":  # the missing-fields message is smoke.py's, not versioned
        assert NEW["name"] in result.reason
    assert TOKEN not in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_production_lane_still_deploys_an_eligible_version() -> None:
    gcloud = FakeGcloud(
        "production",
        registration=eligible_registration(),
        service=serving("agentwatch-worker", OLD["name"]),
    )
    result, _ = drive("production", gcloud)
    assert (result.outcome, result.version) == ("deployed", NEW["name"])


@pytest.mark.parametrize("stage", ["deploy", "after deploy: no tagged url", "unexpected"])
def test_any_failure_on_the_creation_path_deletes_the_new_service(stage: str) -> None:
    kwargs: dict = {
        "deploy": {"fail": {"run deploy": "run deploy failed (exit 1): revision did not start"}},
        "after deploy: no tagged url": {"strip_tags": True},
        "unexpected": {"explode_after_deploy": RuntimeError("boom")},
    }[stage]
    gcloud = FakeGcloud("candidate", service=None, **kwargs)

    if stage == "unexpected":
        with pytest.raises(RuntimeError, match="boom"):
            drive("candidate", gcloud)
    else:
        result, _ = drive("candidate", gcloud)
        assert result.outcome == "failed"
        assert "was created by this run" in result.reason or "nothing to delete" in result.reason
    assert gcloud.events[-1] == "run services delete"
    assert gcloud.service is None

    # Nothing is left serving as the new version, so the next run deploys it afresh.
    again, _ = drive("candidate", FakeGcloud("candidate", service=gcloud.service))
    assert (again.outcome, again.version) == ("deployed", NEW["name"])


def test_tagged_url_failure_on_the_creation_path_says_why() -> None:
    gcloud = FakeGcloud("candidate", service=None, strip_tags=True)
    result, _ = drive("candidate", gcloud)
    assert "reports no revision or URL for tag v-bbbbbbbbbbbb" in result.reason
    assert "was deleted" in result.reason


def test_a_cancelled_creation_is_deleted_and_the_interrupt_propagates() -> None:
    gcloud = FakeGcloud("candidate", service=None, explode_after_deploy=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        drive("candidate", gcloud)
    assert gcloud.events[-1] == "run services delete"


def test_unexpected_failure_on_an_existing_service_deletes_nothing() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        explode_after_deploy=RuntimeError("boom"),
    )
    with pytest.raises(RuntimeError, match="boom"):
        drive("candidate", gcloud)
    assert "run services delete" not in gcloud.events


def test_a_failed_discard_after_an_unexpected_exception_is_reported_on_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=None,
        explode_after_deploy=RuntimeError("boom"),
        fail={"run services delete": "run services delete failed (exit 1): denied"},
    )
    with pytest.raises(RuntimeError, match="boom"):
        drive("candidate", gcloud)
    assert (
        "deleting the unchecked agentwatch-worker-candidate also failed" in capsys.readouterr().err
    )


def test_shift_error_with_traffic_actually_moved_carries_on_to_the_post_shift_check() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        shift_fault="applied",
    )
    result, fetch = drive("candidate", gcloud)

    assert result.outcome == "deployed"
    assert any("update-traffic reported an error" in note for note in result.notes)
    assert len(fetch.calls) == 2  # the post-shift check still ran


def test_shift_error_with_traffic_moved_and_a_failing_service_check_rolls_back() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        shift_fault="applied",
    )
    bad = FakeFetch("candidate", bad_hosts=["agentwatch-worker-candidate-abc"])
    result, _ = drive("candidate", gcloud, bad)

    assert result.outcome == "rolled_back"
    shifts = [c for c in gcloud.commands if c[1:4] == ["run", "services", "update-traffic"]]
    assert gcloud.flag(shifts[1], "--to-revisions") == "agentwatch-worker-candidate-00001=100"


def test_shift_error_with_traffic_unmoved_fails_without_checking_the_service() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        shift_fault="not_applied",
    )
    result, fetch = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert "traffic is still where it was" in result.reason
    assert len(fetch.calls) == 1  # only the tagged check


def test_shift_error_with_unreadable_service_says_traffic_state_unknown() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=serving("agentwatch-worker-candidate", OLD["name"]),
        shift_fault="applied",
        unreadable_after_shift_fault=True,
    )
    result, fetch = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert "traffic state unknown" in result.reason
    assert "agentwatch-worker-candidate-00002" in result.reason
    assert len(fetch.calls) == 1


DESCRIBE_FAILED = "run services describe failed (exit 1): ERROR: (gcloud.run.services.describe) "


@pytest.mark.parametrize(
    "message",
    [
        DESCRIBE_FAILED + "Cannot find service [agentwatch-worker-candidate]",
        DESCRIBE_FAILED + "NOT_FOUND: Resource 'agentwatch-worker-candidate' does not exist.",
        DESCRIBE_FAILED + "Not Found: Resource does not exist.",
    ],
)
def test_status_and_cannot_find_forms_mean_the_service_is_missing(message: str) -> None:
    gcloud = FakeGcloud("candidate", service=None, fail={"run services describe": message})
    # A missing service is not an error: the candidate lane goes on to create it, and the failing
    # describe after the deploy then ends the run (and deletes what it created).
    result, _ = drive("candidate", gcloud)
    assert "builds submit" in gcloud.events
    assert "does not exist after its deploy" in result.reason


def test_unrelated_error_mentioning_not_found_is_a_failure_not_a_missing_service() -> None:
    gcloud = FakeGcloud(
        "candidate",
        service=None,
        fail={"run services describe": DESCRIBE_FAILED + "secret agentwatch-x was not found in p"},
    )
    result, _ = drive("candidate", gcloud)

    assert result.outcome == "failed"
    assert "agentwatch-x was not found" in result.reason
    assert gcloud.mutations() == []  # never read as "missing", so nothing was created or deleted


# --- rebuild: redeploy the version that is already serving with the current worker code ---------

CANDIDATE_SERVICE = "agentwatch-worker-candidate"
TAGGED_NEW = f"https://v-bbbbbbbbbbbb---{CANDIDATE_SERVICE}-abc.a.run.app"
SERVICE_URL = f"https://{CANDIDATE_SERVICE}-abc.a.run.app"


def traffic_by_revision(gcloud: FakeGcloud) -> dict[str, int]:
    return {e["revisionName"]: e["percent"] for e in gcloud.service["status"]["traffic"]}


def rebuilding_candidate(**kwargs) -> FakeGcloud:
    """A candidate service already serving the newest version, whose tag sits on that revision."""
    return FakeGcloud(
        "candidate", service=serving(CANDIDATE_SERVICE, NEW["name"], tagged=True), **kwargs
    )


def test_rebuild_of_the_serving_version_builds_deploys_checks_then_shifts_by_name() -> None:
    gcloud = rebuilding_candidate()
    result, fetch = drive("candidate", gcloud, manual=True, rebuild=True)

    assert (result.outcome, result.version) == ("deployed", NEW["name"])
    assert result.reason.startswith("rebuild requested: m-bbbbbbbbbbbb is serving")
    assert gcloud.mutations() == ["builds submit", "run deploy", "run services update-traffic"]
    events = [event for event in gcloud.events if event != "artifacts generic download"]
    assert events[-5:] == [
        "run deploy",
        "run services describe",
        f"fetch {TAGGED_NEW}/v1/live/attribution/model",
        "run services update-traffic",
        f"fetch {SERVICE_URL}/v1/live/attribution/model",
    ]
    deploy = deploy_command(gcloud)
    assert "--no-traffic" in deploy
    assert gcloud.flag(deploy, "--tag") == "v-bbbbbbbbbbbb"  # the tag moves to the new revision
    assert gcloud.flag(deploy, "--image").endswith(":build-123")
    shift = gcloud.commands[-1]
    assert gcloud.flag(shift, "--to-revisions") == f"{CANDIDATE_SERVICE}-00002=100"
    assert [headers for _, headers, _ in fetch.calls] == [{"Authorization": f"Bearer {TOKEN}"}] * 2
    # The revision that was serving still exists, without traffic, so it can be returned to.
    assert traffic_by_revision(gcloud)[f"{CANDIDATE_SERVICE}-00002"] == 100
    assert traffic_by_revision(gcloud)[f"{CANDIDATE_SERVICE}-00001"] == 0
    assert f"{CANDIDATE_SERVICE}-00001" in gcloud.revision_labels


def test_rebuild_reports_the_rebuild_in_the_written_summary(tmp_path: Path) -> None:
    gcloud = rebuilding_candidate()
    exit_code = driver.main(
        ["--lane", "candidate", "--manual", "--rebuild", "--output-dir", str(tmp_path)],
        ENV,
        runner=gcloud,
        fetch=FakeFetch("candidate"),
    )
    assert exit_code == 0
    assert "rebuild requested" in (tmp_path / "summary.md").read_text()
    assert "rebuild requested" in json.loads((tmp_path / "slack.json").read_text())["text"]


def test_rebuild_failing_the_tagged_check_leaves_traffic_on_the_serving_revision() -> None:
    gcloud = rebuilding_candidate()
    fetch = FakeFetch("candidate", bad_hosts=["v-"])
    result, _ = drive("candidate", gcloud, fetch, manual=True, rebuild=True)

    assert result.outcome == "failed"
    assert "traffic was not moved" in result.reason
    assert "run services update-traffic" not in gcloud.events
    assert traffic_by_revision(gcloud)[f"{CANDIDATE_SERVICE}-00001"] == 100


def test_rebuild_failing_the_service_check_rolls_back_to_the_previous_revision_by_name() -> None:
    gcloud = rebuilding_candidate()
    fetch = FakeFetch("candidate", bad_hosts=[CANDIDATE_SERVICE + "-abc"])
    result, _ = drive("candidate", gcloud, fetch, manual=True, rebuild=True)

    assert result.outcome == "rolled_back"
    assert f"traffic is back on {CANDIDATE_SERVICE}-00001" in result.reason
    shifts = [c for c in gcloud.commands if c[1:4] == ["run", "services", "update-traffic"]]
    assert [gcloud.flag(shift, "--to-revisions") for shift in shifts] == [
        f"{CANDIDATE_SERVICE}-00002=100",
        f"{CANDIDATE_SERVICE}-00001=100",
    ]
    assert traffic_by_revision(gcloud)[f"{CANDIDATE_SERVICE}-00001"] == 100
    assert traffic_by_revision(gcloud)[f"{CANDIDATE_SERVICE}-00002"] == 0


def test_without_rebuild_a_manual_run_of_the_serving_version_still_skips() -> None:
    gcloud = rebuilding_candidate()
    result, fetch = drive("candidate", gcloud, manual=True)

    assert (result.outcome, result.version) == ("skipped", NEW["name"])
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_rebuild_of_a_version_that_is_not_serving_is_a_normal_manual_deploy() -> None:
    gcloud = FakeGcloud("candidate", service=serving(CANDIDATE_SERVICE, OLD["name"]))
    result, _ = drive("candidate", gcloud, manual=True, rebuild=True)

    assert (result.outcome, result.version) == ("deployed", NEW["name"])
    assert "rebuild" not in result.reason
    assert gcloud.mutations() == ["builds submit", "run deploy", "run services update-traffic"]


def test_rebuild_without_manual_fails_before_any_change() -> None:
    gcloud = rebuilding_candidate()
    result, _ = drive("candidate", gcloud, rebuild=True)

    assert result.outcome == "failed"
    assert "manual" in result.reason
    assert gcloud.mutations() == []


def test_rebuild_of_an_unknown_version_fails_without_changes() -> None:
    gcloud = rebuilding_candidate()
    result, _ = drive("candidate", gcloud, requested="m-cccccccccccc", manual=True, rebuild=True)

    assert result.outcome == "failed"
    assert "m-cccccccccccc" in result.reason
    assert gcloud.mutations() == []


def test_rebuild_does_not_bypass_the_candidate_lanes_skip_of_an_eligible_model() -> None:
    gcloud = rebuilding_candidate(registration=eligible_registration())
    result, fetch = drive("candidate", gcloud, manual=True, rebuild=True)

    assert result.outcome == "skipped"
    assert "is eligible" in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_rebuild_of_a_pinned_older_production_version_keeps_the_pin() -> None:
    gcloud = FakeGcloud(
        "production", service=serving("agentwatch-worker", OLD["name"], pinned=True, tagged=True)
    )
    result, _ = drive("production", gcloud, requested=OLD["name"], manual=True, rebuild=True)

    assert (result.outcome, result.version) == ("deployed", OLD["name"])
    labels = gcloud.flag(deploy_command(gcloud), "--labels")
    assert f"model-version={OLD['name']}" in labels
    assert labels.endswith("pinned=true")


def test_rebuild_with_unpin_clears_the_pin_of_the_serving_older_version() -> None:
    gcloud = FakeGcloud(
        "production", service=serving("agentwatch-worker", OLD["name"], pinned=True, tagged=True)
    )
    result, _ = drive(
        "production", gcloud, requested=OLD["name"], unpin=True, manual=True, rebuild=True
    )

    assert result.outcome == "deployed"
    assert gcloud.flag(deploy_command(gcloud), "--labels").endswith("pinned=false")


def test_dry_run_of_a_rebuild_reports_would_rebuild_and_builds_nothing() -> None:
    gcloud = rebuilding_candidate()
    result, fetch = drive("candidate", gcloud, manual=True, rebuild=True, dry_run=True)

    assert result.outcome == "skipped"
    assert result.reason.startswith("dry run, nothing changed; would rebuild m-bbbbbbbbbbbb: ")
    assert "rebuild requested" in result.reason
    assert gcloud.mutations() == []
    assert fetch.calls == []


def test_main_rejects_rebuild_without_manual(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gcloud = rebuilding_candidate()
    with pytest.raises(SystemExit) as exit_info:
        driver.main(
            ["--lane", "candidate", "--rebuild", "--output-dir", str(tmp_path)],
            ENV,
            runner=gcloud,
            fetch=FakeFetch("candidate"),
        )
    assert exit_info.value.code == 2
    usage_error = capsys.readouterr().err
    assert "--rebuild" in usage_error and "--manual" in usage_error
    assert gcloud.commands == []
    assert not (tmp_path / "result.json").exists()
