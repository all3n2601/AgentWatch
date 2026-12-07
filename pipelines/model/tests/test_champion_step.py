"""The workflow step that reads the registry's champion, run against a fake `gcloud`.

`.github/workflows/model.yaml` decides what it tells `ci_report stage` (found, none, unknown or
not_read) in bash. This runs that step's own script, extracted from the workflow, with a fake
`gcloud` on PATH, so the shell logic is exercised without GCP. The fake enforces the one rule the
real `gcloud artifacts generic download` has that a naive fake would miss: the destination
directory must already exist. It is a model of gcloud, not gcloud: real gcloud has not run this step.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml  # a dependency of mlflow, which this package already requires

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="the champion step needs bash and jq",
)

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "model.yaml"
PACKAGE_PATH = "projects/p/locations/l/repositories/r/packages/attribution-champion/versions"
RECORD_TEXT = '{"tags": {}}'

FAKE_GCLOUD = r"""#!/usr/bin/env bash
# Behaviour comes from files in $FAKE_DIR. Every call is logged to $FAKE_DIR/calls.
echo "$*" >> "$FAKE_DIR/calls"
case "$1 $2 $3" in
  "artifacts versions list")
    cat "$FAKE_DIR/list.out"; cat "$FAKE_DIR/list.err" >&2; exit "$(cat "$FAKE_DIR/list.rc")" ;;
  "artifacts repositories describe")
    exit "$(cat "$FAKE_DIR/repo.rc")" ;;
  "artifacts generic download")
    for arg in "$@"; do
      case "$arg" in --destination=*) destination="${arg#--destination=}" ;; esac
    done
    # The real command's rule (lib/surface/artifacts/generic/download.py): no implicit mkdir.
    if [ ! -d "$destination" ]; then
      echo "ERROR: (gcloud.artifacts.generic.download) Destination directory does not exist." >&2
      exit 1
    fi
    cat "$FAKE_DIR/download.err" >&2
    rc="$(cat "$FAKE_DIR/download.rc")"
    if [ "$rc" = 0 ] && [ -f "$FAKE_DIR/download.file" ]; then
      cp "$FAKE_DIR/download.file" "$destination/registration.json"
    fi
    exit "$rc" ;;
esac
echo "unexpected gcloud call: $*" >&2
exit 99
"""

# Records its first argument, then runs the command: the step must bound every gcloud call.
FAKE_TIMEOUT = r"""#!/usr/bin/env bash
echo "$1" >> "$FAKE_DIR/timeouts"
shift
exec "$@"
"""


def version_row(name: str, created: str) -> dict:
    return {"name": f"{PACKAGE_PATH}/{name}", "createTime": created}


def step_script() -> str:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["model-pipeline"]["steps"]
    return next(step for step in steps if step.get("id") == "champion")["run"]


def install(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class Outcome:
    def __init__(self, completed, outputs, calls, timeouts, ci_output):
        self.completed = completed
        self.outputs = outputs
        self.calls = calls
        self.timeouts = timeouts
        self.ci_output = ci_output

    @property
    def mode(self):
        return self.outputs.get("mode")


def run_step(
    tmp_path: Path,
    *,
    push="true",
    list_out="",
    list_err="",
    list_rc=0,
    repo_rc=0,
    download_rc=0,
    download_file=True,
    download_err="",
) -> Outcome:
    fake = tmp_path / "fake"
    fake.mkdir()
    for name, value in {
        "list.out": list_out,
        "list.err": list_err,
        "list.rc": str(list_rc),
        "repo.rc": str(repo_rc),
        "download.rc": str(download_rc),
        "download.err": download_err,
    }.items():
        (fake / name).write_text(value)
    if download_file:
        (fake / "download.file").write_text(RECORD_TEXT)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    install(bin_dir / "gcloud", FAKE_GCLOUD)
    install(bin_dir / "timeout", FAKE_TIMEOUT)
    script = tmp_path / "step.sh"
    script.write_text(step_script())
    github_output = tmp_path / "github_output"
    github_output.write_text("")
    ci_output = tmp_path / "ci"  # deliberately not created: the step must create what it needs
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_DIR": str(fake),
        "GITHUB_OUTPUT": str(github_output),
        "PUSH_TO_GCP": push,
        "CI_OUTPUT": str(ci_output),
        "GCP_PROJECT_ID": "project",
        "GCP_LOCATION": "us-central1",
        "GCP_ARTIFACT_REPOSITORY": "repository",
        "CHAMPION_PACKAGE": "attribution-champion",
        "RECORD": "registration.json",
        "TMPDIR": str(tmp_path),
    }
    completed = subprocess.run(
        ["bash", "-e", "-o", "pipefail", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    outputs = dict(
        line.split("=", 1) for line in github_output.read_text().splitlines() if "=" in line
    )

    def lines(name):
        path = fake / name
        return path.read_text().splitlines() if path.exists() else []

    return Outcome(completed, outputs, lines("calls"), lines("timeouts"), ci_output)


TWO_VERSIONS = [
    version_row("m-aaaaaaaaaaaa", "2026-12-07T10:00:00.500000Z"),
    version_row("m-bbbbbbbbbbbb", "2026-12-07T09:00:00.123456Z"),
]


def test_the_newest_version_is_downloaded_and_found(tmp_path):

    outcome = run_step(tmp_path, list_out=json.dumps(TWO_VERSIONS))

    assert outcome.completed.returncode == 0, outcome.completed.stderr
    assert outcome.mode == "found"
    record = Path(outcome.outputs["path"])
    assert record == outcome.ci_output / "current-champion" / "registration.json"
    assert record.read_text() == RECORD_TEXT
    download = next(call for call in outcome.calls if "generic download" in call)
    assert "--version=m-aaaaaaaaaaaa" in download
    assert "--name=registration.json" in download
    assert "--package=attribution-champion" in download


def test_the_download_destination_is_created_before_gcloud_is_called(tmp_path):

    outcome = run_step(tmp_path, list_out=json.dumps(TWO_VERSIONS))

    # The fake refuses a missing destination, so reaching "found" proves the step created it.
    assert not any("does not exist" in line for line in outcome.completed.stdout.splitlines())
    assert (outcome.ci_output / "current-champion").is_dir()
    assert outcome.mode == "found"


def test_every_gcloud_call_is_bounded_by_a_timeout(tmp_path):

    outcome = run_step(tmp_path, list_out=json.dumps(TWO_VERSIONS))

    assert len(outcome.timeouts) == len(outcome.calls) == 2
    assert set(outcome.timeouts) == {"60"}


def test_a_missing_package_in_an_existing_repository_is_no_champion(tmp_path):
    outcome = run_step(
        tmp_path,
        list_rc=1,
        list_err="ERROR: (gcloud.artifacts.versions.list) NOT_FOUND: no package",
    )

    assert outcome.mode == "none"
    assert any("repositories describe repository" in call for call in outcome.calls)


def test_the_http_reason_form_of_not_found_is_no_champion_too(tmp_path):
    assert run_step(tmp_path, list_rc=1, list_err="ERROR: Not Found: nope").mode == "none"


def test_an_empty_version_list_is_no_champion(tmp_path):
    assert run_step(tmp_path, list_out="[]").mode == "none"


def test_a_newer_version_wins_within_the_same_second_by_its_fraction(tmp_path):

    versions = [
        version_row("m-zzzzzzzzzzzz", "2026-12-07T10:00:00.123456Z"),
        version_row("m-aaaaaaaaaaaa", "2026-12-07T10:00:00.5Z"),  # later, though sorted first
        version_row("m-mmmmmmmmmmmm", "2026-12-07T10:00:00Z"),
    ]

    outcome = run_step(tmp_path, list_out=json.dumps(versions))

    assert outcome.mode == "found"
    assert "--version=m-aaaaaaaaaaaa" in next(c for c in outcome.calls if "generic download" in c)


def test_an_exact_tie_is_broken_by_name_like_the_deploy_driver(tmp_path):

    versions = [
        version_row("m-aaaaaaaaaaaa", "2026-12-07T10:00:00.25Z"),
        version_row("m-bbbbbbbbbbbb", "2026-12-07T10:00:00.250000Z"),
    ]

    outcome = run_step(tmp_path, list_out=json.dumps(versions))

    assert "--version=m-bbbbbbbbbbbb" in next(c for c in outcome.calls if "generic download" in c)


@pytest.mark.parametrize(
    ("label", "arguments"),
    [
        (
            "not found but the repository is missing",
            {"list_rc": 1, "list_err": "NOT_FOUND: x", "repo_rc": 1},
        ),
        ("permission denied", {"list_rc": 1, "list_err": "PERMISSION_DENIED: no"}),
        (
            "not found text without the status prefix",
            {"list_rc": 1, "list_err": "ERROR: not found"},
        ),
        ("a timeout", {"list_rc": 124}),
        ("empty stdout", {"list_out": ""}),
        ("null", {"list_out": "null"}),
        ("an object", {"list_out": "{}"}),
        ("truncated json", {"list_out": '[{"name": "x/m-aaaaaaaaaaaa", "createTime": "2026-12'}),
        ("a row without a name", {"list_out": '[{"createTime": "2026-12-07T10:00:00Z"}]'}),
        (
            "a row with a non-UTC time",
            {"list_out": '[{"name": "m-a", "createTime": "2026-12-07T10:00:00+02:00"}]'},
        ),
        (
            "a version name that is not plain",
            {"list_out": '[{"name": "x/-bad name", "createTime": "2026-12-07T10:00:00Z"}]'},
        ),
    ],
)
def test_a_failed_or_unexpected_listing_is_unknown_never_none(tmp_path, label, arguments):
    outcome = run_step(tmp_path, **arguments)

    assert outcome.completed.returncode == 0, label
    assert outcome.mode == "unknown", label
    assert "path" not in outcome.outputs


def test_a_failed_download_is_unknown(tmp_path):

    outcome = run_step(
        tmp_path, list_out=json.dumps(TWO_VERSIONS), download_rc=1, download_err="PERMISSION_DENIED"
    )

    assert outcome.mode == "unknown"
    assert "PERMISSION_DENIED" in outcome.completed.stdout


def test_a_download_that_leaves_no_record_is_unknown(tmp_path):

    outcome = run_step(tmp_path, list_out=json.dumps(TWO_VERSIONS), download_file=False)

    assert outcome.mode == "unknown"
    assert "has no registration.json" in outcome.completed.stdout


def test_no_registry_read_is_attempted_when_nothing_is_pushed(tmp_path):
    outcome = run_step(tmp_path, push="false", list_out="[]")

    assert outcome.mode == "not_read"
    assert outcome.calls == []
