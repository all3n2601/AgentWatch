"""deploy/gcp/bootstrap.sh against fake `gcloud`, `gh`, `openssl` and `curl` binaries.

Every fake logs its argv (and, where the script pipes a value, its stdin) to a JSON-lines file, so
the tests can check what would have run without a network or a cloud project. The fakes model the
existence checks only: in "missing" mode every describe fails, in "exists" mode every describe
succeeds; IAM bindings are remembered across runs of one test (an add-iam-policy-binding call is
what a later get-iam-policy prints). They are a model of the tools, not the tools: the real
commands have not been run against a fresh project.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "bootstrap.sh"
PROJECT = "agentwatch-demo-test"
REGION = "us-central1"
REPO = "example-owner/AgentWatch"
PROJECT_NUMBER = "123456789012"
ACCESS_TOKEN = "FAKE-ACCESS-TOKEN-0f3c9a1e"
STORED_SECRET = "FAKE-STORED-SECRET-5b7d2c"
CHANNEL = f"projects/{PROJECT}/notificationChannels/42"
REQUIRED_APIS = (
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "compute.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "serviceusage.googleapis.com",
    "sqladmin.googleapis.com",
    "storage.googleapis.com",
    "sts.googleapis.com",
)
GITHUB_VARIABLES = {
    "GCP_PROJECT_ID": PROJECT,
    "GCP_LOCATION": REGION,
    "GCP_ARTIFACT_REPOSITORY": "agentwatch-models",
    "GCP_WORKLOAD_IDENTITY_PROVIDER": (
        f"projects/{PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/providers/github"
    ),
    "GCP_SERVICE_ACCOUNT": f"agentwatch-model-ci@{PROJECT}.iam.gserviceaccount.com",
    "GCP_DEPLOY_SERVICE_ACCOUNT": f"agentwatch-model-deploy@{PROJECT}.iam.gserviceaccount.com",
    "GCP_MONITOR_SERVICE_ACCOUNT": f"agentwatch-model-monitor@{PROJECT}.iam.gserviceaccount.com",
}
GITHUB_SECRETS = (
    "AGENTWATCH_ALERT_SLACK_WEBHOOK_URL",
    "AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE",
    "AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION",
)
STAGES = [
    "project and billing",
    "enable APIs",
    "Artifact Registry repositories",
    "service accounts and roles",
    "Cloud SQL instance",
    "service-token secrets",
    "images and the initial Cloud Run services",
    "workload identity federation",
    "GitHub repository variables",
    "Cloud Monitoring",
]
# argv fragments of commands that change something
WRITE_WORDS = {
    "create",
    "create-oidc",
    "add-iam-policy-binding",
    "deploy",
    "submit",
    "enable",
    "link",
    "set",
    "add",
    "set-password",
}

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="the script needs bash")

FAKE_COMMON = """
import json, os, sys

def log(tool, stdin=None, extra=None):
    entry = {"tool": tool, "argv": sys.argv[1:], "stdin": stdin}
    if extra:
        entry.update(extra)
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\\n")

def refuse_in_dry_run(tool):
    if os.environ.get("FAKE_MODE") == "dry":
        log(tool, extra={"forbidden": True})
        print(f"fake {tool}: called during a dry run", file=sys.stderr)
        sys.exit(97)

def arg(name):
    for item in sys.argv[1:]:
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return None
"""

FAKE_GCLOUD = (
    FAKE_COMMON
    + """
refuse_in_dry_run("gcloud")
mode = os.environ["FAKE_MODE"]
argv = sys.argv[1:]
words = [item for item in argv if not item.startswith("-")]
exists = mode == "exists"
stdin = sys.stdin.read() if "--data-file=-" in argv else None
log("gcloud", stdin)
fmt = arg("--format") or ""
joined = " ".join(words)

def done(text="", code=0):
    if text:
        print(text)
    sys.exit(code)

if joined == "config get-value account":
    done("tester@example.com")
if joined == "auth print-access-token":
    done(os.environ["FAKE_ACCESS_TOKEN"])
if joined.startswith("billing projects describe"):
    done("True")
if joined.startswith("projects describe"):
    done(os.environ["FAKE_PROJECT_NUMBER"] if "projectNumber" in fmt else "project")
if joined.startswith("services list"):
    done("\\n".join(os.environ["FAKE_APIS"].split()) if exists else "")
if joined.startswith("builds get-default-service-account"):
    number = os.environ["FAKE_PROJECT_NUMBER"]
    done(f"projects/{number}/serviceAccounts/{number}-compute@developer.gserviceaccount.com")
if joined.startswith("iam service-accounts describe") and "-compute@developer" in joined:
    done("account")
if joined.startswith("sql users list"):
    done("agentwatch\\nagentwatch_candidate\\npostgres" if exists else "")
if joined.startswith("sql operations wait"):
    done()
if joined.startswith("secrets versions access"):
    sys.stdout.write(os.environ["FAKE_STORED_SECRET"])
    sys.exit(0)
if "providers describe" in joined and "attributeCondition" in fmt:
    repo = os.environ["FAKE_GITHUB_REPO"]
    done(f"assertion.repository=='{repo}' && assertion.ref=='refs/heads/main'")
if joined.startswith("run services describe") and "status.url" in fmt:
    done("https://service.example.run.app" if exists else "", 0 if exists else 1)
if words and words[-1] == "list" or "list" in words[:3]:
    done("")
bindings = os.path.join(os.environ["FAKE_STATE_DIR"], "bindings.txt")
if "get-iam-policy" in words:
    target = words[words.index("get-iam-policy") + 1]
    lines = open(bindings, encoding="utf-8").read().splitlines() if os.path.exists(bindings) else []
    done("\\n".join(line.split("\\t", 1)[1] for line in lines if line.split("\\t", 1)[0] == target))
if "add-iam-policy-binding" in words:
    target = words[words.index("add-iam-policy-binding") + 1]
    with open(bindings, "a", encoding="utf-8") as handle:
        handle.write(f"{target}\\t{arg('--role')},{arg('--member')}\\n")
    done()
if "describe" in words:
    done("described" if exists else "", 0 if exists else 1)
done()
"""
)

FAKE_GH = (
    FAKE_COMMON
    + """
refuse_in_dry_run("gh")
argv = sys.argv[1:]
state = os.environ["FAKE_STATE_DIR"]
if argv[:2] == ["secret", "set"]:
    log("gh", sys.stdin.read())
    sys.exit(0)
log("gh")
if argv[:2] == ["auth", "status"]:
    sys.exit(0)
if argv[:2] == ["variable", "get"]:
    path = os.path.join(state, "ghvar_" + argv[2])
    if not os.path.exists(path):
        print(f"variable {argv[2]} was not found", file=sys.stderr)
        sys.exit(1)
    print(open(path, encoding="utf-8").read())
    sys.exit(0)
if argv[:2] == ["secret", "list"]:
    names = [name for name in os.environ.get("FAKE_GH_SECRETS", "").split(",") if name]
    print("\\n".join(names))
    sys.exit(0)
sys.exit(0)
"""
)

FAKE_OPENSSL = (
    FAKE_COMMON
    + """
import hashlib
refuse_in_dry_run("openssl")
counter = os.path.join(os.environ["FAKE_STATE_DIR"], "openssl.count")
count = int(open(counter).read()) + 1 if os.path.exists(counter) else 1
open(counter, "w").write(str(count))
value = hashlib.sha256(f"generated-secret-{count}".encode()).hexdigest()[: 2 * int(sys.argv[3])]
log("openssl", extra={"generated": value})
print(value)
"""
)

FAKE_CURL = (
    FAKE_COMMON
    + """
refuse_in_dry_run("curl")
argv = sys.argv[1:]
method, output, header_file, body = "GET", None, None, None
for index, item in enumerate(argv):
    if item == "-X":
        method = argv[index + 1]
    elif item == "-o":
        output = argv[index + 1]
    elif item == "-H" and argv[index + 1].startswith("@"):
        header_file = argv[index + 1][1:]
if "--data-binary" in argv:
    body = sys.stdin.read()
header = open(header_file, encoding="utf-8").read() if header_file else None
url = argv[-1]
log("curl", body, {"method": method, "header": header, "url": url})
if "notificationChannels" in url and method == "GET":
    print(json.dumps({"notificationChannels": []}))
    sys.exit(0)
response = {"name": os.environ["FAKE_CHANNEL"]} if "notificationChannels" in url else {"name": "op-1"}
with open(output, "w", encoding="utf-8") as handle:
    json.dump(response, handle)
sys.stdout.write("200")
"""
)


def changes_something(call: dict) -> bool:
    if call["tool"] == "curl":
        return call["method"] != "GET"
    return call["tool"] in ("gcloud", "gh") and bool(WRITE_WORDS & set(call["argv"][:5]))


@dataclass
class Result:
    code: int
    output: str
    calls: list[dict]

    def tool_calls(self, tool: str) -> list[dict]:
        return [call for call in self.calls if call["tool"] == tool]

    def writes(self) -> list[dict]:
        return [call for call in self.calls if changes_something(call)]

    def generated(self) -> list[str]:
        return [call["generated"] for call in self.tool_calls("openssl")]

    def gcloud(self, *words: str) -> list[dict]:
        return [
            call for call in self.tool_calls("gcloud") if call["argv"][: len(words)] == list(words)
        ]


@pytest.fixture
def sandbox(tmp_path: Path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    for name, body in (
        ("gcloud", FAKE_GCLOUD),
        ("gh", FAKE_GH),
        ("openssl", FAKE_OPENSSL),
        ("curl", FAKE_CURL),
    ):
        # A shell wrapper, not a shebang to the interpreter: a shebang cannot hold a path with a
        # space (the repository checkout may live under one).
        source = bin_dir / f"{name}.py"
        source.write_text(body, encoding="utf-8")
        path = bin_dir / name
        path.write_text(
            f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(str(source))} "$@"\n',
            encoding="utf-8",
        )
        path.chmod(0o755)
    return tmp_path


def run_bootstrap(sandbox: Path, mode: str, **settings: str) -> Result:
    log = sandbox / "calls.jsonl"
    log.unlink(missing_ok=True)
    environment = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(sandbox),
        "TMPDIR": str(sandbox),
        "FAKE_LOG": str(log),
        "FAKE_MODE": mode,
        "FAKE_STATE_DIR": str(sandbox / "state"),
        "FAKE_ACCESS_TOKEN": ACCESS_TOKEN,
        "FAKE_STORED_SECRET": STORED_SECRET,
        "FAKE_PROJECT_NUMBER": PROJECT_NUMBER,
        "FAKE_APIS": " ".join(REQUIRED_APIS),
        "FAKE_GITHUB_REPO": REPO,
        "FAKE_CHANNEL": CHANNEL,
        "GITHUB_REPO": REPO,
        "REGION": REGION,
    }
    environment.update(settings)
    completed = subprocess.run(
        ["bash", str(SCRIPT)],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    calls = []
    if log.exists():
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return Result(completed.returncode, completed.stdout + completed.stderr, calls)


def set_github_state(sandbox: Path, variables: dict[str, str]) -> None:
    for name, value in variables.items():
        (sandbox / "state" / f"ghvar_{name}").write_text(value, encoding="utf-8")


def test_refuses_without_project_id(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "dry", DRY_RUN="true")
    assert result.code != 0
    assert "PROJECT_ID is required" in result.output
    assert "Usage:" in result.output
    assert result.calls == []


def test_refuses_the_existing_project_without_allow_existing(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "dry", DRY_RUN="true", PROJECT_ID="agentwatch-512815")
    assert result.code != 0
    assert "refusing to run against the existing project agentwatch-512815" in result.output
    assert result.calls == []


def test_allow_existing_admits_the_existing_project(sandbox: Path) -> None:
    result = run_bootstrap(
        sandbox, "dry", DRY_RUN="true", PROJECT_ID="agentwatch-512815", ALLOW_EXISTING="true"
    )
    assert result.code == 0, result.output
    assert result.calls == []


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("DRY_RUN", "yes", "DRY_RUN must be true or false"),
        ("PROJECT_ID", "Bad_Project", "is not a valid project id"),
        ("CREATE_PROJECT", "true", "CREATE_PROJECT=true needs BILLING_ACCOUNT"),
        ("ALERT_EMAIL", 'a"b@example.com', "ALERT_EMAIL is not an email address"),
        ("GITHUB_REPO", "no-slash", "GITHUB_REPO must be owner/name"),
    ],
)
def test_rejects_invalid_settings(sandbox: Path, setting: str, value: str, message: str) -> None:
    settings = {"DRY_RUN": "true", "PROJECT_ID": PROJECT, setting: value}
    result = run_bootstrap(sandbox, "dry", **settings)
    assert result.code != 0
    assert message in result.output
    assert result.calls == []


def test_dry_run_prints_the_stages_in_order_and_calls_nothing(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "dry", DRY_RUN="true", PROJECT_ID=PROJECT, MONITORING="true")
    assert result.code == 0, result.output
    assert result.calls == [], "a dry run must not call gcloud, gh, openssl or curl"
    positions = [result.output.index(f"== Stage {n}: {name}") for n, name in enumerate(STAGES, 1)]
    assert positions == sorted(positions)
    for planned in (
        "+ gcloud sql instances create agentwatch-db",
        "+ gcloud run deploy agentwatch-worker ",
        "+ gcloud run deploy agentwatch-web ",
        "+ gcloud iam workload-identity-pools providers create-oidc github",
        "+ gh variable set GCP_DEPLOY_SERVICE_ACCOUNT",
        "+ gcloud monitoring policies create",
    ):
        assert planned in result.output
    assert "gcloud run deploy agentwatch-worker-candidate" not in result.output
    assert "Next steps" in result.output


def test_a_fresh_project_creates_everything(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert result.code == 0, result.output
    assert len(result.gcloud("sql", "instances", "create")) == 1
    created_secrets = {call["argv"][2] for call in result.gcloud("secrets", "create")}
    assert created_secrets == {
        "agentwatch-db-password",
        "agentwatch-database-url",
        "agentwatch-candidate-database-url",
        "agentwatch-worker-service-token",
        "agentwatch-candidate-worker-service-token",
    }
    deployed = [call["argv"][2] for call in result.gcloud("run", "deploy")]
    assert deployed == ["agentwatch-worker", "agentwatch-web"]
    configs = [arg for call in result.gcloud("builds", "submit") for arg in call["argv"]]
    assert "--config=deploy/cloudbuild/worker-bootstrap.yaml" in configs
    assert "--config=deploy/cloudbuild/web.yaml" in configs
    assert len(result.gcloud("iam", "workload-identity-pools", "create")) == 1
    variables = {
        call["argv"][2]: call["argv"][-1]
        for call in result.tool_calls("gh")
        if call["argv"][:2] == ["variable", "set"]
    }
    assert variables == GITHUB_VARIABLES
    users = [call for call in result.tool_calls("curl") if "/users" in call["url"]]
    assert [call["method"] for call in users] == ["POST", "POST"]


def test_the_web_service_account_can_read_cloud_monitoring(sandbox: Path) -> None:
    """The Our stack page reads Cloud Monitoring as agentwatch-run (ADR 0031)."""
    member = f"--member=serviceAccount:agentwatch-run@{PROJECT}.iam.gserviceaccount.com"
    dry = run_bootstrap(sandbox, "dry", DRY_RUN="true", PROJECT_ID=PROJECT)
    assert dry.code == 0, dry.output
    assert "--role=roles/monitoring.viewer" in dry.output
    fresh = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert fresh.code == 0, fresh.output
    viewer = [
        call
        for call in fresh.gcloud("projects", "add-iam-policy-binding")
        if "--role=roles/monitoring.viewer" in call["argv"]
    ]
    assert len(viewer) == 1
    assert member in viewer[0]["argv"]
    assert viewer[0]["argv"][2] == PROJECT


def test_an_existing_environment_is_skipped(sandbox: Path) -> None:
    """A second run over what the first created changes nothing, except the one binding the
    first run could not make: the candidate service now exists (the deploy workflow made it)."""
    first = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert first.code == 0, first.output
    assert len(first.gcloud("projects", "add-iam-policy-binding")) > 0
    assert (
        first.gcloud("run", "services", "add-iam-policy-binding", "agentwatch-worker-candidate")
        == []
    )
    set_github_state(sandbox, GITHUB_VARIABLES)
    second = run_bootstrap(
        sandbox,
        "exists",
        PROJECT_ID=PROJECT,
        FAKE_GH_SECRETS=",".join(GITHUB_SECRETS),
    )
    assert second.code == 0, second.output
    candidate_binding = ["run", "services", "add-iam-policy-binding", "agentwatch-worker-candidate"]
    unexpected = [call for call in second.writes() if call["argv"][:4] != candidate_binding]
    assert unexpected == [], unexpected
    assert len(second.gcloud(*candidate_binding)) == 1
    assert second.generated() == []
    assert "exists, skipped" in second.output

    third = run_bootstrap(
        sandbox, "exists", PROJECT_ID=PROJECT, FAKE_GH_SECRETS=",".join(GITHUB_SECRETS)
    )
    assert third.code == 0, third.output
    assert third.writes() == []


def test_monitoring_creates_policies_with_the_channel(sandbox: Path) -> None:
    result = run_bootstrap(
        sandbox, "missing", PROJECT_ID=PROJECT, MONITORING="true", ALERT_EMAIL="ops@example.com"
    )
    assert result.code == 0, result.output
    policies = result.gcloud("monitoring", "policies", "create")
    assert len(policies) >= 4
    assert all(f"--notification-channels={CHANNEL}" in call["argv"] for call in policies)
    channel = [
        call
        for call in result.tool_calls("curl")
        if call["method"] == "POST" and "notificationChannels" in call["url"]
    ]
    assert len(channel) == 1
    assert json.loads(channel[0]["stdin"])["labels"]["email_address"] == "ops@example.com"


def test_generated_secrets_never_reach_argv_or_output(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert result.code == 0, result.output
    generated = result.generated()
    assert len(generated) == 4  # two database passwords, two service tokens
    sensitive = [*generated, ACCESS_TOKEN]
    for call in result.calls:
        argv = " ".join(call["argv"])
        for value in sensitive:
            assert value not in argv, f"secret in argv of {call['tool']} {call['argv'][:3]}"
    for value in sensitive:
        assert value not in result.output
    # The values did travel, on stdin and on the curl header descriptor.
    piped = " ".join(call["stdin"] or "" for call in result.calls)
    for value in generated:
        assert value in piped
    assert all(
        call["header"] == f"Authorization: Bearer {ACCESS_TOKEN}\n"
        for call in result.tool_calls("curl")
    )


def test_database_url_is_composed_from_the_generated_password(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert result.code == 0, result.output
    stdin = {call["argv"][2]: call["stdin"] for call in result.gcloud("secrets", "create")}
    password = stdin["agentwatch-db-password"]
    assert stdin["agentwatch-database-url"] == (
        f"postgresql://agentwatch:{password}@/agentwatch"
        f"?host=/cloudsql/{PROJECT}:{REGION}:agentwatch-db"
    )
    candidate_url = stdin["agentwatch-candidate-database-url"]
    assert candidate_url.startswith("postgresql://agentwatch_candidate:")
    assert candidate_url.endswith(
        f"@/agentwatch_candidate?host=/cloudsql/{PROJECT}:{REGION}:agentwatch-db"
    )
    user_bodies = [
        json.loads(call["stdin"]) for call in result.tool_calls("curl") if "/users" in call["url"]
    ]
    assert user_bodies[0] == {"name": "agentwatch", "password": password}


def test_service_tokens_reach_github_on_stdin(sandbox: Path) -> None:
    result = run_bootstrap(sandbox, "missing", PROJECT_ID=PROJECT)
    assert result.code == 0, result.output
    stored = {call["argv"][2]: call["stdin"] for call in result.gcloud("secrets", "create")}
    github = {
        call["argv"][2]: call["stdin"]
        for call in result.tool_calls("gh")
        if call["argv"][:2] == ["secret", "set"]
    }
    assert github == {
        "AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION": stored["agentwatch-worker-service-token"],
        "AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE": stored[
            "agentwatch-candidate-worker-service-token"
        ],
    }
    assert "AGENTWATCH_ALERT_SLACK_WEBHOOK_URL" in result.output  # the owner must supply it


def test_existing_token_is_copied_from_secret_manager_when_github_lacks_it(sandbox: Path) -> None:
    set_github_state(sandbox, GITHUB_VARIABLES)
    result = run_bootstrap(
        sandbox, "exists", PROJECT_ID=PROJECT, FAKE_GH_SECRETS="AGENTWATCH_ALERT_SLACK_WEBHOOK_URL"
    )
    assert result.code == 0, result.output
    github = {
        call["argv"][2]: call["stdin"]
        for call in result.tool_calls("gh")
        if call["argv"][:2] == ["secret", "set"]
    }
    assert github == {
        "AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION": STORED_SECRET,
        "AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE": STORED_SECRET,
    }
    assert STORED_SECRET not in result.output


def test_a_repository_pointing_elsewhere_is_not_changed(sandbox: Path) -> None:
    set_github_state(sandbox, {"GCP_PROJECT_ID": "someone-elses-project"})
    result = run_bootstrap(
        sandbox, "missing", PROJECT_ID=PROJECT, FAKE_GH_SECRETS=",".join(GITHUB_SECRETS)
    )
    assert result.code != 0
    assert "stage 9 stopped before writing to GitHub" in result.output
    assert "someone-elses-project" in result.output
    github_writes = [call for call in result.writes() if call["tool"] == "gh"]
    assert github_writes == []


def test_overwrite_replaces_a_repository_pointing_elsewhere(sandbox: Path) -> None:
    set_github_state(sandbox, {"GCP_PROJECT_ID": "someone-elses-project"})
    result = run_bootstrap(
        sandbox,
        "missing",
        PROJECT_ID=PROJECT,
        FAKE_GH_SECRETS=",".join(GITHUB_SECRETS),
        GITHUB_OVERWRITE="true",
    )
    assert result.code == 0, result.output
    set_names = [
        call["argv"][2] for call in result.tool_calls("gh") if call["argv"][1:2] == ["set"]
    ]
    assert "GCP_PROJECT_ID" in set_names
    assert "AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION" in set_names


def test_a_user_without_its_secret_gets_a_new_password(sandbox: Path) -> None:
    """Partial failure: the user exists but its URL secret was never written."""
    set_github_state(sandbox, GITHUB_VARIABLES)
    hook = sandbox / "bin" / "gcloud.py"
    # Make only the two DATABASE_URL secrets read as missing.
    hook.write_text(
        hook.read_text(encoding="utf-8").replace(
            'if "describe" in words:',
            'if "describe" in words and "database-url" in joined:\n    done("", 1)\n'
            'if "describe" in words:',
        ),
        encoding="utf-8",
    )
    result = run_bootstrap(
        sandbox, "exists", PROJECT_ID=PROJECT, FAKE_GH_SECRETS=",".join(GITHUB_SECRETS)
    )
    assert result.code == 0, result.output
    users = [call for call in result.tool_calls("curl") if "/users" in call["url"]]
    assert [call["method"] for call in users] == ["PUT", "PUT"]
    assert {call["argv"][2] for call in result.gcloud("secrets", "create")} == {
        "agentwatch-database-url",
        "agentwatch-candidate-database-url",
    }
    assert result.gcloud("sql", "instances", "create") == []
